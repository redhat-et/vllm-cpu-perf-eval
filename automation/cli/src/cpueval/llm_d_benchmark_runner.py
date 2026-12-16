"""Bridge from cpueval to the shared llm-d-benchmark wrapper.

The wrapper lives in ``shared/execution/llm_d_benchmark.py`` so the CLI stays
a thin dispatcher and the migration backend remains usable outside cpueval.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Any, Optional

from cpueval.model_matrix import (
    expand_combinations,
    resolve_cores,
    resolve_models,
    resolve_workloads,
)
from cpueval.paths import get_repo_root

_FIRST_SLICE_SUITES = {"concurrent-load"}

SUPPORTED_SUITES = frozenset(_FIRST_SLICE_SUITES)

_STANDUP_POLICIES = {"group", "combination", "reuse"}


def _single_value(value: Any, name: str) -> str:
    """Require one value for the single-combination compatibility helper."""
    if value is None or str(value).strip() == "":
        raise ValueError(
            f"{name} is required for the llm-d-benchmark backend"
        )
    text = str(value).strip()
    if "," in text:
        raise ValueError(
            "the llm-d-benchmark backend currently runs one model/core/"
            f"workload per invocation; got multiple {name}: {text}"
        )
    return text


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _extra(
    final_vars: dict[str, Any],
    key: str,
    env: Optional[str] = None,
    default: Any = None,
) -> Any:
    """Read an llmdbenchmark_* extra var, falling back to an env var."""
    value = final_vars.get(f"llmdbenchmark_{key}")
    if value is not None and value != "":
        return value
    if env:
        return os.getenv(env, default)
    return default


def _standup_policy(final_vars: dict[str, Any]) -> str:
    """Resolve when standup runs for a matrix.

    ``group`` (default) stands up once per model/core and reuses the DUT for
    each workload. ``combination`` stands up for every model/core/workload.
    ``reuse`` never stands up and targets an existing DUT. The legacy
    ``llmdbenchmark_reuse_dut`` alias maps to ``reuse`` when no policy is set.
    """
    raw = _extra(
        final_vars,
        "standup_policy",
        "LLMDBENCHMARK_STANDUP_POLICY",
    )
    if raw is None or str(raw).strip() == "":
        if _as_bool(_extra(final_vars, "reuse_dut", default=False)):
            return "reuse"
        return "group"
    policy = str(raw).strip().lower()
    if policy not in _STANDUP_POLICIES:
        allowed = ", ".join(sorted(_STANDUP_POLICIES))
        raise ValueError(
            f"invalid llmdbenchmark_standup_policy '{raw}'; "
            f"expected one of: {allowed}"
        )
    return policy


def _optional_int(value: Any, name: str) -> Optional[int]:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer, got {value!r}") from exc


def _nodes(final_vars: dict[str, Any]) -> tuple[str, str]:
    dut_node = _extra(final_vars, "dut_node", "LLMDBENCH_DUT_NODE")
    harness_node = _extra(
        final_vars, "harness_node", "LLMDBENCH_HARNESS_NODE"
    )
    if not dut_node or not harness_node:
        raise ValueError(
            "llmdbenchmark_dut_node and llmdbenchmark_harness_node are "
            "required (or set LLMDBENCH_DUT_NODE/LLMDBENCH_HARNESS_NODE); "
            "the DUT and traffic generator must not share a node"
        )
    if str(dut_node) == str(harness_node):
        raise ValueError(
            "llmdbenchmark_dut_node and llmdbenchmark_harness_node must differ"
        )
    return str(dut_node), str(harness_node)


def _build_command_for(
    model: str,
    workload: str,
    cores: str,
    final_vars: dict[str, Any],
    dry_run: bool,
    *,
    reuse_dut: bool,
    teardown: bool,
    teardown_only: bool = False,
    model_context_length: Optional[int] = None,
) -> list[str]:
    """Build one wrapper command for a resolved model/workload/core."""
    dut_node, harness_node = _nodes(final_vars)
    wrapper = (
        get_repo_root()
        / "automation"
        / "test-execution"
        / "shared"
        / "execution"
        / "llm_d_benchmark.py"
    )
    command = [
        sys.executable,
        str(wrapper),
        "--model",
        model,
        "--workload",
        workload,
        "--cores",
        cores,
        "--dut-node",
        dut_node,
        "--harness-node",
        harness_node,
    ]
    if model_context_length is not None:
        command.extend(
            ["--model-context-length", str(model_context_length)]
        )

    optional = (
        ("harness", "LLMDBENCHMARK_HARNESS", "--harness"),
        ("namespace", "LLMDBENCHMARK_NAMESPACE", "--namespace"),
        ("storage_class", "LLMDBENCHMARK_STORAGE_CLASS", "--storage-class"),
        ("service_account", "LLMDBENCHMARK_SERVICE_ACCOUNT", "--service-account"),
        ("hardware", "LLMDBENCHMARK_HARDWARE", "--hardware"),
        ("machine_type", "LLMDBENCHMARK_MACHINE_TYPE", "--machine-type"),
        ("concurrency_levels", "LLMDBENCHMARK_CONCURRENCY_LEVELS", "--concurrency-levels"),
        ("spec", "LLMDBENCHMARK_SPEC", "--spec"),
        ("bin", "LLMDBENCHMARK_BIN", "--llmdbenchmark-bin"),
        ("repo", "LLMDBENCHMARK_REPO", "--llmdbenchmark-repo"),
        ("kubeconfig", "KUBECONFIG", "--kubeconfig"),
        ("workspace", "LLMDBENCHMARK_WORKSPACE", "--workspace"),
        ("results_dir", "LLMDBENCHMARK_RESULTS_DIR", "--results-dir"),
        ("kubectl_bin", "LLMDBENCHMARK_KUBECTL_BIN", "--kubectl-bin"),
        ("data_access_pod", "LLMDBENCH_DATA_ACCESS_POD", "--data-access-pod"),
        ("dut_memory", "LLMDBENCHMARK_DUT_MEMORY", "--dut-memory"),
        ("vllm_max_num_seqs", "LLMDBENCHMARK_VLLM_MAX_NUM_SEQS", "--vllm-max-num-seqs"),
    )
    for key, env, flag in optional:
        value = _extra(final_vars, key, env)
        if value is not None and value != "":
            command.extend([flag, str(value)])

    normalize_pvc = _extra(
        final_vars,
        "normalize_pvc",
        "LLMDBENCHMARK_NORMALIZE_PVC",
        default=True,
    )
    if not _as_bool(normalize_pvc):
        command.append("--no-normalize-pvc")

    numeric = (
        ("run_as_user", "--run-as-user"),
        ("accelerator_count", "--accelerator-count"),
        ("replicas", "--replicas"),
        ("max_seconds", "--max-seconds"),
        ("max_requests", "--max-requests"),
        ("wait_timeout", "--wait-timeout"),
        ("run_budget", "--run-budget"),
        ("vllm_gpu_memory_utilization", "--vllm-gpu-memory-utilization"),
    )
    for key, flag in numeric:
        value = _extra(final_vars, key)
        if value is not None and value != "":
            command.extend([flag, str(value)])

    if reuse_dut:
        command.append("--reuse-dut")
    if teardown:
        command.append("--teardown")
    if teardown_only:
        command.append("--teardown-only")
    if dry_run:
        command.append("--dry-run")
    return command


def latest_result_dir(results_root: Path) -> Optional[Path]:
    """Return the newest llm-d-benchmark result directory under a root."""
    if not results_root.exists():
        return None

    candidates: list[Path] = []
    for metadata_path in results_root.rglob("test-metadata.json"):
        try:
            metadata = json.loads(metadata_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if metadata.get("execution_backend") != "llm-d-benchmark":
            continue
        candidates.append(metadata_path.parent)

    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)


def result_model(result_dir: Optional[Path]) -> Optional[str]:
    """Return the model recorded in a result directory's metadata.

    Matrix runs expand presets (``--models tiny``) into concrete model IDs,
    so the newest result's ``test-metadata.json`` is the source of truth for
    what actually ran.
    """
    if result_dir is None:
        return None
    metadata_path = result_dir / "test-metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    for key in ("model", "test_model"):
        value = metadata.get(key)
        if value:
            return str(value)
    return None


def build_command(
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> list[str]:
    """Build one wrapper command; requires single model/core/workload values."""
    model = _single_value(
        final_vars.get("models") or final_vars.get("model"),
        "model",
    )
    workload = _single_value(
        final_vars.get("workloads") or final_vars.get("workload"),
        "workload",
    )
    cores = _single_value(final_vars.get("cores"), "cores")
    policy = _standup_policy(final_vars)
    reuse_dut = policy == "reuse"
    teardown = (
        _as_bool(_extra(final_vars, "teardown", default=False))
        and not reuse_dut
    )
    return _build_command_for(
        model,
        workload,
        cores,
        final_vars,
        dry_run,
        reuse_dut=reuse_dut,
        teardown=teardown,
        model_context_length=_optional_int(
            _extra(
                final_vars,
                "model_context_length",
                "LLMDBENCH_MODEL_CONTEXT_LENGTH",
            ),
            "llmdbenchmark_model_context_length",
        ),
    )


@dataclass
class _CommandGroup:
    """One (model, cores) group and its optional cleanup command."""

    model: str
    cores: str
    commands: list[list[str]]
    teardown_command: Optional[list[str]] = None


def _build_groups(
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> list[_CommandGroup]:
    """Expand the matrix into model/core groups with per-group cleanup."""
    phase = str(final_vars.get("phase", "1")).strip()
    if phase not in {"", "1", "1.0"}:
        raise ValueError(
            "the llm-d-benchmark backend currently supports phase 1 only; "
            "use --workloads to select workloads instead of phase 2/3"
        )

    models = resolve_models(
        final_vars.get("models") or final_vars.get("model"),
        suite="concurrent-load",
        skip_models=final_vars.get("skip_models"),
    )
    cores = resolve_cores(final_vars.get("cores"))
    workloads = resolve_workloads(
        final_vars.get("workloads") or final_vars.get("workload")
    )
    combinations = expand_combinations(models, cores, workloads)
    policy = _standup_policy(final_vars)
    teardown_requested = _as_bool(
        _extra(final_vars, "teardown", default=False)
    )
    fallback_context = _optional_int(
        _extra(
            final_vars,
            "model_context_length",
            "LLMDBENCH_MODEL_CONTEXT_LENGTH",
        ),
        "llmdbenchmark_model_context_length",
    )

    groups = [
        list(group)
        for _, group in groupby(
            combinations,
            key=lambda combo: (combo[0].full_name, combo[1]),
        )
    ]

    built: list[_CommandGroup] = []
    for group in groups:
        commands: list[list[str]] = []
        for index, (model, core, workload) in enumerate(group):
            if policy == "combination":
                reuse_dut = False
                teardown = teardown_requested
            elif policy == "reuse":
                reuse_dut = True
                teardown = False
            else:  # group
                # The first workload performs standup; the rest reuse it.
                # Teardown runs only at the end of the group.
                reuse_dut = index > 0
                teardown = (
                    teardown_requested and index == len(group) - 1
                )
            commands.append(
                _build_command_for(
                    model.full_name,
                    workload,
                    str(core),
                    final_vars,
                    dry_run,
                    reuse_dut=reuse_dut,
                    teardown=teardown,
                    model_context_length=(
                        model.context_length or fallback_context
                    ),
                )
            )
        group_model, group_core, group_workload = group[0]
        teardown_command: Optional[list[str]] = None
        if policy != "reuse" and teardown_requested:
            # Fail-fast cleanup: the wrapper reports whether its own teardown
            # ran, so the runner can recover from setup failures without
            # duplicating a successful teardown.
            teardown_command = _build_command_for(
                group_model.full_name,
                group_workload,
                str(group_core),
                final_vars,
                dry_run,
                reuse_dut=False,
                teardown=False,
                teardown_only=True,
                model_context_length=(
                    group_model.context_length or fallback_context
                ),
            )
        built.append(
            _CommandGroup(
                model=group_model.full_name,
                cores=str(group_core),
                commands=commands,
                teardown_command=teardown_command,
            )
        )
    return built


def build_commands(
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> list[list[str]]:
    """Expand the concurrent-load matrix into one wrapper command per combo."""
    return [
        command
        for group in _build_groups(final_vars, dry_run)
        for command in group.commands
    ]


def _teardown_completed(path: Path) -> bool:
    """Return True when the wrapper reported a successful teardown."""
    try:
        text = path.read_text().strip()
    except OSError:
        return False
    return text.split(":", 1)[0].strip().lower() == "ok"


def run_llm_d_benchmark_suite(
    suite: str,
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> tuple[int, list[Path]]:
    """Run the shared wrapper for every expanded suite combination.

    Returns the exit code and the result directories reported by each
    successful leg, so callers no longer need to guess with mtime.
    """
    if suite not in _FIRST_SLICE_SUITES:
        supported = ", ".join(sorted(_FIRST_SLICE_SUITES))
        raise ValueError(
            f"suite '{suite}' is not wired to the llm-d-benchmark backend "
            f"yet; supported: {supported}"
        )

    groups = _build_groups(final_vars, dry_run=dry_run)
    combination_count = sum(len(group.commands) for group in groups)
    print(f"llm-d-benchmark backend: {combination_count} combination(s)")
    policy = _standup_policy(final_vars)
    teardown = _as_bool(_extra(final_vars, "teardown", default=False))
    if policy == "group":
        print(
            "standup runs once per model/core group; set "
            "llmdbenchmark_teardown=true to remove each DUT after its group",
            file=sys.stderr,
        )
    elif policy == "combination":
        print(
            "standup runs for every combination; set "
            "llmdbenchmark_teardown=true to remove each DUT after its run",
            file=sys.stderr,
        )
    elif teardown:
        print(
            "warning: llmdbenchmark_teardown is ignored when reusing an "
            "existing DUT",
            file=sys.stderr,
        )

    continue_on_error = _as_bool(final_vars.get("continue_on_error", False))
    exit_code = 0
    result_paths: list[Path] = []
    with tempfile.TemporaryDirectory(
        prefix="llmdbench-cpueval-results-"
    ) as result_dir:
        leg = 0
        for group in groups:
            last_index = len(group.commands) - 1
            for index, command in enumerate(group.commands):
                leg_command = list(command)
                result_file = Path(result_dir) / f"leg-{leg}.txt"
                teardown_status = (
                    Path(result_dir) / f"leg-{leg}-teardown.txt"
                )
                leg += 1
                if not dry_run:
                    leg_command.extend(
                        [
                            "--result-file",
                            str(result_file),
                            "--teardown-status-file",
                            str(teardown_status),
                        ]
                    )
                returncode = subprocess.run(
                    leg_command,
                    cwd=get_repo_root(),
                    stdout=sys.stdout,
                    stderr=sys.stderr,
                ).returncode
                if returncode == 0:
                    if not dry_run:
                        try:
                            reported = result_file.read_text().strip()
                        except OSError:
                            reported = ""
                        if reported:
                            reported_path = Path(reported)
                            if not reported_path.is_absolute():
                                reported_path = (
                                    get_repo_root() / reported_path
                                )
                            result_paths.append(reported_path.resolve())
                    continue

                exit_code = returncode
                is_standup_leg = "--reuse-dut" not in command
                is_last_leg = index == last_index
                if is_standup_leg and not is_last_leg:
                    print(
                        "warning: standup failed for "
                        f"{group.model} ({group.cores} cores); skipping the "
                        "remaining workloads in this group",
                        file=sys.stderr,
                    )

                # A workload failure mid-group can keep reusing the DUT when
                # the matrix continues; a standup failure cannot.
                if continue_on_error and not is_standup_leg and not is_last_leg:
                    continue

                if group.teardown_command is not None:
                    if _teardown_completed(teardown_status):
                        print(
                            "teardown: wrapper already removed the DUT for "
                            f"{group.model} ({group.cores} cores)",
                            file=sys.stderr,
                        )
                    else:
                        print(
                            "teardown: cleaning up DUT for "
                            f"{group.model} ({group.cores} cores) after a "
                            "failed leg",
                            file=sys.stderr,
                        )
                        cleanup_rc = subprocess.run(
                            group.teardown_command,
                            cwd=get_repo_root(),
                            stdout=sys.stdout,
                            stderr=sys.stderr,
                        ).returncode
                        if cleanup_rc != 0:
                            print(
                                "warning: teardown after failure returned "
                                f"{cleanup_rc}; remove the DUT manually",
                                file=sys.stderr,
                            )

                if not continue_on_error:
                    return exit_code, result_paths
                break
    return exit_code, result_paths
