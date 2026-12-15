"""Bridge from cpueval to the shared llm-d-benchmark wrapper.

The wrapper lives in ``shared/execution/llm_d_benchmark.py`` so the CLI stays
a thin dispatcher and the migration backend remains usable outside cpueval.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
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
    )
    for key, env, flag in optional:
        value = _extra(final_vars, key, env)
        if value is not None and value != "":
            command.extend([flag, str(value)])

    numeric = (
        ("run_as_user", "--run-as-user"),
        ("accelerator_count", "--accelerator-count"),
        ("replicas", "--replicas"),
        ("max_seconds", "--max-seconds"),
        ("max_requests", "--max-requests"),
        ("wait_timeout", "--wait-timeout"),
        ("run_budget", "--run-budget"),
    )
    for key, flag in numeric:
        value = _extra(final_vars, key)
        if value is not None and value != "":
            command.extend([flag, str(value)])

    if reuse_dut:
        command.append("--reuse-dut")
    if teardown:
        command.append("--teardown")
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
    return _build_command_for(
        model,
        workload,
        cores,
        final_vars,
        dry_run,
        reuse_dut=_as_bool(
            _extra(final_vars, "reuse_dut", default=False)
        ),
        teardown=_as_bool(
            _extra(final_vars, "teardown", default=False)
        ),
    )


def build_commands(
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> list[list[str]]:
    """Expand the concurrent-load matrix into one wrapper command per combo."""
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
    reuse_dut = _as_bool(_extra(final_vars, "reuse_dut", default=False))
    teardown = _as_bool(_extra(final_vars, "teardown", default=False))

    groups = [
        list(group)
        for _, group in groupby(
            combinations,
            key=lambda combo: (combo[0].full_name, combo[1]),
        )
    ]

    commands: list[list[str]] = []
    for group in groups:
        for index, (model, core, workload) in enumerate(group):
            commands.append(
                _build_command_for(
                    model.full_name,
                    workload,
                    str(core),
                    final_vars,
                    dry_run,
                    # The first workload in a managed group performs standup;
                    # the rest reuse that DUT. Teardown runs only at the end
                    # of the group, and never when reusing an external DUT.
                    reuse_dut=reuse_dut or index > 0,
                    teardown=(
                        teardown
                        and not reuse_dut
                        and index == len(group) - 1
                    ),
                )
            )
    return commands


def run_llm_d_benchmark_suite(
    suite: str,
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> int:
    """Run the shared wrapper for every expanded suite combination."""
    if suite not in _FIRST_SLICE_SUITES:
        supported = ", ".join(sorted(_FIRST_SLICE_SUITES))
        raise ValueError(
            f"suite '{suite}' is not wired to the llm-d-benchmark backend "
            f"yet; supported: {supported}"
        )

    commands = build_commands(final_vars, dry_run=dry_run)
    print(f"llm-d-benchmark backend: {len(commands)} combination(s)")
    reuse_dut = _as_bool(_extra(final_vars, "reuse_dut", default=False))
    teardown = _as_bool(_extra(final_vars, "teardown", default=False))
    if not reuse_dut:
        print(
            "standup runs once per model/core group; set "
            "llmdbenchmark_teardown=true to remove each DUT after its group",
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
    for command in commands:
        returncode = subprocess.run(
            command,
            cwd=get_repo_root(),
            stdout=sys.stdout,
            stderr=sys.stderr,
        ).returncode
        if returncode != 0:
            exit_code = returncode
            if not continue_on_error:
                break
    return exit_code
