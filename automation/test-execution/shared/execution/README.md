# llm-d-benchmark execution backend

`llm_d_benchmark.py` is the Phase 1 Kubernetes/OpenShift wrapper around
`llm-d-benchmark`. It generates a CPU cluster-config and workload profile,
invokes `llmdbenchmark standup` / `run` / `teardown`, copies BR0.2 reports into
`results/llm`, and normalizes CPU hardware and GuideLLM TPOT.

## Usage

The backend is selected from `cpueval`:

```bash
./cpueval run \
  --suite concurrent-load \
  --execution-backend llm-d-benchmark \
  --models tiny \
  --cores 8,16 \
  --workloads chat,reasoning \
  --extra llmdbenchmark_dut_node=fp1.example.com \
  --extra llmdbenchmark_harness_node=fp2.example.com \
  --extra llmdbenchmark_repo=/path/to/llm-d-benchmark \
  --extra llmdbenchmark_kubeconfig=~/.kube/config
```

`standup` and the traffic generator are pinned to different nodes. The wrapper
rejects a configuration where both nodes are the same.

## Matrix policies

`llmdbenchmark_standup_policy` controls the DUT lifecycle:

| Policy | Behavior |
| --- | --- |
| `group` (default) | One `standup` per `(model, cores)` group; reuse it for each workload; teardown at the end of the group when requested. |
| `combination` | `standup` and teardown for every model/core/workload combination. |
| `reuse` | Never `standup`; target an existing DUT. |

`llmdbenchmark_reuse_dut=true` is kept as a legacy alias for `reuse`.

Set `llmdbenchmark_teardown=true` to remove each managed DUT after its group or
combination. Teardown is ignored under `reuse`, and still runs if a workload
fails.

## Context scaling

`llmdbenchmark_model_context_length` caps the generated workload to the model
context. Matrix models inherit their `context_length` automatically; custom
models can override it:

```bash
--extra llmdbenchmark_model_context_length=1024
```

This keeps shared/dynamic prompts, per-turn inputs, and outputs within the
context window. Without it, small models can reject every request with a 400
context-window error.

## Prism normalization

By default the wrapper normalizes both the local result copy and the
`/requests/<run>` copy on the workload PVC that Prism reads. It finds the
`role=llm-d-benchmark-data-access` pod and runs the normalizer there.

| Option | Default | Purpose |
| --- | --- | --- |
| `llmdbenchmark_normalize_pvc` | `true` | Normalize the PVC copies for Prism. |
| `llmdbenchmark_kubectl_bin` | `kubectl` | Binary used for `cp`/`exec`. |
| `llmdbenchmark_data_access_pod` | auto-detect | Explicit data-access pod name. |

## Results

Local results are written under:

```text
results/llm/<model>/<workload>-llmd-<timestamp>/<cores>cores/
```

BR0.2 reports are the result contract. The in-repo 📈 BR0.2 page and
`llm-d-prism` both read them.
