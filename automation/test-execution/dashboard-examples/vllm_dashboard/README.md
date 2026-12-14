# vLLM CPU Performance Dashboard (Multipage App)

Comprehensive performance analysis dashboard for vLLM CPU benchmarks.

## Features

**Single URL Access**: All dashboards accessible from `http://localhost:8501`

**Multiple Views**:
- 🏠 **Home** - Overview, quick start, system status
- 📊 **Client Metrics** - GuideLLM LLM performance analysis
- 🖥️ **Server Metrics** - vLLM server-side metrics
- 📊 **Embedding Metrics** - Embedding model performance analysis
- 📦 **Offline Batch** - vLLM bench throughput results
- 🚀 **inference-perf** - Multi-stage inference-perf results
- 📈 **BR0.2 Benchmark Reports** - Standardized llm-d-benchmark reports
- 🎧 **Audio Metrics** - Audio-specific performance (ASR models)

**Navigation**: Use the sidebar to switch between views

**Filters**: Platform, Model, Workload, Core Count, vLLM Version

**CSV Import**: Upload benchmark results directly via sidebar (see [CSV_IMPORT_GUIDE.md](../CSV_IMPORT_GUIDE.md))

## Quick Start

```bash
# Launch dashboard
cd automation/test-execution/dashboard-examples/vllm_dashboard
./launch-dashboard.sh

# Open browser to http://localhost:8501

# Navigate using sidebar (←)
```

## Usage

### 1. Run Benchmarks

```bash
# Single test
ansible-playbook llm-benchmark-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores=16"

# Core sweep
ansible-playbook llm-core-sweep-auto.yml \
  -e "test_model=meta-llama/Llama-3.2-1B-Instruct" \
  -e "workload_type=chat" \
  -e "requested_cores_list=[8,16,32,64]"
```

### 2. View Results

1. Open dashboard: `http://localhost:8501`
2. Select a view from sidebar
3. Apply filters as needed
4. Analyze performance

### 3. Navigate

- **Home** - Click "Home" in sidebar
- **Client Metrics** - Click "📊 Client Metrics" in sidebar
- **Server Metrics** - Click "🖥️ Server Metrics" in sidebar
- **Embedding Metrics** - Click "📊 Embedding Metrics" in sidebar

### 4. Import CSV Data (Optional)

You can upload CSV benchmark results directly without requiring a specific directory structure:

1. Navigate to the appropriate dashboard (Client Metrics or Embedding Metrics)
2. Find the "📥 Import CSV" section in the sidebar
3. Upload your CSV file
4. Click "🔄 Reload Data" to merge with existing results

For detailed instructions, see [CSV_IMPORT_GUIDE.md](../CSV_IMPORT_GUIDE.md)

## Dashboard Details

### 📊 Client Metrics (LLM)

> **Transitional**: new `llm-d-benchmark` runs emit BR0.2 reports; use the
> 📈 BR0.2 page and llm-d-prism for those. This page remains for existing
> GuideLLM results during the migration.

**Source**: GuideLLM benchmark results (`benchmarks.json`) or uploaded CSV files

**Metric Families**:
- Throughput (tokens/sec) - mean, P50, P95, P99
- TTFT (ms) - Time To First Token across percentiles
- ITL (ms) - Inter-Token Latency across percentiles
- E2E Latency (s) - End-to-End request latency
- Success Rate (%)
- Efficiency (tokens/sec/core) - managed mode only

**Features**:
- **Multi-percentile overlay**: Select metric family (e.g., TTFT) and view Mean, P50, P95, P99 on the same chart
- **Visual differentiation**: Each percentile uses a distinct line style (solid, dashed, dotted, dash-dot)
- **Configurable X-axis**: Request rate or concurrency
- **Platform comparison**: Side-by-side with % differences for selected percentiles
- **CSV export**: Download filtered data
- **Peak performance summary**: Shows best/peak values for all selected percentiles

**Understanding Percentiles**:

Percentile definition: Pxx = the value below which xx% of data points fall

*Latency percentiles (lower is better)*:
- **P99 = 99% of requests completed within this latency** (worst-case tail)
- High P99 latency = bad (slow tail)
- Example: TTFT P99 = 200ms means 99% of requests got first token within 200ms

*Throughput percentiles (higher is better)*:
- **P99 = 99% of requests achieved this throughput or lower** (upper bound)
- High P99 throughput = good (fast requests)
- Example: Throughput P99 = 100 tok/s means only 1% of requests exceeded 100 tok/s
- **P99 > Mean**: Some fast requests pulled up the average
- **Narrow spread (P99 ≈ P50)**: Consistent per-request throughput

### 📈 BR0.2 Benchmark Reports

**Source**: Standardized `benchmark_report_v0.2*` files emitted by
`llm-d-benchmark` for every harness (inference-perf, GuideLLM, ...).

The viewer scans the configured root recursively, so it can point directly at
an `llm-d-benchmark` workspace or at `results/llm`.

**Metrics**:
- Requests/s, input/output/total tokens/s
- TTFT, TPOT, request latency (mean/P50/P95/P99)
- Successful, failed, and incomplete requests
- Harness, model, namespace, stage, and run identifiers

**Features**:
- Harness, model, namespace, and run filters
- Throughput, latency, outcome, and percentile charts
- Optional **llm-d-prism** link (`VLLM_DASHBOARD_PRISM_URL`)
- Reads both inference-perf and GuideLLM report dialects

> **Migration note**: generic LLM exploration is moving to **llm-d-prism**.
> This page is a bridge so BR0.2 runs remain visible in the existing
> dashboard. The GuideLLM Client Metrics and inference-perf pages are marked
> transitional and remain for existing results.
>
> Set the report root with the sidebar, `VLLM_DASHBOARD_BR_V0_2_RESULTS_DIR`,
> or `results/llm`. Set the Prism URL with the sidebar or
> `VLLM_DASHBOARD_PRISM_URL`.

