# Kubernetes and OpenShift Integration

Status: **Phase 1 in progress** — Kubernetes execution is now a thin wrapper
around `llm-d-benchmark`, not a custom Job renderer. The first CPU
concurrent-load slice has run on OpenShift and produced BR0.2 reports.

## Summary

The default framework path remains Ansible + podman over SSH. Kubernetes and
OpenShift users get a native pod-based path by reusing `llm-d-benchmark`
instead of maintaining a second orchestrator in this repository.

The wrapper:

- translates CPU model, workload, and core inputs into a `llm-d-benchmark`
  CPU scenario and cluster-config,
- invokes `llmdbenchmark standup` / `run` / `teardown`,
- keeps the DUT and traffic generator on separate nodes,
- copies BR0.2 reports into the existing `results/llm` tree,
- normalizes CPU hardware metadata and GuideLLM TPOT.

Existing CPU workload definitions, result normalization, and the Streamlit
dashboard stay in this repository. Generic LLM exploration moves to
`llm-d-prism`.

## Decision

The Kubernetes path is a wrapper around `llm-d-benchmark`:

- **Reuse** its CPU scenario, model download, standalone vLLM deployment,
  harness pods, result collection, analysis, and teardown.
- **Reuse** its BR0.2 benchmark reports and `llm-d-prism` dashboard for generic
  LLM throughput/latency views.
- **Keep** this repository's CPU workload catalog, result normalization, and
  thin Streamlit views for CPU-specific and non-LLM suites.
- **Keep** the legacy host workflow as the default until end users have
  migrated.
