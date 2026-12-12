"""Curated inference-perf workload profiles for CPU inference.

The shapes below are derived from the ``kubernetes-sigs/inference-perf``
v0.7.1 workload catalog (Apache-2.0):

    https://github.com/kubernetes-sigs/inference-perf/tree/v0.7.1/workload-catalog

The upstream catalog is tuned for GPU deployments (large output lengths and
high concurrency). CPU inference has much lower token throughput, so the
profiles here keep the same workload *shape* (API type, distributions, number
of turns) while scaling counts, context lengths, and concurrency down to
values that complete in a reasonable amount of time on a CPU socket.

Every value can be overridden through ``LoadGenConfig.extra_args``. Use
``--config-file`` on the CLI (or ``inference_perf_config_file`` in Ansible) to
run an unmodified upstream config instead.
"""

from copy import deepcopy
from typing import Any, Dict, List

# Canonical names and the workload types used elsewhere in this repository.
WORKLOAD_ALIASES: Dict[str, str] = {
    "interactive-chat": "interactive-chat",
    "interactive_chat": "interactive-chat",
    "chat": "interactive-chat",
    "reasoning": "reasoning",
    "batch-summarization-rag": "batch-summarization-rag",
    "batch_summarization_rag": "batch-summarization-rag",
    "summarization": "batch-summarization-rag",
    "rag": "batch-summarization-rag",
    "batch-synthetic-data-generation": "batch-synthetic-data-generation",
    "batch_synthetic_data_generation": "batch-synthetic-data-generation",
    "batch_generation": "batch-synthetic-data-generation",
}

