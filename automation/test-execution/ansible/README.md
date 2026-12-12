# vLLM Performance Testing - Ansible Automation

Automated testing framework for vLLM embedding and LLM generative models with NUMA-aware CPU optimization.

## Quick Start

### 1. Install Requirements

**On your control machine (where you run Ansible):**

```bash
# From the repository root (recommended)
./cpueval install
```

This installs `ansible-core` (dnf or pip into the cpueval venv), Galaxy
collections from `requirements.yml`, and bash/zsh tab completion. See
[Getting Started](../../../docs/getting-started.md#1-clone-and-install) for
platform notes (RHEL/Fedora/UBI, macOS, Ubuntu).

Verify:

```bash
ansible --version  # Should be 2.14+
./cpueval doctor --no-ping
```

**Ansible Version Compatibility:**
- **Ansible 2.14.x**: Uses `requirements.yml` with pinned versions (containers.podman 1.9.x, ansible.posix 1.4.x-1.5.x)
- **Ansible 2.15+**: Recommended for latest features and security updates

**Installing Required Packages on DUT and Load Generator:**

Option 1: Manual installation:

```bash
# On both DUT and Load Generator hosts
# RHEL/Fedora:
sudo dnf install -y podman python3

# Ubuntu/Debian:
sudo apt update && sudo apt install -y podman python3

# Verify installation
podman --version
python3 --version
```

Option 2: Automated via platform setup:

```bash
# Configure BOTH DUT and Load Generator
ansible-playbook -i inventory/hosts.yml setup-platform.yml

# Configure ONLY DUT
ansible-playbook -i inventory/hosts.yml setup-platform.yml --limit dut

# Configure ONLY Load Generator
ansible-playbook -i inventory/hosts.yml setup-platform.yml --limit load_generator

# Reboot required for kernel parameters to take effect
ansible -i inventory/hosts.yml all -b -m reboot
```

**What this configures:**
- Installs: podman, tuned, kernel-tools, numactl
- Performance optimizations: CPU isolation, NUMA topology, IRQ balancing
- **Targets**: DUT and Load Generator hosts only (NOT your Ansible control machine)

**Important Notes:**
- **Option 2 (setup-platform.yml)**: Automatically installs Podman, Python 3, and all performance tools on **DUT and Load Generator hosts**. On the control machine, run `./cpueval install` for Ansible and the collections from `requirements.yml`.
- **Option 1 (Manual)**: If you prefer minimal setup, manually install Podman/Docker and Python 3 on **DUT and Load Generator hosts** before running test playbooks.
- **Container Images (vLLM and GuideLLM)**: Automatically pulled during test execution. Test playbooks handle this—no manual installation needed.
- **Reboot Required**: After running setup-platform.yml, reboot hosts for kernel parameters to take effect.

**Verify SSH and Network Access:**

Ensure the following before running playbooks:

- **OS**: Ubuntu 22.04+, RHEL 9+, or Fedora 38+
- **SSH Access**: Password-less SSH access from control machine
- **User privileges**: User should have sudo access (or use root directly)
- **Network**: Hosts can reach each other (DUT port 8000 accessible from Load Generator)

```bash
# Verify SSH access from control machine
ssh -i ~/.ssh/your-key.pem ec2-user@your-dut-hostname
ssh -i ~/.ssh/your-key.pem ec2-user@your-loadgen-hostname

# Test sudo access on remote hosts
ssh ec2-user@your-dut-hostname 'sudo whoami'  # Should return 'root'
```

### 2. Configure Inventory

**Option A: Environment Variables (Recommended - No file edits)**

```bash
export DUT_HOSTNAME=your-dut-hostname.compute.amazonaws.com
export LOADGEN_HOSTNAME=your-loadgen-hostname.compute.amazonaws.com
export ANSIBLE_SSH_USER=ec2-user
export ANSIBLE_SSH_KEY=~/.ssh/your-key.pem
export HF_TOKEN=hf_xxxxx  # If using gated models like Llama

# Container images (optional - defaults are provided)
export VLLM_CONTAINER_IMAGE=docker.io/vllm/vllm-openai-cpu:v0.18.0
export GUIDELLM_CONTAINER_IMAGE=ghcr.io/vllm-project/guidellm:v0.8.1

# Health check timeout (optional - default: 600s)
export VLLM_HEALTH_TIMEOUT=600

# Custom entrypoint (optional - only needed for containers without vLLM in default path)
# Example for AMD ZenDNN containers:
export VLLM_CONTAINER_IMAGE=docker.io/amdih/zendnn_zentorch:vllm_v0.18.0_zentorch_v5.2.1_rhel9.5_r5.2.1
export VLLM_CONTAINER_ENTRYPOINT='["vllm", "serve"]'
export VLLM_HEALTH_TIMEOUT=1200  # AMD ZenDNN needs longer startup time
```

The inventory automatically uses these variables with sensible defaults.

**Option B: Edit inventory/hosts.yml directly**

Edit [inventory/hosts.yml](inventory/hosts.yml) - change the IP addresses on **lines 63 and 73**
(see [inventory documentation](inventory/README.md) for details):

```yaml
all:
  vars:
    # Common settings (pre-configured with defaults)
    ansible_user: "{{ lookup('env', 'ANSIBLE_SSH_USER') | default('ec2-user', true) }}"
    # ...

  children:
    # ...

    dut:
      hosts:
        vllm-server:
          ansible_host: "{{ lookup('env', 'DUT_HOSTNAME') | default('192.168.1.10', true) }}"  # ⚠️ Line 63

    load_generator:
      hosts:
        guidellm-client:
          ansible_host: "{{ lookup('env', 'LOADGEN_HOSTNAME') | default('192.168.1.20', true) }}"  # ⚠️ Line 73
```

The file uses Jinja2 templating to read environment variables. If not set, it falls back to the default IPs shown above. Everything else is pre-configured in `inventory/group_vars/`!

### 3. Test Connectivity

```bash
cd automation/test-execution/ansible
ansible -i inventory/hosts.yml all -m ping
```

### 4. Run Your First Test

> **Note:** For production benchmarking or accurate performance measurements, run [Platform Setup](#run-platform-setup-one-time) first (requires reboot). This is optional for quick testing or development but **highly recommended** for reliable results.

```bash
# Set HuggingFace token (if using gated models)
export HF_TOKEN=hf_xxxxx

# Run LLM benchmark with auto-configured cores
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16"

# Results are saved locally at:
# results/llm/meta-llama__Llama-3.2-1B-Instruct/chat-*/benchmarks.json
```

Done! See sections below for advanced usage and additional playbooks.

## Architecture

```text
┌─────────────────┐         ┌──────────────────┐
│  Load Generator │◄───────►│       DUT        │
│                 │  HTTP   │                  │
│  - GuideLLM     │  :8000  │  - vLLM Server   │
│  - vllm bench   │         │  - Containerized │
└─────────────────┘         └──────────────────┘
```

**Two-node architecture:**

- **DUT** (Device Under Test): Runs vLLM server in container
- **Load Generator**: Runs benchmarking tools (GuideLLM, vllm bench serve)

## Available Playbooks

### LLM Testing

| Playbook | Purpose | Usage |
|----------|---------|-------|
| [llm-benchmark.yml](llm-benchmark.yml) | Single LLM test with manual config | `-e "core_config_name=..."` |
| [llm-benchmark-inference-perf.yml](llm-benchmark-inference-perf.yml) | Single inference-perf test with a curated CPU workload | `-e "inference_perf_workload=reasoning" -e "core_config_name=..."` |
| [llm-benchmark-auto.yml](llm-benchmark-auto.yml) | Single LLM test with auto core allocation | `-e "requested_cores=16"` |
| **[llm-benchmark-concurrent-load.yml](llm-benchmark-concurrent-load.yml)** | **3-phase concurrent load testing** | `-e "base_workload=chat" -e "core_sweep_counts=[16,32]"` |
| [llm-core-sweep.yml](llm-core-sweep.yml) | Test multiple core configs | `-e "core_config_names=[...]"` |
| [llm-core-sweep-auto.yml](llm-core-sweep-auto.yml) | Test multiple core counts (auto-allocated) | `-e "requested_cores_list=[8,16,32]"` |
| [embedding-benchmark.yml](embedding-benchmark.yml) | Single embedding test | `-e "test_model=..." -e "scenario=operating_point"` |
| [embedding-core-sweep.yml](embedding-core-sweep.yml) | Embedding core sweep | Multiple configs |

### Platform Setup

| Playbook | Purpose | When |
|----------|---------|------|
| [setup-platform.yml](setup-platform.yml) | Configure DUT/LoadGen for optimal performance | One-time, before testing |
| [collect-logs.yml](collect-logs.yml) | Collect logs from DUT | After tests |
| [health-check.yml](health-check.yml) | Check vLLM server health | Standalone or imported |

## Workload Types

Pre-configured in [inventory/group_vars/all/test-workloads.yml](inventory/group_vars/all/test-workloads.yml):

### Baseline Workloads (Fixed Tokens)

| Workload | ISL:OSL | Use Case | Baseline vLLM Args |
|----------|---------|----------|-----------|
| `chat` | 512:512 | Balanced conversational | `--dtype=bfloat16 --no-enable-prefix-caching` |
| `summarization` | 2048:256 | Prefill-heavy (document summarization) | `--dtype=bfloat16 --no-enable-prefix-caching` |
| `reasoning` | 256:2048 | Decode-heavy (chain-of-thought) | `--dtype=bfloat16 --no-enable-prefix-caching` |
| `batch_generation` | 512:4096 | Sustained bulk decode (data generation) | `--dtype=bfloat16 --no-enable-prefix-caching` |

### Variable Workloads (Realistic Traffic)

| Workload | ISL±σ:OSL±σ (max) | Use Case | Baseline vLLM Args |
|----------|---------|----------|-----------|
| `chat_var` | 512±128:512±128 (1024:1024) | Realistic chat traffic | `--dtype=bfloat16 --no-enable-prefix-caching` |
| `summarization_var` | 1024±256:256±64 (2048:512) | Realistic summarization traffic | `--dtype=bfloat16 --no-enable-prefix-caching` |

**Note:** Baseline mode disables both prefix caching and radix cache for true baseline measurements. Production mode enables caching optimizations.

## 3-Phase Concurrent Load Testing

The recommended testing methodology for CPU inference performance evaluation follows a 3-phase approach:

### Phase 1: Baseline (Fixed Tokens, No Caching)
Establish pure baseline performance without any caching optimizations.
- **Configuration:** `vllm_caching_mode=baseline`
- **Workload:** Fixed token counts (e.g., `chat`, `summarization`, `reasoning`, `batch_generation`)
- **vLLM flags:** `--no-enable-prefix-caching`
- **Concurrency levels:** `[1, 2, 4, 8, 16, 32]`

### Phase 2: Realistic (Variable Tokens, No Caching)
Measure performance under realistic traffic variability.
- **Configuration:** `vllm_caching_mode=baseline`
- **Workload:** Variable token counts (e.g., `chat_var`, `summarization_var`)
- **vLLM flags:** `--no-enable-prefix-caching`
- **Concurrency levels:** `[1, 2, 4, 8, 16, 32]`

### Phase 3: Production (Variable Tokens, With Caching)
Simulate true production conditions with realistic load and optimizations.
- **Configuration:** `vllm_caching_mode=production`
- **Workload:** Variable token counts (e.g., `chat_var`, `summarization_var`)
- **vLLM flags:** Default (caching enabled)
- **Concurrency levels:** `[1, 2, 4, 8, 16, 32]`

### Run All 3 Phases (Recommended)

```bash
export HF_TOKEN=hf_xxxxx

# Full 3-phase concurrent load test with core sweep
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-concurrent-load.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "base_workload=chat" \
  -e "core_sweep_counts=[16,32,64]"
```

This runs:
1. Phase 1: `chat` baseline (fixed tokens, no caching)
2. Phase 2: `chat_var` realistic (variable tokens, no caching)
3. Phase 3: `chat_var` production (variable tokens, with caching)

**Note:** You specify the base workload (e.g., `base_workload=chat`), and the playbook automatically:
- Uses `chat` for Phase 1 (fixed)
- Uses `chat_var` for Phase 2 (adds `_var` suffix)
- Uses `chat_var` for Phase 3 (adds `_var` suffix)

All phases use the same concurrency sweep: `[1, 2, 4, 8, 16, 32]`

### Run Individual Phases

```bash
# Phase 1 only (baseline)
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-concurrent-load.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "base_workload=chat" \
  -e "requested_cores=16" \
  -e "skip_phase_2=true" \
  -e "skip_phase_3=true"

# Phase 3 only (production)
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-concurrent-load.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "base_workload=summarization" \
  -e "core_sweep_counts=[16,32]" \
  -e "skip_phase_1=true" \
  -e "skip_phase_2=true"
```

## Core Sweep Architecture

Core sweeps are orchestrated using a **bash script** that calls a simplified playbook multiple times. This approach works around Ansible's limitation that task files cannot contain playbook-level constructs (hosts:, roles:).

### Components

1. **run-core-sweep.sh** - Main orchestrator
   - Loops over core counts
   - Calls llm-benchmark-auto.yml for each iteration
   - Maintains single test_run_id across all iterations
   - Calls collect-sweep-results.yml at the end

2. **llm-benchmark-auto.yml** - Unified playbook for single and sweep tests
   - Accepts optional test_run_id parameter
   - Auto-generates test_run_id if not provided (single test mode)
   - Uses provided test_run_id when passed in (sweep iteration mode)
   - Results go to `workload-runid/cores_N/` subdirectories in sweep mode

3. **collect-sweep-results.yml** - Results collector
   - Fetches all results from sweep
   - Copies GuideLLM logs for all configurations
   - Extracts per-benchmark timings for all configurations

### Reusable Task Files

**Location:** `playbooks/common/tasks/`

- **`detect-numa-topology.yml`** - Detects NUMA topology on DUT
- **`allocate-cores-from-count.yml`** - Allocates cores from detected topology
- **`setup-hf-token-optional.yml`** - Sets up HuggingFace token
- **`setup-vllm-api-key.yml`** - Sets up vLLM API key

### Helper Scripts

**Location:** `scripts/`

- **`extract_benchmark_timings.py`** - Extracts per-benchmark timing data from benchmarks.json

## Test Metadata Features

All test playbooks now include:

1. **Test Metadata** (`test-metadata.json`)
   - Test run ID
   - Configuration details (cores, CPUs, NUMA, TP)
   - Model and workload info
   - Timestamp
   - Test duration (total and per-benchmark)
   - Configuration type (auto/manual)

2. **GuideLLM Logs** (`guidellm.log`)
   - Full execution logs
   - Automatically copied to results

3. **Per-Benchmark Timings**
   - Individual benchmark durations
   - Warmup/cooldown times
   - Request counts (successful/total)
   - Automatically extracted and added to metadata

## Usage Examples

### Single Test (Auto Mode)

```bash
ansible-playbook llm-benchmark-auto.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e "guidellm_profile=concurrent" \
  -e "guidellm_rate=[1,8,16]"
```

### Core Sweep (Auto Mode) - RECOMMENDED

**Option 1: Via Ansible playbook (maintains consistent interface)**
```bash
ansible-playbook llm-core-sweep-auto.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "workload_type=chat" \
  -e "requested_cores_list=[2,4,8,16]"
```

**Option 2: Direct bash script (simpler for CLI use)**
```bash
./scripts/run-core-sweep.sh \
  TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  chat \
  "2,4,8,16"
```

**With additional parameters:**
```bash
ansible-playbook llm-core-sweep-auto.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "workload_type=chat" \
  -e "requested_cores_list=[8,16,32,64]" \
  -e "guidellm_profile=concurrent" \
  -e "guidellm_rate=[1,8,16]"
```

**With verbosity (shows detailed task execution):**
```bash
# Option 1: Via Ansible playbook
ansible-playbook llm-core-sweep-auto.yml \
  -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \
  -e "workload_type=chat" \
  -e "requested_cores_list=[8,16]" \
  -e "inner_verbosity=-vv"

# Option 2: Via bash script
./scripts/run-core-sweep.sh \
  TinyLlama/TinyLlama-1.1B-Chat-v1.0 \
  chat \
  "8,16" \
  -vv
```

### Run LLM Benchmark

Test with specific core configuration:

```bash
cd automation/test-execution/ansible
export HF_TOKEN=hf_xxxxx

# Manual core config
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=summarization" \
  -e "core_config_name=32cores-single-socket"

# Or auto-configured cores (recommended)
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=32"
```

### Run Embedding Benchmark

```bash
cd automation/test-execution/ansible

ansible-playbook -i inventory/hosts.yml \
  embedding-benchmark.yml \
  -e "test_model=ibm-granite/granite-embedding-278m-multilingual" \
  -e "scenario=operating_point"
```

### Test Multiple Models

```bash
cd automation/test-execution/ansible
export HF_TOKEN=hf_xxxxx

for model in \
  "meta-llama/Llama-3.2-1B-Instruct" \
  "meta-llama/Llama-3.2-3B-Instruct"; do

  ansible-playbook -i inventory/hosts.yml \
    llm-benchmark-auto.yml \
    -e "test_model=$model" \
    -e "workload_type=chat" \
    -e "requested_cores=16"
done
```

## Results Structure

### Single Test Results

```
results/llm/
└── {model_name}/
    └── {workload}-{runid}/
        ├── benchmarks.json      # GuideLLM results
        ├── benchmarks.csv
        ├── benchmarks.html
        ├── guidellm.log         # Execution logs
        ├── test-metadata.json   # Test metadata + timings
        ├── vllm-server.log      # Server logs
        └── system-metrics.log   # System metrics
```

### Core Sweep Results

```
results/llm/
└── {model_name}/
    └── {workload}-{runid}/
        ├── cores_2/
        │   ├── benchmarks.json
        │   ├── benchmarks.csv
        │   ├── benchmarks.html
        │   ├── guidellm.log
        │   ├── test-metadata.json
        │   ├── vllm-server.log
        │   └── system-metrics.log
        ├── cores_4/
        │   └── (same structure)
        ├── cores_8/
        │   └── (same structure)
        └── cores_16/
            └── (same structure)
```

> **Note:** `benchmarks.html` files shown in the directory structures above are not currently generated. HTML output is available in GuideLLM but not enabled in this environment. See [GuideLLM issue #627](https://github.com/vllm-project/guidellm/issues/627). JSON and CSV formats are fully functional.

### Execution Logs

Test execution generates logs in the `logs/` directory at the repository root:

```
logs/
├── playbook-runs/          # Ansible playbook execution logs
│   └── rhaiis-concurrent-load-YYYYMMDD-HHMMSS.log
└── progress/               # Benchmark progress tracking logs
    └── {model}__{workload}-{config}-progress.log
```

- **playbook-runs/**: Full Ansible playbook output from test suite runs (e.g., `run-rhaiis-concurrent-load.sh`)
- **progress/**: Real-time benchmark progress logs showing elapsed time and status updates

These logs are automatically created during test execution and are useful for:
- Debugging test failures
- Monitoring long-running test suites
- Reviewing execution history

> **Note:** The `logs/` directory is gitignored and safe to delete if disk space is needed.

### View Results

After running tests, results are automatically collected to your local machine:

```bash
# LLM results location
ls -la results/llm/

# JSON results for programmatic access
cat results/llm/meta-llama__Llama-3.2-1B-Instruct/chat-*/benchmarks.json

# CSV results for spreadsheet analysis
cat results/llm/meta-llama__Llama-3.2-1B-Instruct/chat-*/benchmarks.csv
```

Results include:
- **benchmarks.json** - Raw JSON data for analysis
- **benchmarks.csv** - CSV format for spreadsheet tools
- **vllm-server.log** - vLLM server logs (collected from DUT)

See [Results Documentation](../../../results/results.md) for more details on result organization and analysis.

## Common Tasks

### Run Platform Setup (One-Time)

```bash
cd automation/test-execution/ansible

# Configure CPU isolation, tuned profile, systemd pinning
ansible-playbook -i inventory/hosts.yml setup-platform.yml

# Reboot required
ansible -i inventory/hosts.yml all -b -m reboot

# Validate after reboot
ansible -i inventory/hosts.yml dut -b -a "tuned-adm active"
```

See [Platform Setup Guide](../../../docs/platform-setup/x86/intel/deterministic-benchmarking.md) for detailed information on platform optimization.

## Advanced Features

### Socket Pinning (NUMA Affinity)

Socket pinning allows you to isolate vLLM server and GuideLLM load generator to different CPU sockets/NUMA nodes, minimizing performance interference.

**Supported Playbooks:**
- ✅ `llm-benchmark-auto.yml`
- ✅ `llm-benchmark-concurrent-load.yml`

**Parameters:**

| Parameter | Description | Example |
|-----------|-------------|---------|
| `vllm_cpu_start` | CPU ID to start vLLM allocation from | `64` (for socket 1) |
| `vllm_numa_node` | NUMA node for vLLM (required for socket pinning) | `1` |
| `guidellm_cpus` | CPU range for load generator | `"0-31"` |
| `guidellm_numa_node` | NUMA node for load generator | `0` |

**Determine Your System's Socket Layout:**

```bash
# Show NUMA topology
lscpu | grep NUMA

# Show cores per NUMA node
numactl --hardware

# Example output:
# node 0 cpus: 0 1 2 ... 31
# node 1 cpus: 64 65 66 ... 95
```

**Example: vLLM on Socket 1, GuideLLM on Socket 0**

Assuming a 2-socket system:
- Socket 0: Cores 0-31 (NUMA node 0)
- Socket 1: Cores 64-95 (NUMA node 1)

```bash
# Single test with socket separation
ansible-playbook llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=32" \
  -e "vllm_cpu_start=64" \
  -e "vllm_numa_node=1" \
  -e "guidellm_cpus=0-31" \
  -e "guidellm_numa_node=0"
```

```bash
# Concurrent load test with socket separation
ansible-playbook llm-benchmark-concurrent-load.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "base_workload=chat" \
  -e "requested_cores=32" \
  -e "vllm_cpu_start=64" \
  -e "vllm_numa_node=1" \
  -e "guidellm_cpus=0-31" \
  -e "guidellm_numa_node=0"
```

**Validation:**

```bash
# Verify vLLM container pinning
podman ps | grep vllm
podman inspect <container-id> | grep -A 2 cpuset
# Expected: "CpusetCpus": "64-95", "CpusetMems": "1"

# Verify GuideLLM container pinning
podman ps | grep guidellm
podman inspect <container-id> | grep -A 2 cpuset
# Expected: "CpusetCpus": "0-31", "CpusetMems": "0"
```

**Use Cases:**
- **Minimize Interference**: Eliminate CPU contention between server and load generator
- **Test Cross-NUMA Performance**: Measure impact of cross-socket memory access
- **Multi-Tenant Systems**: Isolate benchmarks from other workloads

**Notes:**
- Socket pinning requires `vllm_numa_node` to be set
- When pinning to single NUMA node, `tensor_parallel` must equal 1
- The automation validates requested cores fit within specified socket

### Custom Test Naming

Assign custom names to benchmark tests for easier identification and filtering in Streamlit dashboards.

**Usage:**

```bash
# Single test with custom name
ansible-playbook -i inventory/hosts.yml llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e "test_name=baseline-v1"
```

**Result:** Test run ID becomes `20260423-143022-baseline-v1` (timestamp + name)

**Core sweep with custom name:**

```bash
ansible-playbook -i inventory/hosts.yml llm-core-sweep-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores_list=[8,16,32,64]" \
  -e "test_name=perf-optimization-test"
```

All tests in the sweep share the custom name.

**Dashboard filtering:**

When tests have custom names, Streamlit dashboards automatically display a "Custom Test Names" filter, allowing you to:
- Filter results by test name
- Compare specific test runs
- Track iterations (e.g., baseline-v1, baseline-v2, optimized-v1)

**Best practices:**
- `--tag` / `test_name` passed directly to a playbook: keep to **1–30 characters**
  (enforced by `llm-core-sweep-auto.yml` and `llm-benchmark-auto.yml`)
- Suite runner scripts (`run-lm-eval-suite.sh`, `run-concurrent-load-suite.sh`) build
  a composite name from tag + model + core-count; the combined result may be up to
  **100 characters** (enforced inside the runner before passing to the playbook)
- Use alphanumeric characters and hyphens only
- Examples: `baseline-v1`, `cache-enabled`, `production-candidate`, `bug-123-repro`
- Avoid spaces (use hyphens instead)

**Backward compatibility:** Tests without `test_name` work as before (timestamp-only IDs).

### Override GuideLLM Parameters

**Default Configuration (CPU Testing):**
- **Profile:** `concurrent` - Fixed concurrency level testing
- **Concurrency Rates:** `[1, 2, 4, 8, 16, 32]` - CPU-appropriate levels
- **Test Duration:** `600` seconds (10 minutes per concurrency level)
- **Request Timeout:** `600` seconds (matches test duration)
- **Max Concurrency:** `128` (CPU testing limit)

You can customize GuideLLM benchmark parameters in two ways:

**Option 1: Simple flat variables (recommended for quick tests)**

```bash
ansible-playbook -i inventory/hosts.yml llm-benchmark-auto.yml \
  -e "test_model=Qwen/Qwen2.5-3B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e "guidellm_max_seconds=120" \
  -e "guidellm_rate=[1,8,16]"
```

**Option 2: Dictionary syntax (for multiple parameters)**

```bash
ansible-playbook -i inventory/hosts.yml llm-benchmark-auto.yml \
  -e "test_model=Qwen/Qwen2.5-3B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e '{"benchmark_tool": {"guidellm": {"max_seconds": 120, "profile": "throughput", "rate": [32]}}}'
```

**Available flat variables:**
- `guidellm_profile` - Benchmark profile (concurrent, throughput, sweep, synchronous)
- `guidellm_rate` - Concurrency levels for concurrent profile (e.g., `[1,8,16,32]`)
- `guidellm_max_seconds` - Maximum test duration (default: 600)
- `guidellm_max_requests` - Maximum requests to send (default: 1000)
- `guidellm_request_timeout` - Request timeout (default: 600)
- `guidellm_max_concurrency` - Maximum concurrent requests (default: 128)
- `guidellm_warmup` - Warmup percentage (default: 0.1 = 10%)
- `guidellm_cooldown` - Cooldown between tests in seconds (default: 30)
- `guidellm_outputs` - Output formats (default: "html,json,csv")
- `guidellm_container_image` - GuideLLM container image
- `guidellm_use_container` - Use container mode (default: true)
- `guidellm_cpuset_cpus` - CPU allocation for GuideLLM (default: "16-31")
- `guidellm_cpuset_mems` - NUMA node allocation (default: "0")

Defaults are defined in [inventory/group_vars/all/benchmark-tools.yml](inventory/group_vars/all/benchmark-tools.yml).

### Custom Configurations

#### Add Custom Workload

Edit [inventory/group_vars/all/test-workloads.yml](inventory/group_vars/all/test-workloads.yml):

```yaml
test_configs:
  my_custom_workload:
    workload_type: "summarization"
    isl: 2048
    osl: 512
    backend: "openai-completions"
    vllm_args:
      - "--dtype=bfloat16"
      - "--no_enable_prefix_caching"
      - "--my-custom-flag"
    kv_cache_space: "50GiB"
```

#### Add Custom Core Config

Edit [inventory/group_vars/all/hardware-profiles.yml](inventory/group_vars/all/hardware-profiles.yml):

```yaml
core_configs:
  - name: "my-24cores"
    cores: 24
    cpuset_cpus: "0-23"
    cpuset_mems: "0"
    tensor_parallel: 1
```

### Embedding Length Overrides

The embedding benchmark workflow defaults to:

- `embedding_max_model_len=512`
- `embedding_random_input_len=512`

These defaults work for larger embedding models such as IBM Granite embedding models.

Some smaller-context embedding models, for example `sentence-transformers/all-MiniLM-L6-v2`, support lower maximum context lengths and may fail during vLLM startup if the default values are used.

For these models, override the embedding lengths explicitly:

```bash
ansible-playbook -i inventory/hosts.yml embedding-benchmark.yml \
  -e "test_model=sentence-transformers/all-MiniLM-L6-v2" \
  -e "embedding_max_model_len=256" \
  -e "embedding_random_input_len=256"
```

## Platform-Specific Configurations

### Testing vLLM-CPU on AMD Platforms (ZenDNN)

AMD provides optimized vLLM containers with ZenDNN (Zen Deep Neural Network) and ZenTorch acceleration for improved performance on AMD EPYC processors. These containers require a custom entrypoint configuration.

**Why a custom entrypoint is needed:**

The AMD ZenDNN containers package vLLM differently than the standard vLLM containers. Instead of having vLLM in the default PATH, you need to explicitly specify `vllm serve` as the entrypoint. Without this, the container will exit with code 127 ("command not found").

**Configuration:**

Set these environment variables before running your playbooks:

```bash
# AMD ZenDNN optimized vLLM container
export VLLM_CONTAINER_IMAGE=docker.io/amdih/zendnn_zentorch:vllm_v0.18.0_zentorch_v5.2.1_rhel9.5_r5.2.1
export VLLM_CONTAINER_ENTRYPOINT='["vllm", "serve"]'

# AMD ZenDNN containers have longer initialization time
# Increase health check timeout (default: 600s, AMD recommended: 900-1200s)
export VLLM_HEALTH_TIMEOUT=1200
```

**Available AMD ZenDNN Container Versions:**

- `docker.io/amdih/zendnn_zentorch:vllm_v0.18.0_zentorch_v5.2.1_rhel9.5_r5.2.1` (RHEL 9.5)
- `docker.io/amdih/zendnn_zentorch:vllm_v0.18.0_zentorch_v5.2.1_ubuntu22.04_r5.2.1` (Ubuntu 22.04)

Check [AMD Infinity Hub](https://www.amd.com/en/developer/resources/infinity-hub.html) for the latest versions.

**Complete Example - AMD Platform Test:**

```bash
# 1. Configure AMD container
export VLLM_CONTAINER_IMAGE=docker.io/amdih/zendnn_zentorch:vllm_v0.18.0_zentorch_v5.2.1_rhel9.5_r5.2.1
export VLLM_CONTAINER_ENTRYPOINT='["vllm", "serve"]'
export VLLM_HEALTH_TIMEOUT=1200  # AMD ZenDNN needs longer startup time

# 2. Set your infrastructure
export DUT_HOSTNAME=amd-epyc-server.example.com
export LOADGEN_HOSTNAME=loadgen-server.example.com
export HF_TOKEN=hf_xxxxx  # If using gated models

# 3. Run benchmark
cd automation/test-execution/ansible
ansible-playbook llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=64"
```

**What gets optimized:**

- **ZenDNN**: AMD's optimized deep learning library for EPYC processors
- **ZenTorch**: PyTorch integration with ZenDNN for transparent acceleration
- **NUMA-aware execution**: Leverages AMD EPYC multi-die architecture
- **AVX-512 & AVX2**: CPU instruction set optimizations

**NUMA Socket Pinning with AMD ZenDNN:**

AMD ZenDNN containers require special configuration for NUMA pinning. The automation automatically detects AMD ZenDNN containers and applies:

- **CPU Pinning**: Applied via `cpuset_cpus` (e.g., `96-127` for NUMA node 1)
- **Thread Affinity**: `VLLM_CPU_OMP_THREADS_BIND` env var set to match cpuset (required for ZenDNN)
- **Memory Binding**: Skipped (ZenDNN libnuma requires visibility to all NUMA nodes)
- **Memory Affinity**: Achieved naturally via CPU locality

You can use socket pinning parameters normally - the automation handles AMD-specific requirements:

```bash
-e "vllm_cpu_start=96" \
-e "vllm_numa_node=1" \
-e "guidellm_cpus=0-31" \
-e "guidellm_numa_node=0"
```

**Why this configuration:**
- AMD ZenDNN's internal thread affinity requires `VLLM_CPU_OMP_THREADS_BIND` matching the container's CPU set
- Without this env var, vLLM fails with `sched_setaffinity errno 22`
- ZenDNN's libnuma needs to see all NUMA nodes, so `cpuset_mems` is omitted

**Verifying ZenDNN is active:**

Check the vLLM server logs for ZenDNN initialization messages:

```bash
# View logs from the DUT after starting a test
ssh ${DUT_HOSTNAME} "podman logs vllm-server 2>&1 | grep -i zendnn"
```

You should see messages indicating ZenDNN/ZenTorch are loaded.

**Switching back to standard vLLM:**

To use the standard vLLM container, simply unset the environment variables or set them to the default:

```bash
export VLLM_CONTAINER_IMAGE=docker.io/vllm/vllm-openai-cpu:v0.18.0
unset VLLM_CONTAINER_ENTRYPOINT
```

**Technical Details:**

The entrypoint configuration is set in [inventory/group_vars/all/infrastructure.yml](inventory/group_vars/all/infrastructure.yml) and read from the `VLLM_CONTAINER_ENTRYPOINT` environment variable. The framework automatically applies it when starting the container via the [vllm_server role](roles/vllm_server/tasks/start-llm.yml).

## Directory Structure

```text
automation/test-execution/ansible/
├── ansible.cfg                       # Ansible configuration
├── inventory/
│   ├── hosts.yml                    # Main inventory - edit IPs here
│   ├── group_vars/                  # Group variables
│   │   ├── all/                     # Variables for all hosts
│   │   │   ├── benchmark-tools.yml  # GuideLLM, vllm-bench config
│   │   │   ├── credentials.yml      # HuggingFace token setup
│   │   │   ├── endpoints.yml        # Network endpoints
│   │   │   ├── hardware-profiles.yml # Core configurations
│   │   │   ├── infrastructure.yml   # Platform setup config
│   │   │   └── test-workloads.yml   # Workload definitions
│   │   ├── dut/main.yml             # DUT-specific vars
│   │   └── load_generator/main.yml  # Load gen-specific vars
│   └── README.md                    # Inventory documentation
│
├── roles/                           # Reusable roles
│   ├── vllm_server/                 # vLLM server management
│   │   ├── defaults/main.yml        # Default variables
│   │   └── tasks/                   # Tasks
│   │       ├── main.yml
│   │       ├── start-llm.yml
│   │       ├── start-embedding.yml
│   │       └── clean-restart.yml
│   ├── hf_token/                    # HuggingFace token setup
│   │   └── tasks/
│   │       ├── main.yml
│   │       └── setup-optional.yml
│   ├── benchmark_guidellm/          # GuideLLM benchmarks
│   │   ├── defaults/main.yml
│   │   └── tasks/main.yml
│   ├── benchmark_inference_perf/    # inference-perf benchmarks
│   │   └── tasks/main.yml
│   ├── benchmark_embedding/         # Embedding benchmarks
│   │   └── tasks/
│   │       ├── main.yml
│   │       ├── baseline.yml
│   │       └── latency.yml
│   ├── benchmark_vllm_bench/        # vllm-bench base
│   │   └── tasks/main.yml
│   ├── results_collector/           # Log/result collection
│   │   ├── defaults/main.yml        # Default variables
│   │   ├── README.md                # Role documentation
│   │   └── tasks/
│   │       ├── main.yml
│   │       ├── collect-vllm-logs.yml
│   │       └── collect-test-results.yml
│   └── common/                      # Common role
│       └── tasks/                   # Shared task definitions
│           ├── allocate-cores-from-count.yml
│           ├── detect-numa-topology.yml
│           └── setup-vllm-api-key.yml
│
├── llm-benchmark.yml                # LLM playbook (manual config)
├── llm-benchmark-inference-perf.yml # inference-perf LLM playbook
├── llm-benchmark-auto.yml           # LLM playbook (auto-config cores)
├── llm-core-sweep.yml               # LLM sweep (manual configs)
├── llm-core-sweep-auto.yml          # LLM sweep (auto-config cores)
├── embedding-benchmark.yml          # Embedding playbook
├── embedding-core-sweep.yml         # Embedding sweep
├── setup-platform.yml               # Platform setup
├── health-check.yml                 # Health check
├── start-vllm-server.yml            # vLLM starter
│
├── filter_plugins/                  # Custom Jinja2 filters
│   ├── cpu_utils.py                 # CPU topology filters
│   └── test_cpu_utils.py            # Unit tests
│
├── tests/                           # Ansible tests
│
└── README.md                        # This file
```

## Roles

### vllm_server
Manages vLLM server lifecycle:
- Starts vLLM for LLM or embedding workloads
- Handles HuggingFace token setup
- Clean container restarts
- CPU/NUMA pinning

### hf_token
HuggingFace authentication:
- Multiple token sources (env, file, vault, prompt)
- Optional setup (allows public models)

### benchmark_guidellm
GuideLLM benchmark execution:
- Container or host execution
- Configurable workloads
- Result collection

### benchmark_embedding
Embedding model benchmarks:
- Baseline throughput tests
- Latency/concurrency tests
- Uses vllm-bench

### results_collector
Log and result collection:
- Collects vLLM logs from DUT
- Fetches benchmark results from load generator
- Organizes by test run ID

## Troubleshooting

### Connection Issues

```bash
# Test SSH manually
ssh -i ~/.ssh/your-key.pem ec2-user@<DUT_IP>

# Check key permissions
chmod 600 ~/.ssh/your-key.pem

# Verbose Ansible output
ansible -i inventory/hosts.yml all -m ping -vvv
```

### HuggingFace Token

```bash
# Verify token is set
echo $HF_TOKEN

# Test token works
huggingface-cli whoami
```

### vLLM Won't Start

```bash
# Check vLLM logs on DUT
ssh <DUT_IP> "podman logs vllm-server"

# Common issues:
# - Out of memory: Reduce kv_cache_space in inventory
# - Model not found: Check HF_TOKEN
# - Port in use: Check no other vLLM running
```

### Benchmark Timeout

If a benchmark times out waiting for completion:

```bash
# Default timeout = min(max_seconds + 600, 14400)
# - Short tests: max_seconds + 10min buffer
# - Long tests: capped at 4 hours

# Override timeout for very long tests:
ansible-playbook ... -e "guidellm_wait_timeout_seconds=7200"  # 2 hours

# Monitor container in real-time:
ssh <DUT_IP> "sudo podman logs -f <container-name>"

# Check if container is stuck:
ssh <DUT_IP> "sudo podman ps -a"
ssh <DUT_IP> "sudo podman inspect <container-name> --format '{{.State.Status}}'"
```

**Timeout Examples:**
- `max_seconds: 120` → timeout: 720s (12 min)
- `max_seconds: 1800` → timeout: 2400s (40 min)
- `max_seconds: 10800` → timeout: 14400s (4 hours, capped)

## Design Decisions

### Why Bash Orchestration Instead of Pure Ansible?

Ansible has architectural limitations:
- Task files cannot contain playbook-level constructs (`hosts:`, `roles:`, `import_playbook`)
- Loops with `include_role` have limitations around delegation and become privileges
- Bash orchestration provides clearer control flow and is easier to debug

Benefits of the bash approach:
- Each iteration is a complete, independent playbook run
- Easier to parallelize in the future (run multiple core counts concurrently)
- Simpler error handling and recovery
- More flexibility for complex sweep patterns

## Extensibility for Embedding Tests

To extend for embedding tests:
1. Update `embedding-benchmark-auto.yml` to accept optional test_run_id (same pattern as llm-benchmark-auto.yml)
2. Create `scripts/run-embedding-sweep.sh` (similar to run-core-sweep.sh)
3. Update `collect-sweep-results.yml` to handle embedding benchmark format
4. Set `benchmark_type: "embedding"` to route to appropriate benchmark role

## Recent Improvements

1. **Socket Pinning** - Support for pinning vLLM and GuideLLM to separate NUMA nodes/sockets
2. **Localhost Configuration** - Fixed sudo password errors on delegated tasks
3. **Log Collection** - GuideLLM logs now copied to final results
4. **Duration Extraction** - Test duration added to metadata (HH:MM:SS and seconds)
5. **Per-Benchmark Timings** - Detailed timing data for each benchmark iteration
6. **Core Sweep Orchestration** - Bash wrapper for reliable multi-configuration testing

## Key Features

- **Role-based architecture** - Modular, reusable components
- **Group variables** - Environment-specific configuration
- **Custom Jinja2 filters** - Native Python (no shell/awk scripts)
- **Clean restarts** - Fresh vLLM state between tests
- **Secure HF tokens** - Multiple methods (env, file, vault, prompt)
- **Container isolation** - Podman/Docker with CPU/NUMA pinning
- **Platform tuning** - CPU isolation, tuned profiles, systemd pinning
- **Comprehensive testing** - Unit tests for all filters
- **Single inventory** - Just edit IPs and run

## References

- [Inventory Documentation](inventory/README.md) - Detailed inventory guide
- [Results Collector Role](roles/results_collector/README.md) - Log collection documentation
- [vLLM Documentation](https://docs.vllm.ai/)
- [GuideLLM Documentation](https://github.com/neuralmagic/guidellm)
- [Ansible Best Practices](https://docs.ansible.com/projects/ansible/latest/tips_tricks/sample_setup.html)