- **Do not** extend the native load-generator Job runner spike (#235). It is
  closed and retained only as historical reference.

## Goals

- Run vLLM and the load generator as native Kubernetes/OpenShift resources.
- Support both GuideLLM and inference-perf through `llm-d-benchmark` harnesses.
- Preserve the CPU workload shapes, metrics, and result layout used by the
  existing dashboards.
- Keep the DUT and traffic generator on disjoint CPUs.
- Make BR0.2 reports the LLM result contract and expose them in Prism.
- Keep the change behind a backend selector; the legacy path remains default.

## Non-goals

- A second Kubernetes orchestrator, Operator, or CRD.
- Replacing `llm-d-benchmark`'s scenario or harness lifecycle.
- GPU scheduling and GPU-specific tuning.
- Replacing the host/Ansible workflow before users migrate.
- Migrating MTEB, CVE/VLoc, or audio until their harness coverage is verified.

## Target architecture

```text
cpueval / Ansible
        |
        +-- execution backend selector
        |     +-- legacy: Ansible + podman over SSH (default)
        |     +-- llm-d-benchmark: Kubernetes/OpenShift wrapper
        |
        +-- wrapper: shared/execution/llm_d_benchmark.py
              |
              +-- CPU cluster-config  (nodes, storage, SA, resources)
              +-- workload profile    (shared/loadgens/inference-perf)
              |
              +-- llmdbenchmark standup / run / teardown
                    |
                    +-- DUT: standalone vLLM CPU deployment (node A)
                    +-- harness pod: inference-perf / GuideLLM (node B)
                    +-- PVCs: model + workload/results
                    +-- BR0.2 reports + run metadata
                          |
                          +-- normalizer (CPU hardware, TPOT)
                          +-- results/llm -> Streamlit BR0.2 page
                          +-- workload PVC -> llm-d-prism
```

### Responsibilities

| Layer | Responsibility |
| --- | --- |
| `cpueval` / Ansible | Select backend, model, workload, core count, and result root |
| Wrapper (`shared/execution/llm_d_benchmark.py`) | Translate inputs, generate scenario inputs, invoke `llmdbenchmark`, copy and normalize reports |
| `llm-d-benchmark` | Scenario rendering, model download, DUT deployment, harness pods, result collection, analysis, teardown |
| `shared/loadgens` | Generate CPU-scaled inference-perf workload profiles |
| BR0.2 normalizer | Fill CPU hardware labels and GuideLLM TPOT before dashboard/Prism use |
| Streamlit | CPU-specific views and the in-repo BR0.2 report viewer |
| `llm-d-prism` | Generic LLM benchmark exploration and comparison |

## Wrapper inputs and outputs

Inputs:

| Input | Purpose |
| --- | --- |
| `model` | Model served by the CPU DUT |
| `workload` | CPU workload shape (`chat`, `reasoning`, `summarization`, ...) |
| `cores` | CPU request/limit for the DUT and harness |
| `dut_node` | Node hosting the DUT; must differ from `harness_node` |
| `harness_node` | Node hosting the traffic generator |
| `namespace` | Existing or new benchmark namespace |
| `storage_class` | RWX storage class for model and workload PVCs |
| `service_account` | OpenShift service account for harness/data-access pods |
| `kubeconfig` | Cluster credentials |
| `spec` | `llm-d-benchmark` spec; default `examples/cpu` |
| `reuse_dut` | Skip `standup` and target an existing deployment |
| `teardown` | Remove the deployment after the run |

The wrapper writes:

- a cluster-config with separate DUT/harness node selectors, RWX PVCs, service
  account, and CPU resources,
- an inference-perf profile generated from the CPU workload catalog, using
  `llm-d-benchmark`'s `REPLACE_ENV_*` endpoint/model placeholders,
- the `llmdbenchmark standup` / `run` / `teardown` commands.

Results:

```text
results/llm/<model>/<workload>-llmd-<timestamp>/<cores>cores/
  test-metadata.json
  <harness>-<experiment>_1/
    benchmark_report_v0.2_*.yaml
    run_metadata.yaml
```

The wrapper normalizes the copied reports:

- `scenario.stack[].standardized.accelerator.model` gets a real CPU label
  (for example `Intel(R) Xeon(R) 6767P`),
- GuideLLM's `inter_token_latency` fills `time_per_output_token` for consumers
  that only read TPOT.

## What stays in this repository

- CPU workload catalog and model matrix.
- Core/NUMA configuration translation.
- BR0.2 normalization and the in-repo BR0.2 Streamlit page.
- CPU efficiency and cross-suite comparisons.
- MTEB, CVE/VLoc, and audio until their migration is verified.
- The wrapper and backend selector.

## What is reused from `llm-d-benchmark`

- CPU scenario (`config/scenarios/examples/cpu.yaml`).
- Model download and standalone vLLM deployment.
- Harness pods for inference-perf and GuideLLM.
- Workload profile rendering and `REPLACE_ENV_*` substitution.
- Result collection, analysis, and BR0.2 report generation.
- Cluster-config pattern for OpenShift storage, service accounts, and node
  selectors.
- `llm-d-prism` for generic LLM visualization.

## CPU isolation

Implemented:

- The wrapper requires `dut_node` and `harness_node` and rejects the same node.
- The generated cluster-config sets `standalone.nodeSelector` for the DUT and
  `harness.nodeSelector` for the traffic generator.
- The validated Flightpath run used `fp1` for the DUT and `fp2` for the
  harness.

Still open:

- Arbitrary per-core cpuset/NUMA pinning. `llm-d-benchmark` exposes node
  selectors and CPU requests/limits, not a per-pod cpuset. Closing this gap
  requires an upstream contribution (affinity wrapper or explicit cpuset
  support) or a wrapper-side `taskset`/affinity launcher.
- Single-node deployments need either separate nodes or an explicit cpuset
  split; the wrapper currently prefers separate nodes.

## Current validation

Validated on OpenShift 4.21 (amd64) with vLLM CPU v0.35.0 and
`facebook/opt-125m`:

| Check | Result |
| --- | --- |
| `llmdbenchmark standup` with the CPU scenario | Pass |
| DUT on `fp1`, harness on `fp2` | Pass |
| inference-perf harness | Pass — BR0.2 report |
| GuideLLM harness | Pass — BR0.2 report |
| RWX CephFS model/workload PVCs | Pass |
| `anyuid-sa` / `harness.runAsUser: 0` | Pass |
| Prism Local view | Pass — reports listed |
| Wrapper `--execution-backend llm-d-benchmark` | Pass — 16-core chat run, ~50s harness |
| CPU hardware/TPOT normalization | Pass — `Intel(R) Xeon(R) 6767P`, TPOT present |

The first wrapper run wrote:

```text
results/llm/facebook__opt-125m/chat-llmd-20261214-164418/16cores
```

Earlier spike findings still apply to `llm-d-benchmark` deployments:

1. **Service environment injection breaks vLLM.** A Service named `vllm` can
   inject `VLLM_PORT`; use a safe service name or disable service links.
2. **`/dev/shm` must be large enough.** The CPU scenario requests a large
   shared-memory mount; keep it.
3. **Cache and home directories must be writable.** Use a writable PVC or
   writable `HOME`/`HF_HOME` path.
4. **The inference-perf image has no ENTRYPOINT.** `llm-d-benchmark`'s harness
   scripts set the executable explicitly.
5. **OpenShift SCCs matter.** The validated path used `anyuid-sa` and
   `harness.runAsUser: 0`; the default `restricted-v2` path needs writable
   cache/results paths and may need further work.
6. **The inference-perf v0.7.1 image is amd64-only.** Upstream multi-arch
   support is in review (`kubernetes-sigs/inference-perf#1202`); use an amd64
   cluster or a locally built arm64 image until it lands.

## Migration phases

### Phase 0 — Mapping (done)

- Map CPU suites to `llm-d-benchmark` harnesses and workload profiles.
- Validate both GuideLLM and inference-perf on Flightpath.
- Decide on BR0.2 + Prism for generic LLM views.
- Keep MTEB, CVE, and audio custom.

### Phase 1 — Wrapper + first suite (in progress)

- Add the `llm-d-benchmark` wrapper and backend selector.
- Migrate concurrently loaded / core-sweep runs first.
- Keep the legacy backend as the default.
- Validate on Kubernetes and OpenShift.

### Phase 2 — Migrate LLM suites

- Use-case workloads, offline batch, LM Eval, embeddings, audio.
- Keep MTEB, CVE, and unsupported audio on the custom path.
- Add CPU workload profiles upstream where they fit.

### Phase 3 — UX and docs

- CLI/Ansible migration guide and compatibility matrix.
- Side-by-side legacy vs wrapper comparisons.
- Deprecation warnings for duplicated Streamlit pages.

### Phase 4 — Default and removal

- Switch the default only after end users have migrated.
- Remove legacy execution once parity and migration are confirmed.

## Backend selection

The wrapper is selectable per run:

```bash
./cpueval run \
  --suite concurrent-load \
  --execution-backend llm-d-benchmark \
  --model facebook/opt-125m \
  --workload chat \
  --cores 16 \
  --extra llmdbenchmark_dut_node=fp1.example.com \
  --extra llmdbenchmark_harness_node=fp2.example.com \
  --extra llmdbenchmark_reuse_dut=true \
  --extra 'llmdbenchmark_hardware=Intel(R) Xeon(R) 6767P' \
  --extra llmdbenchmark_machine_type=fp1.example.com
```

The first slice intentionally runs one model/core/workload per invocation and
supports inference-perf. GuideLLM harness support and matrix fan-out are next.

## Result contract

- `llm-d-benchmark` always emits BR0.2 reports per stage.
- The wrapper copies the report directory into `results/llm` and writes a
  `test-metadata.json` so existing result discovery keeps working.
- The BR0.2 Streamlit page reads the reports directly.
- Prism reads the same reports from the workload PVC.
- The legacy GuideLLM/inference-perf Streamlit pages are transitional and
  remain only for existing results.

## Upstream follow-ups

| Item | Where | Status |
| --- | --- | --- |
| CPU hardware metadata in BR0.2 | `llm-d-benchmark` | PR #2320 open; wrapper normalizer bridges it |
| GuideLLM TPOT fallback | `llm-d-prism` | PR #212 open; wrapper normalizer bridges it |
| Multi-arch inference-perf image | `kubernetes-sigs/inference-perf` | PR #1202 in review |
| Per-core cpuset/NUMA isolation | `llm-d-benchmark` | Gap; needs upstream design |
| GuideLLM version alignment | `llm-d-benchmark` harness image | 0.8.1 vs our 0.9.0; needs alignment |

## References

- [`llm-d-benchmark`](https://github.com/llm-d/llm-d-benchmark)
- [`llm-d-prism`](https://github.com/llm-d/llm-d-prism)
- [Benchmark Report v0.2](https://github.com/llm-d/llm-d-benchmark/tree/main/benchmark-report)
- [CPU scenario](https://github.com/llm-d/llm-d-benchmark/blob/main/config/scenarios/examples/cpu.yaml)
- [inference-perf](https://github.com/kubernetes-sigs/inference-perf)
- [GuideLLM](https://github.com/vllm-project/guidellm)
- [OpenShift security context constraints](https://docs.openshift.com/container-platform/latest/authentication/managing-security-context-constraints.html)
- [Kubernetes CPU manager](https://kubernetes.io/docs/tasks/administer-cluster/cpu-management-policies/)
