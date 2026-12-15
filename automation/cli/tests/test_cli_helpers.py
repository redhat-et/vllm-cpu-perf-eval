"""Unit tests for cpueval CLI helper functions."""

import json
import os

import pathlib

import pytest

from cpueval.doctor import _is_single_host_mode
from cpueval.cli import (
    _apply_endpoint_env,
    _build_script_args,
    _complete_model,
    _complete_models,
    _complete_profile,
    _complete_suite,
    _llm_d_benchmark_model_hint,
    _result_model_hint,
    _uninstall_completion,
)
from cpueval.suite_registry import SuiteRegistry


def _script_args_as_dict(args: list[str]) -> dict[str, str | bool]:
    """Map script CLI flags to values (boolean flags map to True)."""
    pairs: dict[str, str | bool] = {}
    i = 0
    while i < len(args):
        flag = args[i]
        if i + 1 < len(args) and not args[i + 1].startswith("-"):
            pairs[flag] = args[i + 1]
            i += 2
        else:
            pairs[flag] = True
            i += 1
    return pairs


def test_apply_endpoint_env_sets_external_mode(monkeypatch):
    """--endpoint-url sets VLLM_ENDPOINT_MODE and VLLM_ENDPOINT_URL."""
    monkeypatch.delenv("VLLM_ENDPOINT_MODE", raising=False)
    monkeypatch.delenv("VLLM_ENDPOINT_URL", raising=False)

    _apply_endpoint_env("http://lb.example:8080")

    assert os.environ["VLLM_ENDPOINT_MODE"] == "external"
    assert os.environ["VLLM_ENDPOINT_URL"] == "http://lb.example:8080"


def test_apply_endpoint_env_noop_when_unset(monkeypatch):
    """Omitting --endpoint-url leaves existing env vars unchanged."""
    monkeypatch.setenv("VLLM_ENDPOINT_MODE", "managed")
    monkeypatch.setenv("VLLM_ENDPOINT_URL", "http://existing:8000")

    _apply_endpoint_env(None)

    assert os.environ["VLLM_ENDPOINT_MODE"] == "managed"
    assert os.environ["VLLM_ENDPOINT_URL"] == "http://existing:8000"


def test_build_script_args_prefixes_mapping_values_without_dashes():
    """Mappings may omit --; _build_script_args normalizes before invoking scripts."""
    suite = SuiteRegistry().get_suite("concurrent-load")
    assert suite is not None

    args = _build_script_args(
        suite,
        {
            "vllm_cpu_start": 64,
            "guidellm_cpus": "0-31",
            "continue_on_error": True,
        },
    )

    assert args == [
        "--vllm-cpu-start",
        "64",
        "--guidellm-cpus",
        "0-31",
        "--continue-on-error",
    ]


def test_build_script_args_vllm_cpus_mapping():
    """--vllm-cpus range is forwarded via the suite param_mapping."""
    suite = SuiteRegistry().get_suite("concurrent-load")
    assert suite is not None

    args = _build_script_args(suite, {"vllm_cpus": "64-95"})

    assert args == ["--vllm-cpus", "64-95"]


def test_build_script_args_mteb_endpoint_url():
    """MTEB forwards --endpoint and --vllm-mode external for endpoint-url runs."""
    suite = SuiteRegistry().get_suite("mteb")
    assert suite is not None
    assert "vllm_mode" not in suite.defaults

    args = _build_script_args(
        suite,
        {
            "endpoint_url": "http://vllm.example:8000",
            "vllm_mode": "external",
            "models": "all",
        },
    )

    assert _script_args_as_dict(args) == {
        "--models": "all",
        "--vllm-mode": "external",
        "--endpoint": "http://vllm.example:8000",
    }


def test_build_script_args_mteb_suite():
    """MTEB suite forwards model sweep flags with quick preset by default."""
    suite = SuiteRegistry().get_suite("mteb")
    assert suite is not None
    assert suite.defaults["task_preset"] == "quick"

    args = _build_script_args(
        suite,
        {
            "models": "all",
            "cores": "32",
            "task_preset": "full",
            "vllm_mode": "dut-only",
            "vllm_cpus": "0-31",
            "continue_on_error": True,
        },
    )

    assert args == [
        "--models",
        "all",
        "--cores",
        "32",
        "--task-preset",
        "full",
        "--vllm-mode",
        "dut-only",
        "--vllm-cpus",
        "0-31",
        "--continue-on-error",
    ]


