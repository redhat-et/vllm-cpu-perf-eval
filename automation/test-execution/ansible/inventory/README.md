# Ansible Inventory Configuration

This directory contains the Ansible inventory configuration for vLLM CPU performance testing.

## Structure

```
inventory/
├── hosts.yml                    # Host definitions and SSH configuration
├── group_vars/                  # Configuration organized by logical groups
│   ├── all/                     # Variables applied to all hosts
│   │   ├── infrastructure.yml   # Platform setup, container runtime, health check
│   │   ├── endpoints.yml        # vLLM server and endpoint mode configuration
│   │   ├── benchmark-tools.yml  # GuideLLM and vllm_bench settings
│   │   ├── credentials.yml      # HuggingFace token setup
│   │   ├── test-workloads.yml   # Test configurations (embedding, chat, etc.)
│   │   └── hardware-profiles.yml # CPU/NUMA allocation templates
│   ├── dut/                     # DUT-specific overrides
│   │   └── main.yml
│   └── load_generator/          # Load generator-specific overrides
│       └── main.yml
└── examples/                    # Example configurations (coming soon)
```

## Quick Start

### 1. Configure Hosts

**Option A: Environment Variables (Recommended - No file edits)**

```bash
# Host connectivity
export DUT_HOSTNAME=192.168.1.100
export LOADGEN_HOSTNAME=192.168.1.200
export ANSIBLE_SSH_USER=ec2-user
export ANSIBLE_SSH_KEY=~/.ssh/my-key.pem

# Credentials
export HF_TOKEN=hf_xxxxx  # If using gated models

# Optional: Use external vLLM endpoint instead of managed container
export VLLM_ENDPOINT_MODE=external
export VLLM_ENDPOINT_URL=http://my-vllm-instance.example.com:8000
export VLLM_API_KEY_ENABLED=true  # If endpoint requires authentication
export VLLM_API_KEY=your-api-key
```

The inventory file automatically uses these environment variables with sensible defaults if not set.

**Option B: Edit hosts.yml directly**

Edit `hosts.yml` to set your DUT and load generator connection details:

```yaml
all:
  children:
    dut:
      hosts:
        vllm-server:
          ansible_host: 192.168.1.100        # ⚠️ Change to your DUT IP

    load_generator:
      hosts:
        guidellm-client:
          ansible_host: 192.168.1.200        # ⚠️ Change to your load gen IP
```

Common settings like `ansible_user` and `ansible_ssh_private_key_file` are configured in the `all.vars` section.

### 2. Configure Settings (Optional)

Most settings have sensible defaults, but you can customize them in `group_vars/all/`:

**Common Customizations:**

```yaml
# group_vars/all/benchmark-tools.yml
benchmark_tool:
  guidellm:
    use_container: true              # Set false to run guidellm from PATH
    max_requests: 500                # Adjust for your testing needs

  vllm_bench:
    use_container: true              # Set false to run vllm bench from PATH
    num_prompts: 250                 # 250=quick, 500=balanced, 1000=production

# group_vars/all/endpoints.yml
vllm_endpoint:
  mode: "managed"                    # Or "external" for cloud/k8s endpoints
  external:
    url: "http://my-vllm.example.com:8000"  # Used when mode=external
```

### 3. Set Credentials (If Using Gated Models)

```bash
# For meta-llama models
export HF_TOKEN=hf_xxxxx

# For public models (OPT, Qwen, Granite), no token needed
```

### 4. Test Configuration

```bash
# Verify inventory loads correctly
ansible-inventory -i inventory/hosts.yml --list | head -50

# Test connectivity
ansible -i inventory/hosts.yml all -m ping
```

## Configuration Files Reference

### hosts.yml

**Purpose:** Host definitions and SSH connectivity
**Contains:** ansible_host, ansible_user, SSH keys, bench_config
**When to edit:** When adding/changing test machines

### group_vars/all/infrastructure.yml

**Purpose:** System-level infrastructure settings
**Contains:**
- Platform setup (NUMA balancing, THP, preemption)
- Container runtime (Podman settings, security options)
- Health check timeouts

**When to edit:** When tuning system-level performance or container behavior

### group_vars/all/endpoints.yml

**Purpose:** vLLM server and endpoint configuration
**Contains:**
- vLLM server settings (host, port, container name)
- Endpoint mode (managed vs external)
- External endpoint configuration (URL, API key)

**When to edit:** When testing against external/cloud vLLM deployments

### group_vars/all/benchmark-tools.yml

