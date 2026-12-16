# inference-perf Load Generation

[inference-perf](https://github.com/kubernetes-sigs/inference-perf) is a
Kubernetes SIG load generator for OpenAI-compatible inference servers. This
repository adds it as a second LLM load generator alongside GuideLLM. It is
not a replacement: GuideLLM remains the default for the existing concurrent
load and core-sweep suites, while inference-perf adds multi-stage concurrency
sweeps, conversation replay, and goodput/SLO reporting.

!!! note
    Phase 1 adds the adapter, curated CPU workloads, metrics parsing, and
    tests. Kubernetes/OpenShift runs use the `llm-d-benchmark` execution
    backend; there is no Ansible inference-perf playbook on this branch.
    Trace replay, synthetic agentic workloads, embeddings, rerank, and audio
    are deferred to a later feature PR.

## When to use inference-perf

Use inference-perf when you need:

- A concurrency sweep with per-stage reports.
- Multi-turn conversations with shared system prompts.
- Goodput against TTFT/TPOT/request-latency SLOs.
- Workload shapes aligned with the upstream Kubernetes SIG catalog.

Use GuideLLM for the existing fixed-shape sweeps, rate-based profiles, and
embedding throughput tests.

## Supported workloads

The Phase 1 catalog is CPU-scaled. Workload shapes come from the upstream
inference-perf v0.7.1 catalog (Apache-2.0), with counts, context limits, and
concurrency reduced so a test completes on a CPU socket. The exact values live
in `automation/test-execution/shared/loadgens/inference_perf_workloads.py`.

| Workload | Shape | CPU adaptation |
| --- | --- | --- |
| `interactive-chat` | Multi-turn chat, shared system prompt, dynamic per-conversation prompts | 10 conversations, 1–6 turns, 8K context |
| `reasoning` | Decode-heavy single turn with long chain-of-thought output | 5 conversations, ~1K output mean, 4K output cap |
| `batch-summarization-rag` | Prefill-heavy long-document summarization | 10 conversations, 8K input cap |
| `batch-synthetic-data-generation` | Decode-heavy bulk generation with uniform output | 10 conversations, 4K output cap |

All four use `data.type: conversation_replay` and `api.type: completion`, as in
the upstream catalog. CPU runs disable the upstream interactive-chat simulated
tool latency; set `tool_call_latency_sec` in `extra_args` to restore it.

To run an unmodified upstream config, pass it with `--config-file` to the
shared CLI. The `llm-d-benchmark` wrapper generates its own profile from the
CPU catalog; it does not expose a raw config-file override.

## Running with llm-d-benchmark

Kubernetes and OpenShift runs use the `llm-d-benchmark` execution backend.
The wrapper generates the inference-perf profile from the CPU catalog and
runs it as a harness pod:

```bash
./cpueval run \
  --suite concurrent-load \
  --execution-backend llm-d-benchmark \
  --models tiny \
  --cores 8 \
  --workloads reasoning \
  --extra llmdbenchmark_harness=inference-perf \
  --extra llmdbenchmark_dut_node=<dut-node> \
  --extra llmdbenchmark_harness_node=<harness-node> \
  --extra 'llmdbenchmark_hardware=Intel(R) Xeon(R) 6767P' \
  --extra llmdbenchmark_repo=/path/to/llm-d-benchmark \
  --extra llmdbenchmark_teardown=true
```

The wrapper sizes the profile to the model's context: matrix models use their
`context_length` from `models/llm-models/model-matrix.yaml` when present, and
`llmdbenchmark_model_context_length` only applies to models without a matrix
value (the matrix value wins when both are set). No separate server-side
`test-workloads.yml` entry is needed. See
[Kubernetes and OpenShift Benchmarking](../kubernetes-benchmarking.md) for
prerequisites, standup policies, and the full extras list.

## Configuration generation

The shared CLI can generate the inference-perf YAML without Ansible:

```bash
cd automation/test-execution

python3 -m shared.loadgens get-config inference_perf \
  --target http://localhost:8000 \
  --model meta-llama/Llama-3.2-1B-Instruct \
  --workload reasoning \
  --catalog-workload reasoning \
  --rate "1,2,4" \
  --max-requests 100 \
  --extra-args '{"num_workers": 2}'
```

The JSON output includes a `config_files` object. Write each entry into the
container's `/results` mount before starting the container. The generated
command is:

```text
inference-perf --config_file /results/inference-perf.yaml
```

Container image: `quay.io/inference-perf/inference-perf:v0.7.1`.

## Metrics mapping

inference-perf writes `summary_lifecycle_metrics.json` (plus per-stage and an
optional per-request report) to the storage path. The adapter maps:

| `LoadGenMetrics` field | inference-perf source |
| --- | --- |
| `requests_successful` | `successes.count` |
| `requests_failed` | `failures.count` |
| `throughput_rps` | `successes.throughput.requests_per_sec` |
| `throughput_tps` | `successes.throughput.total_tokens_per_sec` |
| `output_throughput_tps` | `successes.throughput.output_tokens_per_sec` |
| `latency_mean_ms` | `successes.latency.request_latency.mean` |
| `latency_p50_ms` | `...request_latency.median` |
| `latency_p95_ms` | `...request_latency.p95` |
| `latency_p99_ms` | `...request_latency.p99` |
| `ttft_mean_ms` | `successes.latency.time_to_first_token.mean` |
| `tpot_mean_ms` | `successes.latency.time_per_output_token.mean` |

inference-perf reports latency in **seconds**; the adapter converts to
milliseconds. Raw JSON is retained in `raw_metrics`.

## Goodput and SLOs

Add SLO constraints through `extra_args`:

```json
{
  "goodput": {
    "ttft": 2.0,
    "tpot": 0.05,
    "request_latency": 30.0
  }
}
```

Constraints are in seconds. inference-perf then emits `goodput_metrics` in the
summary report.

## Image architecture

The official `quay.io/inference-perf/inference-perf:v0.7.1` image is
**`linux/amd64` only**, and that is the harness image in the
`llm-d-benchmark` CPU scenario. Use an amd64 cluster until a multi-arch tag is
published. The adapter and CLI themselves are architecture-independent.

Build a local arm64 image from the same Python package:

```bash
podman build -t localhost/inference-perf:0.7.1-arm64 - <<'EOF'
FROM python:3.12-slim
RUN pip install --no-cache-dir inference-perf==0.7.1
WORKDIR /workspace
ENTRYPOINT ["inference-perf"]
EOF
```

Then point the scenario's harness image at the local build (see the
`llm-d-benchmark` CPU scenario) until a multi-arch tag is published.