### 🚀 inference-perf

**Source**: `summary_lifecycle_metrics.json` and `test-metadata.json` from the
inference-perf load generator.

> **Transitional**: inference-perf runs executed through `llm-d-benchmark`
> emit BR0.2 reports; use the 📈 BR0.2 page and llm-d-prism for those.

**Metrics**:
- Requests/s, input/output/total tokens/s
- TTFT, TPOT, request latency (mean/P50/P95/P99)
- Success and failure counts
- Tokens/s/core efficiency

**Features**:
- Model, workload, core-config, and run filters
- Throughput, latency, outcome, and efficiency charts
- Run details and raw summary paths
- Coexists with the GuideLLM Client Metrics page

### 📊 Embedding Metrics

**Source**: Embedding benchmark results or uploaded CSV files

**Metrics**:
- Request throughput (requests/sec)
- Token throughput (tokens/sec)
- RPS per core
- Latency (mean, median, P99)

**Features**:
- Concurrent vs. Baseline test comparison
- Platform and model filtering
- Request rate and concurrency analysis
- CSV import support

### 🖥️ Server Metrics

**Source**: vLLM Prometheus metrics (`vllm-metrics.json`)

**Metrics**:
- Queue depth (running/waiting)
- CPU cache usage
- Token generation rates
- Request patterns

**Features**:
- Time-series analysis
- Single test or comparison mode
- Summary statistics
- Raw data inspection

## Analysis Workflow

**Recommended approach**:

1. **Start with Client Metrics** - Understand end-user performance
   - Check throughput and latency trends
   - Identify optimal load points
   - Compare P95 vs P99 to understand tail latency

2. **Switch to Server Metrics** - Investigate bottlenecks
   - Look for queue buildup
   - Check cache usage patterns
   - Identify resource constraints

3. **Correlate findings** - Root cause analysis
   - High client latency + server queue buildup = Insufficient capacity
   - Good throughput + high cache usage = Optimal utilization
   - Client issues + empty queue = Network/configuration problem

### 🎧 Audio Metrics

**Source**: GuideLLM audio benchmark results (`benchmarks.json` + `test-metadata.json`)

**Audio-Specific Metrics**:
- **Audio Throughput** (audio_sec/wall_sec) - How many seconds of audio processed per wall-clock second
- **Real-Time Factor (RTF)** - Processing time / audio duration (< 1.0 = faster than real-time)
- **Request Throughput** (files/sec) - Audio files processed per second
- **Efficiency** - Audio throughput per CPU core

**Metric Families**:
- Audio throughput by stage and model
- RTF percentiles (Mean, P50, P95, P99) - Lower is better
- Latency vs audio duration scaling
- Request throughput comparison
- Per-core efficiency

**Features**:
- **Stage-based analysis**: Sequential, concurrent-N, max-throughput
- **RTF visualization**: Shows if processing is faster/slower than real-time
- **Latency scaling**: How processing time scales with audio length
- **Model comparison**: Compare Whisper tiny/small/medium
- **CSV export**: Download filtered data

**Understanding RTF (Real-Time Factor)**:
- **RTF < 1.0** = Processing faster than real-time ✓ (e.g., RTF=0.1 means 10x faster)
- **RTF = 1.0** = Processing at real-time speed
- **RTF > 1.0** = Processing slower than real-time ⚠️ (e.g., RTF=2.0 means 2x slower)

Example: If RTF=0.2, a 10-second audio clip is processed in 2 seconds.

**Supported Models**:
- Whisper (tiny, small, medium) - ASR transcription
- Ultravox - Audio chat

## Stopping

```bash
./stop-dashboard.sh

# Or kill directly
pkill -f "streamlit.*8501"
```

## Configuration

### Results Directory

Default: `../../../../../results/llm` (relative to pages directory)

Change in sidebar of any dashboard view.

### BR0.2 Reports

Default: `results/llm` (the loader scans it recursively).

Override with the sidebar, `VLLM_DASHBOARD_BR_V0_2_RESULTS_DIR`, or point it
at an `llm-d-benchmark` workspace. Set `VLLM_DASHBOARD_PRISM_URL` to show the
**Open in llm-d-prism** link.

### Filters

All views support:
- Platform
- Model
- Workload
- Core Count
- vLLM Version

Filters apply to the current view only.

## Troubleshooting

### Dashboard won't start

```bash
# Check logs
tail -f /tmp/streamlit-vllm-dashboard.log

# Ensure virtual environment exists
cd ../
./setup.sh
```

### No data showing

1. Verify results directory path
2. Check that benchmarks have been run
3. Look for `benchmarks.json` in results directory

### Navigation not working

- Sidebar should always show navigation links
- Refresh browser if sidebar doesn't appear
- Check that you're running from `Home.py`

## Architecture

```
vllm_dashboard/
├── Home.py                           # Main entry point (run this)
├── pages/
│   ├── 1_📊_Client_Metrics.py       # GuideLLM LLM analysis
│   ├── 2_🖥️_Server_Metrics.py       # vLLM server metrics
│   ├── 3_📊_Embedding_Metrics.py    # Embedding performance analysis
│   └── 4_🎧_Audio_Metrics.py        # Audio-specific metrics
├── config_manager.py                 # Dashboard configuration
├── launch-dashboard.sh               # Start script
├── stop-dashboard.sh                 # Stop script
└── README.md                         # This file

dashboard-examples/
└── CSV_IMPORT_GUIDE.md               # CSV import documentation
```
