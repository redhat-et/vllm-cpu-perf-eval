# inference-perf Phase 2 Design

Status: **Proposed** — the Phase 1 workload catalog and adapter are carried
forward by the llm-d-benchmark wrapper. Phase 2 extends the catalog and API
surface to the remaining upstream workload types.

> The Phase 2 workload recipes build on the Phase 1 catalog/adapter. The
> Kubernetes execution path is the llm-d-benchmark wrapper described in the
> integration plan; the host/Ansible path remains the legacy default.

Related documents:

- [Kubernetes/OpenShift integration plan](kubernetes-integration.md)
- [inference-perf workload catalog](https://github.com/kubernetes-sigs/inference-perf/tree/v0.7.1/workload-catalog)
- [upstream inference-perf v0.7.1](https://github.com/kubernetes-sigs/inference-perf/tree/v0.7.1)

## Background

Phase 1 adds inference-perf as a second CPU load generator alongside GuideLLM.
It currently supports four curated `conversation_replay` workloads using the
OpenAI completion API:

- `interactive-chat`
- `reasoning`
- `batch-summarization-rag`
- `batch-synthetic-data-generation`

The workload catalog, adapter, metrics parser, and result normalization are
carried forward by the llm-d-benchmark wrapper. The legacy Ansible role is not
the migration target. Phase 2 expands the data and API surface without changing
the Phase 1 user experience.

## Goals

- Support the remaining inference-perf v0.7.1 API types:
  `embeddings`, `rerank`, `chat`, `anthropic_messages`, and
  `sglang_generate` where the backend supports them.
- Support additional data sources:
  `trace_replay` (OTel, Tracelab, Weka), `synthetic_agentic`, `random`,
  `shared_prefix`, Hugging Face datasets, and multimodal/audio inputs.
- Keep workloads CPU-scaled and reproducible.
- Preserve the existing `LoadGenConfig`, `LoadGenMetrics`, CLI, and Ansible
  interfaces.
- Reuse the Kubernetes execution plan for cluster-based validation.

## Non-goals

- GPU-specific tuning or multi-node tensor parallelism.
- Building a general-purpose trace collection service.
- Replacing GuideLLM for the existing suites.
- Changing the Phase 1 metric semantics for generative workloads.

## Upstream capabilities

The official v0.7.1 CLI exposes these API types:

```text
completion, chat, anthropic_messages, embeddings, rerank, sglang_generate
```

The data layer supports:

- `conversation_replay` (Phase 1)
- `trace_replay` with OTel, Tracelab, and Weka trace sources
- `synthetic_agentic` replay graphs
- `random` and `shared_prefix` synthetic data
- Hugging Face dataset loaders
- Multimodal/audio datasets

The upstream workload catalog also includes `agentic-trace-replay`,
`code-generation`, and `deep-research`; these can inform curated CPU profiles.

## Workstreams

### 2a. Embeddings and rerank

Goal: run inference-perf against OpenAI-compatible embedding and rerank
endpoints.

Scope:

- `api.type: embeddings` and `api.type: rerank`.
- Data sources: random synthetic inputs and Hugging Face datasets.
- CPU-scaled request counts and input lengths.
- Metrics: request latency, request throughput, input-token throughput.
  TTFT/TPOT are not applicable.
- Ansible server configs for an embedding model and a reranker.
- E2E validation with small CPU-friendly models.

Deliverables:

- Config builder branch for embeddings/rerank.
- Metrics mapping with nullable TTFT/TPOT.
- CLI workload aliases.
- Ansible `test_configs` entries and playbook example.
- Unit and E2E tests.

### 2b. Synthetic agentic workloads

Goal: exercise multi-turn, tool-calling, and session-oriented traffic.

Scope:

- `data.type: synthetic_agentic`.
- Replay-graph sessions with parent/child request relationships.
- Tool-call latency, fan-out, fan-in, and parallel-request patterns.
- CPU-scaled session counts and context lengths.
- Metrics: session lifecycle, request rates, goodput, and tool latency.

Deliverables:

- Session/replay-graph config builder.
- CPU-scaled profiles derived from the upstream `agentic-trace-replay` catalog.
- Server context limits that cover multi-turn sessions.
- Tests for session counts, concurrency, and tool latency.

### 2c. Trace replay

Goal: replay real production traces with controlled time scaling.

Scope:

- `data.type: otel_trace_replay`, `weka_trace_replay`, or
  `tracelab_trace_replay`; the load type is `trace_session_replay`.
- Trace sources: local files, PVC/S3, OTel endpoint, Tracelab, Weka.
- Trace conversion to the inference-perf replay graph.
- Time-scaling and concurrency controls.
- CPU-scaled synthetic trace fixtures for tests.

Deliverables:

- Trace source configuration and mounting.
- Data-preparation step (outside the load generator) for OTel/Tracelab/Weka.
- Replay config builder and validation.
- Session/request metrics and goodput.
- Documentation for supported trace formats and limitations.

### 2d. Audio and multimodal

Goal: support audio inputs where vLLM CPU serving is viable.

Scope:

- Audio/multimodal data sources and request shapes.
- CPU feasibility assessment for supported audio models.
- Metrics: request latency and throughput; TTFT/TPOT where applicable.
- Defer image/video until CPU support is proven.

Deliverables:

- Config builder for audio inputs.
- Ansible model/server examples.
- E2E smoke test with a small audio model or a mock server.
- Documentation of CPU limitations.

## Adapter changes

The current `_build_config` hard-codes:

```yaml
data:
  type: conversation_replay
api:
  type: completion
```

Phase 2 replaces this with a data/API builder matrix:

| Workload family | `data.type` | `api.type` |
| --- | --- | --- |
| conversation replay | `conversation_replay` | `completion` or `chat` |
| embeddings | `random` | `embeddings` |
| rerank | `random` | `rerank` |
| agentic | `synthetic_agentic` | `chat` or `completion` |
| trace replay | `otel_trace_replay` / `weka_trace_replay` / `tracelab_trace_replay` (load type `trace_session_replay`) | `chat` or `completion` |
| audio | multimodal source | model-specific |

> inference-perf 0.7.1 does not accept `data.type: hf`. The adapter must not
> emit it. Phase 2a uses `random` for synthetic input; Hugging Face datasets
> require a converter or a validated `huggingface` source before they are
> added to the matrix.

Additional changes:

- Add `data` and `api` builder classes or functions per family.
- Validate incompatible combinations early with clear errors.
- Extend `validate_config` to reject unsupported API/data pairs.
- Add metrics mapping per API type; make TTFT/TPOT optional.
- Add trace-source and multimodal fields to `extra_args` and document them.
- Preserve `get_config_files` and the protected `--extra-args-file` path.
- Add CLI flags for trace files/sources only if they cannot be expressed in
  `extra_args`.

## Ansible changes

> These are legacy host-path changes. The llm-d-benchmark wrapper reuses the
> same workload catalog and is the preferred Kubernetes/OpenShift execution
> path.

- Add prefixed `inference_perf_*` server configs for:
  - embedding models,
  - rerank models,
  - agentic/trace replay context limits,
  - audio/multimodal models.
- If the legacy host path is revived, add `benchmark_inference_perf` role
  options for:
  - trace source path or URL,
  - data type and API type overrides,
  - multimodal/audio dataset path,
  - session/concurrency controls.
- Keep secrets out of argv and logs, as in Phase 1.
- Collect trace fixtures and replay results through the results PVC or S3.

## Testing strategy

### Unit and schema tests

- Config builders for every data/API pair.
- Rejection tests for unsupported combinations.
- Metrics parsing for embeddings/rerank/session reports.
- Schema validation against `inference-perf==0.7.1`.

### Cluster E2E

- Use the llm-d-benchmark CPU scenario and the wrapper described in the
  Kubernetes integration plan.
- Small models for each workstream:
  - generative: TinyLlama or equivalent,
  - embedding: a small BGE/E5 model,
  - rerank: a small cross-encoder,
  - audio: only if CPU serving is proven.
- Verify summary metrics and parsed output.

### Ansible smoke test

The full Ansible playbook starts vLLM with podman and then runs
inference-perf. It requires an **amd64 Linux host** with:

- SSH access,
- podman,
- enough CPU/memory for the model,
- network access to the Hugging Face Hub.

Suggested smoke run:

> This legacy host-path recipe is not carried on this branch — inference-perf
> runs use the llm-d-benchmark wrapper. It is retained here for reference if
> the host path is revived on an amd64 Linux host.

```bash
export DUT_HOSTNAME=<amd64-host>
export LOADGEN_HOSTNAME=<amd64-host>
export ANSIBLE_SSH_USER=<user>
export ANSIBLE_SSH_KEY=<key>

cd automation/test-execution/ansible
ansible-playbook -i inventory/hosts.yml llm-benchmark-inference-perf.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "inference_perf_workload=reasoning" \
  -e "core_config_name=<core-config>" \
  -e "inference_perf_container_image=quay.io/inference-perf/inference-perf:v0.7.1"
```

Expected result:

- vLLM `/health` becomes ready.
- inference-perf exits 0.
- `summary_lifecycle_metrics.json` and `inference-perf.log` are written under
  `results/llm/<model>/reasoning-<run_id>/<core>/`.
- The parsed metrics are written to `inference-perf-metrics.json`.

The Mac podman machine is arm64 and cannot run the amd64-only image without
slow emulation; use an amd64 host or a local arm64 image build for this test.

Local arm64 build:

```bash
podman build -t localhost/inference-perf:0.7.1-arm64 - <<'EOF'
FROM python:3.12-slim
RUN pip install --no-cache-dir inference-perf==0.7.1
WORKDIR /workspace
ENTRYPOINT ["inference-perf"]
EOF
```

Then set `inference_perf_container_image=localhost/inference-perf:0.7.1-arm64`.
The upstream multi-arch build proposal is
[kubernetes-sigs/inference-perf#1202](https://github.com/kubernetes-sigs/inference-perf/pull/1202).

The official `quay.io/inference-perf/inference-perf:v0.7.1` image is
`linux/amd64` only. The Ansible role fails fast on `aarch64`/`arm64` unless
the image is overridden with an arm64 build.

## Phasing and milestones

| Phase | Content | Exit criteria |
| --- | --- | --- |
| 2a | Embeddings + rerank | Config, parser, Ansible, E2E with small models |
| 2b | Synthetic agentic | Session/replay graph, Ansible, E2E |
| 2c | Trace replay | OTel/Tracelab/Weka source, replay, E2E |
| 2d | Audio/multimodal | CPU feasibility, config, E2E |

Each phase should be a separate PR with its own tests and docs.

## Open questions

- Which trace format should ship first: local file, OTel, Tracelab, or Weka?
- Should trace data live on a PVC, S3, or an OTel endpoint?
- Which embedding and rerank models are the CPU reference targets?
- How should embedding/rerank metrics be represented in the shared
  `LoadGenMetrics` type?
- Is CPU audio serving viable enough to include in Phase 2, or should it be
  deferred?
- Should synthetic agentic profiles be curated in the repo or loaded from the
  upstream workload catalog?

## References

- [inference-perf configuration](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/config.md)
- [inference-perf workload catalog](https://github.com/kubernetes-sigs/inference-perf/tree/v0.7.1/workload-catalog)
- [OTel trace replay](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/otel_trace_replay.md)
- [Tracelab trace replay](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/tracelab_trace_replay.md)
- [Weka trace replay](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/weka_trace_replay.md)