An upstream multi-arch build proposal is tracked in
[kubernetes-sigs/inference-perf#1202](https://github.com/kubernetes-sigs/inference-perf/pull/1202).

## Limitations

- The Kubernetes path runs inference-perf as a harness container; there is no
  host-native mode.
- Concurrent stages are request-count based; there is no duration-based stage
  in Phase 1. Use the wrapper's `llmdbenchmark_max_requests` extra to bound
  run time.
- Per-request reports are disabled by default because they are large. The
  llm-d-benchmark wrapper regenerates the profile on every run and does not
  forward a per-request-report option, so they cannot be enabled through the
  wrapper today.

## Cluster validation

Validated on an OpenShift 4.21 cluster (amd64) against a vLLM v0.35.0 CPU
server serving `TinyLlama/TinyLlama-1.1B-Chat-v1.0`:

- The official `quay.io/inference-perf/inference-perf:v0.7.1` image accepted
  an adapter-generated `reasoning` config and completed 2/2 requests with
  0 failures.
- Parsed metrics: 0.42 requests/s, 21.3 total tokens/s, 7.53 output tokens/s,
  TTFT 469.9 ms, TPOT 112.9 ms.
- The image has no `ENTRYPOINT` (its CMD is
  `python inference_perf/main.py ...`), so the adapter emits
  `inference-perf --config_file ...` explicitly. This is required for podman,
  Kubernetes, and OpenShift Job containers.

See [Kubernetes/OpenShift integration](https://github.com/redhat-et/vllm-cpu-perf-eval/blob/main/docs/design/kubernetes-integration.md)
for the phased plan to run the full framework natively in a cluster.

## Related documentation

- [Load Generator Usage Guide](../../automation/test-execution/docs/LOADGEN_USAGE_GUIDE.md)
- [Testing Methodology Overview](overview.md)
- [Metrics Guide](metrics.md)
- [Kubernetes/OpenShift Integration](https://github.com/redhat-et/vllm-cpu-perf-eval/blob/main/docs/design/kubernetes-integration.md)
- [upstream inference-perf configuration](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/config.md)
