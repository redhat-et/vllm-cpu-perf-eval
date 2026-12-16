# Kubernetes and OpenShift Benchmarking

Status: **Phase 1, migration branch** — the Kubernetes/OpenShift execution path
is a thin wrapper around [`llm-d-benchmark`](https://github.com/llm-d/llm-d-benchmark).
The host Ansible + podman workflow remains the default.

The Phase 1 code lives on `migration/llm-d-benchmark-v2` and is not merged into
`main` yet. This page documents the implemented workflow and the Flightpath
validation so users can evaluate it early.

## Why a wrapper

`llm-d-benchmark` already provides the Kubernetes lifecycle we need:

- CPU scenario rendering,
- model download and PVC storage,
- standalone vLLM deployment,
- harness pods for inference-perf and GuideLLM,
- result collection, analysis, and teardown,
- BR0.2 benchmark reports and the Prism dashboard.

This repository adds the CPU workload catalog, a backend selector, BR0.2
normalization, and the Streamlit views. It does not implement a second
Kubernetes orchestrator.

```text
cpueval / Ansible
  -> execution backend selector
       -> legacy: Ansible + podman over SSH (default)
       -> llm-d-benchmark: Kubernetes/OpenShift wrapper
            -> CPU cluster-config + workload profile
            -> llmdbenchmark standup / run / teardown
            -> BR0.2 reports
                 -> normalize CPU hardware + GuideLLM TPOT
                 -> results/llm -> Streamlit
                 -> workload PVC -> llm-d-prism
```

## Prerequisites

- A Kubernetes or OpenShift cluster with:
  - at least two schedulable nodes (DUT and traffic generator must not share a
    node),
  - an RWX storage class for the model and workload PVCs (CephFS or NFS),
  - enough CPU and memory for the selected model.
- A clone of `llm-d-benchmark`; the wrapper invokes its `llmdbenchmark` CLI.
- `kubectl` (or `oc`) for PVC result normalization.
- A Hugging Face token for gated models.

On OpenShift, the validated path used an `anyuid` service account:

```bash
NS=llmdbench-cpu-eval
oc new-project "$NS"  # or kubectl create namespace "$NS"
oc -n "$NS" create serviceaccount anyuid-sa
oc adm policy add-scc-to-user anyuid -z anyuid-sa -n "$NS"
```

The wrapper passes that service account to the harness and data-access pods.

## Quick start

Run the concurrent-load suite through the wrapper:

```bash
./cpueval run \
  --suite concurrent-load \
  --execution-backend llm-d-benchmark \
  --models tiny \
  --cores 8 \
  --workloads chat,reasoning \
  --extra llmdbenchmark_dut_node=fp1.example.com \
  --extra llmdbenchmark_harness_node=fp2.example.com \
  --extra llmdbenchmark_repo=/path/to/llm-d-benchmark \
  --extra llmdbenchmark_kubeconfig=~/.kube/config \
  --extra 'llmdbenchmark_hardware=Intel(R) Xeon(R) 6767P' \
  --extra llmdbenchmark_machine_type=fp1.example.com \
  --extra llmdbenchmark_storage_class=nfs-rwx \
  --extra llmdbenchmark_service_account=anyuid-sa \
  --extra llmdbenchmark_standup_policy=group \
  --extra llmdbenchmark_teardown=true
```

`llmdbenchmark_storage_class` is applied to both the model and workload PVCs;
replace `nfs-rwx` with an RWX storage class available on your cluster (the
default `ocs-storagecluster-cephfs` is OpenShift-specific). The wrapper passes
`llmdbenchmark_service_account` to the harness and data-access pods: use the
OpenShift `anyuid-sa` from Prerequisites, or an existing service account in
the namespace on Kubernetes.

To benchmark an existing DUT instead of deploying a new one:

```bash
./cpueval run \
  --suite concurrent-load \
  --execution-backend llm-d-benchmark \
  --models facebook/opt-125m \
  --cores 16 \
  --workloads chat,reasoning,summarization \
  --extra llmdbenchmark_dut_node=fp1.example.com \
  --extra llmdbenchmark_harness_node=fp2.example.com \
  --extra llmdbenchmark_standup_policy=reuse \
  --extra llmdbenchmark_model_context_length=1024 \
  --extra llmdbenchmark_repo=/path/to/llm-d-benchmark \
  --extra llmdbenchmark_kubeconfig=~/.kube/config
```

`--models all` expands the concurrent-load model matrix and skips
`gpt-oss-20b`, matching the legacy suite. Gated models need `HF_TOKEN` or a
Kubernetes secret.

## Standup policy

`llmdbenchmark_standup_policy` controls the DUT lifecycle:

| Policy | Behavior |
| --- | --- |
| `group` (default) | One `standup` per `(model, cores)` group; reuse the DUT for every workload; teardown at the end of the group when requested. |
| `combination` | `standup` and teardown for every model/core/workload combination. |
| `reuse` | Never `standup`; target an existing DUT. |

`llmdbenchmark_reuse_dut=true` is a legacy alias for `reuse`. Teardown is
ignored under `reuse`, and still runs if a workload fails.

Example dry-run counts for two workloads:

| Policy | standup | runs | teardown |
| --- | ---: | ---: | ---: |
| `group` | 1 | 2 | 1 |
| `combination` | 2 | 2 | 2 |
| `reuse` | 0 | 2 | 0 |

### Matrix failures and cleanup

Teardown runs only for wrapper invocations that carry `--teardown`:

- `group` (default): only the **last workload** of each `(model, cores)`
  group.
- `combination`: every model/core/workload combination.
- `reuse`: never — teardown is ignored.

Within one invocation the wrapper still runs teardown after a failed workload
when that invocation requested it. The gap is between invocations: with
`group` policy, a failure **before the group's last workload** stops the
matrix before the teardown leg runs:

- `continue_on_error=false` (default): `cpueval` stops at the first failed
  combination. The failed group's teardown leg never runs, so its DUT stays
  on the cluster, and later `(model, cores)` groups are not started.
- `--continue-on-error`: remaining combinations still run, so each group's
  last workload tears its DUT down. The trade-off: a failure no longer stops
  the matrix, so check the per-combination exit codes instead of the final
  exit code.

If a DUT is left behind, remove it by one of:

1. Re-running the teardown command the wrapper printed (every command is
   echoed with a `+` prefix), for example:

   ```bash
   llmdbenchmark --spec examples/cpu --workspace <workspace> teardown \
     -p <namespace> -t standalone --cluster-config <cluster-config.yaml> \
     -m <model>
   ```

2. Re-running the matrix with
   `--extra llmdbenchmark_standup_policy=combination`, which tears down each
   combination's DUT after its run.
3. Deleting the standalone deployment and its PVCs directly with
   `kubectl`/`oc` in the benchmark namespace.

## Context scaling

Small CPU models reject requests that exceed their context window. The wrapper
scales inference-perf and GuideLLM prompts/outputs to the model context:

- matrix models inherit `context_length` from
  `models/llm-models/model-matrix.yaml`,
- custom models can set `llmdbenchmark_model_context_length`, for example
  `1024` for `facebook/opt-125m`.

Without this, a chat profile can exceed a 1024-token model and every request
fails with an HTTP 400 context-window error.

## DUT memory and vLLM

The default CPU DUT requests 32 GiB and uses a vLLM memory fraction of `0.7`:

```bash
--extra llmdbenchmark_dut_memory=32Gi
--extra llmdbenchmark_vllm_gpu_memory_utilization=0.7
# optional:
--extra llmdbenchmark_vllm_max_num_seqs=64
```

The 0.7 fraction leaves room for the model and runtime. Without it, vLLM can
reserve more KV cache than the pod has available and crash-loop during
standup. Increase the DUT memory or lower the fraction for larger models.

## PVC and Prism normalization

The report generator can miss CPU hardware metadata and GuideLLM TPOT. The
wrapper normalizes both the local result copy and the
`/requests/<run>` copy that Prism reads.

It finds the `role=llm-d-benchmark-data-access` pod and runs the normalizer
inside it. Controls:

| Extra var | Default | Purpose |
| --- | --- | --- |
| `llmdbenchmark_normalize_pvc` | `true` | Normalize the PVC copies. |
| `llmdbenchmark_kubectl_bin` | `kubectl` | Binary for `cp`/`exec`. |
| `llmdbenchmark_data_access_pod` | auto-detect | Explicit pod name. Auto-detect prefers the `role=llm-d-benchmark-data-access` label and falls back to a name match; set it explicitly when multiple data-access pods exist in the namespace. |

Disable with `--extra llmdbenchmark_normalize_pvc=false` if Prism is not used.

## Results and dashboards

Results are copied into the existing layout:

```text
results/llm/<model>/<workload>-llmd-<timestamp>/<cores>cores/
```

BR0.2 reports are the result contract:

- **Streamlit** — the 📈 BR0.2 Benchmark Reports page reads the reports.
- **Prism** — reads the same reports from the workload PVC. The wrapper's
  normalization makes hardware and TPOT visible there.

The GuideLLM Streamlit page remains for existing results and is transitional;
inference-perf results are read through the BR0.2 page and Prism. The
inference-perf Streamlit page and its loader were removed.

## Flightpath validation

Validated on OpenShift 4.21, amd64, vLLM CPU v0.35.0, DUT on `fp1`, harness on
`fp2`:

| Case | Result |
| --- | --- |
| inference-perf, `opt-125m`, chat/reasoning/summarization (reuse) | 5/5 requests each; TPOT 74.6 / 82.3 / 90.1 ms |
| GuideLLM, `opt-125m`, chat/reasoning/summarization (reuse) | 5/5 each; TPOT 182.6 / 151.5 / 174.9 ms |
| inference-perf, `TinyLlama`, chat/reasoning (managed group) | 5/5 each; one standup, one teardown; TPOT 245 / 270 ms |
| GuideLLM, `TinyLlama`, chat (managed group) | 3/3; one standup, one teardown; TPOT 306 ms |
| Prism parser | `Intel(R) Xeon(R) 6767P`, TPOT present, no warnings |

The managed runs used 8 CPU cores and 32 GiB, with the 0.7 vLLM memory
fraction.

## Current limitations

- Phase 1 only: the concurrent-load suite. Matrix runs are supported:
  `cpueval` expands the model/core/workload matrix and invokes the wrapper
  once per combination, honoring the [standup policy](#standup-policy). Each
  wrapper subprocess still runs exactly one model/core/workload combination.
  Phase 2/3 workload variants are rejected; use `--workloads` to select
  phase 1 workloads.
- Per-core cpuset/NUMA isolation is not explicit in `llm-d-benchmark`. The
  wrapper enforces **separate nodes** and rejects a shared DUT/harness node.
- The `llm-d-benchmark` harness image currently ships GuideLLM 0.8.1; this
  repository pins 0.9.0. Align the harness image before relying on version-
  specific metrics.
- The official inference-perf v0.7.1 image is amd64-only. Upstream multi-arch
  publishing merged in
  [kubernetes-sigs/inference-perf#1202](https://github.com/kubernetes-sigs/inference-perf/pull/1202);
  new builds publish amd64/arm64 manifests. Use an amd64 cluster or a locally
  built arm64 image until a new tag is published.
- Gated models require a Hugging Face token/secret.
- The default host workflow remains the stable path until the migration branch
  is merged.

## Related

- [Kubernetes/OpenShift integration design](https://github.com/redhat-et/vllm-cpu-perf-eval/blob/main/docs/design/kubernetes-integration.md)
- [Wrapper README](https://github.com/redhat-et/vllm-cpu-perf-eval/blob/migration/llm-d-benchmark-v2/automation/test-execution/shared/execution/README.md)
- [concurrent-load suite](../tests/concurrent-load/concurrent-load.md)
- [Dashboards](dashboards-quickstart.md)
- [`llm-d-benchmark` CPU scenario](https://github.com/llm-d/llm-d-benchmark/blob/main/config/scenarios/examples/cpu.yaml)
