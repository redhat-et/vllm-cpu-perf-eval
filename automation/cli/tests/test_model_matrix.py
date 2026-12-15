"""Tests for concurrent-load model matrix resolution."""

from __future__ import annotations

import pytest

from cpueval.model_matrix import (
    expand_combinations,
    resolve_cores,
    resolve_models,
    resolve_workloads,
)


def test_all_preset_excludes_large_model():
    models = resolve_models("all")
    names = {model.full_name for model in models}

    assert "openai/gpt-oss-20b" not in names
    assert "TinyLlama/TinyLlama-1.1B-Chat-v1.0" in names
    assert len(models) == 5


def test_llama_preset_excludes_tinyllama():
    names = {model.full_name for model in resolve_models("llama")}
    assert names == {
        "meta-llama/Llama-3.2-1B-Instruct",
        "meta-llama/Llama-3.2-3B-Instruct",
    }


def test_tiny_preset_selects_tinyllama():
    models = resolve_models("tiny")
    assert [model.full_name for model in models] == [
        "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
    ]


def test_explicit_model_and_skip_models():
    models = resolve_models(
        "TinyLlama/TinyLlama-1.1B-Chat-v1.0,facebook/opt-125m",
        skip_models="facebook/opt-125m",
    )
    assert [model.full_name for model in models] == [
        "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
    ]


def test_resolve_cores_deduplicates():
    assert resolve_cores("8, 16,16,32") == [8, 16, 32]


def test_resolve_cores_rejects_invalid_values():
    with pytest.raises(ValueError, match="invalid core count"):
        resolve_cores("8,nope")


def test_resolve_workloads_normalizes_aliases():
    assert resolve_workloads("chat,rag,batch_generation") == [
        "chat",
        "summarization",
        "batch_generation",
    ]


def test_expand_combinations_skips_excluded_workloads():
    models = resolve_models("tiny")
    combinations = expand_combinations(
        models,
        [8],
        ["chat", "batch_generation"],
    )

    assert [(model.full_name, core, workload) for model, core, workload in combinations] == [
        ("TinyLlama/TinyLlama-1.1B-Chat-v1.0", 8, "chat")
    ]
