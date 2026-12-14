"""vLLM CPU Performance - Dashboard Home.

Main landing page for the multipage dashboard app.
Navigate to different views using the sidebar.
"""

import streamlit as st
from pathlib import Path
from config_manager import DashboardConfig

# Page config
st.set_page_config(
    page_title="vLLM CPU Performance Dashboards",
    page_icon="🚀",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Dark mode friendly CSS
st.markdown("""
<style>
    /* Remove light background from sidebar in dark mode */
    [data-testid="stSidebar"] {
        background-color: transparent;
    }

    /* Ensure sidebar text is readable in both modes */
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
        color: inherit;
    }

    /* Navigation links */
    [data-testid="stSidebar"] a {
        color: inherit;
    }
</style>
""", unsafe_allow_html=True)

# Header
st.title("🚀 vLLM CPU Performance Dashboards")
st.markdown("**Comprehensive performance analysis for vLLM CPU benchmarks**")
st.markdown("---")

# Welcome section
st.markdown("""
### Welcome!

This dashboard suite provides comprehensive analysis of your
vLLM CPU benchmark results:

📊 **Client-Side Metrics** - End-user performance (GuideLLM - LLM models)
🖥️ **Server-Side Metrics** - Internal server (vLLM metrics - LLM models)
📊 **Embedding Metrics** - Embedding model performance (vLLM bench serve)
📦 **Offline Batch** - Batch processing performance (vLLM bench throughput)
🚀 **inference-perf** - Multi-stage concurrency, replay, and goodput metrics
📈 **BR0.2 Benchmark Reports** - Standardized llm-d-benchmark reports (Prism bridge)
🎧 **Audio Metrics** - Audio-specific performance for ASR models
🔍 **CVE VLoc** - Vulnerability localization quality (VLoc Bench agent loop)
🎯 **LM Eval** - Accuracy benchmarks (hellaswag, arc, winogrande, …) from the lm-eval suite

**👈 Use the sidebar to navigate between dashboards**
""")

st.markdown("---")

# Dashboard overview cards
col1, col2 = st.columns(2)

with col1:
    st.markdown("### 📊 Client-Side (LLM)")
    st.info("""
    **What**: GuideLLM benchmark results (LLM models)

    **Metrics**:
    - Throughput (tokens/sec)
    - TTFT, ITL, E2E latency
    - Success rates
    - Efficiency (tok/s/core)

    **Features**:
    - Multi-percentile overlay
    - Platform comparison
    - Configurable X-axis
    - CSV data export

    ⚠️ **Transitional**: new `llm-d-benchmark` runs emit BR0.2 reports;
    use 📈 BR0.2 / Prism for those.
    """)

with col2:
    st.markdown("### 🎧 Audio Metrics")
    st.info("""
    **What**: Audio-specific performance (ASR/translation/chat)

    **Metrics**:
    - Audio throughput (audio_sec/wall_sec)
    - Real-Time Factor (RTF)
    - Request throughput (files/sec)
    - Efficiency (per core)

    **Features**:
    - RTF percentile analysis
    - Audio duration scaling
    - Model comparison
    - CSV export
    """)

col3, col4 = st.columns(2)

with col3:
    st.markdown("### 🖥️ Server-Side")
    st.info("""
    **What**: vLLM server metrics (LLM models - Prometheus)

    **Metrics**:
    - Queue depth over time
    - CPU cache usage
    - Token generation rates
    - Request patterns

    **Features**:
    - Time-series analysis
    - Multi-test comparison
    - Summary statistics
    """)

col5, col6 = st.columns(2)

with col5:
    st.markdown("### 📊 Embedding")
    st.info("""
    **What**: vLLM bench serve results (Embedding models)

    **Metrics**:
    - Request throughput (req/s)
    - End-to-end latency (P50, P99)
    - Token processing speed
    - Concurrent load handling

    **Features**:
    - Saturation curves
    - Model comparison
    - CSV data export
    """)

with col4:
    st.markdown("### 📦 Offline Batch")
    st.info("""
    **What**: vLLM bench throughput results (Batch processing)

    **Metrics**:
    - Processing capacity (items/hour)
    - Processing time estimates
    - Core scaling efficiency
    - Batch size impact

    **Features**:
    - Use case analysis (11 scenarios)
    - Model comparison
    - Resource efficiency metrics
    - Environment tracking
    """)

with col6:
    st.markdown("### 🔍 CVE VLoc")
    st.info("""
    **What**: VLoc Bench agent-loop quality (CVE localization)

    **Metrics**:
    - File F1 (Phase A)
    - True Negative Rate (Phase B)
    - Abstain rate
    - Tasks per hour

    **Features**:
    - Upstream leaderboard comparison
    - File F1 score bands
    - CPU vs GPU delta
    """)

col7, col8 = st.columns(2)

with col7:
    st.markdown("### 🎯 LM Eval")
    st.info("""
    **What**: lm-evaluation-harness accuracy benchmarks

    **Metrics**:
    - Accuracy (acc) per task
    - Normalised accuracy (acc_norm)
    - Per-model, per-core breakdown

    **Features**:
    - Task accuracy bar charts
    - Model comparison across cores
    - Accuracy heatmap (model × task)
    - Supports hellaswag, arc, winogrande, mmlu, …
    """)

with col8:
    st.markdown("### 🚀 inference-perf")
    st.info("""
    **What**: Kubernetes SIG inference-perf load generation

    **Metrics**:
    - Requests/s and total/output tokens/s
    - TTFT, TPOT, and request latency
    - Success/failure rates
    - Tokens/s/core efficiency

    **Features**:
    - Multi-stage concurrency and replay runs
    - Model/workload/core comparison
    - Run details and raw summary paths
    - Works alongside the GuideLLM client dashboard

    ⚠️ **Transitional**: `llm-d-benchmark` runs emit BR0.2 reports;
    use 📈 BR0.2 / Prism for those.
    """)

col9, col10 = st.columns(2)

with col9:
    st.markdown("### 📈 BR0.2 Reports")
    st.info("""
    **What**: Standardized `benchmark_report_v0.2` files from
    `llm-d-benchmark` harnesses (inference-perf, GuideLLM, ...)

    **Metrics**:
    - Requests/s and input/output/total tokens/s
    - TTFT, TPOT, request-latency percentiles
    - Successful, failed, and incomplete requests
    - Harness/model/namespace/run breakdown

    **Features**:
    - Recursively reads llm-d-benchmark workspaces
    - Transition bridge while generic LLM views move to
      **llm-d-prism**
    - One-click Prism link when a deployment URL is configured
    """)

with col10:
    st.markdown("### 🧭 Migration status")
    st.warning("""
    The framework is migrating its LLM execution to a wrapper around
    **llm-d-benchmark** on the long-lived `migration/llm-d-benchmark`
    branch. During the transition:

    - **GuideLLM Client Metrics** and **inference-perf** stay available
      for existing results.
    - New runs should use `llm-d-benchmark` + BR0.2 + **llm-d-prism**.
    - MTEB, CVE, audio, and CPU-specific comparisons remain in this
      dashboard until their migration is verified.
    """)

st.markdown("---")

# Quick start
st.markdown("### 🚀 Quick Start")

tab1, tab2, tab3 = st.tabs(["Run Tests", "View Results", "Features"])

with tab1:
    st.markdown("""
    #### Running Benchmarks

    **LLM Models** - Text generation:
    ```bash
    # Single test
    ansible-playbook llm-benchmark-auto.yml \\
      -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \\
      -e "workload_type=chat" \\
      -e "requested_cores=16"

    # Core sweep
    ansible-playbook llm-core-sweep-auto.yml \\
      -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \\
      -e "workload_type=chat" \\
      -e "requested_cores_list=[8,16,32,64]"
    ```

    **Audio Models** - ASR, translation, audio chat:
    ```bash
    # Quick test (5 files, ~2 minutes)
    ansible-playbook audio-benchmark.yml \\
      -e "test_model=openai/whisper-tiny" \\
      -e "test_scenario=transcription-throughput" \\
      -e "requested_cores=32" \\
      -e "audio_num_files=5"

    # Production test (100 files per stage)
    ansible-playbook audio-benchmark.yml \\
      -e "test_model=openai/whisper-small" \\
      -e "test_scenario=transcription-throughput" \\
      -e "requested_cores=32"
    ```

    **External Endpoint Mode** - Test existing vLLM deployment:
    ```bash
    export VLLM_ENDPOINT_MODE=external
    export VLLM_ENDPOINT_URL=http://your-vllm-endpoint:8000

    # Concurrent load test (auto-detects model)
    ansible-playbook llm-benchmark-concurrent-load.yml \\
      -e "base_workload=chat" \\
      -e "requested_cores=16"
    ```

    **Results locations:**
    - LLM models: `results/llm/`
    - Audio models: `results/audio-models/`

    **Embedding Model Tests:**
    ```bash
    # Baseline + concurrent load tests
    ansible-playbook embedding-benchmark.yml \\
      -e "test_model=RedHatAI/all-MiniLM-L6-v2" \\
      -e "scenario=all"

    # External endpoint mode
    export VLLM_MODE=external
    export VLLM_ENDPOINT_URL=http://your-endpoint:8000
    ansible-playbook embedding-benchmark.yml \\
      -e "scenario=baseline"
    ```

    **Embedding results are saved to:** `results/embedding/`

    **Offline Batch Tests:**
    ```bash
    # Recommended: from repository root
    ./cpueval --suite offline-batch
    ./cpueval --suite offline-batch --mode use-cases --runs 5 --models all

    # Advanced: bash script directly
    cd automation/test-execution/scripts/bash
    ./run-offline-batch-suite.sh use-cases 5 all
    ./run-offline-batch-suite.sh run_test all sonnet 1000 16

    # RHAIIS container
    export VLLM_CONTAINER_IMAGE=registry.redhat.io/rhaii/vllm-cpu-rhel9:3.4.0
    ./cpueval --suite offline-batch --mode use-cases --runs 3 --models all
    ```

    **Offline batch results are saved to:** `results/llm/`

    **CVE VLoc Tests:**
    ```bash
    # Quick smoke (5 tasks, Granite-4.0-350M, Phase A)
    ./automation/test-execution/scripts/bash/run-cve-vloc-suite.sh smoke

    # Phase A, Granite family, 25 tasks
    ./automation/test-execution/scripts/bash/run-cve-vloc-suite.sh phase-a \\
      --models granite --n-limit 25 --cores 16
    ```

    **CVE VLoc results are saved to:** `results/llm/*/cve-vloc-*/`

    Each dashboard loads from its respective directory —
    just run a test and refresh!

    **Note**: External endpoint runs always show client metrics.
    Server-side metrics are available when the external endpoint
    exposes `/metrics`.
    """)

with tab2:
    st.markdown("""
    #### Viewing Your Results

    1. **Run a benchmark** (see "Run Tests" tab)
    2. **Navigate to a dashboard** using the sidebar (←)
    3. **Apply filters** to focus on specific tests
    4. **Analyze performance** using charts and metrics

    **Default Results Paths**:
    - LLM models: `../../../results/llm`
    - Audio models: `../../../../results/audio-models`

    You can change the path in each dashboard's sidebar configuration.

    **For audio results**: Go to 🎧 Audio Metrics page and update the results
    directory to `../../../../results/audio-models`
    """)

with tab3:
    st.markdown("""
    #### Dashboard Features

    **All dashboards include:**
    - 🔍 Platform filtering
    - 📦 Model filtering
    - 📋 Workload filtering
    - ⚙️ Core count filtering
    - 🏷️ vLLM version filtering

    **Client Dashboard adds:**
    - 📊 Configurable X-axis (request rate or concurrency)
    - 📈 Multiple percentile views (P50, P95, P99)
    - 🔀 Platform comparison with % differences
    - 💾 CSV export for external analysis

    **Server Dashboard adds:**
    - ⏱️ Time-series charts
    - 🔄 Multi-test comparison mode
    - 📊 Summary statistics
    - 🔍 Raw data tab

    **Embedding Dashboard adds:**
    - 📈 Saturation curve analysis (throughput vs latency)
    - 🔀 Concurrent load testing
    - 📊 Model-to-model comparison
    - 💾 CSV export

    **Offline Batch Dashboard adds:**
    - 📦 Processing capacity visualization (items/hour)
    - ⏱️ Time estimates for batch sizes
    - 🔄 Core scaling analysis
    - 📈 Batch size scaling curves
    - 🐳 Container/version tracking

    **CVE VLoc Dashboard adds:**
    - 🎯 Phase A File F1 vs abstain rate
    - 🛡️ Phase B true-negative / false-positive rates
    - 📊 Upstream GPU leaderboard comparison
    - ⚡ Tasks/hour throughput

    **BR0.2 Dashboard adds:**
    - 📈 Standardized llm-d-benchmark reports across harnesses
    - 🔗 Direct link to llm-d-prism
    - 🧪 Side-by-side comparison during the execution migration
    - 🏷️ Harness, model, namespace, and run filters

    **Analysis Workflow:**
    - LLM (Online): Start with Client Metrics, then Server Metrics
    - LLM (Offline Batch): Use Offline Batch for throughput workloads
    - LLM (Accuracy): Use LM Eval for hellaswag / arc / winogrande scores
    - CVE localization: Use CVE VLoc for File F1 / TNR (not offline capacity)
    - Embedding: Use saturation curves to find optimal load
    - Compare metrics between models for performance analysis
    """)

st.markdown("---")

# System status
st.markdown("### 📊 System Status")

# Sidebar configuration
st.sidebar.markdown("---")
st.sidebar.header("Configuration")

# Initialize config manager
config = DashboardConfig()
default_results_dir = config.get_results_directory()

# Results directory input
results_dir_input = st.sidebar.text_input(
    "Results Directory",
    value=default_results_dir,
    help="Path to results directory",
    key="results_dir_home"
)

# Save button
col1, col2 = st.sidebar.columns([3, 1])
with col2:
    if st.button("💾", help="Save configuration", key="save_btn_home"):
        if results_dir_input != default_results_dir:
            config.set_results_directory(results_dir_input)
            st.sidebar.success("✓ Saved!")
        else:
            st.sidebar.info("No changes")

# Check for results
results_base = Path(results_dir_input)
if results_base.exists():
    # Count test runs (filter out hidden files like .DS_Store)
    model_dirs = [
        m for m in results_base.glob("*")
        if m.is_dir() and not m.name.startswith('.')
    ]
    test_count = sum(
        len(list(m.rglob("test-metadata.json")))
        for m in model_dirs
    )

    col1, col2, col3 = st.columns(3)
    col1.metric("Models Tested", len(model_dirs))
    col2.metric("Total Test Runs", test_count)
    col3.metric("Results Directory", "✓ Found")

    if test_count > 0:
        st.success(
            f"✓ Found {test_count} test results. "
            "Navigate to a dashboard to analyze!"
        )
    else:
        st.warning(
            "⚠️ No test results found yet. "
            "Run a benchmark to get started."
        )
else:
    st.warning(f"⚠️ Results directory not found: `{results_base}`")
    st.info("Run your first benchmark to create the results directory.")

# Footer
st.sidebar.markdown("---")
st.sidebar.markdown("### 📍 Navigation")
st.sidebar.caption("Use the links above to switch between dashboards")
st.sidebar.caption("Click 'Home' to return here")

st.sidebar.markdown("---")
st.sidebar.caption("**vLLM CPU Performance Dashboard Suite**")
st.sidebar.caption("v1.0.0")
