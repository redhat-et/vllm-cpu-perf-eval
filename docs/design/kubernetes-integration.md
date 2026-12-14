# Kubernetes and OpenShift Integration

Status: **Proposed** — Phase 1 is not implemented yet. This document defines the
phased plan and records the findings from the initial OpenShift validation
spike.

## Summary

The framework currently runs vLLM and the load generators through Ansible over
SSH, using podman on the DUT and load-generator hosts. Kubernetes and OpenShift
users need a native pod-based path that does not require SSH access to worker
nodes.

This plan adds a Kubernetes execution backend alongside the existing
SSH + podman workflow. Existing workloads, core configurations, metrics, and
result layouts are reused. The host-based path remains the default.

## Goals

- Run the vLLM server as a Kubernetes `Deployment` + `Service`.
- Run **both GuideLLM and inference-perf** as Kubernetes `Job` resources from
  the first release, using one generic load-generator Job renderer.
- Reuse `shared/backends` and `shared/loadgens` for commands and configs.
- Store models and results on persistent volumes.
- Keep credentials in Kubernetes `Secret` objects and out of logs and argv.
- Preserve the existing `results/llm/<model>/<workload>-<run_id>/<core>/`
  layout so the dashboard and result tooling keep working.
- Support OpenShift `restricted-v2` security constraints without requiring
  cluster-admin changes for the default path.

## Non-goals for Phase 1

- An Operator or CRD.
- Multi-cluster scheduling, autoscaling, or queueing.
- GPU scheduling and GPU-specific tuning.
- Replacing the Ansible host workflow.
- Running podman inside Kubernetes pods. The Kubernetes path uses native
  `Deployment` and `Job` resources, not nested podman.
- A hosted service or UI.

## Target architecture

```text
cpueval / Ansible
        |
        +-- execution backend
        |     +-- local podman (existing)
        |     +-- ssh podman (existing, through Ansible)
        |     +-- kubernetes (new)
        |
        +-- shared/backends   -> vLLM image + start command
        +-- shared/loadgens   -> GuideLLM command / inference-perf YAML
        |
        +-- Kubernetes resources
              +-- Deployment + Service   (vLLM server)
              +-- Job                    (GuideLLM or inference-perf)
              +-- ConfigMap / Secret     (loadgen config + credentials)
              +-- PVC                    (models, results)
```

### Responsibilities

| Layer | Responsibility |
| --- | --- |
| `cpueval` / Ansible | Select backend, workloads, core configs, and output directory |
| `shared/backends` | Generate the vLLM start command and image reference |
| `shared/loadgens` | Generate the load-generator command and config files |
| Kubernetes backend | Create/apply resources, wait for readiness, stream logs, collect results |
| Kubernetes cluster | Scheduling, storage, networking, security constraints |

## Reuse existing projects

Before adding Kubernetes orchestration, reuse the projects that already cover
this space:

- **llm-d-benchmark** — end-to-end Kubernetes/OpenShift benchmarking. It
  supports inference-perf, GuideLLM, vLLM benchmark, CPU scenarios, result
  collection, analysis, and teardown. This is the preferred orchestration
  layer: wrap it or contribute the CPU profiles and tests to it.
- **inference-perf Helm chart** — Job, ConfigMap, Secret, metrics, and node
  selection for inference-perf.
- **GuideLLM Kubernetes/Tekton pipeline** — Red Hat's `guidellm-pipeline` and
  the public vLLM + GuideLLM Kubernetes guide.
- **Kubernetes Job primitives** — `activeDeadlineSeconds`,
  `ttlSecondsAfterFinished`, `podFailurePolicy`, and
  `kubectl wait --for=condition=complete`.
- **Kueue / JobSet / Argo / Tekton** — only when queueing or multi-step
  pipelines are required.

The Kubernetes backend should be a thin integration layer that supplies the CPU
workload catalog, result normalization, and dashboard. It should not
reimplement harness lifecycle, result collection, or analysis that
llm-d-benchmark already provides. Phase 1 starts with an evaluation spike: run
the llm-d-benchmark CPU scenario on Flightpath with inference-perf and
GuideLLM. If it fits, wrap it; otherwise reuse its harness pod template and
the inference-perf Helm chart.

## Findings from the initial OpenShift spike

