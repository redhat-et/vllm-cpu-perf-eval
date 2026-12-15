"""Resolve concurrent-load model presets and matrix combinations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml

from cpueval.paths import get_repo_root

MODEL_MATRIX_RELATIVE = Path("models") / "llm-models" / "model-matrix.yaml"

_PRESETS = {"all", "llama", "tiny", "granite", "qwen"}

# Mirrors the legacy concurrent-load script: gpt-oss-20b is too large for the
# typical CPU evaluation and is skipped by presets unless requested explicitly.
_PRESET_SKIP = {"openai/gpt-oss-20b"}

_WORKLOAD_ALIASES = {
    "chat": "chat",
    "interactive-chat": "chat",
    "interactive_chat": "chat",
    "summarization": "summarization",
    "rag": "summarization",
    "batch-summarization-rag": "summarization",
    "batch_summarization_rag": "summarization",
    "reasoning": "reasoning",
    "batch_generation": "batch_generation",
    "batch-generation": "batch_generation",
    "batch-synthetic-data-generation": "batch_generation",
    "batch_synthetic_data_generation": "batch_generation",
}


@dataclass(frozen=True)
class ModelSpec:
    """One model selected for a concurrent-load run."""

    name: str
    full_name: str
    gated: bool = False
    excluded_workloads: frozenset[str] = frozenset()
    context_length: Optional[int] = None


def _load_matrix() -> list[dict[str, Any]]:
    path = get_repo_root() / MODEL_MATRIX_RELATIVE
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    matrix = data.get("matrix") or {}
    return list(matrix.get("llm_models") or [])


def _matrix_models(suite: str) -> list[ModelSpec]:
    models: list[ModelSpec] = []
    for entry in _load_matrix():
        if suite not in (entry.get("test_suites") or []):
            continue
        full_name = entry.get("full_name")
        if not full_name:
            continue
        models.append(
            ModelSpec(
                name=str(entry.get("name") or full_name),
                full_name=str(full_name),
                gated=bool(entry.get("gated", False)),
                excluded_workloads=frozenset(
                    entry.get("excluded_workloads") or []
                ),
                context_length=(
                    int(entry.get("context_length") or 0) or None
                ),
            )
        )
    return models


def _matches_preset(model: ModelSpec, preset: str) -> bool:
    if preset == "all":
        return True
    haystack = f"{model.name} {model.full_name}".lower()
    if preset == "llama":
        return "tinyllama" not in haystack and "llama" in haystack
    if preset == "tiny":
        return "tinyllama" in haystack or "tiny" in haystack
    if preset == "granite":
        return "granite" in haystack
    if preset == "qwen":
        return "qwen" in haystack
    return False


def _find_model(full_name: str) -> ModelSpec | None:
    needle = full_name.lower()
    for model in _matrix_models("concurrent-load"):
        if needle in {
            model.full_name.lower(),
            model.name.lower(),
        }:
            return model
    return None


def _split_csv(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            parts.extend(str(item).split(","))
    else:
        parts = str(value).split(",")
    return [part.strip() for part in parts if part.strip()]


def resolve_models(
    value: Any,
    suite: str = "concurrent-load",
    skip_models: Any = None,
) -> list[ModelSpec]:
    """Resolve comma-separated model IDs and presets to concrete models."""
    tokens = _split_csv(value)
    if not tokens:
        raise ValueError("at least one model is required")

    matrix = _matrix_models(suite)
    resolved: list[ModelSpec] = []
    seen: set[str] = set()

    for token in tokens:
        if token.lower() in _PRESETS:
            candidates = [
                model
                for model in matrix
                if _matches_preset(model, token.lower())
                and model.full_name.lower() not in _PRESET_SKIP
            ]
            if not candidates:
                raise ValueError(
                    f"model preset '{token}' has no {suite} models in "
                    f"{MODEL_MATRIX_RELATIVE}"
                )
        else:
            found = _find_model(token)
            candidates = [
                found
                if found is not None
                else ModelSpec(name=token, full_name=token)
            ]

        for model in candidates:
            key = model.full_name.lower()
            if key not in seen:
                seen.add(key)
                resolved.append(model)

    skipped = {name.lower() for name in _split_csv(skip_models)}
    if skipped:
        resolved = [
            model
            for model in resolved
            if model.full_name.lower() not in skipped
            and model.name.lower() not in skipped
        ]

    if not resolved:
        raise ValueError("no models remain after applying skip_models")
    return resolved


def resolve_cores(value: Any) -> list[int]:
    """Resolve a comma-separated core list to positive integers."""
    tokens = _split_csv(value)
    if not tokens:
        raise ValueError("at least one core count is required")
    cores = []
    for token in tokens:
        try:
            core = int(token)
        except ValueError as exc:
            raise ValueError(
                f"invalid core count '{token}' (expected an integer)"
            ) from exc
        if core <= 0:
            raise ValueError(f"core count must be positive: {core}")
        if core not in cores:
            cores.append(core)
    return cores


def resolve_workloads(value: Any) -> list[str]:
    """Resolve comma-separated workload names/aliases to matrix names."""
    tokens = _split_csv(value)
    if not tokens:
        raise ValueError("at least one workload is required")
    workloads = []
    for token in tokens:
        canonical = _WORKLOAD_ALIASES.get(token.lower(), token)
        if canonical not in workloads:
            workloads.append(canonical)
    return workloads


def expand_combinations(
    models: Iterable[ModelSpec],
    cores: Iterable[int],
    workloads: Iterable[str],
) -> list[tuple[ModelSpec, int, str]]:
    """Expand model × core × workload, skipping unsupported workloads."""
    combinations: list[tuple[ModelSpec, int, str]] = []
    for model in models:
        for core in cores:
            for workload in workloads:
                if workload in model.excluded_workloads:
                    continue
                combinations.append((model, core, workload))
    if not combinations:
        raise ValueError(
            "no model/core/workload combinations remain after applying "
            "model workload exclusions"
        )
    return combinations
