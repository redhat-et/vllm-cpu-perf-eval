"""Unit tests for the llm-d-benchmark BR0.2 loader."""

import sys
from pathlib import Path

import pytest
import yaml

DASHBOARD_DIR = Path(__file__).parent.parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

from br_v0_2_data import (  # noqa: E402
    load_br_v0_2_data,
    prism_url,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "br-v0-2"


def _row_for(df, harness: str):
    matches = df[df["harness"] == harness]
    assert len(matches) == 1
    return matches.iloc[0]


def test_empty_directory_returns_empty_dataframe(tmp_path):
    assert load_br_v0_2_data(str(tmp_path)).empty


def test_nonexistent_directory_returns_empty_dataframe():
    df = load_br_v0_2_data(
        "/tmp/this-path-does-not-exist-cpueval-br-v0-2"
    )
    assert df.empty


def test_fixture_loads_one_row_per_report():
    df = load_br_v0_2_data(str(FIXTURE_DIR))
    assert len(df) == 2
    assert set(df["harness"]) == {"inference-perf", "guidellm"}


def test_inference_perf_metrics_are_normalized():
    row = _row_for(load_br_v0_2_data(str(FIXTURE_DIR)), "inference-perf")
    assert row["model"] == "facebook/opt-125m"
    assert row["model_short"] == "opt-125m"
    assert row["namespace"] == "llmdbench-cpu-eval"
    assert row["harness_version"] == "v0.7.1"
    assert row["duration_seconds"] == pytest.approx(42.068)
    assert row["requests_total"] == 30
    assert row["requests_successful"] == 30
    assert row["requests_failed"] == 0
    assert row["requests_incomplete"] == 0
    assert row["success_rate"] == pytest.approx(100.0)
    assert row["throughput_rps"] == pytest.approx(0.7481449932514296)
    assert row["throughput_tps"] == pytest.approx(324.0714729100776)
    assert row["output_throughput_tps"] == pytest.approx(
        37.257620663921195
    )
    # inference-perf reports latency in seconds; the loader emits ms.
    assert row["latency_mean_ms"] == pytest.approx(11313.521309259038)
    assert row["latency_p50_ms"] == pytest.approx(11125.647773966193)
    assert row["ttft_mean_ms"] == pytest.approx(598.7649598779777)
    assert row["tpot_mean_ms"] == pytest.approx(218.7343660855294)
    assert row["rate_qps"] == pytest.approx(1.0)
    assert row["parallelism"] == 1
    assert row["tensor_parallel"] == 1
    assert row["input_seq_len"] == pytest.approx(384.0)
    assert row["output_seq_len"] == pytest.approx(50.0)


def test_guidellm_metrics_are_normalized():
    row = _row_for(load_br_v0_2_data(str(FIXTURE_DIR)), "guidellm")
    assert row["harness_version"] == "v0.8.1"
    assert row["duration_seconds"] == pytest.approx(30.0)
    assert row["requests_total"] == 31
    assert row["requests_failed"] == 0
    assert row["requests_incomplete"] == 10
    assert row["requests_successful"] == 21
    assert row["success_rate"] == pytest.approx(21 / 31 * 100.0)
    assert row["throughput_rps"] == pytest.approx(0.7000000000000001)
    assert row["throughput_tps"] == pytest.approx(71.2)
    assert row["input_throughput_tps"] == pytest.approx(0.0)
    # GuideLLM mixes units per metric block: request latency is seconds,
    # TTFT and inter-token latency are already milliseconds.
    assert row["latency_mean_ms"] == pytest.approx(9804.299411319551)
    assert row["ttft_mean_ms"] == pytest.approx(387.9159291585286)
    assert row["tpot_mean_ms"] == pytest.approx(178.29740101201133)


def test_required_columns_present():
    df = load_br_v0_2_data(str(FIXTURE_DIR))
    required = {
        "test_run_id",
        "experiment_id",
        "namespace",
        "harness",
        "harness_version",
        "stage",
        "model",
        "model_short",
        "throughput_rps",
        "throughput_tps",
        "latency_mean_ms",
        "ttft_mean_ms",
        "tpot_mean_ms",
        "requests_successful",
        "requests_failed",
        "requests_incomplete",
        "report_path",
    }
    assert required.issubset(set(df.columns))


def test_multistage_run_ids_are_distinct(tmp_path):
    source = next(
        FIXTURE_DIR.rglob(
            "benchmark_report_v0.2,_stage_0_lifecycle_metrics.json.yaml"
        )
    )
    report = yaml.safe_load(source.read_text())
    for stage in (1, 2):
        staged = yaml.safe_load(source.read_text())
        staged["scenario"]["load"]["standardized"]["stage"] = stage
        staged["run"]["uid"] = f"inference-perf-stage-{stage}"
        out = tmp_path / f"stage-{stage}"
        out.mkdir()
        (out / "benchmark_report_v0.2,_stage.yaml").write_text(
            yaml.safe_dump(staged)
        )

    df = load_br_v0_2_data(str(tmp_path))
    assert len(df) == 2
    run_ids = set(df["test_run_id"])
    assert report["run"]["description"] + " (stage 1)" in run_ids
    assert report["run"]["description"] + " (stage 2)" in run_ids


def test_prism_url_reads_environment(monkeypatch):
    monkeypatch.delenv("VLLM_DASHBOARD_PRISM_URL", raising=False)
    assert prism_url() == ""
    monkeypatch.setenv(
        "VLLM_DASHBOARD_PRISM_URL",
        "http://prism.example.test",
    )
    assert prism_url() == "http://prism.example.test"
