"""Tests for the cpueval -> llm-d-benchmark bridge."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from cpueval.llm_d_benchmark_runner import (
    build_command,
    build_commands,
    latest_result_dir,
    result_model,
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
            llmdbenchmark_harness="guidellm",
            llmdbenchmark_namespace="bench",
            llmdbenchmark_hardware="Intel Xeon",
            llmdbenchmark_machine_type="fp1.example.com",
            llmdbenchmark_repo="/tmp/llm-d-benchmark",
            llmdbenchmark_kubeconfig="/tmp/kubeconfig",
            llmdbenchmark_concurrency_levels="1,2,4",
            llmdbenchmark_max_requests="30",
            llmdbenchmark_normalize_pvc=False,
            llmdbenchmark_kubectl_bin="oc",
            llmdbenchmark_data_access_pod="data-pod",
            llmdbenchmark_dut_memory="64Gi",
            llmdbenchmark_vllm_gpu_memory_utilization=0.6,
            llmdbenchmark_vllm_max_num_seqs=64,
        ),
        dry_run=True,
    )

    assert "--reuse-dut" in command
    assert "--dry-run" in command
    assert _option(command, "--harness") == "guidellm"
    assert _option(command, "--namespace") == "bench"
    assert _option(command, "--hardware") == "Intel Xeon"
    assert _option(command, "--machine-type") == "fp1.example.com"
    assert _option(command, "--llmdbenchmark-repo") == "/tmp/llm-d-benchmark"
    assert _option(command, "--kubeconfig") == "/tmp/kubeconfig"
    assert _option(command, "--concurrency-levels") == "1,2,4"
    assert _option(command, "--max-requests") == "30"
    assert "--no-normalize-pvc" in command
    assert _option(command, "--kubectl-bin") == "oc"
    assert _option(command, "--data-access-pod") == "data-pod"
    assert _option(command, "--dut-memory") == "64Gi"
    assert _option(command, "--vllm-gpu-memory-utilization") == "0.6"
    assert _option(command, "--vllm-max-num-seqs") == "64"


def test_build_command_maps_teardown_without_reuse():
    command = build_command(
        _vars(
            llmdbenchmark_standup_policy="combination",
            llmdbenchmark_teardown=True,
        )
    )

    assert "--reuse-dut" not in command
    assert "--teardown" in command


def test_build_commands_expands_models_cores_and_workloads():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8,16",
            workloads="chat,reasoning",
            phase="1",
        )
    )

    assert len(commands) == 4
    assert {_option(command, "--model") for command in commands} == {
        "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
    }
    assert {_option(command, "--cores") for command in commands} == {
        "8",
        "16",
    }
    assert {_option(command, "--workload") for command in commands} == {
        "chat",
        "reasoning",
    }


def test_build_commands_skips_excluded_workloads():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,batch_generation",
        )
    )

    assert len(commands) == 1
    assert _option(commands[0], "--workload") == "chat"


def test_build_commands_groups_standup_per_model_core():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8,16",
            workloads="chat,reasoning",
            llmdbenchmark_teardown=True,
        )
    )

    assert len(commands) == 4

    # (8, chat): standup, no teardown yet.
    assert "--reuse-dut" not in commands[0]
    assert "--teardown" not in commands[0]
    # (8, reasoning): reuse the DUT, then tear it down.
    assert "--reuse-dut" in commands[1]
    assert "--teardown" in commands[1]

    # (16, chat): new standup for the next core count.
    assert "--reuse-dut" not in commands[2]
    assert "--teardown" not in commands[2]
    # (16, reasoning): reuse and tear down.
    assert "--reuse-dut" in commands[3]
    assert "--teardown" in commands[3]


def test_build_commands_uses_matrix_context_length():
    commands = build_commands(
        _vars(models="tiny", cores="8", workloads="chat")
    )

    assert _option(commands[0], "--model-context-length") == "2048"


def test_build_commands_uses_context_override_for_custom_model():
    commands = build_commands(
        _vars(
            models="facebook/opt-125m",
            cores="8",
            workloads="chat",
            llmdbenchmark_model_context_length=1024,
        )
    )

    assert _option(commands[0], "--model-context-length") == "1024"


def test_build_command_uses_context_override():
    command = build_command(
        _vars(llmdbenchmark_model_context_length=1024)
    )

    assert _option(command, "--model-context-length") == "1024"


def test_build_commands_rejects_invalid_context():
    with pytest.raises(ValueError, match="must be an integer"):
        build_commands(
            _vars(
                models="tiny",
                cores="8",
                workloads="chat",
                llmdbenchmark_model_context_length="large",
            )
        )


def test_build_commands_standup_policy_combination():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,reasoning",
            llmdbenchmark_standup_policy="combination",
            llmdbenchmark_teardown=True,
        )
    )

    assert len(commands) == 2
    for command in commands:
        assert "--reuse-dut" not in command
        assert "--teardown" in command


def test_build_commands_standup_policy_reuse():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,reasoning",
            llmdbenchmark_standup_policy="reuse",
            llmdbenchmark_teardown=True,
        )
    )

    assert len(commands) == 2
    for command in commands:
        assert "--reuse-dut" in command
        assert "--teardown" not in command


def test_build_commands_policy_overrides_reuse_dut_alias():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat",
            llmdbenchmark_reuse_dut=True,
            llmdbenchmark_standup_policy="combination",
        )
    )

    assert len(commands) == 1
    assert "--reuse-dut" not in commands[0]


def test_build_commands_rejects_invalid_standup_policy():
    with pytest.raises(ValueError, match="invalid llmdbenchmark_standup_policy"):
        build_commands(
            _vars(
                models="tiny",
                cores="8",
                workloads="chat",
                llmdbenchmark_standup_policy="sometimes",
            )
        )


def test_build_commands_reuse_dut_ignores_teardown():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,reasoning",
            llmdbenchmark_reuse_dut=True,
            llmdbenchmark_teardown=True,
        )
    )

    assert len(commands) == 2
    for command in commands:
        assert "--reuse-dut" in command
        assert "--teardown" not in command


def test_build_commands_single_workload_teardown():
    commands = build_commands(
        _vars(
            models="tiny",
            cores="8",
            workloads="chat",
            llmdbenchmark_teardown=True,
        )
    )

    assert len(commands) == 1
    assert "--reuse-dut" not in commands[0]
    assert "--teardown" in commands[0]


def test_build_commands_all_preset():
    commands = build_commands(
        _vars(
            models="all",
            cores="16",
            workloads="chat",
        )
    )

    assert len(commands) == 5


def test_build_commands_rejects_unmigrated_phase():
    with pytest.raises(ValueError, match="phase 1 only"):
        build_commands(_vars(phase="2"))


def test_latest_result_dir_ignores_legacy_results(tmp_path):
    legacy = tmp_path / "legacy" / "32cores"
    legacy.mkdir(parents=True)
    (legacy / "test-metadata.json").write_text(
        json.dumps({"execution_backend": "legacy"})
    )

    wrapper = tmp_path / "wrapper" / "16cores"
    wrapper.mkdir(parents=True)
    (wrapper / "test-metadata.json").write_text(
        json.dumps({"execution_backend": "llm-d-benchmark"})
    )

    assert latest_result_dir(tmp_path) == wrapper


def test_latest_result_dir_returns_none_without_metadata(tmp_path):
    assert latest_result_dir(tmp_path) is None


def _write_metadata(root: Path, metadata: dict) -> Path:
    result_dir = root / "wrapper" / "16cores"
    result_dir.mkdir(parents=True, exist_ok=True)
    (result_dir / "test-metadata.json").write_text(json.dumps(metadata))
    return result_dir


def test_result_model_reads_model_from_metadata(tmp_path):
    result_dir = _write_metadata(
        tmp_path,
        {
            "execution_backend": "llm-d-benchmark",
            "model": "TinyLlama/TinyLlama-1.1B-Chat-v1.0",
        },
    )

    assert result_model(result_dir) == "TinyLlama/TinyLlama-1.1B-Chat-v1.0"


def test_result_model_falls_back_to_test_model(tmp_path):
    result_dir = _write_metadata(tmp_path, {"test_model": "facebook/opt-125m"})

    assert result_model(result_dir) == "facebook/opt-125m"


def test_result_model_prefers_model_over_test_model(tmp_path):
    result_dir = _write_metadata(
        tmp_path,
        {"model": "model-a", "test_model": "model-b"},
    )

    assert result_model(result_dir) == "model-a"


def test_result_model_returns_none_without_metadata(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()

    assert result_model(empty) is None


def test_result_model_tolerates_missing_dir(tmp_path):
    assert result_model(tmp_path / "missing") is None


def test_result_model_tolerates_invalid_json(tmp_path):
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "test-metadata.json").write_text("{not json")

    assert result_model(broken) is None


def test_result_model_returns_none_for_none_dir():
    assert result_model(None) is None


def test_unsupported_suite_is_rejected():
    with pytest.raises(ValueError, match="not wired"):
        run_llm_d_benchmark_suite("chat-smoke", _vars())


def test_run_suite_returns_result_paths(monkeypatch, tmp_path):
    """Each successful leg reports its result dir via --result-file."""
    import cpueval.llm_d_benchmark_runner as runner

    reported = tmp_path / "results" / "model" / "run" / "8cores"
    reported.mkdir(parents=True)

    def fake_run(command, **kwargs):
        if "--result-file" in command:
            index = command.index("--result-file")
            Path(command[index + 1]).write_text(str(reported) + "\n")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, result_dirs = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(models="tiny", cores="8", workloads="chat"),
    )

    assert exit_code == 0
    assert result_dirs == [reported.resolve()]


def test_run_suite_resolves_relative_result_paths(monkeypatch):
    """Relative wrapper output resolves against the wrapper working dir."""
    import cpueval.llm_d_benchmark_runner as runner
    from cpueval.paths import get_repo_root

    def fake_run(command, **kwargs):
        if "--result-file" in command:
            index = command.index("--result-file")
            Path(command[index + 1]).write_text(
                "results/llm/relative/8cores\n"
            )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, result_dirs = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(models="tiny", cores="8", workloads="chat"),
    )

    assert exit_code == 0
    assert result_dirs == [
        (get_repo_root() / "results/llm/relative/8cores").resolve()
    ]


def test_run_suite_tears_down_group_after_mid_group_failure(monkeypatch):
    """A failed mid-group leg must not orphan the group's DUT."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if (
            "--workload" in command
            and command[command.index("--workload") + 1] == "chat"
            and "--teardown" not in command
            and "--teardown-only" not in command
        ):
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,reasoning",
            llmdbenchmark_teardown=True,
        ),
    )

    assert exit_code == 1
    assert any("--teardown-only" in command for command in calls)
    # Fail-fast: the later workload leg never runs.
    assert not any("reasoning" in command for command in calls)