def test_build_script_args_vllm_append_args_mapping():
    """vllm_append_args is forwarded as --vllm-args with the full value."""
    suite = SuiteRegistry().get_suite("concurrent-load")
    assert suite is not None

    args = _build_script_args(
        suite,
        {"vllm_append_args": "--stream-interval=20 --max-num-seqs=16"},
    )

    assert args == [
        "--vllm-args",
        "--stream-interval=20 --max-num-seqs=16",
    ]


def test_build_script_args_vllm_extra_env_mapping():
    """vllm_extra_env_str is forwarded as --vllm-env."""
    suite = SuiteRegistry().get_suite("concurrent-load")
    assert suite is not None

    args = _build_script_args(
        suite,
        {"vllm_extra_env_str": "VLLM_V1_OUTPUT_PROC_CHUNK_SIZE=256"},
    )

    assert args == [
        "--vllm-env",
        "VLLM_V1_OUTPUT_PROC_CHUNK_SIZE=256",
    ]


def test_build_script_args_preserves_existing_dash_prefix():
    """Mappings that already include -- are left unchanged."""
    suite = SuiteRegistry().get_suite("concurrent-load")
    assert suite is not None

    args = _build_script_args(suite, {"cores": "8"})

    assert args == ["--cores", "8"]


# ---------------------------------------------------------------------------
# _result_model_hint — preset blocklist
# ---------------------------------------------------------------------------

def test_result_model_hint_preset_tiny_returns_none():
    """'tiny' is a preset name and must not be used as a model directory filter."""
    assert _result_model_hint(None, "tiny", {}) is None


def test_result_model_hint_preset_llama_returns_none():
    """'llama' is a preset name and must not be used as a model directory filter."""
    assert _result_model_hint(None, "llama", {}) is None


def test_result_model_hint_preset_qwen_returns_none():
    """'qwen' is a preset name and must not be used as a model directory filter."""
    assert _result_model_hint(None, "qwen", {}) is None


def test_result_model_hint_preset_in_final_vars_returns_none():
    """Preset stored in final_vars.models must also be blocked."""
    assert _result_model_hint(None, None, {"models": "tiny"}) is None


def test_result_model_hint_real_model_returned():
    """An actual model ID passes through the blocklist unchanged."""
    model = "RedHatAI/Meta-Llama-3.1-8B-Instruct-quantized.w8a8"
    assert _result_model_hint(model, None, {}) == model


def test_result_model_hint_prefers_explicit_model():
    """--model takes precedence over --models even when both are present."""
    assert (
        _result_model_hint(
            "RedHatAI/model-a", "tiny", {}
        ) == "RedHatAI/model-a"
    )


# ---------------------------------------------------------------------------
# _llm_d_benchmark_model_hint — last-run model hint for wrapper matrix runs
# ---------------------------------------------------------------------------

def _wrapper_result_dir(tmp_path, metadata: dict) -> pathlib.Path:
    result_dir = tmp_path / "wrapper" / "16cores"
    result_dir.mkdir(parents=True, exist_ok=True)
    (result_dir / "test-metadata.json").write_text(json.dumps(metadata))
    return result_dir


def test_llm_d_benchmark_hint_prefers_explicit_model(tmp_path):
    """--model keeps single-model invocations unchanged."""
    result_dir = _wrapper_result_dir(
        tmp_path, {"model": "TinyLlama/TinyLlama-1.1B-Chat-v1.0"}
    )

    assert (
        _llm_d_benchmark_model_hint(
            "facebook/opt-125m", None, {}, result_dir
        ) == "facebook/opt-125m"
    )


def test_llm_d_benchmark_hint_reads_result_metadata(tmp_path):
    """Matrix runs record the expanded model in the newest metadata."""
    result_dir = _wrapper_result_dir(
        tmp_path, {"model": "TinyLlama/TinyLlama-1.1B-Chat-v1.0"}
    )

    assert (
        _llm_d_benchmark_model_hint(None, "tiny", {}, result_dir)
        == "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
    )


def test_llm_d_benchmark_hint_reads_test_model_field(tmp_path):
    """test_model is honored when model is absent."""
    result_dir = _wrapper_result_dir(tmp_path, {"test_model": "meta/model-b"})

    assert _llm_d_benchmark_model_hint(None, None, {}, result_dir) == (
        "meta/model-b"
    )


