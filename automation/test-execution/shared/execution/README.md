# Kubernetes execution backend

> **Status: validation spike.** This runner is not the final Kubernetes
> orchestration layer. It exists to validate the native Job path and the
> `shared.loadgens` adapters. Do not extend it with new orchestration features
> before evaluating the existing projects below.

## Reuse before extending

The Kubernetes ecosystem already has most of this orchestration. Prefer these
over adding features to this runner:

- **llm-d-benchmark** — end-to-end benchmarking workflow for llm-d/Kubernetes.
  It already supports inference-perf, GuideLLM, vLLM benchmark, CPU scenarios,
  OpenShift, result collection, analysis, and teardown. Evaluate it first.
- **inference-perf Helm chart** (`kubernetes-sigs/inference-perf/deploy/inference-perf`)
  — Job, ConfigMap, Secret, metrics, and node selection for inference-perf.
- **GuideLLM Kubernetes pipeline** — Red Hat's `guidellm-pipeline` (Tekton) and
  the public "deploy and benchmark vLLM with GuideLLM on Kubernetes" guide.
- **Kubernetes Job primitives** — `activeDeadlineSeconds`,
  `ttlSecondsAfterFinished`, `podFailurePolicy`, `restartPolicy: Never`,
  `kubectl wait --for=condition=complete`, and `ttlSecondsAfterFinished`
  instead of a custom polling loop.
- **Kueue / JobSet / Argo Workflows / Tekton** — only if queueing or
  multi-step pipelines are needed.

The value this repository adds is the CPU-specific workload catalog, result
normalization, and dashboard. Those should be contributed to or layered on top
of the existing orchestration, not reimplemented here.

Phase 1 native Kubernetes runner for the load generators. It uses the existing
`shared.loadgens` adapters for the command, environment, config files, image,
and result parsing, then creates a Kubernetes `Job` and any required
`ConfigMap` resources.

The runner schedules the load-generator pod on a **different node** from the
vLLM server using pod anti-affinity against `app=vllm`. On a multi-node
cluster this keeps the server and traffic-generator CPUs disjoint.

## Prerequisites

- `kubectl` configured for the target cluster.
- A namespace containing:
  - a reachable vLLM service,
  - a results PVC mounted at `/results`.
- The load-generator image available to the cluster.

## Usage

Run from `automation/test-execution`:

```bash
python3 -m shared.execution.kubernetes \
  --kubeconfig ~/.kube/config \
  --namespace vllm-cpu-perf-eval \
  --loadgen inference_perf \
  --target-url http://vllm:8000 \
  --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  --workload reasoning \
  --results-pvc inference-perf-results \
  --max-requests 10 \
  --timeout 600
```

GuideLLM uses the same runner with a different adapter:

```bash
python3 -m shared.execution.kubernetes \
  --kubeconfig ~/.kube/config \
  --namespace vllm-cpu-perf-eval \
  --loadgen guidellm \
  --target-url http://vllm:8000 \
  --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  --workload chat \
  --results-pvc inference-perf-results \
  --max-requests 5 \
  --extra-args '{"profile":"synchronous","warmup":0,"cooldown":0,"isl":128,"osl":32}' \
  --timeout 600
```

Useful flags:

- `--keep` leaves the completed Job and pod for inspection.
- `--read-results` deletes the Job, then starts a small reader pod that prints
  `summary_lifecycle_metrics.json`, `benchmarks.json`, and
  `test-metadata.json` from the results PVC.
- `--fs-group` sets the pod `fsGroup` for OpenShift random-UID namespaces.
- `--cpu` / `--memory` set the load-generator resource requests and limits.

The Job writes results under `/results/<run-id>/` and a shared
`test-metadata.json` next to them. The Streamlit dashboard reads both
inference-perf summaries and GuideLLM `benchmarks.json`.
