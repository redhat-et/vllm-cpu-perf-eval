# vLLM Performance Evaluation Guide - CPU Inferencing

<!-- ## Contributors

| Name |
| --- |
| Maryam Tahhan |
| John Harrigan |
| Mark Kurtz |
| Tyler Michael Smith |
| Anton Ivanov |
| Luigi Mario Zuccarelli |
| Paul Power |

-->

## Introduction

This guide outlines the methodology, tools, and procedures for evaluating the
performance of the vLLM framework (CPU Mode) when running Small Language Models
(SLMs), Tiny Models, and Embedding models. This evaluation is structured into
multiple phases, with each phase incorporating specific models, test scenarios,
and performance goals.

### Primary Goals

The primary goals of this performance evaluation effort are to:

- **Establish Baseline Performance for CPU inferencing in vLLM:** Determine the
  fundamental performance characteristics (latency and throughput) of vLLM's
  CPU inferencing capabilities for various SLMs
- **Identify Optimal Operating Points:** Find the sweet spot between throughput
  and latency for different workload types
- **Characterize Architectural Differences:** Understand performance
  characteristics across different model architectures

### Future Stages

Future stages will incorporate the following goals:

- Establish which models work on CPU
- Establish guidance on coexistence of CPU inference loads and enterprise
  compute/service loads
- Assess the performance impact of using a subset of cores and/or NUMA nodes
- Measure configuration impact of vLLM CPU tuning and quantization parameters

## Performance Evaluation Utility

The chosen Performance Evaluation tool is **GuideLLM** (specifically v0.9.0).
GuideLLM is a platform for evaluating and optimizing the deployment of Large
Language Models (LLMs). By simulating real-world inference workloads, GuideLLM
enables users to assess the performance, resource requirements, and cost
implications of deploying LLMs on various hardware configurations.

GuideLLM serves a dual role: it functions as the **benchmark utility**,
meaning it provides the framework and metrics for measuring performance, and it
also acts as the **load generator**, meaning it simulates the user requests or
workload necessary to test the system under realistic or stress conditions.

### GuideLLM Parameters

<!-- markdownlint-disable MD013 MD060 -->

| Test Type | GuideLLM CLI Parameter Example | GuideLLM Podman Parameter Example |
| --- | --- | --- |
| **concurrent** | `guidellm run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=concurrent,warmup=0.1,streams=1" --override profile.streams 1,2,4,8,16,32 --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_duration,seconds=600"` | `sudo podman run --rm -it --network=host --cpuset-cpus=17-31 -v "/tmp/results:/results:z" -e HF_TOKEN=$HF_TOKEN ghcr.io/vllm-project/guidellm:0.9.0 run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=concurrent,warmup=0.1,streams=1" --override profile.streams 1,2,4,8,16,32 --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_duration,seconds=600"` |
| **sweep** | `guidellm run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=sweep,warmup=30" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=130"` | `sudo podman run --rm -it --network=host --cpuset-cpus=17-31 -v "/tmp/results:/results:z" -e HF_TOKEN=$HF_TOKEN ghcr.io/vllm-project/guidellm:0.9.0 run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=sweep,warmup=30" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=130"` |
| **synchronous** | `guidellm run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=synchronous,warmup=30" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=100"` | `sudo podman run --rm -it --network=host --cpuset-cpus=17-31 -v "/tmp/results:/results:z" -e HF_TOKEN=$HF_TOKEN ghcr.io/vllm-project/guidellm:0.9.0 run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=synchronous,warmup=30" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=100"` |
| **poisson** | `guidellm run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=poisson,warmup=30,rate=32" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=280"` | `sudo podman run --rm -it --network=host --cpuset-cpus=17-31 -v "/tmp/results:/results:z" -e HF_TOKEN=$HF_TOKEN ghcr.io/vllm-project/guidellm:0.9.0 run --backend "kind=openai_http,target=http://localhost:8000" --profile "kind=poisson,warmup=30,rate=32" --data "kind=synthetic_text,prompt_tokens=512,output_tokens=256" --tokenizer "kind=huggingface_auto,model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" --constraint "kind=max_requests,count=280"` |