def test_run_suite_reuse_never_tears_down(monkeypatch):
    """Reuse mode must never tear down a pre-existing DUT."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8",
            workloads="chat",
            llmdbenchmark_standup_policy="reuse",
            llmdbenchmark_teardown=True,
        ),
    )

    assert exit_code == 1
    assert not any("--teardown" in command for command in calls)
    assert not any("--teardown-only" in command for command in calls)


def test_run_suite_last_leg_failure_cleans_up_without_status(monkeypatch):
    """A final-leg setup failure still needs runner cleanup."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8",
            workloads="chat",
            llmdbenchmark_teardown=True,
        ),
    )

    assert exit_code == 1
    assert any("--teardown-only" in command for command in calls)


def test_run_suite_last_leg_skips_cleanup_when_wrapper_tore_down(monkeypatch):
    """Do not duplicate teardown when the wrapper already completed it."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "--teardown-status-file" in command:
            index = command.index("--teardown-status-file")
            Path(command[index + 1]).write_text("ok\n")
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8",
            workloads="chat",
            llmdbenchmark_teardown=True,
        ),
    )

    assert exit_code == 1
    assert not any("--teardown-only" in command for command in calls)


def test_run_suite_standup_failure_skips_group(monkeypatch):
    """A failed standup skips the group's reuse legs, then continues."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def option(command, flag):
        return command[command.index(flag) + 1]

    def fake_run(command, **kwargs):
        calls.append(command)
        if (
            "--reuse-dut" not in command
            and "--teardown-only" not in command
            and option(command, "--cores") == "8"
        ):
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8,16",
            workloads="chat,reasoning",
            llmdbenchmark_teardown=True,
            continue_on_error=True,
        ),
    )

    assert exit_code == 1
    assert not any(
        option(command, "--cores") == "8" and "reasoning" in command
        for command in calls
    )
    assert any(
        option(command, "--cores") == "16"
        and "--reuse-dut" not in command
        and "--teardown-only" not in command
        for command in calls
    )
    assert any(
        option(command, "--cores") == "16" and "reasoning" in command
        for command in calls
    )


def test_run_suite_mid_group_workload_failure_keeps_reusing_dut(monkeypatch):
    """A mid-group workload failure keeps the DUT for later workloads."""
    import cpueval.llm_d_benchmark_runner as runner

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if (
            "reasoning" in command
            and "--teardown" not in command
            and "--teardown-only" not in command
        ):
            return subprocess.CompletedProcess(command, 1)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    exit_code, _ = runner.run_llm_d_benchmark_suite(
        "concurrent-load",
        _vars(
            models="tiny",
            cores="8",
            workloads="chat,reasoning,summarization",
            llmdbenchmark_teardown=True,
            continue_on_error=True,
        ),
    )

    assert exit_code == 1
    summarization = [
        command for command in calls if "summarization" in command
    ]
    assert summarization
    assert "--reuse-dut" in summarization[0]
    assert not any("--teardown-only" in command for command in calls)