Validated manually in a fresh namespace on an OpenShift 4.21 cluster
(amd64 workers) against a vLLM v0.35.0 CPU server serving
`TinyLlama/TinyLlama-1.1B-Chat-v1.0`.

| Check | Result |
| --- | --- |
| vLLM `v0.35.0` image starts | Pass (`0.35.0+cpu`) |
| vLLM serve, `/v1/models`, `/v1/completions` | Pass |
| vLLM `bench serve` | Pass — 5/5 requests, 0 failures |
| GuideLLM `0.9.0` image and E2E run | Pass — 5/5 requests, 0 errors |
| inference-perf `v0.7.1` image | Pass |
| inference-perf adapter config + parser E2E | Pass — 2/2 requests, 0 failures |

Kubernetes/OpenShift specifics discovered during the spike:

1. **Service environment injection breaks vLLM.** A `Service` named `vllm`
   causes Kubernetes to inject `VLLM_PORT=tcp://...:8000` into the pod. vLLM
   rejects this. Set `enableServiceLinks: false` on the pod spec, or use a
   service name that does not collide with `VLLM_*` variables.
2. **`/dev/shm` is too small by default.** Kubernetes defaults
   `/dev/shm` to 64 MiB; vLLM needs more. Mount a memory-backed `emptyDir`
   at `/dev/shm` (2 GiB is sufficient for CPU smoke tests).
3. **Cache and home directories must be writable.** Under the OpenShift
   `restricted-v2` SCC, writes to `/.cache` fail. Set `HOME` and `HF_HOME` to
   a writable PVC or `emptyDir` path.
4. **The inference-perf image has no `ENTRYPOINT`.** Its CMD is
   `python inference_perf/main.py --config_file config.yml`. Kubernetes must
   set `command: ["inference-perf"]` (or the full Python command) and pass
   `--config_file` as args. The adapter now emits the executable explicitly.
5. **The default `restricted-v2` SCC worked** for the vLLM and inference-perf
   images in a fresh namespace. No `anyuid` binding was required for these
   images, provided the cache/results paths were writable.
6. **CPU pinning is not a pod field.** The host workflow uses
   `--cpuset-cpus` and `--cpuset-mems`. In Kubernetes, use `taskset` inside
   the container (the existing `llm-bench` namespace uses this approach) or
   Guaranteed QoS pods with the static CPU manager and topology manager.
7. **Storage classes available in the test cluster:**
   `ocs-storagecluster-ceph-rbd` (RWO), `ocs-storagecluster-cephfs` (RWX),
   `nfs-storage` (RWX), and `localblock`. RWO is sufficient for a single
   server pod; use RWX or S3 when multiple load-generator pods need shared
   results.