<!-- markdownlint-enable MD013 -->

#### Parameter Clarifications

**Warmup (`warmup` profile field):**

- Excludes initial requests/time from metrics to allow the system to stabilize
- With `--constraint kind=max_requests`: Value represents number of warmup
  requests (e.g., `warmup=30` = first 30 requests excluded)
- With time-based tests: Use fraction for percentage (e.g., `warmup=0.1` =
  10% of duration)
- Warmup requests are executed but not included in final metrics

**Rampup (`rampup` profile field):**

- Gradually increases request rate over specified seconds to avoid sudden load
  spikes
- Specified in seconds (e.g., `rampup=15.0` = 15 seconds to reach target rate)
- Applicable to: `throughput`, `concurrent`, and `constant` profiles
- Not applicable to: `synchronous` and `poisson` profiles
- Helps identify system behavior during load transitions

> **Note:** GuideLLM does not support embedding endpoints. For embedding model
> testing, use `vllm bench serve` with the `--backend openai-embeddings` flag
> instead.

## Testbed Configuration

<!-- markdownlint-disable MD013 MD060 -->

| Component | Description |
| --- | --- |
| **Device Under Test (DUT)** | Server Platform (e.g. Intel Xeon 6, AMD EPYC 9005) |
| **Load Generator** | Separate node (≥ 16 cores), same network segment as DUT (≥ 10 GbE), running GuideLLM |
| **SUT Boundary** | Model Engine (vLLM inference runtime only, per [IETF profiles](ietf-alignment.md#sut-boundary)) |

<!-- markdownlint-enable MD013 MD060 -->

## Guidellm Simulated Workload Rate Types

GuideLLM supports various mechanisms for driving inference load against the
vLLM server, allowing for comprehensive testing across different traffic
patterns. The following table details the simulated workload rate types, which
define how user requests are submitted during the benchmarking process.

<!-- markdownlint-disable MD013 MD033 MD060 -->

| Type | Description | Primary Purpose / What It Measures |
| --- | --- | --- |
| **Sweep** | Runs synchronous (min), throughput (max) benchmarks, and then runs a series of benchmarks equally spaced between the two rates. The number of benchmarks is set by the rate override (default is 10). | • Full load–latency curve (end-to-end scalability profile)<br>• Determines optimal operating point before saturation |
| **Synchronous** | Runs a single stream of requests one at a time | • Baseline model response latency (no concurrency)<br>• Measures raw end-to-end response time per request<br>• Establishes performance floor before parallel load |
| **Throughput** | Issues all requests concurrently to fully saturate the model/server. Equivalent to a "max load" test | • Maximum throughput capacity of the serving system<br>• Identifies saturation point where latency begins to increase sharply<br>• Useful for sizing instances or cores |
| **Constant** | Sends requests at a fixed, steady rate (RPS), regardless of completion time. | • Stability of serving performance under steady, controlled load<br>• Queueing effects when request arrival exceeds processing rate |
| **Poisson** | Sends requests according to a Poisson process (random intervals, same average rate). Simulates unpredictable real-world traffic | • System responsiveness to bursty or stochastic traffic<br>• Latency jitter and recovery time after spikes |
| **Concurrent** | Runs a fixed number of streams of requests in parallel | • Scalability with concurrency<br>• Measures how latency and throughput scale as more users or parallel sessions connect |

<!-- markdownlint-enable MD013 -->

## Test Suites

Testing is organized into independent test suites, each with specific
goals and test scenarios. Test suites can be run in any order based on
your evaluation needs. For detailed test case specifications, models
under test, and execution instructions, see the README in each test
suite directory.

### 3-Phase Testing Methodology

> **Note:** 3-phase testing is currently **only implemented for concurrent
> load tests**. Embedding uses a **latency sweep** and **operating-point**
> workflow; scalability uses separate sweep tooling.

The **Concurrent Load Test Suite** implements a structured 3-phase testing approach:

1. **Phase 1: Baseline Tests** - Fixed tokens, no caching
   - Establishes reproducible performance baselines
   - Enables cross-architecture comparison
   - Provides pure performance characteristics

2. **Phase 2: Realistic Tests** - Variable tokens, no caching
   - Simulates real-world traffic variability
   - Quantifies impact of token distribution variance
   - Tests performance stability under realistic load

3. **Phase 3: Production Tests** - Realistic datasets, with caching
   - Simulates true production conditions
   - Measures performance with optimizations enabled
   - Validates production configurations

For detailed 3-phase methodology and how it applies to concurrent load
testing, see [Testing Phases](testing-phases.md).

---

### Test Suite 1: Concurrent Load

**Goal:** Measure P95 latency and throughput scaling under concurrent load

- Tests 7 LLM models + 2 embedding models
- Concurrency levels: {1, 2, 4, 8, 16, 32} for LLMs
- Concurrency levels: {4, 8, 16, 32, 64} for embeddings
- Workloads: Chat, RAG, CodeGen, Summarization, Embedding

**📚 See [Concurrent Load Test Suite](../../tests/concurrent-load/concurrent-load.md) for
complete test specifications**

### Test Suite 2: Scalability

**Goal:** Characterize maximum throughput and generate load-latency curves

- Sweep tests for full performance curves
- Synchronous baseline tests
- Poisson tests for bursty traffic
- Focus on max throughput (OTPS/TTPS), TTFT scaling, and KV cache efficiency

**📚 See [Scalability Test Suite](../../tests/scalability/scalability.md) for
complete test specifications**

### Test Suite 3: Resource Contention (Planned)

**Goal:** Test platform stability with resource sharing and noisy neighbors

- Fractional core allocation
- NUMA node isolation
- Co-located workloads
- Multi-tenant scenarios

**📚 See [Resource Contention Test Suite](../../tests/resource-contention/resource-contention.md)
for status and planned tests**

### Test Suite 4: Configuration Tuning (Future)

**Goal:** Measure configuration impact of vLLM CPU tuning and quantization

- KV cache size variations
- Quantization methods (AWQ, GPTQ)
- Thread binding strategies
- Batch size optimization

## Related Documentation

- **[IETF Alignment](ietf-alignment.md)** - Alignment with IETF LLM
  benchmarking drafts (methodology, profiles, terminology)
- **[3-Phase Testing Methodology](testing-phases.md)** - General testing
  approach for all suites
- **[Offline Batch Testing](offline-batch.md)** - Methodology for offline
  batch benchmarking with `vllm bench throughput`
<!-- markdownlint-disable MD013 -->
- **[Kubernetes/OpenShift Integration](https://github.com/redhat-et/vllm-cpu-perf-eval/blob/main/docs/design/kubernetes-integration.md)** - Phased
  plan for native pod-based execution
<!-- markdownlint-enable MD013 -->
- **[Metrics Guide](metrics.md)** - Definitions of all measured metrics
- **[Test Reporting](reporting.md)** - Test report structure and formats
- **[Manual Sweep Testing](manual-sweep.md)** - Detailed manual testing
  procedures
- **[Platform Setup](../platform-setup/x86/intel/deterministic-benchmarking.md)**
  \- System configuration for deterministic testing
- **[Test Execution](../../tests/tests.md)** - Actual test implementations and
  scenarios
- **[Model Selection](../../models/models.md)** - Centralized model
  definitions and rationale

## References

- [IETF: Benchmarking Methodology for LLMs](https://datatracker.ietf.org/doc/draft-gaikwad-llm-benchmarking-methodology/)
- [IETF: Benchmarking Profiles for LLMs](https://datatracker.ietf.org/doc/draft-gaikwad-llm-benchmarking-profiles/)
- [IETF: Benchmarking Terminology for LLMs](https://datatracker.ietf.org/doc/draft-gaikwad-llm-benchmarking-terminology/)
