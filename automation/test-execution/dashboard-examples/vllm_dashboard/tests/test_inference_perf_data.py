"""Unit tests for load_inference_perf_data()."""

import sys
from pathlib import Path

import pytest

DASHBOARD_DIR = Path(__file__).parent.parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

from inference_perf_data import load_inference_perf_data  # noqa: E402

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "inference-perf"


def test_empty_directory_returns_empty_dataframe(tmp_path):
    df = load_inference_perf_data(str(tmp_path))
    assert df.empty


def test_nonexistent_directory_returns_empty_dataframe():
    df = load_inference_perf_data(
        "/tmp/this-path-does-not-exist-cpueval-inference-perf"
    )
    assert df.empty


def test_fixture_loads_one_row():
    df = load_inference_perf_data(str(FIXTURE_DIR))
    assert len(df) == 1
    row = df.iloc[0]
    assert row["model"] == "RedHatAI/TinyLlama-1.1B-Chat-v1.0"
    assert row["model_short"] == "TinyLlama-1.1B-Chat-v1.0"
    assert row["workload"] == "reasoning"
    assert row["core_config"] == "16cores-single-socket"
    assert row["cores"] == 16
    assert row["loadgen"] == "inference_perf"


def test_metrics_are_normalized():
    row = load_inference_perf_data(str(FIXTURE_DIR)).iloc[0]
    assert row["benchmark_duration_s"] == pytest.approx(14.0)
    assert row["requests_total"] == 30
    assert row["requests_successful"] == 28
    assert row["requests_failed"] == 2
    assert row["success_rate"] == pytest.approx(28 / 30 * 100)
    assert row["throughput_rps"] == pytest.approx(2.0)
    assert row["throughput_tps"] == pytest.approx(500.0)
    assert row["output_throughput_tps"] == pytest.approx(350.0)
    assert row["latency_mean_ms"] == pytest.approx(1500.0)
    assert row["latency_p50_ms"] == pytest.approx(1200.0)
    assert row["latency_p95_ms"] == pytest.approx(2500.0)
    assert row["latency_p99_ms"] == pytest.approx(3000.0)
    assert row["ttft_mean_ms"] == pytest.approx(400.0)
    assert row["tpot_mean_ms"] == pytest.approx(20.0)
    assert row["efficiency_tps_per_core"] == pytest.approx(500.0 / 16)


def test_required_columns_present():
    df = load_inference_perf_data(str(FIXTURE_DIR))
    required = {
        "test_run_id",
        "model",
        "model_short",
        "workload",
        "core_config",
        "cores",
        "throughput_rps",
        "throughput_tps",
        "ttft_mean_ms",
        "tpot_mean_ms",
        "latency_mean_ms",
        "summary_path",
    }
    assert required.issubset(set(df.columns))