8. **inference-perf image architecture:** the official v0.7.1 image is
   `linux/amd64` only. On arm64 nodes, build a local arm64 image or wait for
   the upstream multi-arch proposal
   ([kubernetes-sigs/inference-perf#1202](https://github.com/kubernetes-sigs/inference-perf/pull/1202)).

### Minimal manifest patterns

These are the minimum patterns the manifest generator must emit; they capture
the failures found during the spike.

```yaml
# vLLM server pod: avoid service-env collisions and give vLLM enough shm.
spec:
  enableServiceLinks: false
  containers:
    - name: vllm
      image: docker.io/vllm/vllm-openai-cpu:v0.35.0
      command: ["vllm", "serve"]
      env:
        - name: HOME
          value: /models
        - name: HF_HOME
          value: /models
      volumeMounts:
        - name: models
          mountPath: /models
        - name: shm
          mountPath: /dev/shm
  volumes:
    - name: models
      persistentVolumeClaim:
        claimName: vllm-models
    - name: shm
      emptyDir:
        medium: Memory
        sizeLimit: 2Gi
```

```yaml
# inference-perf Job: the image has no ENTRYPOINT.
containers:
  - name: inference-perf
    image: quay.io/inference-perf/inference-perf:v0.7.1
    command: ["inference-perf"]
    args: ["--config_file", "/config/inference-perf.yaml"]
    volumeMounts:
      - name: config
        mountPath: /config
        readOnly: true
      - name: results
        mountPath: /results
```

## Load generator support

Both load generators are first-class in the Kubernetes backend. The Job
renderer consumes the existing `LoadGenerator` interface, so adding a future
load generator does not require a new Kubernetes-specific implementation.

| Load generator | Kubernetes resource | Input | Output |
| --- | --- | --- | --- |
| GuideLLM | `Job` | CLI arguments and environment variables | `benchmarks.json` |
| inference-perf | `Job` | YAML `ConfigMap` | `summary_lifecycle_metrics.json` |

Shared pieces:

- the same vLLM `Deployment` + `Service`,
- the same results PVC, using RWX storage or an RWO volume colocated with the
  load-generator Job,
- a separate tokenizer cache for the load generator; the server's model cache
  PVC is `ReadWriteOnce` and is not mounted by the Job by default,
- the same `test-metadata.json` layout,
- the inference-perf dashboard extension from PR #233
  (`inference_perf_data.py` and `pages/9_🚀_Inference_Perf.py`); GuideLLM
  remains on the existing Client Metrics page.

The generic renderer calls methods provided by the Phase 1 load-generator
abstraction in PR #233:

- `get_command()` for CLI arguments,
- `get_env_vars()` for environment variables,
- `get_config_files()` for `ConfigMap` content. The hook is added to
  `automation/test-execution/shared/loadgens/base.py` and implemented by
  `InferencePerfLoadGen` in
  `automation/test-execution/shared/loadgens/inference_perf_loadgen.py`,
- `get_container_image()` for the image,
- `parse_results()` for the normalized metrics.

The upstream inference-perf Helm chart already provides `Job`, `ConfigMap`, and
`Secret` templates that can be reused. The GuideLLM Job uses the same Job
skeleton with CLI arguments instead of a config file.

## CPU isolation

The host workflow keeps vLLM and the load generator on disjoint CPU sets
(`cpuset_cpus` and `cpuset_mems` in the core config). The Kubernetes backend
must preserve that guarantee.

Placement options, in order of preference:

1. **Separate nodes.** Schedule the server and the load-generator Job on
   different nodes with `nodeSelector`, affinity, or pod anti-affinity.
   Different nodes have disjoint CPUs. This is the default for multi-node
   clusters.
2. **Disjoint CPU sets on one node.** Render an explicit affinity wrapper
   (`taskset -c` or a Python `os.sched_setaffinity` + `execvp` wrapper) using
   the server and load-generator CPU sets from the core config. Reject
   manifests where the sets intersect.
3. **Guaranteed QoS + static CPU manager/topology manager.** Requests equal to
   limits give pods exclusive CPUs. Combine this with separate nodes or an
   explicit affinity wrapper for deterministic placement.

The manifest generator must:

- read `server_cpuset` and `loadgen_cpuset` from the core config,
- validate that the sets are disjoint and fail early otherwise,
- render the affinity wrapper or node placement,
- set CPU requests and limits consistently with the core count,
- prefer separate nodes when the cluster has more than one worker.

The vLLM image includes `taskset`; GuideLLM and inference-perf images may not.
Use a small Python affinity wrapper, or add `util-linux` to the load-generator
image. Do not assume `taskset` is present in every image.

Cross-node placement also means the results volume cannot be a single RWO
volume: use RWX (CephFS/NFS), S3/MinIO, or a colocated results reader.

## Phased plan

Phase 1 prerequisites: PR #233 provides the inference-perf adapter, the
`LoadGenerator.get_config_files()` hook, the result parser, and the Streamlit
dashboard page. The Kubernetes backend consumes those; it does not
reimplement them.

### Phase 1: Minimum viable Kubernetes backend

Goal: run a single vLLM server and either a GuideLLM or inference-perf Job in
an existing namespace, using a tiny model for smoke validation. Both load
generators must work before Phase 1 is considered complete.

Deliverables:

- A `kubernetes` execution backend behind a CLI flag or Ansible variable.
- Manifest generation for:
  - namespace (optional, create if missing),
  - vLLM `Deployment` + `Service`,
  - model cache PVC,
  - results PVC,
  - a generic load-generator `Job` for GuideLLM **and** inference-perf,
  - a config `ConfigMap` for inference-perf,
  - optional HF/API key `Secret` references.
- Readiness and completion handling:
  - wait for `/health` before starting the load generator,
  - fail on `Job` timeout, non-zero exit, or missing summary.
- Result collection from the results PVC into the standard local layout.
- CPU placement and isolation: schedule the server and load generator on
  separate nodes, or render disjoint CPU affinity sets on one node.
- Inference-perf dashboard support through the PR #233 page; the acceptance
  check is that a Kubernetes run appears in the Streamlit page.
- Unit tests for manifest generation and command/config assembly.
- A documented smoke test using an ungated model.

Implementation tasks:

1. Add an execution-backend interface with a `kubernetes` implementation.
2. Add manifest builders that consume `BackendConfig` and `LoadGenConfig`.
3. Add a thin `kubectl` / Kubernetes client wrapper for apply, wait, logs, and
   cleanup.
4. Add a generic load-generator Job renderer used by both GuideLLM and
   inference-perf.
5. Add CLI flags such as `--kubeconfig`, `--namespace`, `--context`, and
   `--keep-resources`.
6. Consume the Phase 1 `get_config_files()` hook and inference-perf adapter /
   parser from PR #233, and render the returned YAML into a Kubernetes
   `ConfigMap`.
7. Add a results-collection helper (PVC reader pod or an uploader sidecar).
8. Add a Secret-backed GuideLLM API key path. `GuideLLMLoadGen.get_command()`
   currently embeds `api_key` in `--backend`; the Kubernetes renderer must not
   copy that into Job arguments. Pass the key through a `Secret`/environment
   variable and update the adapter to omit it from generated arguments.
9. Add tests and docs.
10. Add CPU placement tests that reject overlapping server and load-generator
    CPU sets.

Acceptance criteria:

- In a fresh namespace, a GuideLLM run against a tiny vLLM server succeeds.
- In a fresh namespace, an inference-perf run with an adapter-generated config
  succeeds, and the parsed metrics are written to the standard results layout.
- The inference-perf Streamlit page from PR #233 lists the Kubernetes run.
- Server and load-generator CPU sets are disjoint; manifest validation rejects
  an overlapping allocation.
- Both load generators use the same server deployment and results layout, and
  can be selected without changing the server manifests.
- No credentials appear in ConfigMaps, container arguments, pod logs, or
  verbose CLI output.
- Switching back to the host path requires no changes to workload configs.
- Manifest generation is covered by unit tests that do not need a cluster.

### Phase 2: OpenShift and scale-out

Goal: make the backend production-usable on OpenShift and for multi-core,
multi-model sweeps.

Deliverables:

- OpenShift `Route` support for external endpoints.
- Explicit `securityContext`, `fsGroup`, and Pod Security labels.
- S3/MinIO result upload in addition to PVC storage.
- Multi-node scheduling:
  - node selectors, affinity, and tolerations for CPU workers,
  - anti-affinity between the server and load-generator pods,
  - parallel load-generator Jobs for core sweeps.
- CPU and NUMA strategy:
  - `taskset` for explicit cpusets, or
  - Guaranteed QoS with the static CPU manager and topology manager.
- Model distribution options:
  - shared RWX model PVC,
  - pre-populated model volume,
  - download-at-start with a writable cache PVC.
- Dashboard data source for PVC- or S3-backed results.

Acceptance criteria:

- A core sweep runs across the configured core counts on a multi-node cluster.
- Results are identical in layout to the host path and can be opened by the
  dashboard.
- Server and load generator can be placed on separate nodes.
- A documented OpenShift installation path works with the default SCC.

### Phase 3: Packaging and operations

Goal: make the Kubernetes path easy to install and operate.

Deliverables:

- Helm chart or Kustomize base for the manifests.
- Optional Operator/CRD if the project needs declarative test runs.
- CI coverage on `kind`/`minikube` and an OpenShift cluster.
- Upgrade and cleanup procedures.
- Resource sizing guidance for CPU, memory, `/dev/shm`, and storage.

## Proposed repository layout

```text
automation/test-execution/
├── shared/
│   └── execution/
│       ├── base.py            # ExecutionBackend interface
│       ├── podman.py          # Existing host behavior
│       └── kubernetes.py      # New Kubernetes backend
├── k8s/
│   ├── manifests/             # Rendered or template manifests
│   ├── examples/              # Tiny-model smoke example
│   └── README.md
└── ansible/
    └── inventory/             # Optional k8s inventory/vars
```

The exact layout can change during implementation; the key boundary is that
Kubernetes orchestration lives outside the existing podman roles.

## CLI and Ansible UX

Proposed CLI shape:

```bash
cpueval k8s run \
  --kubeconfig ~/.kube/config \
  --namespace vllm-cpu-perf-eval \
  --model TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  --workload reasoning \
  --loadgen inference_perf \
  --cores 16
```

Proposed Ansible shape:

```bash
ansible-playbook llm-benchmark-inference-perf.yml \
  -e execution_backend=kubernetes \
  -e k8s_namespace=vllm-cpu-perf-eval \
  -e kubeconfig=~/.kube/config
```

Either entry point should generate the same manifests and results.

## Resource model

| Resource | Purpose | Phase 1 default |
| --- | --- | --- |
| `Deployment` | vLLM server | 1 replica, `Recreate` |
| `Service` | Cluster-internal endpoint | `vllm:8000` + `enableServiceLinks: false` |
| `Job` | Load generator | `backoffLimit: 0`, `restartPolicy: Never` |
| `ConfigMap` | inference-perf YAML | One entry per run |
| `Secret` | HF token / API key | Referenced by env, never in argv |
| PVC (models) | HF cache/model storage | 10–100 GiB, RWO; server only |
| PVC (results) | Metrics/logs | 1–10 GiB, RWX for cross-node, or RWO with a colocated reader |
| `emptyDir` (memory) | `/dev/shm` | 2 GiB |
| CPU placement | Server/loadgen isolation | Separate nodes, or disjoint `taskset`/affinity sets |

The model PVC is `ReadWriteOnce`. Do not mount it into the load-generator Job
unless the Job is colocated on the server node or the volume is RWX. The load
generator uses its own tokenizer cache (an `emptyDir` or a separate RWO/RWX
volume). For cross-node CPU isolation, results need RWX storage or S3.

## Security checklist

- Do not put `HF_TOKEN` or `vllm_api_key` in ConfigMaps, container arguments,
  or logs.
- Mount credentials from a `Secret` through `secretKeyRef`.
- For GuideLLM, do not copy `api_key` from `--backend` into Job arguments.
  Pass it through a `Secret`/environment variable and update
  `GuideLLMLoadGen` to omit it from generated arguments.
- Use `no_log` for Ansible tasks that handle generated config content.
- Set `enableServiceLinks: false` to avoid service-variable collisions.
- Set `securityContext` (`allowPrivilegeEscalation: false`,
  `capabilities.drop: ["ALL"]`) and use the default `restricted-v2` SCC where
  possible.
- Set `fsGroup` on PVC-backed pods when the image runs as a non-root UID.
- Fail fast when a Job times out; do not accept zero-valued metrics.

## Validation plan

1. **Unit tests:** manifest generation, command/config assembly, and secret
   redaction. No cluster required.
2. **`kind`/`minikube` smoke:** deploy a tiny model and run GuideLLM and
   inference-perf Jobs.
3. **OpenShift E2E:** run the same smoke test with the default SCC and with a
   `Route`.
4. **Regression:** compare Kubernetes results against the host path for the
   same model, workload, and core count.
5. **Security:** grep logs and rendered manifests for credentials; verify
   container arguments do not contain secrets.
6. **Cleanup:** verify namespace deletion removes all resources, or that
   `--keep-resources` leaves the expected objects.

## Open questions

- Should the primary UX be `cpueval k8s run` or an Ansible variable? The
  recommendation is the CLI, with Ansible as a compatibility wrapper.
- Should results default to a PVC or S3? PVC is simpler for a single cluster;
  S3 is better for CI and multi-cluster use.
- Should CPU pinning use `taskset` or rely on the static CPU manager and
  topology manager? `taskset` is portable and matches the existing workloads;
  the CPU manager path needs node-level kubelet configuration.
- How should models be distributed? A shared RWX PVC or a pre-populated model
  volume is more reproducible than download-at-start.
- Do multiple load-generator pods need a shared RWX results volume, or can
  each Job upload to S3?

## References

- [OpenShift security context constraints](https://docs.openshift.com/container-platform/latest/authentication/managing-security-context-constraints.html)
- [Kubernetes Pod security standards](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
- [Kubernetes CPU manager](https://kubernetes.io/docs/tasks/administer-cluster/cpu-management-policies/)
- [vLLM environment variables](https://docs.vllm.ai/en/latest/configuration/env_vars.html)
- [inference-perf configuration](https://github.com/kubernetes-sigs/inference-perf/blob/v0.7.1/docs/config.md)
- Existing cluster pattern in the `llm-bench` namespace (`Deployment` +
  `Service` + `PVC` + `taskset`).
