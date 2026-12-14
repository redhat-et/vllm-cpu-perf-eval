"""inference-perf Results Dashboard.

Reads ``summary_lifecycle_metrics.json`` files produced by the inference-perf
load generator. GuideLLM results remain on the Client Metrics page; both
load generators share the same results directory and metadata layout.
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent.parent))

from config_manager import DashboardConfig  # noqa: E402
from inference_perf_data import load_inference_perf_data  # noqa: E402

st.title("🚀 inference-perf Results")
st.markdown(
    "Multi-stage concurrency, conversation replay, and goodput/SLO runs "
    "from the Kubernetes SIG inference-perf load generator."
)
st.info(
    "**Transitional view.** inference-perf runs executed through "
    "`llm-d-benchmark` emit BR0.2 reports — see **📈 BR0.2 Benchmark "
    "Reports** and **llm-d-prism**. This page remains for existing "
    "`summary_lifecycle_metrics.json` results during the migration."
)

config = DashboardConfig()
results_dir = config.get_results_directory()
df = load_inference_perf_data(results_dir)

if df.empty:
    st.info(
        "No inference-perf results found in the configured results "
        f"directory: `{results_dir}`"
    )
    st.markdown(
        """
        Run the inference-perf playbook or generate results manually:

        ```bash
        cd automation/test-execution/ansible
        ansible-playbook llm-benchmark-inference-perf.yml \\
          -e "test_model=TinyLlama/TinyLlama-1.1B-Chat-v1.0" \\
          -e "inference_perf_workload=reasoning" \\
          -e "core_config_name=<core-config>"
        ```

        The dashboard scans for `summary_lifecycle_metrics.json` under the
        configured results directory.
        """
    )
    st.stop()

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("inference-perf Filters")

    models = st.multiselect(
        "Model",
        sorted(df["model_short"].unique()),
        default=sorted(df["model_short"].unique()),
    )
    workloads = st.multiselect(
        "Workload",
        sorted(df["workload"].unique()),
        default=sorted(df["workload"].unique()),
    )
    core_configs = st.multiselect(
        "Core config",
        sorted(df["core_config"].unique()),
        default=sorted(df["core_config"].unique()),
    )
    runs = st.multiselect(
        "Run",
        sorted(df["test_run_id"].unique()),
        default=sorted(df["test_run_id"].unique()),
    )

filtered = df[
    df["model_short"].isin(models)
    & df["workload"].isin(workloads)
    & df["core_config"].isin(core_configs)
    & df["test_run_id"].isin(runs)
]

if filtered.empty:
    st.warning("No runs match the selected filters.")
    st.stop()

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
col1, col2, col3, col4 = st.columns(4)
col1.metric("Runs", len(filtered))
col2.metric("Models", filtered["model_short"].nunique())
col3.metric("Workloads", filtered["workload"].nunique())
best_tps = filtered["throughput_tps"].max()
col4.metric("Best total throughput", f"{best_tps:,.1f} tok/s")

st.markdown("---")

# ---------------------------------------------------------------------------
# Throughput
# ---------------------------------------------------------------------------
st.subheader("Throughput")
throughput_df = filtered.melt(
    id_vars=["test_run_id", "model_short", "workload", "core_config"],
    value_vars=[
        "throughput_rps",
        "input_throughput_tps",
        "output_throughput_tps",
        "throughput_tps",
    ],
    var_name="metric",
    value_name="value",
)
throughput_df["metric"] = throughput_df["metric"].map(
    {
        "throughput_rps": "Requests/s",
        "input_throughput_tps": "Input tok/s",
        "output_throughput_tps": "Output tok/s",
        "throughput_tps": "Total tok/s",
    }
)
fig = px.bar(
    throughput_df,
    x="test_run_id",
    y="value",
    color="metric",
    barmode="group",
    hover_data=["model_short", "workload", "core_config"],
    labels={"test_run_id": "Run", "value": "Value", "metric": "Metric"},
)
fig.update_layout(height=420, legend_title_text="")
st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Latency
# ---------------------------------------------------------------------------
st.subheader("Latency")
latency_df = filtered.melt(
    id_vars=["test_run_id", "model_short", "workload", "core_config"],
    value_vars=[
        "ttft_mean_ms",
        "tpot_mean_ms",
        "latency_mean_ms",
    ],
    var_name="metric",
    value_name="ms",
)
latency_df["metric"] = latency_df["metric"].map(
    {
        "ttft_mean_ms": "TTFT mean",
        "tpot_mean_ms": "TPOT mean",
        "latency_mean_ms": "Request latency mean",
    }
)
fig = px.bar(
    latency_df,
    x="test_run_id",
    y="ms",
    color="metric",
    barmode="group",
    hover_data=["model_short", "workload", "core_config"],
    labels={"test_run_id": "Run", "ms": "Milliseconds", "metric": "Metric"},
)
fig.update_layout(height=420, legend_title_text="")
st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Success / failure and efficiency
# ---------------------------------------------------------------------------
left, right = st.columns(2)

with left:
    st.subheader("Request outcomes")
    outcomes = filtered[
        [
            "test_run_id",
            "requests_successful",
            "requests_failed",
        ]
    ].melt(
        id_vars=["test_run_id"],
        var_name="outcome",
        value_name="requests",
    )
    outcomes["outcome"] = outcomes["outcome"].map(
        {
            "requests_successful": "Successful",
            "requests_failed": "Failed",
        }
    )
    fig = px.bar(
        outcomes,
        x="test_run_id",
        y="requests",
        color="outcome",
        barmode="stack",
        labels={"test_run_id": "Run", "requests": "Requests"},
    )
    fig.update_layout(height=360, legend_title_text="")
    st.plotly_chart(fig, width="stretch")

with right:
    st.subheader("Efficiency")
    efficiency = filtered.dropna(subset=["efficiency_tps_per_core"])
    if efficiency.empty:
        st.info("No core counts available for efficiency calculations.")
    else:
        fig = px.bar(
            efficiency,
            x="test_run_id",
            y="efficiency_tps_per_core",
            color="core_config",
            hover_data=["model_short", "workload", "cores"],
            labels={
                "test_run_id": "Run",
                "efficiency_tps_per_core": "Tokens/s/core",
                "core_config": "Core config",
            },
        )
        fig.update_layout(height=360, legend_title_text="")
        st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------
st.subheader("Run details")
table_columns = [
    "test_run_id",
    "model_short",
    "workload",
    "core_config",
    "cores",
    "benchmark_duration_s",
    "requests_successful",
    "requests_failed",
    "throughput_rps",
    "throughput_tps",
    "output_throughput_tps",
    "ttft_mean_ms",
    "tpot_mean_ms",
    "latency_mean_ms",
]
st.dataframe(
    filtered[table_columns].sort_values(
        "throughput_tps", ascending=False
    ),
    width="stretch",
    hide_index=True,
)

with st.expander("Raw summary paths"):
    st.dataframe(
        filtered[["test_run_id", "summary_path"]],
        width="stretch",
        hide_index=True,
    )