def test_llm_d_benchmark_hint_falls_back_to_models_preset(tmp_path):
    """Without metadata, the raw preset string is saved as the hint."""
    assert _llm_d_benchmark_model_hint(None, "tiny", {}, None) == "tiny"


def test_llm_d_benchmark_hint_falls_back_to_final_vars(tmp_path):
    """final_vars.models is used when no CLI option was passed."""
    assert _llm_d_benchmark_model_hint(
        None, None, {"models": "tiny"}, None
    ) == "tiny"


def test_llm_d_benchmark_hint_falls_back_to_final_vars_model(tmp_path):
    """final_vars.model is the last fallback before None."""
    assert _llm_d_benchmark_model_hint(
        None, None, {"model": "facebook/opt-125m"}, None
    ) == "facebook/opt-125m"


def test_llm_d_benchmark_hint_ignores_unreadable_metadata(tmp_path):
    """Broken metadata falls through to the models string."""
    result_dir = tmp_path / "broken"
    result_dir.mkdir()
    (result_dir / "test-metadata.json").write_text("{not json")

    assert _llm_d_benchmark_model_hint(None, "tiny", {}, result_dir) == "tiny"


def test_llm_d_benchmark_hint_none_when_nothing_available(tmp_path):
    """No model, metadata, or models input yields None."""
    assert _llm_d_benchmark_model_hint(None, None, {}, None) is None


# ---------------------------------------------------------------------------
# Shell completion helpers
# ---------------------------------------------------------------------------

def test_complete_suite_returns_all_when_empty():
    """Empty incomplete string returns all registered suite names."""
    results = _complete_suite(None, None, "")
    assert isinstance(results, list)
    assert len(results) > 0
    assert all(isinstance(s, str) for s in results)


def test_complete_suite_prefix_filtering():
    """Prefix 'ch' returns only suites starting with 'ch'."""
    results = _complete_suite(None, None, "ch")
    assert results == ["chat-smoke"]


def test_complete_suite_no_match_returns_empty():
    """Prefix that matches nothing returns an empty list."""
    results = _complete_suite(None, None, "zzz-nonexistent")
    assert results == []


def test_complete_model_converts_double_underscore(tmp_path, monkeypatch):
    """Directory names with __ are converted to org/model format."""
    import cpueval.cli as cli_mod

    llm_dir = tmp_path / "llm"
    llm_dir.mkdir()
    (llm_dir / "meta-llama__Llama-3.2-1B-Instruct").mkdir()
    (llm_dir / "TinyLlama__TinyLlama-1.1B-Chat-v1.0").mkdir()

    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    embed_dir = tmp_path / "embedding"
    embed_dir.mkdir()

    monkeypatch.setattr(cli_mod, "get_llm_results_dir", lambda: llm_dir)
    monkeypatch.setattr(cli_mod, "get_audio_results_dir", lambda: audio_dir)
    monkeypatch.setattr(cli_mod, "get_embedding_results_dir", lambda: embed_dir)

    results = _complete_model(None, None, "")
    assert "meta-llama/Llama-3.2-1B-Instruct" in results
    assert "TinyLlama/TinyLlama-1.1B-Chat-v1.0" in results


def test_complete_model_prefix_filtering(tmp_path, monkeypatch):
    """Prefix 'meta' returns only models starting with 'meta'."""
    import cpueval.cli as cli_mod

    llm_dir = tmp_path / "llm"
    llm_dir.mkdir()
    (llm_dir / "meta-llama__Llama-3.2-1B-Instruct").mkdir()
    (llm_dir / "TinyLlama__TinyLlama-1.1B-Chat-v1.0").mkdir()

    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    embed_dir = tmp_path / "embedding"
    embed_dir.mkdir()

    monkeypatch.setattr(cli_mod, "get_llm_results_dir", lambda: llm_dir)
    monkeypatch.setattr(cli_mod, "get_audio_results_dir", lambda: audio_dir)
    monkeypatch.setattr(cli_mod, "get_embedding_results_dir", lambda: embed_dir)

    results = _complete_model(None, None, "meta")
    assert results == ["meta-llama/Llama-3.2-1B-Instruct"]


