"""inference-perf load generator implementation.

Container-only load generator for Kubernetes SIG inference-perf. Unlike
GuideLLM, inference-perf is configured through a YAML file passed with
``--config_file``, so this implementation generates that file and exposes it
through the optional :meth:`LoadGenerator.get_config_files` hook.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .base import LoadGenerator, LoadGenConfig, LoadGenMetrics
from .inference_perf_workloads import (
    WORKLOAD_PROFILES,
    build_workload,
    canonical_workload,
    list_workloads,
)


def _to_ms(value: Optional[float]) -> float:
    """Convert a latency in seconds to milliseconds."""
    return float(value) * 1000 if value is not None else 0.0


class InferencePerfLoadGen(LoadGenerator):
    """Kubernetes SIG inference-perf load generator."""

    CONFIG_FILENAME = "inference-perf.yaml"
    CONFIG_CONTAINER_PATH = "/results/inference-perf.yaml"

    @property
    def name(self) -> str:
        return "inference_perf"

    @property
    def version(self) -> str:
        return "0.7.1"

    def get_command(self, config: LoadGenConfig) -> List[str]:
        """Return the inference-perf command.

        The generated YAML config is mounted into the container's results
        directory and passed with ``--config_file``.
        """
        _ = config
        path = self.CONFIG_CONTAINER_PATH
        # The official image has no ENTRYPOINT (its Cmd is
        # ``python inference_perf/main.py ...``), so include the executable
        # explicitly. This keeps the command valid for podman, Kubernetes, and
        # OpenShift Job containers.
        return ["inference-perf", "--config_file", path]

    def get_container_image(self) -> str:
        return f"quay.io/inference-perf/inference-perf:v{self.version}"

    def get_env_vars(self, config: LoadGenConfig) -> Dict[str, str]:
        """Return environment variables for the inference-perf container."""
        env = {
            "PYTHONUNBUFFERED": "1",
        }
        if config.extra_args.get("HF_TOKEN"):
            env["HF_TOKEN"] = config.extra_args["HF_TOKEN"]
        return env

    def get_config_files(self, config: LoadGenConfig) -> Dict[str, str]:
        """Generate the inference-perf YAML configuration file."""
        explicit = config.extra_args.get("config_file_content")
        if explicit:
            return {self.CONFIG_FILENAME: explicit}

        generated = self._build_config(config)
        return {self.CONFIG_FILENAME: self._dump_yaml(generated)}

    def _build_config(self, config: LoadGenConfig) -> Dict[str, Any]:
        """Build an inference-perf config dictionary from a LoadGenConfig."""
        extra = config.extra_args or {}
        catalog_workload = (
            extra.get("catalog_workload")
            or extra.get("profile")
            or config.workload_type
        )
        canonical = canonical_workload(catalog_workload)

        overrides: Dict[str, Any] = dict(extra.get("profile_overrides") or {})
        for key in WORKLOAD_PROFILES[canonical]:
            if key in extra:
                overrides[key] = extra[key]
        profile = build_workload(canonical, overrides)

        levels = self._concurrency_levels(config, profile)
        per_stage = self._requests_per_stage(config, profile, len(levels))

        api: Dict[str, Any] = {
            "type": profile.get("api_type", "completion"),
            "streaming": bool(profile.get("streaming", True)),
        }

        server: Dict[str, Any] = {
            "type": "vllm",
            "model_name": config.model,
            "base_url": config.target_url.rstrip("/"),
            "ignore_eos": bool(profile.get("ignore_eos", True)),
        }
        api_key = extra.get("api_key")
        if api_key:
            server["api_key"] = api_key

        conversation_replay: Dict[str, Any] = {
            "seed": int(profile.get("seed", 42)),
            # conversation_replay requires a pool at least as large as the
            # widest concurrency level.
            "num_conversations": max(
                int(profile.get("num_conversations", 10)),
                max(levels),
            ),
            "shared_system_prompt_len": int(
                profile.get("shared_system_prompt_len", 0)
            ),
            "turns_per_conversation": profile.get(
                "turns_per_conversation", {"type": "fixed", "mean": 1}
            ),
            "input_tokens_per_turn": profile.get("input_tokens_per_turn", {}),
            "output_tokens_per_turn": profile.get("output_tokens_per_turn", {}),
        }
        for optional in (
            "dynamic_system_prompt_len",
            "tool_call_latency_sec",
        ):
            if profile.get(optional):
                conversation_replay[optional] = profile[optional]
        if profile.get("max_model_len"):
            conversation_replay["max_model_len"] = int(profile["max_model_len"])

        report: Dict[str, Any] = {
            "request_lifecycle": {
                "summary": True,
                "per_stage": True,
                # Per-request files are large and not needed for aggregate
                # CPU benchmarking. Enable explicitly when debugging.
                "per_request": bool(extra.get("per_request_report", False)),
                "per_adapter": False,
            },
            "prometheus": {
                "summary": False,
                "per_stage": False,
            },
            "session_lifecycle": {
                "summary": True,
                "per_stage": True,
                "per_session": False,
            },
        }
        goodput = extra.get("goodput")
        if goodput:
            report["goodput"] = {"constraints": goodput}

        generated: Dict[str, Any] = {
            "load": {
                "type": "concurrent",
                "stages": [
                    {"num_requests": per_stage, "concurrency_level": level}
                    for level in levels
                ],
                "num_workers": int(profile.get("num_workers", 1)),
                "request_timeout": int(
                    extra.get("request_timeout")
                    or max(config.max_seconds, 900)
                ),
            },
            "api": api,
            "server": server,
            "data": {
                "type": "conversation_replay",
                "conversation_replay": conversation_replay,
            },
            "report": report,
            "storage": {
                "local_storage": {
                    "path": config.output_path.rstrip("/") or "/results",
                }
            },
            "tokenizer": {
                "pretrained_model_name_or_path": config.model,
            },
        }
        return generated

    def _concurrency_levels(
        self,
        config: LoadGenConfig,
        profile: Dict[str, Any],
    ) -> List[int]:
        """Resolve concurrency levels from config.rate, extra args, or profile."""
        raw = config.extra_args.get("concurrency_levels")
        if raw is None:
            raw = config.rate
        if raw is None:
            raw = profile.get("concurrency_levels", [1])

        if isinstance(raw, str):
            raw = [part for part in raw.replace("[", "").replace("]", "").split(",")]
        if isinstance(raw, (int, float)):
            raw = [raw]

        levels = [int(value) for value in raw if str(value).strip()]
        if not levels:
            raise ValueError("concurrency_levels must contain at least one value")
        if any(level <= 0 for level in levels):
            raise ValueError("concurrency_levels must contain positive integers")
        return levels

    def _requests_per_stage(
        self,
        config: LoadGenConfig,
        profile: Dict[str, Any],
        num_stages: int,
    ) -> int:
        """Resolve the per-stage request count.

        Callers can set an explicit per-stage count. Otherwise the profile
        default is used as an upper bound, and ``max_requests`` is treated as
        a total budget split evenly across stages. This keeps the default CLI
        budget from inflating CPU runs while still honoring smaller budgets.
        """
        explicit = config.extra_args.get("num_requests_per_stage")
        if explicit:
            value = int(explicit)
            if value <= 0:
                raise ValueError("num_requests_per_stage must be positive")
            return value

        profile_default = int(profile.get("num_requests_per_stage", 10))
        budget = max(1, int(config.max_requests) // max(1, num_stages))
        return max(1, min(profile_default, budget))

    def _dump_yaml(self, data: Dict[str, Any]) -> str:
        """Serialize config as YAML, falling back to JSON (valid YAML)."""
        try:
            import yaml
        except ImportError:
            return json.dumps(data, indent=2) + "\n"
        return yaml.safe_dump(data, sort_keys=False, default_flow_style=False)

    def parse_results(self, results_path: str) -> LoadGenMetrics:
        """Parse inference-perf summary metrics.

        Args:
            results_path: Path to ``summary_lifecycle_metrics.json`` or to the
                directory that contains it.

        Returns:
            Standardized metrics.
        """
        results_file = Path(results_path)
        if results_file.is_dir():
            candidate = results_file / "summary_lifecycle_metrics.json"
            if not candidate.exists():
                candidates = sorted(
                    results_file.glob("*_lifecycle_metrics.json")
                )
                if not candidates:
                    return LoadGenMetrics()
                candidate = candidates[-1]
            results_file = candidate

        if not results_file.exists():
            return LoadGenMetrics()

        try:
            with open(results_file, "r") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError):
            return LoadGenMetrics()

        metrics = LoadGenMetrics(raw_metrics=data)

        successes = data.get("successes", {}) or {}
        failures = data.get("failures", {}) or {}
        metrics.requests_successful = int(successes.get("count", 0) or 0)
        metrics.requests_failed = int(failures.get("count", 0) or 0)
        metrics.requests_total = (
            metrics.requests_successful + metrics.requests_failed
        )

        throughput = successes.get("throughput", {}) or {}
        metrics.throughput_rps = float(
            throughput.get("requests_per_sec", 0.0) or 0.0
        )
        metrics.throughput_tps = float(
            throughput.get("total_tokens_per_sec", 0.0) or 0.0
        )
        metrics.output_throughput_tps = float(
            throughput.get("output_tokens_per_sec", 0.0) or 0.0
        )

        latency = successes.get("latency", {}) or {}
        request_latency = latency.get("request_latency", {}) or {}
        metrics.latency_mean_ms = _to_ms(request_latency.get("mean"))
        metrics.latency_p50_ms = _to_ms(
            request_latency.get("median", request_latency.get("p50"))
        )
        metrics.latency_p95_ms = _to_ms(request_latency.get("p95"))
        metrics.latency_p99_ms = _to_ms(request_latency.get("p99"))

        ttft = latency.get("time_to_first_token", {}) or {}
        if ttft:
            metrics.ttft_mean_ms = _to_ms(ttft.get("mean"))

        tpot = latency.get("time_per_output_token", {}) or {}
        if tpot:
            metrics.tpot_mean_ms = _to_ms(tpot.get("mean"))

        # Prefer the explicitly reported benchmark duration. Deriving it from
        # requests/throughput overstates runs with failures because
        # throughput_rps counts successful requests only.
        benchmark_time = data.get("benchmark_time_seconds")
        if benchmark_time is not None:
            metrics.duration_seconds = float(benchmark_time or 0.0)
        elif metrics.throughput_rps > 0:
            # Backward-compatible fallback for summaries that predate the
            # benchmark_time_seconds field.
            metrics.duration_seconds = (
                metrics.requests_successful / metrics.throughput_rps
            )

        return metrics

    def validate_config(self, config: LoadGenConfig) -> None:
        """Validate inference-perf configuration."""
        if config.mode == "offline_batch":
            raise ValueError(
                "inference-perf does not support offline_batch mode. "
                "Use vllm bench throughput directly."
            )

        if not config.target_url:
            raise ValueError("target_url is required for online mode")
        if not config.target_url.startswith("http"):
            raise ValueError(
                "target_url must start with http:// or https://"
                f", got: {config.target_url}"
            )
        if not config.model:
            raise ValueError("model is required")
        if config.max_requests <= 0:
            raise ValueError(
                "max_requests must be positive"
                f", got: {config.max_requests}"
            )
        if config.max_seconds <= 0:
            raise ValueError(
                "max_seconds must be positive"
                f", got: {config.max_seconds}"
            )

        catalog_workload = (
            config.extra_args.get("catalog_workload")
            or config.workload_type
        )
        if not config.extra_args.get("config_file_content"):
            canonical_workload(catalog_workload)

    def supports_workload(self, workload_type: str) -> bool:
        """Return True for the curated catalog workloads and their aliases."""
        try:
            canonical_workload(workload_type)
        except ValueError:
            return False
        return True

    def get_output_format(self) -> str:
        return "json"

    def list_workloads(self) -> List[str]:
        """Return the curated inference-perf workload names."""
        return list_workloads()
