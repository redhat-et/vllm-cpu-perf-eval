"""Tests for the llm-d-benchmark execution wrapper."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

TEST_EXECUTION = Path(__file__).resolve().parents[3]
if str(TEST_EXECUTION) not in sys.path:
    sys.path.insert(0, str(TEST_EXECUTION))

from shared.execution import llm_d_benchmark as backend  # noqa: E402


def _cfg(tmp_path: Path, **overrides) -> backend.LlmDBenchmarkConfig:
    repo = tmp_path / "llmdbenchmark"
    repo.mkdir(exist_ok=True)
    values = {
        "model": "facebook/opt-125m",
        "dut_node": "fp1.example.com",
        "harness_node": "fp2.example.com",
        "workload": "chat",
        "cores": 16,
        "workspace": tmp_path / "workspace",
        "results_dir": tmp_path / "results",
        "llmdbenchmark_repo": repo,
        "hardware": "Intel(R) Xeon(R) 6767P",
        "machine_type": "fp1.example.com",
        "dry_run": True,
    }
    values.update(overrides)
    return backend.LlmDBenchmarkConfig(**values)


def _cluster_config(cfg):
    return cfg.workspace / "cluster-config.yaml"


def _profile(cfg):
    return cfg.workspace / "profile-inference-perf.yaml"


def test_cluster_config_pins_nodes_and_resources(tmp_path):
    cfg = _cfg(tmp_path)
    config = backend.build_cluster_config(cfg)

    standalone = config["standalone"]
    harness = config["harness"]
    assert standalone["nodeSelector"]["kubernetes.io/hostname"] == (
        "fp1.example.com"
    )
    assert harness["nodeSelector"]["kubernetes.io/hostname"] == (
        "fp2.example.com"
    )
    assert standalone["resources"]["limits"]["cpu"] == "16"
    assert standalone["resources"]["requests"]["cpu"] == "16"
    assert standalone["resources"]["limits"]["memory"] == "32Gi"
    assert config["model"]["gpuMemoryUtilization"] == 0.7
    assert harness["resources"]["cpu"] == "16"
    assert harness["serviceAccount"] == "anyuid-sa"
    assert config["dataAccess"]["serviceAccount"] == "anyuid-sa"
    assert config["vllmCommon"]["cacheMountPath"] == ""


def test_cluster_config_overrides_vllm_memory_controls(tmp_path):
    cfg = _cfg(
        tmp_path,
        dut_memory="64Gi",
        vllm_gpu_memory_utilization=0.6,
        vllm_max_num_seqs=64,
    )
    config = backend.build_cluster_config(cfg)

    assert config["standalone"]["resources"]["limits"]["memory"] == "64Gi"
    assert config["standalone"]["resources"]["requests"]["memory"] == "64Gi"
    assert config["model"]["gpuMemoryUtilization"] == 0.6
    assert config["model"]["maxNumSeq"] == 64


def test_profile_uses_llm_d_placeholders_and_concurrency(tmp_path):
    cfg = _cfg(tmp_path)
    profile_text = backend.build_inference_perf_profile(cfg)

    assert "REPLACE_ENV_LLMDBENCH_HARNESS_STACK_ENDPOINT_URL" in profile_text
    assert "REPLACE_ENV_LLMDBENCH_DEPLOY_CURRENT_MODEL" in profile_text

    profile = yaml.safe_load(profile_text)
    assert profile["load"]["type"] == "concurrent"
    assert [
        stage["concurrency_level"] for stage in profile["load"]["stages"]
    ] == [1, 2]
    assert profile["server"]["type"] == "vllm"


def test_guidellm_profile_uses_placeholders_and_workload_tokens(tmp_path):
    cfg = _cfg(
        tmp_path,
        harness="guidellm",
        workload="reasoning",
        max_seconds=45,
    )
    profile_text = backend.build_guidellm_profile(cfg)

    assert "REPLACE_ENV_LLMDBENCH_HARNESS_STACK_ENDPOINT_URL" in profile_text
    assert "REPLACE_ENV_LLMDBENCH_DEPLOY_CURRENT_MODEL" in profile_text

    profile = yaml.safe_load(profile_text)
    spec = profile["spec"]
    assert spec["backend"]["kind"] == "openai_http"
    assert spec["constraints"][0]["seconds"] == 45
    assert spec["data"][0]["output_tokens"] == 2048


def test_inference_perf_profile_scales_to_small_context(tmp_path):
    cfg = _cfg(
        tmp_path,
        workload="chat",
        model_context_length=1024,
    )
    profile = yaml.safe_load(backend.build_inference_perf_profile(cfg))
    replay = profile["data"]["conversation_replay"]

    assert replay["max_model_len"] == 1024
    assert replay["shared_system_prompt_len"] <= 128
    assert replay["input_tokens_per_turn"]["max"] <= 256
    assert replay["output_tokens_per_turn"]["max"] <= 256
    assert replay["turns_per_conversation"]["max"] == 1


def test_guidellm_profile_includes_max_requests(tmp_path):
    cfg = _cfg(
        tmp_path,
        harness="guidellm",
        max_requests=5,
    )
    profile = yaml.safe_load(backend.build_guidellm_profile(cfg))
    constraints = profile["spec"]["constraints"]

    assert {
        "kind": "max_requests",
        "count": 5,
    } in constraints


def test_guidellm_profile_scales_to_small_context(tmp_path):
    cfg = _cfg(
        tmp_path,
        harness="guidellm",
        model_context_length=1024,
    )
    profile = yaml.safe_load(backend.build_guidellm_profile(cfg))
    data = profile["spec"]["data"][0]

    assert data["prompt_tokens"] <= 256
    assert data["output_tokens"] <= 256


def test_guidellm_profile_reasoning_uses_256_2048(tmp_path):
    cfg = _cfg(tmp_path, harness="guidellm", workload="reasoning")
    profile = yaml.safe_load(backend.build_guidellm_profile(cfg))
    data = profile["spec"]["data"][0]

    assert data["prompt_tokens"] == 256
    assert data["output_tokens"] == 2048


def test_guidellm_profile_rejects_unknown_workload(tmp_path):
    cfg = _cfg(tmp_path, harness="guidellm", workload="not-a-workload")

    with pytest.raises(ValueError, match="unsupported workload"):
        backend.build_guidellm_profile(cfg)


def test_batch_generation_keeps_large_output_when_context_allows(tmp_path):
    cfg = _cfg(
        tmp_path,
        workload="batch_generation",
        model_context_length=8192,
    )
    profile = yaml.safe_load(backend.build_inference_perf_profile(cfg))
    replay = profile["data"]["conversation_replay"]

    assert replay["output_tokens_per_turn"]["max"] <= 4096
    assert replay["shared_system_prompt_len"] <= 1024


def test_guidellm_dry_run_writes_profile_and_harness_command(tmp_path, capsys):
    cfg = _cfg(tmp_path, harness="guidellm")
    workspace = backend.run(cfg)

    profile_path = workspace / "profile-guidellm.yaml"
    assert profile_path.is_file()
    profile = yaml.safe_load(profile_path.read_text())
    assert profile["spec"]["profile"]["kind"] == "constant"

    output = capsys.readouterr().out
    assert "-l guidellm" in output
    assert "profile-guidellm.yaml" in output


def test_commands_skip_standup_when_reusing_dut(tmp_path):
    cfg = _cfg(tmp_path, reuse_dut=True)
    cfg.workspace.mkdir()
    commands = backend.build_commands(cfg, _profile(cfg), _cluster_config(cfg))

    assert len(commands) == 1
    command = commands[0]
    assert "run" in command
    assert "standup" not in command
    assert "-m" in command
    assert "facebook/opt-125m" in command
    assert "-l" in command
    assert "inference-perf" in command
    assert "--workload-file-path" in command


def test_commands_include_standup_and_teardown(tmp_path):
    cfg = _cfg(
        tmp_path,
        reuse_dut=False,
        teardown=True,
    )
    cfg.workspace.mkdir()
    commands = backend.build_commands(cfg, _profile(cfg), _cluster_config(cfg))

    assert len(commands) == 3
    assert "standup" in commands[0]
    assert "-m" in commands[0]
    assert "facebook/opt-125m" in commands[0]
    assert "--no-monitoring" in commands[0]
    assert "run" in commands[1]
    assert "facebook/opt-125m" in commands[1]
    assert "teardown" in commands[2]
    assert "facebook/opt-125m" in commands[2]


def test_validate_rejects_same_nodes(tmp_path):
    cfg = _cfg(tmp_path, harness_node="fp1.example.com")
    with pytest.raises(ValueError, match="must differ"):
        cfg.validate()


def test_validate_rejects_missing_repo_for_real_runs(tmp_path):
    cfg = _cfg(
        tmp_path,
        llmdbenchmark_repo=None,
        dry_run=False,
    )
    with pytest.raises(ValueError, match="llmdbenchmark_repo is required"):
        cfg.validate()


def test_validate_rejects_unsupported_harness(tmp_path):
    cfg = _cfg(tmp_path, harness="vllm-benchmark")
    with pytest.raises(ValueError, match="not wired yet"):
        cfg.validate()


def test_dry_run_writes_inputs_and_prints_commands(tmp_path, capsys):
    cfg = _cfg(tmp_path)
    workspace = backend.run(cfg)

    assert workspace == cfg.workspace
    assert _profile(cfg).is_file()
    assert _cluster_config(cfg).is_file()

    output = capsys.readouterr().out
    assert "profile:" in output
    assert "cluster-config:" in output
    assert " run " in output
    assert "--reuse-dut" not in output


def test_copy_results_writes_metadata(tmp_path):
    cfg = _cfg(tmp_path)
    run_dir = tmp_path / "workspace" / "results" / "inference-perf-demo_1"
    run_dir.mkdir(parents=True)
    (run_dir / "benchmark_report_v0.2_test.yaml").write_text(
        "kind: benchmark-report\n"
    )
    (run_dir / "run_metadata.yaml").write_text("harness_name: inference-perf\n")

    destination = backend._copy_results(cfg, [run_dir])

    assert (
        destination / run_dir.name / "benchmark_report_v0.2_test.yaml"
    ).is_file()
    metadata = yaml.safe_load((destination / "test-metadata.json").read_text())
    assert metadata["execution_backend"] == "llm-d-benchmark"
    assert metadata["model"] == "facebook/opt-125m"
    assert metadata["core_count"] == 16
    assert metadata["dut_node"] == "fp1.example.com"
    assert metadata["harness_node"] == "fp2.example.com"


def test_normalize_results_fills_hardware_and_tpot(tmp_path):
    cfg = _cfg(tmp_path)
    destination = tmp_path / "results" / "run"
    destination.mkdir(parents=True)
    report = {
        "version": "0.2.1",
        "run": {
            "description": "demo",
            "eid": "experiment-1",
            "uid": "stage-0",
            "user": "namespace=llmdbench-cpu-eval",
        },
        "scenario": {
            "load": {"standardized": {"tool": "guidellm"}},
            "stack": [
                {
                    "metadata": {},
                    "standardized": {
                        "kind": "inference_engine",
                        "replicas": 1,
                        "model": {"name": "facebook/opt-125m"},
                        "accelerator": {"model": "", "count": 1},
                    },
                }
            ],
        },
        "results": {
            "request_performance": {
                "aggregate": {
                    "latency": {
                        "inter_token_latency": {
                            "mean": 100.0,
                            "p50": 101.0,
                            "units": "ms/token",
                        }
                    }
                }
            }
        },
    }
    report_path = destination / "benchmark_report_v0.2_test.yaml"
    report_path.write_text(yaml.safe_dump(report, sort_keys=False))

    backend._normalize_results(cfg, destination)

    normalized = yaml.safe_load(report_path.read_text())
    standardized = normalized["scenario"]["stack"][0]["standardized"]
    assert standardized["accelerator"]["model"] == (
        "Intel(R) Xeon(R) 6767P"
    )
    assert standardized["machine_type"] == "fp1.example.com"
    latency = normalized["results"]["request_performance"]["aggregate"][
        "latency"
    ]
    assert latency["time_per_output_token"]["mean"] == 100.0


def test_find_data_access_pod_prefers_explicit(tmp_path):
    cfg = _cfg(tmp_path, data_access_pod="explicit-pod")
    assert backend._find_data_access_pod(cfg) == "explicit-pod"


def test_find_data_access_pod_warns_on_single_name_fallback(
    tmp_path, capsys, monkeypatch
):
    cfg = _cfg(tmp_path)

    def fake_capture(_cfg, *args):
        if "-l" in args:
            return subprocess.CompletedProcess(args=[], returncode=0, stdout="")
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="pod/foo-access-to-harness-data-abc\n",
        )

    monkeypatch.setattr(backend, "_kubectl_capture", fake_capture)

    assert (
        backend._find_data_access_pod(cfg) == "foo-access-to-harness-data-abc"
    )
    err = capsys.readouterr().err
    assert "foo-access-to-harness-data-abc" in err
    assert "falling back to name match" in err


def test_find_data_access_pod_refuses_ambiguous_name_fallback(
    tmp_path, capsys, monkeypatch
):
    cfg = _cfg(tmp_path)

    def fake_capture(_cfg, *args):
        if "-l" in args:
            return subprocess.CompletedProcess(args=[], returncode=0, stdout="")
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=(
                "pod/a-access-to-harness-data-1\n"
                "pod/b-access-to-harness-data-2\n"
            ),
        )

    monkeypatch.setattr(backend, "_kubectl_capture", fake_capture)

    assert backend._find_data_access_pod(cfg) is None
    err = capsys.readouterr().err
    assert "multiple data-access pods" in err
    assert "llmdbenchmark_data_access_pod" in err


def test_find_data_access_pod_returns_none_without_matches(
    tmp_path, monkeypatch
):
    cfg = _cfg(tmp_path)

    def fake_capture(_cfg, *args):
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="")

    monkeypatch.setattr(backend, "_kubectl_capture", fake_capture)

    assert backend._find_data_access_pod(cfg) is None


def test_find_data_access_pod_refuses_ambiguous_labeled_matches(
    tmp_path, capsys, monkeypatch
):
    cfg = _cfg(tmp_path)

    def fake_capture(_cfg, *args):
        return subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="pod/data-a\npod/data-b\n",
        )

    monkeypatch.setattr(backend, "_kubectl_capture", fake_capture)

    assert backend._find_data_access_pod(cfg) is None
    err = capsys.readouterr().err
    assert "multiple pods labeled" in err
    assert "llmdbenchmark_data_access_pod" in err


def test_find_data_access_pod_handles_missing_kubectl(
    tmp_path, capsys, monkeypatch
):
    cfg = _cfg(tmp_path)

    def fake_run(*args, **kwargs):
        raise FileNotFoundError("kubectl")

    monkeypatch.setattr(backend.subprocess, "run", fake_run)

    assert backend._find_data_access_pod(cfg) is None
    assert "could not run" in capsys.readouterr().err


def test_kubectl_helpers_warn_when_binary_missing(tmp_path, capsys):
    cfg = _cfg(tmp_path, kubectl_bin="/nonexistent/kubectl-binary")

    result = backend._kubectl_capture(cfg, "-n", cfg.namespace, "get", "pods")
    assert result.returncode == 127
    assert backend._kubectl_run(cfg, "version") == 127
    assert "could not run" in capsys.readouterr().err


def test_build_commands_teardown_only(tmp_path):
    cfg = _cfg(tmp_path, teardown_only=True)
    cfg.workspace.mkdir()
    commands = backend.build_commands(cfg, _profile(cfg), _cluster_config(cfg))

    assert len(commands) == 1
    assert "teardown" in commands[0]
    assert "standup" not in commands[0]
    assert "run" not in commands[0]


def test_run_teardown_only_skips_results(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, teardown_only=True, dry_run=False)
    calls: list[list[str]] = []
    monkeypatch.setattr(
        backend, "_run_command", lambda _cfg, command: calls.append(command)
    )

    result = backend.run(cfg)

    assert result == cfg.workspace
    assert len(calls) == 1
    assert "teardown" in calls[0]
    assert not (cfg.results_dir / cfg.model.replace("/", "__")).exists()


def test_run_teardown_only_skips_profile_validation(tmp_path, monkeypatch):
    """Invalid workloads must not block teardown-only cleanup."""
    cfg = _cfg(
        tmp_path,
        teardown_only=True,
        dry_run=False,
        harness="guidellm",
        workload="not-a-workload",
    )
    calls: list[list[str]] = []
    monkeypatch.setattr(
        backend, "_run_command", lambda _cfg, command: calls.append(command)
    )

    result = backend.run(cfg)

    assert result == cfg.workspace
    assert len(calls) == 1
    assert "teardown" in calls[0]


def test_run_teardown_only_writes_status(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, teardown_only=True, dry_run=False)
    status = tmp_path / "teardown-status.txt"
    monkeypatch.setattr(backend, "_run_command", lambda _cfg, _command: None)

    backend.run(cfg, teardown_status_file=status)

    assert status.read_text().strip() == "ok"


def test_run_teardown_only_writes_failed_status(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, teardown_only=True, dry_run=False)
    status = tmp_path / "teardown-status.txt"

    def fake_run(_cfg, command):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(backend, "_run_command", fake_run)

    with pytest.raises(subprocess.CalledProcessError):
        backend.run(cfg, teardown_status_file=status)

    assert status.read_text().startswith("failed")


def test_run_writes_teardown_status_on_success(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, teardown=True, dry_run=False)
    status = tmp_path / "teardown-status.txt"
    run_dir = tmp_path / "workspace" / "inference-perf-demo_1"
    run_dir.mkdir(parents=True)
    destination = tmp_path / "results" / "dest"
    destination.mkdir(parents=True)

    monkeypatch.setattr(backend, "_run_command", lambda _cfg, _command: None)
    monkeypatch.setattr(backend, "_find_run_dirs", lambda _ws: [run_dir])
    monkeypatch.setattr(backend, "_copy_results", lambda _cfg, _dirs: destination)
    monkeypatch.setattr(backend, "_normalize_results", lambda _cfg, _dest: None)
    monkeypatch.setattr(backend, "_normalize_pvc", lambda _cfg, _dirs: None)

    result = backend.run(cfg, teardown_status_file=status)

    assert result == destination
    assert status.read_text().strip() == "ok"


def test_validate_rejects_teardown_only_with_reuse(tmp_path):
    cfg = _cfg(tmp_path, teardown_only=True, reuse_dut=True)

    with pytest.raises(ValueError, match="teardown_only"):
        cfg.validate()


def test_main_writes_result_file(tmp_path, monkeypatch):
    repo = tmp_path / "llmdbenchmark"
    repo.mkdir()
    result_dir = tmp_path / "results" / "run"
    result_dir.mkdir(parents=True)
    result_file = tmp_path / "result.txt"
    monkeypatch.setattr(backend, "run", lambda _cfg, **_kw: result_dir)

    exit_code = backend.main(
        [
            "--model",
            "facebook/opt-125m",
            "--dut-node",
            "fp1.example.com",
            "--harness-node",
            "fp2.example.com",
            "--workload",
            "chat",
            "--cores",
            "8",
            "--llmdbenchmark-repo",
            str(repo),
            "--workspace",
            str(tmp_path / "workspace"),
            "--result-file",
            str(result_file),
        ]
    )

    assert exit_code == 0
    assert result_file.read_text().strip() == str(result_dir)


def test_main_result_file_write_failure_returns_nonzero(
    tmp_path, monkeypatch, capsys
):
    repo = tmp_path / "llmdbenchmark"
    repo.mkdir()
    result_dir = tmp_path / "results" / "run"
    result_dir.mkdir(parents=True)
    # A directory cannot be written as a file.
    result_file = tmp_path / "result-dir"
    result_file.mkdir()
    monkeypatch.setattr(backend, "run", lambda _cfg, **_kw: result_dir)

    exit_code = backend.main(
        [
            "--model",
            "facebook/opt-125m",
            "--dut-node",
            "fp1.example.com",
            "--harness-node",
            "fp2.example.com",
            "--workload",
            "chat",
            "--cores",
            "8",
            "--llmdbenchmark-repo",
            str(repo),
            "--workspace",
            str(tmp_path / "workspace"),
            "--result-file",
            str(result_file),
        ]
    )

    assert exit_code == 1
    captured = capsys.readouterr()
    assert f"results: {result_dir}" in captured.out
    assert "could not write result file" in captured.err


def test_main_teardown_only_skips_result_file(tmp_path, monkeypatch):
    repo = tmp_path / "llmdbenchmark"
    repo.mkdir()
    result_file = tmp_path / "result.txt"
    monkeypatch.setattr(
        backend, "run", lambda _cfg, **_kw: tmp_path / "workspace"
    )

    exit_code = backend.main(
        [
            "--model",
            "facebook/opt-125m",
            "--dut-node",
            "fp1.example.com",
            "--harness-node",
            "fp2.example.com",
            "--workload",
            "chat",
            "--cores",
            "8",
            "--llmdbenchmark-repo",
            str(repo),
            "--workspace",
            str(tmp_path / "workspace"),
            "--teardown-only",
            "--result-file",
            str(result_file),
        ]
    )

    assert exit_code == 0
    assert not result_file.exists()


def test_normalize_pvc_invokes_normalizer(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)
    run_dir = tmp_path / "workspace" / "inference-perf-demo_1"
    run_dir.mkdir(parents=True)
    calls: list[tuple[str, ...]] = []

    monkeypatch.setattr(
        backend, "_find_data_access_pod", lambda _cfg: "data-pod"
    )

    def fake_kubectl(_cfg, *args):
        calls.append(args)
        return 0

    monkeypatch.setattr(backend, "_kubectl_run", fake_kubectl)

    backend._normalize_pvc(cfg, [run_dir])

    assert any(args[0] == "cp" for args in calls)
    exec_calls = [args for args in calls if "exec" in args]
    assert len(exec_calls) == 1
    assert "/requests/inference-perf-demo_1" in exec_calls[0]
    assert "--hardware" in exec_calls[0]
    assert "Intel(R) Xeon(R) 6767P" in exec_calls[0]


def test_normalize_pvc_skips_without_pod(tmp_path, monkeypatch, capsys):
    cfg = _cfg(tmp_path)
    calls: list[tuple] = []
    monkeypatch.setattr(
        backend, "_find_data_access_pod", lambda _cfg: None
    )
    monkeypatch.setattr(
        backend,
        "_kubectl_run",
        lambda *args, **kwargs: calls.append(args) or 0,
    )

    backend._normalize_pvc(cfg, [tmp_path])

    assert calls == []
    assert "skipping PVC normalization" in capsys.readouterr().err


def test_normalize_pvc_disabled(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, normalize_pvc=False)
    calls: list[tuple] = []
    monkeypatch.setattr(
        backend,
        "_kubectl_run",
        lambda *args, **kwargs: calls.append(args) or 0,
    )

    backend._normalize_pvc(cfg, [tmp_path])

    assert calls == []


def test_teardown_runs_when_workload_fails(tmp_path, monkeypatch):
    cfg = _cfg(
        tmp_path,
        reuse_dut=True,
        teardown=True,
        dry_run=False,
    )
    calls: list[list[str]] = []

    def fake_run(_cfg, command):
        calls.append(command)
        if "run" in command:
            raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(backend, "_run_command", fake_run)

    with pytest.raises(subprocess.CalledProcessError):
        backend.run(cfg)

    assert any("teardown" in command for command in calls)


def test_main_dry_run_returns_zero(tmp_path, capsys):
    repo = tmp_path / "llmdbenchmark"
    repo.mkdir()
    workspace = tmp_path / "workspace"
    exit_code = backend.main(
        [
            "--model",
            "facebook/opt-125m",
            "--dut-node",
            "fp1.example.com",
            "--harness-node",
            "fp2.example.com",
            "--workload",
            "chat",
            "--cores",
            "16",
            "--reuse-dut",
            "--llmdbenchmark-repo",
            str(repo),
            "--workspace",
            str(workspace),
            "--dry-run",
        ]
    )

    assert exit_code == 0
    assert workspace.is_dir()
    output = capsys.readouterr().out
    assert "workspace:" in output
    assert " run " in output
