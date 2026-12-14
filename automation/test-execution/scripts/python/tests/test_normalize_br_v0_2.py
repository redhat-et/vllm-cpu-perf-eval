"""Tests for the BR0.2 CPU/TPOT normalizer."""

import copy
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS_DIR = Path(__file__).parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import normalize_br_v0_2 as normalizer  # noqa: E402


def _base_report() -> dict:
    return {
        "kind": "benchmark-report",
        "version": "0.2.1",
        "run": {
            "eid": "experiment-1",
            "uid": "stage-0",
            "description": "demo",
        },
        "scenario": {
            "load": {"standardized": {"tool": "guidellm"}},
            "stack": [
                {
                    "metadata": {"label": ""},
                    "standardized": {
                        "kind": "inference_engine",
                        "replicas": 1,
                        "model": {"name": "facebook/opt-125m"},
                        "accelerator": {
                            "model": "",
                            "count": 1,
                            "parallelism": {"tp": 1, "dp": 1},
                        },
                    },
                }
            ],
        },
        "results": {
            "request_performance": {
                "aggregate": {
                    "latency": {
                        "time_to_first_token": {
                            "mean": 377.5,
                            "units": "ms",
                        },
                        "inter_token_latency": {
                            "mean": 165.3,
                            "p50": 170.4,
                            "p99": 190.0,
                            "units": "ms/token",
                        },
                    }
                }
            }
        },
    }


def test_populates_cpu_hardware_and_tpot():
    report = normalizer.normalize_report(
        _base_report(),
        hardware="Intel(R) Xeon(R) 6767P",
        machine_type="fp1.fm2aihpcsed.com",
        accelerator_count=1,
        replicas=1,
    )
    stack = report["scenario"]["stack"][0]
    assert stack["standardized"]["accelerator"]["model"] == (
        "Intel(R) Xeon(R) 6767P"
    )
    assert stack["standardized"]["accelerator"]["count"] == 1
    assert stack["standardized"]["replicas"] == 1
    assert stack["standardized"]["machine_type"] == "fp1.fm2aihpcsed.com"
    assert stack["metadata"]["machine_type"] == "fp1.fm2aihpcsed.com"

    latency = report["results"]["request_performance"]["aggregate"]["latency"]
    assert latency["time_per_output_token"] == (
        latency["inter_token_latency"]
    )
    assert latency["time_per_output_token"]["units"] == "ms/token"


def test_existing_tpot_is_not_overwritten():
    report = _base_report()
    latency = report["results"]["request_performance"]["aggregate"]["latency"]
    latency["time_per_output_token"] = {
        "mean": 42.0,
        "units": "ms/token",
    }
    normalizer.normalize_report(report)
    assert latency["time_per_output_token"]["mean"] == 42.0


def test_no_tpot_alias_without_a_source_block():
    report = _base_report()
    latency = report["results"]["request_performance"]["aggregate"]["latency"]
    del latency["inter_token_latency"]
    normalizer.normalize_report(report)
    assert "time_per_output_token" not in latency


def test_normalize_tree_writes_output_and_leaves_input_untouched(tmp_path):
    source = tmp_path / "in" / "run-1" / "benchmark_report_v0.2,x.yaml"
    source.parent.mkdir(parents=True)
    original = _base_report()
    source.write_text(yaml.safe_dump(original))

    out = tmp_path / "out"
    written = normalizer.normalize_tree(
        tmp_path / "in",
        out,
        hardware="CPU",
    )
    assert written == 1
    destination = out / "run-1" / "benchmark_report_v0.2,x.yaml"
    assert destination.is_file()

    normalized = yaml.safe_load(destination.read_text())
    assert normalized["scenario"]["stack"][0]["standardized"][
        "accelerator"
    ]["model"] == "CPU"

    unchanged = yaml.safe_load(source.read_text())
    assert unchanged["scenario"]["stack"][0]["standardized"][
        "accelerator"
    ]["model"] == ""


def test_normalize_tree_in_place(tmp_path):
    source = tmp_path / "in" / "benchmark_report_v0.2.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(yaml.safe_dump(_base_report()))

    written = normalizer.normalize_tree(
        tmp_path / "in",
        in_place=True,
        hardware="CPU",
    )
    assert written == 1
    normalized = yaml.safe_load(source.read_text())
    assert normalized["scenario"]["stack"][0]["standardized"][
        "accelerator"
    ]["model"] == "CPU"


def test_cli_requires_output_without_in_place(tmp_path):
    with pytest.raises(SystemExit, match="--output is required"):
        normalizer.main(["--input", str(tmp_path)])


def test_cli_returns_nonzero_when_no_reports(tmp_path):
    assert normalizer.main(["--input", str(tmp_path), "--in-place"]) == 1


def test_malformed_report_is_skipped(tmp_path, capsys):
    source = tmp_path / "bad" / "benchmark_report_v0.2,bad.yaml"
    source.parent.mkdir(parents=True)
    source.write_text("not: [valid: yaml")

    written = normalizer.normalize_tree(
        tmp_path,
        tmp_path.parent / "out-bad",
        hardware="CPU",
    )
    assert written == 0
    assert "skip" in capsys.readouterr().err


def test_normalize_report_does_not_share_nested_tpot_block():
    report = _base_report()
    normalizer.normalize_report(report)
    latency = report["results"]["request_performance"]["aggregate"]["latency"]
    latency["time_per_output_token"]["mean"] = 1.0
    assert latency["inter_token_latency"]["mean"] == 165.3


def test_original_fixture_is_not_mutated_by_copy():
    report = _base_report()
    normalizer.normalize_report(copy.deepcopy(report), hardware="CPU")
    assert report["scenario"]["stack"][0]["standardized"][
        "accelerator"
    ]["model"] == ""
