"""Load inference-perf summary metrics into a dashboard DataFrame.

inference-perf writes ``summary_lifecycle_metrics.json`` and, when run through
the Ansible playbook, a sibling ``test-metadata.json``. This module converts
those files into the same flat DataFrame shape used by the GuideLLM client
dashboard so both load generators can live side by side.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

SUMMARY_FILENAME = "summary_lifecycle_metrics.json"
METADATA_FILENAME = "test-metadata.json"


def _to_ms(value: Optional[float]) -> float:
    """Convert a latency in seconds to milliseconds."""
    return float(value) * 1000.0 if value is not None else 0.0


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _successes(summary: Dict[str, Any]) -> Dict[str, Any]:
    value = summary.get("successes")
    return value if isinstance(value, dict) else {}


def _failures(summary: Dict[str, Any]) -> Dict[str, Any]:
    value = summary.get("failures")
    return value if isinstance(value, dict) else {}


def _latency_block(
    summary: Dict[str, Any], name: str
) -> Dict[str, Any]:
    latency = _successes(summary).get("latency")
    if not isinstance(latency, dict):
        return {}
    value = latency.get(name)
    return value if isinstance(value, dict) else {}


def _row_from_summary(
    summary_file: Path,
    summary: Dict[str, Any],
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    successes = _successes(summary)
    failures = _failures(summary)
    throughput = successes.get("throughput")
    throughput = throughput if isinstance(throughput, dict) else {}

    request_latency = _latency_block(summary, "request_latency")
    ttft = _latency_block(summary, "time_to_first_token")
    tpot = _latency_block(summary, "time_per_output_token")

    success_count = int(successes.get("count", 0) or 0)
    failure_count = int(failures.get("count", 0) or 0)
    total = success_count + failure_count
    model = metadata.get("model") or metadata.get("test_model") or "unknown"
    workload = (
        metadata.get("inference_perf_workload")
        or metadata.get("workload")
        or "unknown"
    )
    cores = int(metadata.get("core_count", 0) or 0)
    throughput_tps = float(throughput.get("total_tokens_per_sec", 0.0) or 0.0)

    return {
        "test_run_id": metadata.get("test_run_id", summary_file.parent.name),
        "model": model,
        "model_short": str(model).split("/")[-1],
        "workload": workload,
        "core_config": metadata.get("core_config_name", "unknown"),
        "cores": cores,
        "platform": metadata.get("platform", "unknown"),
        "loadgen": metadata.get("loadgen", "inference_perf"),
        "container_image": metadata.get(
            "inference_perf_container_image", "unknown"
        ),
        "vllm_version": metadata.get("vllm_version", "unknown"),
        "benchmark_duration_s": float(
            summary.get("benchmark_time_seconds", 0.0) or 0.0
        ),
        "requests_total": total,
        "requests_successful": success_count,
        "requests_failed": failure_count,
        "success_rate": (
            success_count / total * 100.0 if total else 0.0
        ),
        "throughput_rps": float(
            throughput.get("requests_per_sec", 0.0) or 0.0
        ),
        "throughput_tps": throughput_tps,
        "input_throughput_tps": float(
            throughput.get("input_tokens_per_sec", 0.0) or 0.0
        ),
        "output_throughput_tps": float(
            throughput.get("output_tokens_per_sec", 0.0) or 0.0
        ),
        "latency_mean_ms": _to_ms(request_latency.get("mean")),
        "latency_p50_ms": _to_ms(request_latency.get("median")),
        "latency_p95_ms": _to_ms(request_latency.get("p95")),
        "latency_p99_ms": _to_ms(request_latency.get("p99")),
        "ttft_mean_ms": _to_ms(ttft.get("mean")),
        "ttft_p95_ms": _to_ms(ttft.get("p95")),
        "tpot_mean_ms": _to_ms(tpot.get("mean")),
        "tpot_p95_ms": _to_ms(tpot.get("p95")),
        "efficiency_tps_per_core": (
            throughput_tps / cores if cores else None
        ),
        "summary_path": str(summary_file),
    }


def load_inference_perf_data(results_dir: str) -> pd.DataFrame:
    """Load all inference-perf summary files under ``results_dir``.

    Args:
        results_dir: Root results directory, usually ``results/llm``.

    Returns:
        A DataFrame with one row per run. Empty when no summaries are found.
    """
    results_path = Path(results_dir)
    if not results_path.exists():
        return pd.DataFrame()

    rows = []
    for summary_file in sorted(
        results_path.rglob(SUMMARY_FILENAME)
    ):
        summary = _read_json(summary_file)
        if not summary:
            continue
        metadata_file = summary_file.parent / METADATA_FILENAME
        metadata = _read_json(metadata_file) if metadata_file.exists() else {}
        rows.append(_row_from_summary(summary_file, summary, metadata))

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows)