# CPU-scaled profiles. Comments record the upstream catalog value where the
# shape was changed so the adaptation is explicit and reviewable.
WORKLOAD_PROFILES: Dict[str, Dict[str, Any]] = {
    "interactive-chat": {
        "source": "workload-catalog/interactive-chat",
        "description": (
            "Multi-turn chat with a shared system prompt and dynamic per-"
            "conversation prompts."
        ),
        "api_type": "completion",
        "streaming": True,
        # Upstream: 50 conversations, 1-15 turns (mean 4), dynamic system
        # prompt 500-15000 (mean 4000), output 10-1000 (mean 300).
        "num_conversations": 10,
        "shared_system_prompt_len": 1000,
        "dynamic_system_prompt_len": {
            "type": "lognormal",
            "min": 500,
            "max": 4000,
            "mean": 1500,
            "std_dev": 900,
        },
        "turns_per_conversation": {
            "type": "lognormal",
            "min": 1,
            "max": 6,
            "mean": 2,
            "std_dev": 1,
        },
        "input_tokens_per_turn": {
            "type": "lognormal",
            "min": 10,
            "max": 1000,
            "mean": 50,
            "std_dev": 40,
        },
        "output_tokens_per_turn": {
            "type": "normal",
            "min": 10,
            "max": 512,
            "mean": 150,
            "std_dev": 75,
        },
        # Upstream inserts a 5-300s (mean 45s) simulated tool latency per turn.
        # That models agentic traffic, not CPU token throughput, so it is
        # disabled by default. Set ``tool_call_latency_sec`` in extra_args to
        # restore it.
        "tool_call_latency_sec": None,
        # Upstream: 10-50 concurrency, 300 requests per stage.
        "concurrency_levels": [1, 2, 4, 8],
        "num_requests_per_stage": 20,
        "num_workers": 1,
        "max_model_len": 8192,
    },
    "reasoning": {
        "source": "workload-catalog/reasoning",
        "description": (
            "Decode-heavy single-turn workload with short prompts and long "
            "chain-of-thought outputs."
        ),
        "api_type": "completion",
        "streaming": True,
        # Upstream: 10 conversations, input 100-5000 (mean 1000),
        # output 500-32000 (mean 8000).
        "num_conversations": 5,
        "shared_system_prompt_len": 250,
        "turns_per_conversation": {
            "type": "fixed",
            "mean": 1,
        },
        "input_tokens_per_turn": {
            "type": "lognormal",
            "min": 100,
            "max": 2000,
            "mean": 800,
            "std_dev": 600,
        },
        "output_tokens_per_turn": {
            "type": "lognormal",
            "min": 256,
            "max": 4096,
            "mean": 1024,
            "std_dev": 800,
        },
        # Upstream: 2-10 concurrency, 20 requests per stage.
        "concurrency_levels": [1, 2, 4, 8],
        "num_requests_per_stage": 10,
        "num_workers": 1,
        "max_model_len": 8192,
    },
    "batch-summarization-rag": {
        "source": "workload-catalog/batch-summarization-rag",
        "description": (
            "Prefill-heavy RAG/summarization traffic with long document "
            "prompts and short summaries."
        ),
        "api_type": "completion",
        "streaming": True,
        # Upstream: 30 conversations, input 1000-80000 (mean 15000),
        # output 50-2000 (mean 500).
        "num_conversations": 10,
        "shared_system_prompt_len": 500,
        "turns_per_conversation": {
            "type": "fixed",
            "mean": 1,
        },
        "input_tokens_per_turn": {
            "type": "normal",
            "min": 512,
            "max": 8192,
            "mean": 3000,
            "std_dev": 3000,
        },
        "output_tokens_per_turn": {
            "type": "normal",
            "min": 50,
            "max": 1024,
            "mean": 300,
            "std_dev": 200,
        },
        # Upstream: 6-30 concurrency, 450 requests per stage.
        "concurrency_levels": [1, 2, 4, 8],
        "num_requests_per_stage": 20,
        "num_workers": 1,
        "max_model_len": 12288,
    },
    "batch-synthetic-data-generation": {
        "source": "workload-catalog/batch-synthetic-data-generation",
        "description": (
            "Decode-heavy bulk generation with a small prompt and a large "
            "uniform output, used to measure sustained generation throughput."
        ),
        "api_type": "completion",
        "streaming": True,
        # Upstream: 40 conversations, shared prompt 2000, input 50-15000
        # (mean 500), output 500-8000 uniform (mean 4000).
        "num_conversations": 10,
        "shared_system_prompt_len": 1000,
        "turns_per_conversation": {
            "type": "fixed",
            "mean": 1,
        },
        "input_tokens_per_turn": {
            "type": "lognormal",
            "min": 50,
            "max": 8192,
            "mean": 500,
            "std_dev": 1200,
        },
        "output_tokens_per_turn": {
            "type": "uniform",
            "min": 512,
            "max": 4096,
            "mean": 2048,
            "std_dev": 1000,
        },
        # Upstream: 8-40 concurrency, 160 requests per stage.
        "concurrency_levels": [1, 2, 4, 8],
        "num_requests_per_stage": 10,
        "num_workers": 1,
        "max_model_len": 12288,
    },
}


def canonical_workload(workload_type: str) -> str:
    """Return the canonical profile name for a workload type or alias."""
    name = WORKLOAD_ALIASES.get(workload_type, workload_type)
    if name not in WORKLOAD_PROFILES:
        available = ", ".join(sorted(WORKLOAD_PROFILES))
        raise ValueError(
            f"Unknown inference-perf workload: {workload_type}. "
            f"Available workloads: {available}"
        )
    return name


def list_workloads() -> List[str]:
    """List canonical inference-perf workload names."""
    return sorted(WORKLOAD_PROFILES)


def build_workload(
    workload_type: str,
    overrides: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Build a workload profile, applying optional field overrides.

    Args:
        workload_type: Canonical workload name or an alias.
        overrides: Optional mapping of profile fields to replace. Unknown
            fields are ignored so callers can pass loadgen-specific keys in
            the same dictionary.

    Returns:
        A deep copy of the profile with overrides applied.
    """
    profile = deepcopy(WORKLOAD_PROFILES[canonical_workload(workload_type)])
    if not overrides:
        return profile

    allowed = set(profile)
    for key, value in overrides.items():
        if key in allowed:
            profile[key] = value
    return profile
