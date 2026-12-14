"""Tests for the cpueval -> llm-d-benchmark bridge."""

from __future__ import annotations

import pytest

from cpueval.llm_d_benchmark_runner import (
    build_command,
    run_llm_d_benchmark_suite,
)


def _vars(**overrides):
    values = {
        "models": "facebook/opt-125m",
        "workloads": "chat",
        "cores": "16",
        "llmdbenchmark_dut_node": "fp1.example.com",
        "llmdbenchmark_harness_node": "fp2.example.com",
    }
    values.update(overrides)
    return values


def _option(command, flag):
    index = command.index(flag)
    return command[index + 1]


def test_build_command_maps_first_slice_flags():
    command = build_command(_vars())

    assert command[0].endswith("python") or "python" in command[0]
    assert command[1].endswith("llm_d_benchmark.py")
    assert _option(command, "--model") == "facebook/opt-125m"
    assert _option(command, "--workload") == "chat"
    assert _option(command, "--cores") == "16"
    assert _option(command, "--dut-node") == "fp1.example.com"
    assert _option(command, "--harness-node") == "fp2.example.com"


def test_build_command_rejects_multiple_values():
    with pytest.raises(ValueError, match="one model/core/workload"):
        build_command(_vars(models="a,b"))


def test_build_command_requires_separate_nodes():
    with pytest.raises(ValueError, match="must differ"):
        build_command(
            _vars(
                llmdbenchmark_harness_node="fp1.example.com",
            )
        )


def test_build_command_uses_env_node_fallbacks(monkeypatch):
    monkeypatch.setenv("LLMDBENCH_DUT_NODE", "env-fp1")
    monkeypatch.setenv("LLMDBENCH_HARNESS_NODE", "env-fp2")
    command = build_command(
        {
            "models": "facebook/opt-125m",
            "workloads": "chat",
            "cores": "16",
        }
    )
    assert _option(command, "--dut-node") == "env-fp1"
    assert _option(command, "--harness-node") == "env-fp2"


def test_build_command_maps_optional_backend_settings():
    command = build_command(
        _vars(
            llmdbenchmark_reuse_dut=True,
            llmdbenchmark_teardown=True,
            llmdbenchmark_harness="guidellm",
            llmdbenchmark_namespace="bench",
            llmdbenchmark_hardware="Intel Xeon",
            llmdbenchmark_machine_type="fp1.example.com",
            llmdbenchmark_repo="/tmp/llm-d-benchmark",
            llmdbenchmark_kubeconfig="/tmp/kubeconfig",
            llmdbenchmark_concurrency_levels="1,2,4",
            llmdbenchmark_max_requests="30",
        ),
        dry_run=True,
    )

    assert "--reuse-dut" in command
    assert "--teardown" in command
    assert "--dry-run" in command
    assert _option(command, "--harness") == "guidellm"
    assert _option(command, "--namespace") == "bench"
    assert _option(command, "--hardware") == "Intel Xeon"
    assert _option(command, "--machine-type") == "fp1.example.com"
    assert _option(command, "--llmdbenchmark-repo") == "/tmp/llm-d-benchmark"
    assert _option(command, "--kubeconfig") == "/tmp/kubeconfig"
    assert _option(command, "--concurrency-levels") == "1,2,4"
    assert _option(command, "--max-requests") == "30"


def test_unsupported_suite_is_rejected():
    with pytest.raises(ValueError, match="not wired"):
        run_llm_d_benchmark_suite("chat-smoke", _vars())