def test_complete_model_includes_embedding_results(tmp_path, monkeypatch):
    """Embedding results directory is included in model completion."""
    import cpueval.cli as cli_mod

    (tmp_path / "llm").mkdir()
    (tmp_path / "audio").mkdir()
    embed_dir = tmp_path / "embedding"
    embed_dir.mkdir()
    (embed_dir / "ibm-granite__granite-embedding-278m-multilingual").mkdir()

    monkeypatch.setattr(cli_mod, "get_llm_results_dir", lambda: tmp_path / "llm")
    monkeypatch.setattr(cli_mod, "get_audio_results_dir", lambda: tmp_path / "audio")
    monkeypatch.setattr(cli_mod, "get_embedding_results_dir", lambda: embed_dir)

    results = _complete_model(None, None, "ibm")
    assert "ibm-granite/granite-embedding-278m-multilingual" in results


def test_complete_model_missing_dirs_returns_empty(tmp_path, monkeypatch):
    """Missing results directories produce an empty list, not an exception."""
    import cpueval.cli as cli_mod

    monkeypatch.setattr(cli_mod, "get_llm_results_dir", lambda: tmp_path / "no-llm")
    monkeypatch.setattr(cli_mod, "get_audio_results_dir", lambda: tmp_path / "no-audio")
    monkeypatch.setattr(cli_mod, "get_embedding_results_dir", lambda: tmp_path / "no-embed")

    assert _complete_model(None, None, "") == []


def test_complete_models_includes_presets():
    """_complete_models surfaces preset names alongside discovered models."""
    results = _complete_models(None, None, "")
    for preset in ("all", "tiny", "llama", "qwen", "granite"):
        assert preset in results


def test_complete_models_preset_prefix_filtering():
    """Prefix 't' returns 'tiny' from presets."""
    results = _complete_models(None, None, "t")
    assert "tiny" in results


def test_complete_profile_returns_stem(tmp_path, monkeypatch):
    """Profile names are returned without the .yaml extension."""
    import cpueval.cli as cli_mod

    (tmp_path / "dual-socket-split.yaml").touch()
    (tmp_path / "single-socket.yaml").touch()

    monkeypatch.setattr(cli_mod, "get_profiles_dir", lambda: tmp_path)

    results = _complete_profile(None, None, "")
    assert "dual-socket-split" in results
    assert "single-socket" in results
    assert not any(r.endswith(".yaml") for r in results)


def test_complete_profile_prefix_filtering(tmp_path, monkeypatch):
    """Prefix 'dual' returns only matching profiles."""
    import cpueval.cli as cli_mod

    (tmp_path / "dual-socket-split.yaml").touch()
    (tmp_path / "single-socket.yaml").touch()

    monkeypatch.setattr(cli_mod, "get_profiles_dir", lambda: tmp_path)

    results = _complete_profile(None, None, "dual")
    assert results == ["dual-socket-split"]


def test_complete_profile_missing_dir_returns_empty(tmp_path, monkeypatch):
    """Missing profiles directory produces an empty list, not an exception."""
    import cpueval.cli as cli_mod

    monkeypatch.setattr(
        cli_mod, "get_profiles_dir", lambda: tmp_path / "no-profiles"
    )

    assert _complete_profile(None, None, "") == []


# ---------------------------------------------------------------------------
# _uninstall_completion
# ---------------------------------------------------------------------------

def test_uninstall_completion_bash_removes_file_and_source_line(
    tmp_path, monkeypatch
):
    """Bash uninstall removes the completion file and its source line from .bashrc."""
    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )

    completions_dir = tmp_path / ".bash_completions"
    completions_dir.mkdir()
    completion_file = completions_dir / "cpueval.sh"
    completion_file.write_text("# completion\n")

    source_line = f"source '{completion_file}'\n"
    bashrc = tmp_path / ".bashrc"
    bashrc.write_text(f"# existing config\n{source_line}export FOO=bar\n")

    _uninstall_completion("cpueval", "bash")

    assert not completion_file.exists()
    rc_text = bashrc.read_text()
    assert source_line not in rc_text
    assert "# existing config" in rc_text
    assert "export FOO=bar" in rc_text