**Purpose:** Benchmark tool configuration
**Contains:**
- GuideLLM settings (profile, concurrency, duration, execution mode)
- vllm_bench settings (num_prompts, execution mode)

**When to edit:** When adjusting benchmark parameters or switching container/host modes

### group_vars/all/credentials.yml

**Purpose:** Authentication credentials
**Contains:**
- HuggingFace token configuration (source, env var name)

**Security:** Consider adding this to `.gitignore` if storing secrets
**When to edit:** When changing credential sources (env → file → vault)

### group_vars/all/test-workloads.yml

**Purpose:** Predefined test workload configurations
**Contains:**
- Embedding workload (512:1 tokens)
- LLM workloads (chat, summarization, code, RAG)
- Backend types and vLLM arguments

**When to edit:** When adding new workload types or adjusting token lengths

### group_vars/all/hardware-profiles.yml

**Purpose:** CPU/NUMA allocation templates
**Contains:**
- Core configurations (8c, 16c, 32c, 64c, 96c, 128c)
- Tensor parallelism settings
- OMP thread configuration

**When to edit:** When testing new hardware or core count configurations

## Common Scenarios

### Scenario 1: Local Development (Mac with Podman)

```yaml
# hosts.yml
load_generator:
  hosts:
    my-loadgen:
      ansible_host: localhost
      ansible_connection: local

# group_vars/all/benchmark-tools.yml (use ARM container)
benchmark_tool:
  vllm_bench:
    container_image: "quay.io/mtahhan/vllm:arm-base-cpu"
```

### Scenario 2: Testing Public Models (No HF Token)

```yaml
# No configuration needed! Just run tests with public models:
# - facebook/opt-125m
# - Qwen/Qwen3-0.6B
# - ibm-granite/granite-3.2-2b-instruct
```

The framework will automatically skip token setup for these models.

### Scenario 3: External vLLM Endpoint (AWS/K8s)

**Option A: Environment Variables (Recommended)**

```bash
# Load generator connection (required - GuideLLM runs here)
export LOADGEN_HOSTNAME=192.168.1.200  # or your load generator hostname/IP
export ANSIBLE_SSH_USER=ec2-user
export ANSIBLE_SSH_KEY=~/.ssh/my-key.pem

# External vLLM endpoint (replaces DUT configuration)
export VLLM_ENDPOINT_MODE=external
export VLLM_ENDPOINT_URL=http://my-vllm-lb.example.com:8000

# Optional: If endpoint requires API key authentication
export VLLM_API_KEY_ENABLED=true
export VLLM_API_KEY=your-api-key

# Optional: HuggingFace token (if needed)
export HF_TOKEN=hf_xxxxx
```

**Note:** In external mode, you only need load generator access. DUT connection is not required since vLLM is already running externally.

Then run tests **without specifying `test_model`** - it will be auto-detected from the endpoint:

```bash
ansible-playbook -i inventory/hosts.yml llm-benchmark-concurrent-load.yml \
  -e "base_workload=chat" \
  -e "requested_cores=16"
```

**Option B: Edit Configuration File**

```yaml
# group_vars/all/endpoints.yml
vllm_endpoint:
  mode: "external"
  external:
    url: "http://my-vllm-lb.example.com:8000"
    api_key:
      enabled: true
      source: "env"
      env_var: "VLLM_API_KEY"
```

Then run tests normally - playbooks will skip vLLM container management and connect to your external endpoint.

### Scenario 4: Host-Based Execution (No Containers)

**Option A: Command-line Flags (Recommended)**

```bash
cd automation/test-execution/ansible

ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e "guidellm_use_container=false"
```

**Option B: Edit Configuration File**

```yaml
# group_vars/all/benchmark-tools.yml
benchmark_tool:
  guidellm:
    use_container: false  # Requires: pip install guidellm

  vllm_bench:
    use_container: false  # Requires: pip install vllm
```

**Prerequisites:**

```bash
# Install guidellm on the load generator host
pip install guidellm  # Latest version (0.9.0+)

# Or specify a version
pip install guidellm==0.9.0
```

**Version Compatibility:**
- guidellm 0.7.0+ uses the structured `guidellm run` CLI (auto-detected)
- guidellm 0.4.0–0.6.x use `guidellm benchmark run` (auto-detected)
- guidellm 0.3.x and earlier use `guidellm` directly (auto-detected)

Useful for CI/CD environments, when avoiding container overhead, or when using specific Python versions.

### Scenario 5: Local Execution (Ansible on Same Host as Guidellm)

When running Ansible directly on the load generator machine (e.g., inside a container or VM), you need to override the connection type to `local` and disable container mode:

**Setup:**

```bash
# Set environment variables for endpoint and credentials
export VLLM_ENDPOINT_MODE=external
export VLLM_ENDPOINT_URL=http://my-vllm-instance:8000
export LOADGEN_HOSTNAME=localhost
export HF_TOKEN=hf_xxxxx
```

**Run Tests:**

```bash
cd automation/test-execution/ansible

ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-concurrent-load.yml \
  -e "base_workload=chat" \
  -e "guidellm_rate=[16]" \
  -e "guidellm_max_seconds=300" \
  -e "guidellm_use_container=false" \
  -e "ansible_connection=local"
```

**Required Flags:**
- `-e "guidellm_use_container=false"` - Run guidellm from PATH instead of container
- `-e "ansible_connection=local"` - Use local execution (no SSH)

**Benefits:**
- No SSH overhead
- No container overhead
- Simpler setup for single-machine testing

## Variable Precedence

Ansible loads variables in this order (later overrides earlier):

1. `group_vars/all/*.yml` - Global defaults
2. `group_vars/dut/main.yml` - DUT-specific overrides
3. `group_vars/load_generator/main.yml` - Load gen overrides
4. `hosts.yml` host vars - Per-host overrides
5. Command-line `-e` flags - Runtime overrides

Example:
```bash
# Override num_prompts at runtime
ansible-playbook ... -e "benchmark_tool={'vllm_bench': {'num_prompts': 1000}}"
```

## Migration from Old hosts.yml

If you have an existing monolithic `hosts.yml`:

1. **Backup your current configuration:**
   ```bash
   cp hosts.yml hosts.yml.backup
   ```

2. **Extract your host-specific values:**
   - `ansible_host` values
   - `ansible_user` settings
   - SSH key paths
   - Any custom overrides you made

3. **Update the new `hosts.yml` with your values**

4. **Verify:**
   ```bash
   ansible-inventory -i inventory/hosts.yml --list | jq '.all.vars' > new.json
   ansible-inventory -i inventory/hosts.yml.backup --list | jq '.all.vars' > old.json
   diff new.json old.json  # Should show no differences in variable values
   ```

## Troubleshooting

### Variables not loading

```bash
# Check what Ansible sees
ansible-inventory -i inventory/hosts.yml --list

# Check for YAML syntax errors
ansible-inventory -i inventory/hosts.yml --list --yaml
```

### Precedence issues

```bash
# See which file defines a variable
ansible-inventory -i inventory/hosts.yml --host my-dut --yaml

# Test with verbose output
ansible-playbook -i inventory/hosts.yml playbook.yml -vvv
```

### Group vars not found

Ensure directory structure matches exactly:
```
inventory/
├── hosts.yml
└── group_vars/
    └── all/
        └── *.yml
```

Ansible looks for `group_vars/` in the same directory as the inventory file.

### Tokenizer/Processor Resolution Issues

When vLLM's `served_model_name` differs from the HuggingFace model ID, GuideLLM may fail to resolve the correct tokenizer. This happens with quantized or custom models.

**Symptoms:**
```
Error: Could not find tokenizer for model 'meta-llama-31-8b-instruct-quantizedw8a8'
```

**Solution:** Manually specify the HuggingFace model ID:

```bash
ansible-playbook -i inventory/hosts.yml \
  llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.1-8B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16" \
  -e "guidellm_processor=RedHatAI/Meta-Llama-3.1-8B-Instruct-quantized.w8a8"
```

**How it works:**
- By default, GuideLLM uses the model name from the `/v1/models` endpoint
- If vLLM returns a simplified `served_model_name`, GuideLLM can't find the tokenizer
- `guidellm_processor` overrides this with the full HuggingFace model ID
- Works in both container mode (via `GUIDELLM_PROCESSOR` env var) and host mode (via `--processor` CLI arg)

## Best Practices

1. **Never commit credentials:** Add `group_vars/all/credentials.yml` to `.gitignore` if storing secrets
2. **Use environment variables for secrets:** `export HF_TOKEN=...` instead of hardcoding
3. **Keep hosts.yml minimal:** Only host definitions and SSH config
4. **Document custom values:** Add comments explaining non-obvious settings
5. **Test after changes:** Run `ansible-inventory --list` to verify
6. **Use consistent formatting:** Follow YAML best practices (2-space indent, quotes for strings with special chars)

## See Also

- [Main README](../../../../README.md) - Project overview and usage
- [Playbook Documentation](../playbooks/README.md) - How to run tests
- [Model Matrix](../../../../models/) - Available models and their gating status
