"""Bridge from cpueval to the shared llm-d-benchmark wrapper.

The wrapper lives in ``shared/execution/llm_d_benchmark.py`` so the CLI stays
a thin dispatcher and the migration backend remains usable outside cpueval.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any, Optional

from cpueval.paths import get_repo_root

_FIRST_SLICE_SUITES = {"concurrent-load"}


def _single_value(value: Any, name: str) -> str:
    """Require one value; the first slice does not fan out a matrix."""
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


def build_command(
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> list[str]:
    """Build the wrapper command from merged cpueval extra vars.

    Raises:
        ValueError: If the first-slice constraints are not met.
    """
    model = _single_value(
        final_vars.get("models") or final_vars.get("model"),
        "model",
    )
    workload = _single_value(
        final_vars.get("workloads") or final_vars.get("workload"),
        "workload",
    )
    cores = _single_value(final_vars.get("cores"), "cores")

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
        str(dut_node),
        "--harness-node",
        str(harness_node),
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

    if _as_bool(_extra(final_vars, "reuse_dut", default=False)):
        command.append("--reuse-dut")
    if _as_bool(_extra(final_vars, "teardown", default=False)):
        command.append("--teardown")
    if dry_run:
        command.append("--dry-run")
    return command


def run_llm_d_benchmark_suite(
    suite: str,
    final_vars: dict[str, Any],
    dry_run: bool = False,
) -> int:
    """Run the shared wrapper for a migrated suite.

    Raises:
        ValueError: If the suite is not wired for this backend yet.
    """
    if suite not in _FIRST_SLICE_SUITES:
        supported = ", ".join(sorted(_FIRST_SLICE_SUITES))
        raise ValueError(
            f"suite '{suite}' is not wired to the llm-d-benchmark backend "
            f"yet; supported: {supported}"
        )
    command = build_command(final_vars, dry_run=dry_run)
    return subprocess.run(
        command,
        cwd=get_repo_root(),
        stdout=sys.stdout,
        stderr=sys.stderr,
    ).returncode
