"""Wrap llm-d-benchmark for CPU Kubernetes benchmark execution.

This is the first slice of the ``migration/llm-d-benchmark`` backend. It
translates the framework's CPU model/workload/cores inputs into an
``llm-d-benchmark`` CPU scenario plus a cluster-config, invokes
``llmdbenchmark standup``/``run``/``teardown``, and copies the resulting BR0.2
reports into the existing ``results/llm`` tree.

The wrapper deliberately stays thin:

* scenario authoring and harness lifecycle belong to ``llm-d-benchmark``,
* workload shapes come from :mod:`shared.loadgens.inference_perf_loadgen`,
* CPU hardware/GuideLLM TPOT normalization is delegated to
  ``scripts/python/normalize_br_v0_2.py``.

The legacy SSH/podman path remains the default in ``cpueval``. Select this
backend with ``--execution-backend llm-d-benchmark``.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

# Make ``shared`` importable when this file is executed directly as well as
# through ``python -m shared.execution.llm_d_benchmark``.
_PACKAGE_PARENT = Path(__file__).resolve().parents[2]
if str(_PACKAGE_PARENT) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_PARENT))

from shared.loadgens.base import LoadGenConfig  # noqa: E402
from shared.loadgens.inference_perf_loadgen import (  # noqa: E402
    InferencePerfLoadGen,
)

DEFAULT_SPEC = "examples/cpu"
DEFAULT_NAMESPACE = "llmdbench-cpu-eval"
DEFAULT_HARNESS = "inference-perf"
DEFAULT_STORAGE_CLASS = "ocs-storagecluster-cephfs"
DEFAULT_SERVICE_ACCOUNT = "anyuid-sa"
DEFAULT_WORKLOAD = "chat"
DEFAULT_CORES = 16
DEFAULT_CONCURRENCY_LEVELS = "1,2"
DEFAULT_MAX_SECONDS = 300
DEFAULT_MAX_REQUESTS = 20
DEFAULT_WAIT_TIMEOUT = 900
DEFAULT_RUN_AS_USER = 0

SUPPORTED_HARNESSES = {"inference-perf", "guidellm"}

GUIDELLM_WORKLOAD_TOKENS = {
    "chat": (512, 512),
    "interactive-chat": (512, 512),
    "reasoning": (256, 2048),
    "summarization": (512, 512),
    "batch-summarization-rag": (512, 512),
    "batch_generation": (512, 4096),
    "batch-synthetic-data-generation": (512, 4096),
}
SUPPORTED_WORKLOADS = frozenset(GUIDELLM_WORKLOAD_TOKENS)


def repo_root() -> Path:
    """Return the repository root."""
    return Path(__file__).resolve().parents[4]


def results_root() -> Path:
    """Return the legacy LLM results root."""
    return repo_root() / "results" / "llm"


def normalizer_path() -> Path:
    """Return the BR0.2 normalization script."""
    return (
        Path(__file__).resolve().parents[2]
        / "scripts"
        / "python"
        / "normalize_br_v0_2.py"
    )


@dataclass
class LlmDBenchmarkConfig:
    """Inputs for one CPU llm-d-benchmark run."""

    model: str
    dut_node: str
    harness_node: str
    workload: str = DEFAULT_WORKLOAD
    cores: int = DEFAULT_CORES
    model_context_length: Optional[int] = None
    dut_memory: str = "32Gi"
    vllm_gpu_memory_utilization: float = 0.7
    vllm_max_num_seqs: Optional[int] = None
    harness: str = DEFAULT_HARNESS
    namespace: str = DEFAULT_NAMESPACE
    storage_class: str = DEFAULT_STORAGE_CLASS
    service_account: str = DEFAULT_SERVICE_ACCOUNT
    run_as_user: int = DEFAULT_RUN_AS_USER
    hardware: Optional[str] = None
    machine_type: Optional[str] = None
    accelerator_count: int = 1
    replicas: int = 1
    concurrency_levels: str = DEFAULT_CONCURRENCY_LEVELS
    max_seconds: int = DEFAULT_MAX_SECONDS
    max_requests: int = DEFAULT_MAX_REQUESTS
    wait_timeout: int = DEFAULT_WAIT_TIMEOUT
    run_budget: Optional[int] = None
    spec: str = DEFAULT_SPEC
    llmdbenchmark_bin: str = "llmdbenchmark"
    llmdbenchmark_repo: Optional[Path] = None
    kubeconfig: Optional[Path] = None
    workspace: Optional[Path] = None
    results_dir: Optional[Path] = None
    normalize_pvc: bool = True
    kubectl_bin: str = "kubectl"
    data_access_pod: Optional[str] = None
    reuse_dut: bool = False
    teardown: bool = False
    teardown_only: bool = False
    dry_run: bool = False

    def validate(self) -> None:
        """Validate inputs that would otherwise fail late in a cluster run."""
        if not self.model:
            raise ValueError("model is required")
        if not self.dut_node or not self.harness_node:
            raise ValueError(
                "dut_node and harness_node are required so the DUT and "
                "traffic generator cannot share CPUs"
            )
        if self.dut_node == self.harness_node:
            raise ValueError(
                "dut_node and harness_node must differ; the DUT and traffic "
                "generator must not share a node"
            )
        if self.cores <= 0:
            raise ValueError("cores must be a positive integer")
        if not 0 < self.vllm_gpu_memory_utilization <= 1:
            raise ValueError(
                "vllm_gpu_memory_utilization must be > 0 and <= 1"
            )
        if self.vllm_max_num_seqs is not None and self.vllm_max_num_seqs <= 0:
            raise ValueError("vllm_max_num_seqs must be positive")
        if self.harness not in SUPPORTED_HARNESSES:
            supported = ", ".join(sorted(SUPPORTED_HARNESSES))
            raise ValueError(
                f"harness '{self.harness}' is not wired yet; supported: {supported}"
            )
        if self.teardown_only and self.reuse_dut:
            raise ValueError(
                "teardown_only cannot be combined with reuse_dut; refusing "
                "to tear down a pre-existing DUT"
            )
        if self.concurrency_levels:
            for level in self.concurrency_levels.split(","):
                if not level.strip().isdigit() or int(level) <= 0:
                    raise ValueError(
                        "concurrency_levels must be a comma-separated list of "
                        "positive integers"
                    )
        if self.kubeconfig is not None and not self.kubeconfig.exists():
            raise ValueError(f"kubeconfig not found: {self.kubeconfig}")
        if self.llmdbenchmark_repo is not None:
            if not self.llmdbenchmark_repo.is_dir():
                raise ValueError(
                    f"llmdbenchmark_repo not found: {self.llmdbenchmark_repo}"
                )
        elif not self.dry_run and not Path(self.spec).exists():
            raise ValueError(
                "llmdbenchmark_repo is required when spec is not an absolute "
                "path; set LLMDBENCHMARK_REPO or --llmdbenchmark-repo"
            )


def build_cluster_config(cfg: LlmDBenchmarkConfig) -> dict[str, Any]:
    """Build the llm-d-benchmark cluster-config for a CPU run."""
    return {
        "storage": {
            "workloadPvc": {
                "accessModes": ["ReadWriteMany"],
                "storageClassName": cfg.storage_class,
            },
            "modelPvc": {
                "accessModes": ["ReadWriteMany"],
                "storageClassName": cfg.storage_class,
            },
        },
        "harness": {
            "serviceAccount": cfg.service_account,
            "runAsUser": cfg.run_as_user,
            "resources": {
                "cpu": str(cfg.cores),
                "memory": "16Gi",
            },
            "nodeSelector": {
                "kubernetes.io/hostname": cfg.harness_node,
            },
        },
        "dataAccess": {
            "serviceAccount": cfg.service_account,
            "runAsUser": cfg.run_as_user,
        },
        "vllmCommon": {
            "cacheMountPath": "",
        },
        "model": {
            "gpuMemoryUtilization": cfg.vllm_gpu_memory_utilization,
            **(
                {"maxNumSeq": cfg.vllm_max_num_seqs}
                if cfg.vllm_max_num_seqs is not None
                else {}
            ),
        },
        "standalone": {
            "nodeSelector": {
                "kubernetes.io/hostname": cfg.dut_node,
            },
            "resources": {
                "limits": {
                    "cpu": str(cfg.cores),
                    "memory": cfg.dut_memory,
                },
                "requests": {
                    "cpu": str(cfg.cores),
                    "memory": cfg.dut_memory,
                },
            },
        },
    }


def _context_fractions(workload: str) -> tuple[float, float, float]:
    """Return (input, output, shared/dynamic) fractions of the context."""
    decode_heavy = workload in {
        "reasoning",
        "batch_generation",
        "batch-synthetic-data-generation",
    }
    if decode_heavy:
        return 0.25, 0.5, 0.125
    return 0.25, 0.25, 0.125


def _scale_stat_block(
    block: Any,
    max_value: int,
    min_value: int,
) -> None:
    if not isinstance(block, dict):
        return
    cap = max(min_value, max_value)
    current_max = int(block.get("max", cap) or cap)
    block["max"] = min(current_max, cap)
    current_mean = int(block.get("mean", block["max"]) or block["max"])
    block["mean"] = min(
        current_mean,
        max(min_value, block["max"] // 2),
    )
    current_min = int(block.get("min", min_value) or min_value)
    block["min"] = min(current_min, block["mean"])


def _scale_profile_to_context(
    profile: dict[str, Any],
    context_length: int,
    workload: str,
) -> None:
    """Scale conversation-replay prompts so they fit a small model context."""
    if context_length <= 0:
        return

    input_fraction, output_fraction, shared_fraction = (
        _context_fractions(workload)
    )
    shared_cap = max(1, int(context_length * shared_fraction))
    dynamic_cap = max(1, int(context_length * shared_fraction))
    input_cap = max(1, int(context_length * input_fraction))
    output_cap = max(1, int(context_length * output_fraction))

    profile["shared_system_prompt_len"] = min(
        int(profile.get("shared_system_prompt_len", 0) or 0),
        shared_cap,
    )
    profile["max_model_len"] = min(
        int(profile.get("max_model_len", context_length) or context_length),
        context_length,
    )
    _scale_stat_block(
        profile.get("dynamic_system_prompt_len"),
        dynamic_cap,
        1,
    )
    _scale_stat_block(profile.get("input_tokens_per_turn"), input_cap, 10)
    _scale_stat_block(profile.get("output_tokens_per_turn"), output_cap, 10)

    turns = profile.get("turns_per_conversation")
    if isinstance(turns, dict):
        max_turns = max(1, context_length // 2048)
        turns["max"] = min(
            int(turns.get("max", max_turns) or max_turns),
            max_turns,
        )
        turns["mean"] = min(
            int(turns.get("mean", turns["max"]) or turns["max"]),
            turns["max"],
        )
        turns["min"] = min(
            int(turns.get("min", 1) or 1),
            turns["mean"],
        )


def build_inference_perf_profile(cfg: LlmDBenchmarkConfig) -> str:
    """Build an inference-perf profile with llm-d render placeholders.

    ``llm-d-benchmark`` replaces the ``REPLACE_ENV_*`` values with the
    detected endpoint and deployed model before starting the harness.
    """
    loadgen = InferencePerfLoadGen()
    loadgen_config = LoadGenConfig(
        target_url="REPLACE_ENV_LLMDBENCH_HARNESS_STACK_ENDPOINT_URL",
        model="REPLACE_ENV_LLMDBENCH_DEPLOY_CURRENT_MODEL",
        workload_type=cfg.workload,
        max_requests=cfg.max_requests,
        max_seconds=cfg.max_seconds,
        output_path="/workspace",
        extra_args={
            "concurrency_levels": cfg.concurrency_levels,
        },
    )
    files = loadgen.get_config_files(loadgen_config)
    profile_text = files[loadgen.CONFIG_FILENAME]
    if cfg.model_context_length:
        profile = yaml.safe_load(profile_text)
        replay = (
            profile.get("data", {}).get("conversation_replay")
            if isinstance(profile, dict)
            else None
        )
        if isinstance(replay, dict):
            _scale_profile_to_context(
                replay,
                cfg.model_context_length,
                cfg.workload,
            )
            profile_text = yaml.safe_dump(profile, sort_keys=False)
    return profile_text


def build_guidellm_profile(cfg: LlmDBenchmarkConfig) -> str:
    """Build a GuideLLM profile with llm-d render placeholders."""
    try:
        prompt_tokens, output_tokens = GUIDELLM_WORKLOAD_TOKENS[cfg.workload]
    except KeyError:
        supported = ", ".join(sorted(SUPPORTED_WORKLOADS))
        raise ValueError(
            f"unsupported workload '{cfg.workload}' for the GuideLLM "
            f"profile; supported: {supported}"
        ) from None
    profile = {
        "spec": {
            "backend": {
                "kind": "openai_http",
                "target": (
                    "REPLACE_ENV_LLMDBENCH_HARNESS_STACK_ENDPOINT_URL"
                ),
                "model": "REPLACE_ENV_LLMDBENCH_DEPLOY_CURRENT_MODEL",
                "request_format": "/v1/completions",
            },
            "profile": {
                "kind": "constant",
                "rate": 1,
            },
            "constraints": [
                {
                    "kind": "max_duration",
                    "seconds": cfg.max_seconds,
                },
                {
                    "kind": "max_requests",
                    "count": cfg.max_requests,
                },
            ],
            "data": [
                {
                    "kind": "synthetic_text",
                    "prompt_tokens": prompt_tokens,
                    "prompt_tokens_stdev": 10,
                    "prompt_tokens_min": max(1, prompt_tokens - 50),
                    "prompt_tokens_max": prompt_tokens + 50,
                    "output_tokens": output_tokens,
                    "output_tokens_stdev": 10,
                    "output_tokens_min": max(1, output_tokens - 50),
                    "output_tokens_max": output_tokens + 50,
                }
            ],
        }
    }
    if cfg.model_context_length:
        input_fraction, output_fraction, _ = _context_fractions(
            cfg.workload
        )
        prompt_cap = max(
            1, int(cfg.model_context_length * input_fraction)
        )
        output_cap = max(
            1, int(cfg.model_context_length * output_fraction)
        )
        data = profile["spec"]["data"][0]
        data["prompt_tokens"] = min(data["prompt_tokens"], prompt_cap)
        data["prompt_tokens_max"] = min(
            data["prompt_tokens_max"], prompt_cap
        )
        data["prompt_tokens_min"] = min(
            data["prompt_tokens_min"], data["prompt_tokens"]
        )
        data["output_tokens"] = min(data["output_tokens"], output_cap)
        data["output_tokens_max"] = min(
            data["output_tokens_max"], output_cap
        )
        data["output_tokens_min"] = min(
            data["output_tokens_min"], data["output_tokens"]
        )
    return yaml.safe_dump(profile, sort_keys=False)


def _resolved_bin(cfg: LlmDBenchmarkConfig) -> str:
    """Resolve the llmdbenchmark executable."""
    candidate = Path(cfg.llmdbenchmark_bin)
    if candidate.is_absolute() or os.sep in cfg.llmdbenchmark_bin:
        return str(candidate)
    if cfg.llmdbenchmark_repo is not None:
        venv_bin = cfg.llmdbenchmark_repo / ".venv" / "bin" / "llmdbenchmark"
        if venv_bin.exists():
            return str(venv_bin)
    return cfg.llmdbenchmark_bin


def build_commands(
    cfg: LlmDBenchmarkConfig,
    profile_path: Path,
    cluster_config_path: Path,
) -> list[list[str]]:
    """Build the standup/run/teardown commands for one CPU run."""
    base = [
        _resolved_bin(cfg),
        "--spec",
        cfg.spec,
        "--workspace",
        str(cfg.workspace),
    ]
    common = [
        "-p",
        cfg.namespace,
        "-t",
        "standalone",
        "--cluster-config",
        str(cluster_config_path),
    ]
    if cfg.kubeconfig is not None:
        common.extend(["--kubeconfig", str(cfg.kubeconfig)])

    commands: list[list[str]] = []
    if cfg.teardown_only:
        return [base + ["teardown"] + common + ["-m", cfg.model]]

    if not cfg.reuse_dut:
        commands.append(
            base
            + ["standup"]
            + common
            + ["-m", cfg.model, "--no-monitoring", "--skip-smoketest"]
        )

    run_cmd = (
        base
        + ["run"]
        + common
        + [
            "-m",
            cfg.model,
            "-l",
            cfg.harness,
            "--workload-file-path",
            str(profile_path),
            "--wait-timeout",
            str(cfg.wait_timeout),
        ]
    )
    if cfg.run_budget is not None:
        run_cmd.extend(["--run-budget", str(cfg.run_budget)])
    commands.append(run_cmd)

    if cfg.teardown:
        commands.append(
            base + ["teardown"] + common + ["-m", cfg.model]
        )
    return commands


def _run_command(cfg: LlmDBenchmarkConfig, command: list[str]) -> None:
    """Print and execute one llmdbenchmark command."""
    print("+ " + shlex.join(command), flush=True)
    env = os.environ.copy()
    if cfg.kubeconfig is not None:
        env["KUBECONFIG"] = str(cfg.kubeconfig)
    cwd = str(cfg.llmdbenchmark_repo) if cfg.llmdbenchmark_repo else None
    subprocess.run(command, cwd=cwd, env=env, check=True)


def _write_inputs(
    cfg: LlmDBenchmarkConfig,
    workspace: Path,
    *,
    with_profile: bool = True,
) -> tuple[Path, Path]:
    """Write the generated profile and cluster-config."""
    workspace.mkdir(parents=True, exist_ok=True)

    profile_path = workspace / f"profile-{cfg.harness}.yaml"
    if with_profile:
        if cfg.harness == "guidellm":
            profile_path.write_text(build_guidellm_profile(cfg))
        else:
            profile_path.write_text(build_inference_perf_profile(cfg))

    cluster_config_path = workspace / "cluster-config.yaml"
    cluster_config_path.write_text(
        yaml.safe_dump(build_cluster_config(cfg), sort_keys=False)
    )
    return profile_path, cluster_config_path


def _find_run_dirs(workspace: Path) -> list[Path]:
    """Return the directories containing BR0.2 reports."""
    reports = sorted(workspace.rglob("benchmark_report_v0.2*"))
    return sorted({path.parent for path in reports})


def _normalize_results(cfg: LlmDBenchmarkConfig, destination: Path) -> None:
    """Normalize copied BR0.2 reports (CPU hardware + GuideLLM TPOT)."""
    script = normalizer_path()
    if not script.exists():
        raise RuntimeError(f"BR0.2 normalizer not found: {script}")

    command = [
        sys.executable,
        str(script),
        "--input",
        str(destination),
        "--in-place",
        "--accelerator-count",
        str(cfg.accelerator_count),
        "--replicas",
        str(cfg.replicas),
    ]
    if cfg.hardware:
        command.extend(["--hardware", cfg.hardware])
    if cfg.machine_type:
        command.extend(["--machine-type", cfg.machine_type])
    subprocess.run(command, check=True)


def _kubectl_env(cfg: LlmDBenchmarkConfig) -> dict[str, str]:
    env = os.environ.copy()
    if cfg.kubeconfig is not None:
        env["KUBECONFIG"] = str(cfg.kubeconfig)
    return env


def _kubectl_capture(
    cfg: LlmDBenchmarkConfig,
    *args: str,
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [cfg.kubectl_bin, *args],
            env=_kubectl_env(cfg),
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        print(
            f"warning: could not run {cfg.kubectl_bin}: {exc}",
            file=sys.stderr,
        )
        return subprocess.CompletedProcess(
            args=[cfg.kubectl_bin, *args],
            returncode=127,
            stdout="",
            stderr=str(exc),
        )


def _kubectl_run(cfg: LlmDBenchmarkConfig, *args: str) -> int:
    command = [cfg.kubectl_bin, *args]
    print("+ " + shlex.join(command), flush=True)
    try:
        return subprocess.run(
            command,
            env=_kubectl_env(cfg),
            check=False,
        ).returncode
    except OSError as exc:
        print(
            f"warning: could not run {shlex.join(command)}: {exc}",
            file=sys.stderr,
        )
        return 127


def _find_data_access_pod(cfg: LlmDBenchmarkConfig) -> Optional[str]:
    """Find the pod that serves the workload PVC at /requests."""
    if cfg.data_access_pod:
        return cfg.data_access_pod

    result = _kubectl_capture(
        cfg,
        "-n",
        cfg.namespace,
        "get",
        "pods",
        "-l",
        "role=llm-d-benchmark-data-access",
        "-o",
        "name",
    )
    labeled: list[str] = []
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            name = line.removeprefix("pod/").strip()
            if name:
                labeled.append(name)
    if len(labeled) == 1:
        return labeled[0]
    if len(labeled) > 1:
        print(
            "warning: multiple pods labeled role=llm-d-benchmark-data-access ("
            + ", ".join(labeled)
            + "); set llmdbenchmark_data_access_pod to select one; "
            "skipping PVC normalization",
            file=sys.stderr,
        )
        return None

    # Fallback for clusters where the label query returns nothing: match on
    # the llm-d-benchmark data-access pod name. Ambiguous matches refuse to
    # guess; llmdbenchmark_data_access_pod selects explicitly.
    matches: list[str] = []
    result = _kubectl_capture(
        cfg,
        "-n",
        cfg.namespace,
        "get",
        "pods",
        "-o",
        "name",
    )
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            name = line.removeprefix("pod/").strip()
            if "access-to-harness-data" in name:
                matches.append(name)
    if len(matches) == 1:
        print(
            "warning: no pod labeled role=llm-d-benchmark-data-access; "
            f"falling back to name match: {matches[0]}",
            file=sys.stderr,
        )
        return matches[0]
    if len(matches) > 1:
        print(
            "warning: multiple data-access pods found ("
            + ", ".join(matches)
            + "); set llmdbenchmark_data_access_pod to select one; "
            "skipping PVC normalization",
            file=sys.stderr,
        )
    return None


def _normalize_pvc(
    cfg: LlmDBenchmarkConfig,
    run_dirs: list[Path],
) -> None:
    """Normalize the /requests copies that Prism reads."""
    if not cfg.normalize_pvc:
        return
    pod = _find_data_access_pod(cfg)
    if pod is None:
        print(
            "warning: no llm-d-benchmark data-access pod found; skipping "
            "PVC normalization (Prism may show unknown hardware/TPOT)",
            file=sys.stderr,
        )
        return

    script = normalizer_path()
    if not script.exists():
        print(
            f"warning: BR0.2 normalizer not found: {script}; skipping PVC "
            "normalization",
            file=sys.stderr,
        )
        return

    copy_rc = _kubectl_run(
        cfg,
        "cp",
        str(script),
        f"{cfg.namespace}/{pod}:/tmp/normalize_br_v0_2.py",
    )
    if copy_rc != 0:
        print(
            "warning: could not copy the normalizer into the data-access "
            "pod; skipping PVC normalization",
            file=sys.stderr,
        )
        return

    for run_dir in run_dirs:
        command = [
            "python3",
            "/tmp/normalize_br_v0_2.py",
            "--input",
            f"/requests/{run_dir.name}",
            "--in-place",
            "--accelerator-count",
            str(cfg.accelerator_count),
            "--replicas",
            str(cfg.replicas),
        ]
        if cfg.hardware:
            command.extend(["--hardware", cfg.hardware])
        if cfg.machine_type:
            command.extend(["--machine-type", cfg.machine_type])
        rc = _kubectl_run(
            cfg,
            "-n",
            cfg.namespace,
            "exec",
            pod,
            "--",
            *command,
        )
        if rc != 0:
            print(
                f"warning: PVC normalization failed for {run_dir.name}",
                file=sys.stderr,
            )


def _copy_results(cfg: LlmDBenchmarkConfig, run_dirs: list[Path]) -> Path:
    """Copy harness results into the existing results/llm layout."""
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    model_safe = cfg.model.replace("/", "__")
    root = cfg.results_dir or results_root()
    destination = (
        root
        / model_safe
        / f"{cfg.workload}-llmd-{timestamp}"
        / f"{cfg.cores}cores"
    )
    destination.mkdir(parents=True, exist_ok=True)

    for run_dir in run_dirs:
        shutil.copytree(run_dir, destination / run_dir.name, dirs_exist_ok=True)

    metadata = {
        "test_run_id": f"{cfg.workload}-llmd-{timestamp}",
        "model": cfg.model,
        "test_model": cfg.model,
        "workload": cfg.workload,
        "core_config_name": f"{cfg.cores}cores",
        "core_count": cfg.cores,
        "loadgen": cfg.harness.replace("-", "_"),
        "execution_backend": "llm-d-benchmark",
        "platform": "kubernetes",
        "namespace": cfg.namespace,
        "dut_node": cfg.dut_node,
        "harness_node": cfg.harness_node,
        "hardware": cfg.hardware or "unknown",
        "timestamp": timestamp,
    }
    (destination / "test-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )
    return destination


def _write_teardown_status(
    path: Optional[Path], ok: bool, detail: str = ""
) -> None:
    """Record whether teardown completed for a matrix leg."""
    if path is None:
        return
    text = "ok" if ok else "failed"
    if detail:
        text += f": {detail}"
    try:
        path.write_text(text + "\n")
    except OSError as exc:
        print(
            f"warning: could not write teardown status {path}: {exc}",
            file=sys.stderr,
        )


def run(
    cfg: LlmDBenchmarkConfig,
    *,
    teardown_status_file: Optional[Path] = None,
) -> Path:
    """Run one CPU benchmark through llm-d-benchmark.

    Returns:
        The result directory under ``results/llm``.
    """
    cfg.validate()
    workspace = cfg.workspace or Path(
        tempfile.mkdtemp(prefix="llmdbench-cpueval-")
    )
    cfg.workspace = workspace
    profile_path, cluster_config_path = _write_inputs(
        cfg, workspace, with_profile=not cfg.teardown_only
    )
    commands = build_commands(cfg, profile_path, cluster_config_path)

    if cfg.dry_run:
        print(f"profile: {profile_path}")
        print(f"cluster-config: {cluster_config_path}")
        for command in commands:
            print("+ " + shlex.join(command))
        return workspace

    if cfg.teardown_only:
        try:
            for command in commands:
                _run_command(cfg, command)
        except subprocess.CalledProcessError as exc:
            _write_teardown_status(teardown_status_file, False, str(exc))
            raise
        _write_teardown_status(teardown_status_file, True)
        return workspace

    # Keep teardown out of the normal sequence so it still runs when a
    # workload fails. A failed matrix leg should not leave its DUT behind.
    teardown_command: Optional[list[str]] = None
    if cfg.teardown and commands and "teardown" in commands[-1]:
        teardown_command = commands[-1]
        commands = commands[:-1]

    run_error: Optional[subprocess.CalledProcessError] = None
    try:
        for command in commands:
            _run_command(cfg, command)
    except subprocess.CalledProcessError as exc:
        run_error = exc
        raise
    finally:
        if teardown_command is not None:
            try:
                _run_command(cfg, teardown_command)
            except subprocess.CalledProcessError as exc:
                _write_teardown_status(
                    teardown_status_file, False, str(exc)
                )
                if run_error is None:
                    raise
                print(
                    f"warning: teardown failed after run failure: {exc}",
                    file=sys.stderr,
                )
            else:
                _write_teardown_status(teardown_status_file, True)

    run_dirs = _find_run_dirs(workspace)
    if not run_dirs:
        raise RuntimeError(
            "llm-d-benchmark finished but produced no BR0.2 reports under "
            f"{workspace}; inspect {workspace / 'logs'} for details"
        )

    destination = _copy_results(cfg, run_dirs)
    _normalize_results(cfg, destination)
    _normalize_pvc(cfg, run_dirs)
    return destination


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a CPU benchmark through llm-d-benchmark.",
    )
    parser.add_argument("--model", required=True, help="Model ID")
    parser.add_argument("--dut-node", required=True, help="DUT node hostname")
    parser.add_argument(
        "--harness-node",
        required=True,
        help="Traffic-generator node hostname",
    )
    parser.add_argument(
        "--workload",
        default=DEFAULT_WORKLOAD,
        help=f"Workload type (default: {DEFAULT_WORKLOAD})",
    )
    parser.add_argument(
        "--cores",
        type=int,
        default=DEFAULT_CORES,
        help=f"CPU cores for the DUT and harness (default: {DEFAULT_CORES})",
    )
    parser.add_argument(
        "--model-context-length",
        type=int,
        help=(
            "Model context length; scales workload prompts/outputs to fit "
            "small CPU models"
        ),
    )
    parser.add_argument(
        "--dut-memory",
        default="32Gi",
        help="Memory limit/request for the DUT (default: 32Gi)",
    )
    parser.add_argument(
        "--vllm-gpu-memory-utilization",
        type=float,
        default=0.7,
        help=(
            "vLLM KV-cache memory fraction for CPU (default: 0.7)"
        ),
    )
    parser.add_argument(
        "--vllm-max-num-seqs",
        type=int,
        help="Optional vLLM max concurrent sequences",
    )
    parser.add_argument(
        "--harness",
        default=DEFAULT_HARNESS,
        choices=sorted(SUPPORTED_HARNESSES),
        help=f"Load generator (default: {DEFAULT_HARNESS})",
    )
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    parser.add_argument("--storage-class", default=DEFAULT_STORAGE_CLASS)
    parser.add_argument("--service-account", default=DEFAULT_SERVICE_ACCOUNT)
    parser.add_argument(
        "--run-as-user",
        type=int,
        default=DEFAULT_RUN_AS_USER,
    )
    parser.add_argument("--hardware", help="Hardware label for BR0.2 reports")
    parser.add_argument("--machine-type", help="Machine type for BR0.2 reports")
    parser.add_argument("--accelerator-count", type=int, default=1)
    parser.add_argument("--replicas", type=int, default=1)
    parser.add_argument(
        "--concurrency-levels",
        default=DEFAULT_CONCURRENCY_LEVELS,
        help=f"Comma-separated inference-perf concurrency levels (default: {DEFAULT_CONCURRENCY_LEVELS})",
    )
    parser.add_argument(
        "--max-seconds",
        type=int,
        default=DEFAULT_MAX_SECONDS,
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_MAX_REQUESTS,
    )
    parser.add_argument(
        "--wait-timeout",
        type=int,
        default=DEFAULT_WAIT_TIMEOUT,
    )
    parser.add_argument("--run-budget", type=int)
    parser.add_argument("--spec", default=DEFAULT_SPEC)
    parser.add_argument(
        "--llmdbenchmark-bin",
        default=os.getenv("LLMDBENCHMARK_BIN", "llmdbenchmark"),
    )
    parser.add_argument(
        "--llmdbenchmark-repo",
        type=Path,
        default=(
            Path(os.environ["LLMDBENCHMARK_REPO"])
            if os.getenv("LLMDBENCHMARK_REPO")
            else None
        ),
    )
    parser.add_argument(
        "--kubeconfig",
        type=Path,
        default=(
            Path(os.environ["KUBECONFIG"])
            if os.getenv("KUBECONFIG")
            else None
        ),
    )
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument(
        "--normalize-pvc",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "Normalize the /requests copies that Prism reads "
            "(default: true)"
        ),
    )
    parser.add_argument(
        "--kubectl-bin",
        default=os.getenv("LLMDBENCHMARK_KUBECTL_BIN", "kubectl"),
        help="kubectl/oc binary used for PVC normalization",
    )
    parser.add_argument(
        "--data-access-pod",
        default=os.getenv("LLMDBENCH_DATA_ACCESS_POD"),
        help="Explicit data-access pod name for PVC normalization",
    )
    parser.add_argument(
        "--reuse-dut",
        action="store_true",
        help="Skip standup and run against an existing deployment",
    )
    parser.add_argument(
        "--teardown",
        action="store_true",
        help="Tear down the deployment after the run",
    )
    parser.add_argument(
        "--teardown-only",
        action="store_true",
        help=(
            "Run only the teardown step (used to clean up a group DUT after "
            "a failed matrix leg)"
        ),
    )
    parser.add_argument(
        "--result-file",
        type=Path,
        help="Write the result directory path to this file on success",
    )
    parser.add_argument(
        "--teardown-status-file",
        type=Path,
        help="Write whether teardown completed (used by the matrix runner)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Write inputs and print commands without executing",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    cfg = LlmDBenchmarkConfig(
        model=args.model,
        dut_node=args.dut_node,
        harness_node=args.harness_node,
        workload=args.workload,
        cores=args.cores,
        model_context_length=args.model_context_length,
        dut_memory=args.dut_memory,
        vllm_gpu_memory_utilization=args.vllm_gpu_memory_utilization,
        vllm_max_num_seqs=args.vllm_max_num_seqs,
        harness=args.harness,
        namespace=args.namespace,
        storage_class=args.storage_class,
        service_account=args.service_account,
        run_as_user=args.run_as_user,
        hardware=args.hardware,
        machine_type=args.machine_type,
        accelerator_count=args.accelerator_count,
        replicas=args.replicas,
        concurrency_levels=args.concurrency_levels,
        max_seconds=args.max_seconds,
        max_requests=args.max_requests,
        wait_timeout=args.wait_timeout,
        run_budget=args.run_budget,
        spec=args.spec,
        llmdbenchmark_bin=args.llmdbenchmark_bin,
        llmdbenchmark_repo=args.llmdbenchmark_repo,
        kubeconfig=args.kubeconfig,
        workspace=args.workspace,
        results_dir=args.results_dir,
        normalize_pvc=args.normalize_pvc,
        kubectl_bin=args.kubectl_bin,
        data_access_pod=args.data_access_pod,
        reuse_dut=args.reuse_dut,
        teardown=args.teardown,
        teardown_only=args.teardown_only,
        dry_run=args.dry_run,
    )
    try:
        result = run(
            cfg, teardown_status_file=args.teardown_status_file
        )
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if cfg.dry_run:
        print(f"workspace: {result}")
    elif cfg.teardown_only:
        print("teardown: complete")
    else:
        print(f"results: {result}")
        if args.result_file is not None:
            try:
                args.result_file.write_text(str(result) + "\n")
            except OSError as exc:
                print(
                    f"warning: could not write result file "
                    f"{args.result_file}: {exc}",
                    file=sys.stderr,
                )
                return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