@pytest.mark.parametrize("source_fmt", [
    "source '{path}'",
    'source "{path}"',
    "source {path}",
    ". '{path}'",
    '. "{path}"',
    ". {path}",
])
def test_uninstall_completion_bash_source_line_variants(
    tmp_path, monkeypatch, source_fmt
):
    """Both 'source' and '.' forms, with any quoting, are removed from .bashrc."""
    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )

    completions_dir = tmp_path / ".bash_completions"
    completions_dir.mkdir()
    completion_file = completions_dir / "cpueval.sh"
    completion_file.write_text("# completion\n")

    line = source_fmt.format(path=completion_file) + "\n"
    bashrc = tmp_path / ".bashrc"
    bashrc.write_text(f"# keep this\n{line}export BAR=1\n")

    _uninstall_completion("cpueval", "bash")

    rc_text = bashrc.read_text()
    assert line not in rc_text
    assert "# keep this" in rc_text
    assert "export BAR=1" in rc_text


def test_uninstall_completion_bash_missing_file_does_not_raise(
    tmp_path, monkeypatch
):
    """Bash uninstall with no completion file does not raise."""
    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )
    bashrc = tmp_path / ".bashrc"
    bashrc.write_text("# config\n")

    _uninstall_completion("cpueval", "bash")  # should not raise


def test_uninstall_completion_zsh_removes_completion_file(
    tmp_path, monkeypatch
):
    """Zsh uninstall removes the completion script from ~/.zfunc/."""
    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )

    zfunc_dir = tmp_path / ".zfunc"
    zfunc_dir.mkdir()
    completion_file = zfunc_dir / "_cpueval"
    completion_file.write_text("#compdef cpueval\n")

    _uninstall_completion("cpueval", "zsh")

    assert not completion_file.exists()


def test_uninstall_completion_zsh_missing_file_does_not_raise(
    tmp_path, monkeypatch
):
    """Zsh uninstall with no completion file does not raise."""
    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )

    _uninstall_completion("cpueval", "zsh")  # should not raise


def test_uninstall_completion_unsupported_shell(tmp_path, monkeypatch):
    """Unsupported shell name exits with a non-zero code."""
    import typer

    monkeypatch.setattr(
        pathlib.Path, "home", staticmethod(lambda: tmp_path)
    )

    with pytest.raises(typer.Exit) as exc_info:
        _uninstall_completion("cpueval", "fish")

    assert exc_info.value.exit_code != 0


# --- _is_single_host_mode tests ---

def test_is_single_host_mode_same_hostname(monkeypatch):
    monkeypatch.setenv("DUT_HOSTNAME", "myhost.example.com")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "myhost.example.com")
    assert _is_single_host_mode() is True


def test_is_single_host_mode_different_hosts(monkeypatch):
    monkeypatch.setenv("DUT_HOSTNAME", "dut.example.com")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "loadgen.example.com")
    assert _is_single_host_mode() is False


def test_is_single_host_mode_missing_env(monkeypatch):
    monkeypatch.delenv("DUT_HOSTNAME", raising=False)
    monkeypatch.delenv("LOADGEN_HOSTNAME", raising=False)
    assert _is_single_host_mode() is False


def test_is_single_host_mode_localhost(monkeypatch):
    monkeypatch.setenv("DUT_HOSTNAME", "localhost")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "127.0.0.1")
    assert _is_single_host_mode() is True


def test_is_single_host_mode_machine_hostname(monkeypatch):
    """Both hostnames matching gethostname/getfqdn triggers single-host."""
    import cpueval.doctor as doctor_mod

    monkeypatch.setenv("DUT_HOSTNAME", "my-server")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "my-server.local")
    monkeypatch.setattr(doctor_mod.socket, "gethostname", lambda: "my-server")
    monkeypatch.setattr(doctor_mod.socket, "getfqdn", lambda: "my-server.local")
    assert _is_single_host_mode() is True


def test_is_single_host_mode_hostname_lookup_raises(monkeypatch):
    """Socket lookup failure falls back to empty set; non-local hosts return False."""
    import cpueval.doctor as doctor_mod

    def _raise():
        raise OSError("lookup failed")

    monkeypatch.setenv("DUT_HOSTNAME", "my-server")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "my-server.local")
    monkeypatch.setattr(doctor_mod.socket, "gethostname", _raise)
    monkeypatch.setattr(doctor_mod.socket, "getfqdn", _raise)
    assert _is_single_host_mode() is False


def test_is_single_host_mode_only_one_is_local(monkeypatch):
    """Only one host being a local alias is not enough; both must be local."""
    monkeypatch.setenv("DUT_HOSTNAME", "localhost")
    monkeypatch.setenv("LOADGEN_HOSTNAME", "real-loadgen.example.com")
    assert _is_single_host_mode() is False
