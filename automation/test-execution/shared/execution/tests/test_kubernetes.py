"""Unit tests for the native Kubernetes load-generator Job renderer."""

import argparse
import json

import pytest

from shared.execution.kubernetes import (
    CONFIG_MOUNT,
    METADATA_MOUNT,
    RESULTS_MOUNT,
    _container_command,
    _loadgen_config,
    _metadata,
    _render_job,
)
from shared.loadgens import get_loadgen


def make_args(loadgen: str) -> argparse.Namespace:
    extra_args = {
        "guidellm": {
            "profile": "synchronous",
            "warmup": 0,
            "cooldown": 0,
            "isl": 32,
            "osl": 8,
        },
        "inference_perf": {
            "catalog_workload": "reasoning",
            "max_model_len": 2048,
            "concurrency_levels": [1],
            "num_requests_per_stage": 1,
            "num_conversations": 1,
            "shared_system_prompt_len": 0,
            "input_tokens_per_turn": {"type": "fixed", "mean": 8},
            "output_tokens_per_turn": {"type": "fixed", "mean": 4},
        },
    }[loadgen]
    return argparse.Namespace(
        kubeconfig="~/.kube/config",
        namespace="vllm-cpu-perf-eval",
        loadgen=loadgen,
        target_url="http://vllm:8000",
        model="TinyLlama/TinyLlama-1.1B-Chat-v1.0",
        workload="reasoning" if loadgen == "inference_perf" else "chat",
        run_id=f"{loadgen}-run",
        results_pvc="inference-perf-results",
        max_requests=5,
        max_seconds=60,
        rate=None,
        extra_args=json.dumps(extra_args),
        cpu="8",
        memory="8Gi",
        timeout=60,
        core_config_name="smoke",
        cores=8,
        fs_group=1001,
        keep=False,
        read_results=False,
    )


@pytest.mark.parametrize("loadgen_name", ["guidellm", "inference_perf"])
def test_job_is_native_and_cpu_isolated(loadgen_name):
    args = make_args(loadgen_name)
    loadgen = get_loadgen(loadgen_name)
    config = _loadgen_config(args)
    loadgen.validate_config(config)

    command = _container_command(loadgen_name, loadgen, config)
    metadata = _metadata(args, "image:test", args.run_id, loadgen.version)
    job = _render_job(
        args,
        "image:test",
        command,
        loadgen.get_env_vars(config),
        loadgen.get_config_files(config),
        metadata,
    )

    spec = job["spec"]["template"]["spec"]
    assert job["kind"] == "Job"
    assert spec["restartPolicy"] == "Never"
    assert spec["enableServiceLinks"] is False
    assert spec["securityContext"]["fsGroup"] == 1001

    anti_affinity = spec["affinity"]["podAntiAffinity"][
        "requiredDuringSchedulingIgnoredDuringExecution"
    ]
    assert anti_affinity[0]["labelSelector"]["matchLabels"]["app"] == "vllm"
    assert anti_affinity[0]["topologyKey"] == "kubernetes.io/hostname"

    container = spec["containers"][0]
    assert container["resources"]["limits"]["cpu"] == "8"
    assert container["volumeMounts"][0]["mountPath"] == RESULTS_MOUNT
    assert container["volumeMounts"][1]["mountPath"] == METADATA_MOUNT

    volumes = {volume["name"]: volume for volume in spec["volumes"]}
    assert (
        volumes["results"]["persistentVolumeClaim"]["claimName"]
        == "inference-perf-results"
    )
    assert volumes["metadata"]["configMap"]["name"].endswith("-metadata")


def test_inference_perf_uses_configmap_and_explicit_command():
    args = make_args("inference_perf")
    loadgen = get_loadgen("inference_perf")
    config = _loadgen_config(args)
    loadgen.validate_config(config)
    command = _container_command("inference_perf", loadgen, config)
    metadata = _metadata(args, "image:test", args.run_id, loadgen.version)
    job = _render_job(
        args,
        "image:test",
        command,
        loadgen.get_env_vars(config),
        loadgen.get_config_files(config),
        metadata,
    )

    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == ["inference-perf"]
    assert container["args"] == [
        "--config_file",
        f"{CONFIG_MOUNT}/inference-perf.yaml",
    ]
    mount_paths = {
        mount["name"]: mount["mountPath"]
        for mount in container["volumeMounts"]
    }
    assert mount_paths["config"] == CONFIG_MOUNT
    assert "inference-perf.yaml" in loadgen.get_config_files(config)
    assert metadata["workload"] == "reasoning"
    assert metadata["vllm_mode"] == "external"


def test_guidellm_uses_cli_command_and_shared_metadata():
    args = make_args("guidellm")
    loadgen = get_loadgen("guidellm")
    config = _loadgen_config(args)
    loadgen.validate_config(config)
    command = _container_command("guidellm", loadgen, config)
    metadata = _metadata(args, "image:test", args.run_id, loadgen.version)
    job = _render_job(
        args,
        "image:test",
        command,
        loadgen.get_env_vars(config),
        loadgen.get_config_files(config),
        metadata,
    )

    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == ["guidellm"]
    assert container["args"][0] == "run"
    assert "--backend" in container["args"]
    assert metadata["workload"] == "chat"
    assert metadata["guidellm_version"] == loadgen.version
