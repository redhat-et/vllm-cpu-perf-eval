"""Run a load generator as a native Kubernetes Job.

This is the Phase 1 Kubernetes execution path. It uses the existing
``shared.loadgens`` adapters for the command, environment, config files, and
container image, then renders native ``Job``/``ConfigMap`` resources. The vLLM
server is expected to be reachable at ``--target-url`` (for example the
``vllm`` Service in the same namespace).

The load-generator pod uses pod anti-affinity against ``app=vllm`` so it runs
on a different node from the server. On multi-node clusters this guarantees
that the server and the traffic generator do not share CPUs. For a single-node
cluster, pass explicit CPU affinity through the load-generator command or use
a CPU-managed node pool instead.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from shared.loadgens import get_loadgen
from shared.loadgens.base import LoadGenConfig

RESULTS_MOUNT = "/results"
CONFIG_MOUNT = "/config"
METADATA_MOUNT = "/metadata"
METADATA_FILENAME = "test-metadata.json"


def _slug(value: str, limit: int = 50) -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9-]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value[:limit].rstrip("-") or "run"


def _kubectl(
    args: List[str],
    kubeconfig: str,
    namespace: str,
    *,
    check: bool = True,
    stdin: Optional[str] = None,
) -> subprocess.CompletedProcess:
    cmd = [
        "kubectl",
        "--kubeconfig",
        kubeconfig,
        "-n",
        namespace,
        *args,
    ]
    result = subprocess.run(
        cmd,
        input=stdin,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"kubectl {' '.join(args)} failed:\n{result.stderr}"
        )
    return result


def _apply(
    obj: Dict[str, Any],
    kubeconfig: str,
    namespace: str,
) -> None:
    _kubectl(
        ["apply", "-f", "-"],
        kubeconfig,
        namespace,
        stdin=json.dumps(obj),
    )


def _loadgen_config(args: argparse.Namespace) -> LoadGenConfig:
    extra_args: Dict[str, Any] = {}
    if args.extra_args:
        extra_args = json.loads(args.extra_args)
    return LoadGenConfig(
        target_url=args.target_url,
        model=args.model,
        workload_type=args.workload,
        max_requests=args.max_requests,
        max_seconds=args.max_seconds,
        rate=args.rate,
        output_path=f"{RESULTS_MOUNT}/{args.run_id}",
        extra_args=extra_args,
    )


def _metadata(
    args: argparse.Namespace,
    image: str,
    run_id: str,
    loadgen_version: str,
) -> Dict[str, Any]:
    return {
        "test_run_id": run_id,
        "config_type": "kubernetes",
        "loadgen": args.loadgen,
        "inference_perf_container_image": image,
        "inference_perf_workload": args.workload,
        "workload": args.workload,
        "core_config_name": args.core_config_name,
        "core_count": args.cores,
        "tensor_parallel": 1,
        "model": args.model,
        "platform": "kubernetes",
        "backend": "vllm",
        "vllm_version": "external/unknown",
        "vllm_container_image": "external",
        "vllm_mode": "external",
        "vllm_endpoint_url": args.target_url,
        "guidellm_version": (
            loadgen_version if args.loadgen == "guidellm" else "n/a"
        ),
        "model_source": "specified",
        "sut_boundary": "model_engine",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _render_job(
    args: argparse.Namespace,
    image: str,
    command: List[str],
    env: Dict[str, str],
    config_files: Dict[str, str],
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    job_name = f"loadgen-{_slug(args.run_id, 40)}"
    output_path = f"{RESULTS_MOUNT}/{args.run_id}"

    env_list = [
        {"name": "HOME", "value": "/tmp"},
        {"name": "HF_HOME", "value": "/tmp/hf"},
        {"name": "PYTHONUNBUFFERED", "value": "1"},
    ]
    env_list.extend(
        {"name": key, "value": value}
        for key, value in sorted(env.items())
        if key not in {"HOME", "HF_HOME", "PYTHONUNBUFFERED"}
    )

    volume_mounts: List[Dict[str, Any]] = [
        {"name": "results", "mountPath": RESULTS_MOUNT},
        {"name": "metadata", "mountPath": METADATA_MOUNT},
    ]
    volumes: List[Dict[str, Any]] = [
        {
            "name": "results",
            "persistentVolumeClaim": {"claimName": args.results_pvc},
        },
        {
            "name": "metadata",
            "configMap": {"name": f"{job_name}-metadata"},
        },
    ]

    if config_files:
        volume_mounts.append(
            {
                "name": "config",
                "mountPath": CONFIG_MOUNT,
                "readOnly": True,
            }
        )
        volumes.append(
            {
                "name": "config",
                "configMap": {"name": f"{job_name}-config"},
            }
        )

    init_command = (
        f"mkdir -p {output_path} && "
        f"cp {METADATA_MOUNT}/{METADATA_FILENAME} "
        f"{output_path}/{METADATA_FILENAME}"
    )

    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": job_name,
            "labels": {
                "app": "loadgen",
                "loadgen": args.loadgen,
                "run-id": _slug(args.run_id, 40),
            },
        },
        "spec": {
            "backoffLimit": 0,
            "template": {
                "metadata": {
                    "labels": {
                        "app": "loadgen",
                        "loadgen": args.loadgen,
                    }
                },
                "spec": {
                    "restartPolicy": "Never",
                    "enableServiceLinks": False,
                    **(
                        {"securityContext": {"fsGroup": args.fs_group}}
                        if args.fs_group
                        else {}
                    ),
                    "affinity": {
                        "podAntiAffinity": {
                            "requiredDuringSchedulingIgnoredDuringExecution": [
                                {
                                    "labelSelector": {
                                        "matchLabels": {"app": "vllm"}
                                    },
                                    "topologyKey": "kubernetes.io/hostname",
                                }
                            ]
                        }
                    },
                    "initContainers": [
                        {
                            "name": "metadata",
                            "image": "busybox:1.36",
                            "command": ["sh", "-c", init_command],
                            "volumeMounts": [
                                {
                                    "name": "results",
                                    "mountPath": RESULTS_MOUNT,
                                },
                                {
                                    "name": "metadata",
                                    "mountPath": METADATA_MOUNT,
                                    "readOnly": True,
                                },
                            ],
                        }
                    ],
                    "containers": [
                        {
                            "name": "loadgen",
                            "image": image,
                            "imagePullPolicy": "IfNotPresent",
                            "command": [command[0]],
                            "args": command[1:],
                            "env": env_list,
                            "resources": {
                                "requests": {
                                    "cpu": args.cpu,
                                    "memory": args.memory,
                                },
                                "limits": {
                                    "cpu": args.cpu,
                                    "memory": args.memory,
                                },
                            },
                            "volumeMounts": volume_mounts,
                        }
                    ],
                    "volumes": volumes,
                },
            },
        },
    }


def _wait_for_job(
    job_name: str,
    kubeconfig: str,
    namespace: str,
    timeout: int,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = _kubectl(
            [
                "get",
                "job",
                job_name,
                "-o",
                "jsonpath={.status.conditions[?(@.type==\"Complete\")].status}",
            ],
            kubeconfig,
            namespace,
            check=False,
        )
        if result.stdout.strip() == "True":
            return True
        failed = _kubectl(
            [
                "get",
                "job",
                job_name,
                "-o",
                "jsonpath={.status.conditions[?(@.type==\"Failed\")].status}",
            ],
            kubeconfig,
            namespace,
            check=False,
        )
        if failed.stdout.strip() == "True":
            return False
        time.sleep(5)
    return False


def _pod_name(
    job_name: str,
    kubeconfig: str,
    namespace: str,
) -> str:
    result = _kubectl(
        [
            "get",
            "pods",
            "-l",
            f"job-name={job_name}",
            "-o",
            "jsonpath={.items[0].metadata.name}",
        ],
        kubeconfig,
        namespace,
        check=False,
    )
    return result.stdout.strip()


def _logs(
    pod: str,
    kubeconfig: str,
    namespace: str,
) -> str:
    result = _kubectl(
        ["logs", pod, "--tail=200"],
        kubeconfig,
        namespace,
        check=False,
    )
    return (result.stdout or "") + (result.stderr or "")


def _delete_job(
    job_name: str,
    kubeconfig: str,
    namespace: str,
) -> None:
    _kubectl(
        ["delete", "job", job_name, "--ignore-not-found", "--wait=true"],
        kubeconfig,
        namespace,
        check=False,
    )


def _read_results(
    job_name: str,
    args: argparse.Namespace,
) -> None:
    reader = f"reader-{_slug(job_name, 40)}"
    script = (
        "find /results -maxdepth 5 -type f "
        "\\( -name summary_lifecycle_metrics.json "
        "-o -name benchmarks.json "
        "-o -name test-metadata.json \\) "
        "-print -exec sh -c 'echo ---; cat \"$1\"' _ {} \\;"
    )
    pod = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": {"name": reader},
        "spec": {
            "restartPolicy": "Never",
            "containers": [
                {
                    "name": "reader",
                    "image": "busybox:1.36",
                    "command": ["sh", "-c", script],
                    "volumeMounts": [
                        {
                            "name": "results",
                            "mountPath": RESULTS_MOUNT,
                            "readOnly": True,
                        }
                    ],
                }
            ],
            "volumes": [
                {
                    "name": "results",
                    "persistentVolumeClaim": {
                        "claimName": args.results_pvc
                    },
                }
            ],
        },
    }
    _kubectl(
        ["delete", "pod", reader, "--ignore-not-found", "--wait=true"],
        args.kubeconfig,
        args.namespace,
        check=False,
    )
    _apply(pod, args.kubeconfig, args.namespace)
    _kubectl(
        ["wait", "--for=condition=Ready", f"pod/{reader}", "--timeout=120s"],
        args.kubeconfig,
        args.namespace,
        check=False,
    )
    print("--- results ---")
    print(_logs(reader, args.kubeconfig, args.namespace))
    _kubectl(
        ["delete", "pod", reader, "--ignore-not-found", "--wait=true"],
        args.kubeconfig,
        args.namespace,
        check=False,
    )


def _container_command(
    loadgen_name: str,
    loadgen: Any,
    config: LoadGenConfig,
) -> List[str]:
    if loadgen_name == "guidellm":
        return ["guidellm", *loadgen.get_command(config)]
    if loadgen_name == "inference_perf":
        return [
            "inference-perf",
            "--config_file",
            f"{CONFIG_MOUNT}/inference-perf.yaml",
        ]
    raise SystemExit(
        f"Unsupported k8s load generator: {loadgen_name}"
    )


def run(args: argparse.Namespace) -> int:
    loadgen = get_loadgen(args.loadgen)
    config = _loadgen_config(args)
    loadgen.validate_config(config)

    loadgen_command = _container_command(args.loadgen, loadgen, config)

    image = loadgen.get_container_image()
    env = loadgen.get_env_vars(config)
    config_files = loadgen.get_config_files(config)
    metadata = _metadata(args, image, args.run_id, loadgen.version)
    job = _render_job(
        args,
        image,
        loadgen_command,
        env,
        config_files,
        metadata,
    )
    job_name = job["metadata"]["name"]

    metadata_config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": f"{job_name}-metadata"},
        "data": {METADATA_FILENAME: json.dumps(metadata, indent=2)},
    }
    _apply(metadata_config, args.kubeconfig, args.namespace)

    if config_files:
        config_config = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": f"{job_name}-config"},
            "data": config_files,
        }
        _apply(config_config, args.kubeconfig, args.namespace)

    _delete_job(job_name, args.kubeconfig, args.namespace)
    print(f"Applying Job {job_name} in {args.namespace}")
    _apply(job, args.kubeconfig, args.namespace)

    completed = _wait_for_job(
        job_name,
        args.kubeconfig,
        args.namespace,
        args.timeout,
    )
    pod = _pod_name(job_name, args.kubeconfig, args.namespace)
    if pod:
        node = _kubectl(
            [
                "get",
                "pod",
                pod,
                "-o",
                "jsonpath={.spec.nodeName}",
            ],
            args.kubeconfig,
            args.namespace,
            check=False,
        ).stdout.strip()
        print(f"Loadgen pod: {pod} (node: {node or 'unknown'})")
        print(_logs(pod, args.kubeconfig, args.namespace))

    if not completed:
        print(
            f"Job {job_name} did not complete successfully",
            file=sys.stderr,
        )
        return 1

    print(f"Job {job_name} completed")
    if args.read_results:
        _delete_job(job_name, args.kubeconfig, args.namespace)
        _read_results(job_name, args)
    elif not args.keep:
        _delete_job(job_name, args.kubeconfig, args.namespace)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a load generator as a Kubernetes Job"
    )
    parser.add_argument("--kubeconfig", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument(
        "--loadgen",
        required=True,
        choices=["guidellm", "inference_perf"],
    )
    parser.add_argument("--target-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--workload", default="chat")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--results-pvc", required=True)
    parser.add_argument("--max-requests", type=int, default=5)
    parser.add_argument("--max-seconds", type=int, default=300)
    parser.add_argument("--rate", default=None)
    parser.add_argument("--extra-args", default=None)
    parser.add_argument("--cpu", default="8")
    parser.add_argument("--memory", default="8Gi")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--core-config-name", default="k8s-loadgen")
    parser.add_argument("--cores", type=int, default=8)
    parser.add_argument(
        "--fs-group",
        type=int,
        default=None,
        help="Pod fsGroup for the results PVC (OpenShift random UID)",
    )
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--read-results", action="store_true")
    return parser


def main() -> None:
    args = _parser().parse_args()
    if not args.run_id:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        args.run_id = f"{args.loadgen}-{args.workload}-{stamp}"
    sys.exit(run(args))


if __name__ == "__main__":
    main()
