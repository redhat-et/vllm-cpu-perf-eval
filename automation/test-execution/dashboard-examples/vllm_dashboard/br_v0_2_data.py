"""Read llm-d-benchmark BR0.2 reports into a dashboard DataFrame.

BR0.2 is the standardized benchmark report emitted by llm-d-benchmark for
every harness (inference-perf, GuideLLM, vLLM benchmark, ...). This reader
normalizes the aggregate request-performance block into the same flat shape
used by the existing dashboard, so both legacy summaries and BR0.2 reports can
be compared during the migration.

The reader is intentionally tolerant: missing optional blocks default to zero
or ``None`` so a partial report still appears in the dashboard.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
import yaml

REPORT_GLOB = "benchmark_report_v0.2*"


def _read_yaml(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(path) as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return None
    return data if isinstance(data, dict) else None


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _duration_seconds(value: Any) -> float:
    """Parse an ISO-8601 duration such as ``PT42.068S``."""
    if not isinstance(value, str):
        return 0.0
    match = re.fullmatch(
        r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?"
        r"(?:(\d+(?:\.\d+)?)S)?",
        value,
    )
    if not match:
        return 0.0
    hours, minutes, seconds = (
        float(part) if part is not None else 0.0 for part in match.groups()
    )
    return hours * 3600.0 + minutes * 60.0 + seconds


def _to_ms(block: Dict[str, Any], key: str, default: float = 0.0) -> float:
    """Return a latency/percentile block in milliseconds.

    BR0.2 reports carry the unit per metric block. inference-perf reports
    latencies in ``s``, GuideLLM in ``ms`` (and ``ms/token`` for per-token
    metrics), so conversion is driven by the block's own ``units`` field.
    """
    value = block.get(key)
    if value is None:
        return default
    units = str(block.get("units", "ms")).strip().lower()
    if units == "s" or units.startswith("s/"):
        return float(value) * 1000.0
    return float(value)


def _mean(block: Dict[str, Any], key: str, default: float = 0.0) -> float:
    value = block.get(key)
    if value is None:
        return default
    return float(value)


def _model_name(report: Dict[str, Any]) -> str:
    stack = _as_list(_as_dict(report.get("scenario")).get("stack"))
    for item in stack:
        standardized = _as_dict(_as_dict(item).get("standardized"))
        model = _as_dict(standardized.get("model"))
        name = model.get("name") or model.get("id")
        if name:
            return str(name)
    return "unknown"


def _stack_parallelism(report: Dict[str, Any]) -> Dict[str, Any]:
    stack = _as_list(_as_dict(report.get("scenario")).get("stack"))
    for item in stack:
        standardized = _as_dict(_as_dict(item).get("standardized"))
        accelerator = _as_dict(standardized.get("accelerator"))
        parallelism = _as_dict(accelerator.get("parallelism"))
        if parallelism:
            return parallelism
        replicas = standardized.get("replicas")
        if replicas is not None:
            return {"replicas": replicas}
    return {}


def _namespace(run: Dict[str, Any]) -> str:
    user = str(run.get("user", "") or "")
    if "=" in user:
        return user.split("=", 1)[1].strip() or "unknown"
    return user.strip() or "unknown"


def _tpot_block(latency: Dict[str, Any]) -> Dict[str, Any]:
    """Return the per-output-token latency block across harness dialects.

    inference-perf emits ``time_per_output_token``; GuideLLM emits
    ``inter_token_latency`` (raw) and ``normalized_time_per_output_token``.
    """
    for key in (
        "time_per_output_token",
        "inter_token_latency",
        "normalized_time_per_output_token",
    ):
        block = _as_dict(latency.get(key))
        if block:
            return block
    return {}


def _row_from_report(path: Path, report: Dict[str, Any]) -> Dict[str, Any]:
    run = _as_dict(report.get("run"))
    scenario = _as_dict(report.get("scenario"))
    load = _as_dict(scenario.get("load"))
    standardized = _as_dict(load.get("standardized"))
    stack_parallelism = _stack_parallelism(report)

    performance = _as_dict(
        _as_dict(report.get("results")).get("request_performance")
    )
    aggregate = _as_dict(performance.get("aggregate"))
    latency = _as_dict(aggregate.get("latency"))
    requests = _as_dict(aggregate.get("requests"))
    throughput = _as_dict(aggregate.get("throughput"))

    total = int(requests.get("total", 0) or 0)
    failures = int(requests.get("failures", 0) or 0)
    incomplete = int(requests.get("incomplete", 0) or 0)
    successful = max(total - failures - incomplete, 0)

    model = _model_name(report)
    input_len = _as_dict(standardized.get("input_seq_len"))
    output_len = _as_dict(standardized.get("output_seq_len"))

    request_latency = _as_dict(latency.get("request_latency"))
    ttft = _as_dict(latency.get("time_to_first_token"))
    tpot = _tpot_block(latency)

    stage = int(standardized.get("stage", 0) or 0)
    description = run.get("description") or run.get("uid") or path.parent.name
    test_run_id = str(description)
    if stage:
        test_run_id = f"{test_run_id} (stage {stage})"

    tool = standardized.get("tool") or "unknown"
    tool_version = standardized.get("tool_version") or "unknown"

    return {
        "test_run_id": test_run_id,
        "experiment_id": run.get("eid", "unknown"),
        "run_uid": run.get("uid", "unknown"),
        "namespace": _namespace(run),
        "harness": tool,
        "harness_version": tool_version,
        "tool": tool,
        "tool_version": tool_version,
        "stage": stage,
        "model": model,
        "model_short": str(model).split("/")[-1],
        "rate_qps": float(standardized.get("rate_qps", 0.0) or 0.0),
        "parallelism": int(standardized.get("parallelism", 0) or 0),
        "tensor_parallel": int(stack_parallelism.get("tp", 0) or 0),
        "data_parallel": int(stack_parallelism.get("dp", 0) or 0),
        "input_seq_len": float(input_len.get("value", 0.0) or 0.0),
        "output_seq_len": float(output_len.get("value", 0.0) or 0.0),
        "duration_seconds": _duration_seconds(
            _as_dict(run.get("time")).get("duration")
        ),
        "requests_total": total,
        "requests_successful": successful,
        "requests_failed": failures,
        "requests_incomplete": incomplete,
        "success_rate": (successful / total * 100.0) if total else 0.0,
        "throughput_rps": _mean(
            _as_dict(throughput.get("request_rate")), "mean"
        ),
        "throughput_tps": _mean(
            _as_dict(throughput.get("total_token_rate")), "mean"
        ),
        "output_throughput_tps": _mean(
            _as_dict(throughput.get("output_token_rate")), "mean"
        ),
        "input_throughput_tps": _mean(
            _as_dict(throughput.get("input_token_rate")), "mean"
        ),
        "latency_mean_ms": _to_ms(request_latency, "mean"),
        "latency_p50_ms": _to_ms(request_latency, "p50"),
        "latency_p95_ms": _to_ms(request_latency, "p95"),
        "latency_p99_ms": _to_ms(request_latency, "p99"),
        "ttft_mean_ms": _to_ms(ttft, "mean"),
        "ttft_p95_ms": _to_ms(ttft, "p95"),
        "tpot_mean_ms": _to_ms(tpot, "mean"),
        "tpot_p95_ms": _to_ms(tpot, "p95"),
        "report_path": str(path),
    }


def _iter_reports(results_dir: str) -> Iterable[Path]:
    root = Path(results_dir)
    if not root.exists():
        return []
    return sorted(
        path
        for path in root.rglob(REPORT_GLOB)
        if path.is_file()
    )


def load_br_v0_2_data(results_dir: str) -> pd.DataFrame:
    """Load all BR0.2 reports under ``results_dir``.

    Args:
        results_dir: Root results directory, usually ``results/llm``.

    Returns:
        One row per BR0.2 stage report. Empty when none are found.
    """
    rows: List[Dict[str, Any]] = []
    for path in _iter_reports(results_dir):
        report = _read_yaml(path)
        if report is None:
            continue
        rows.append(_row_from_report(path, report))
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


def prism_url() -> str:
    """Return the configured Prism URL, if any."""
    return os.getenv("VLLM_DASHBOARD_PRISM_URL", "").strip()
