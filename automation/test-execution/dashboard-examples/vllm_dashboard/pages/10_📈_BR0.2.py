"""llm-d-benchmark BR0.2 report viewer.

Reads standardized ``benchmark_report_v0.2*`` files emitted by
``llm-d-benchmark`` for every harness (inference-perf, GuideLLM, ...). This is
the migration bridge: detailed interactive analysis belongs in ``llm-d-prism``;
this page keeps a lightweight, in-repo view of the same reports and links out
to Prism when a deployment URL is configured.
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent.parent))

from br_v0_2_data import load_br_v0_2_data, prism_url  # noqa: E402
from config_manager import DashboardConfig  # noqa: E402

st.title("📈 BR0.2 Benchmark Reports")
st.markdown(
    "Standardized reports from `llm-d-benchmark` harnesses. Generic "
    "throughput/latency exploration is moving to **llm-d-prism**; this page "
    "keeps the reports visible alongside the legacy dashboard during the "
    "migration."
)

config = DashboardConfig()
default_dir = config.get_br_v0_2_results_directory()

with st.sidebar:
    st.header("BR0.2 Source")
    results_dir = st.text_input(
        "Reports directory",
        value=default_dir,
        help=(
            "Root to scan recursively for benchmark_report_v0.2* files. "
            "Point this at the llm-d-benchmark workspace or at results/llm."
        ),
        key="br_v0_2_results_dir",
    )
    default_prism = prism_url()
    prism = st.text_input(
        "Prism URL",
        value=default_prism,
        help=(
            "Optional llm-d-prism deployment URL. Also configurable via "
            "VLLM_DASHBOARD_PRISM_URL."
        ),
        key="br_v0_2_prism_url",
    )
    if st.button("💾 Save source", key="br_v0_2_save"):
        config.set_br_v0_2_results_directory(results_dir)
        st.success("Saved BR0.2 source")

df = load_br_v0_2_data(results_dir)

if prism:
    st.link_button("Open in llm-d-prism", prism)

if df.empty:
    st.info(
        "No BR0.2 reports found under the configured directory: "
        f"`{results_dir}`"
    )
    st.markdown(
        """
        Generate reports with `llm-d-benchmark`:

        ```bash
        llmdbenchmark --spec examples/cpu standup \\
          -p <namespace> -t standalone --cluster-config <cluster-config.yaml>

        llmdbenchmark --spec examples/cpu run \\
          -p <namespace> -t standalone \\
          -l inference-perf -w sanity_random.yaml \\
          --cluster-config <cluster-config.yaml>
        ```

        Reports are written under the run workspace at
        `results/<harness>-*/benchmark_report_v0.2*.yaml`. Point the sidebar at
        that workspace (or copy the reports into `results/llm`).
        """
    )
    st.stop()

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("BR0.2 Filters")
    harnesses = st.multiselect(
        "Harness",
        sorted(df["harness"].unique()),
        default=sorted(df["harness"].unique()),
    )
    models = st.multiselect(
        "Model",
        sorted(df["model_short"].unique()),
        default=sorted(df["model_short"].unique()),
    )
    namespaces = st.multiselect(
        "Namespace",
        sorted(df["namespace"].unique()),
        default=sorted(df["namespace"].unique()),
    )
    runs = st.multiselect(
        "Run",
        sorted(df["test_run_id"].unique()),
        default=sorted(df["test_run_id"].unique()),
    )

filtered = df[
    df["harness"].isin(harnesses)
    & df["model_short"].isin(models)
    & df["namespace"].isin(namespaces)
    & df["test_run_id"].isin(runs)
]

if filtered.empty:
    st.warning("No reports match the selected filters.")
    st.stop()

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
col1, col2, col3, col4 = st.columns(4)
col1.metric("Reports", len(filtered))
col2.metric("Harnesses", filtered["harness"].nunique())
col3.metric("Models", filtered["model_short"].nunique())
best_tps = filtered["throughput_tps"].max()
col4.metric("Best total throughput", f"{best_tps:,.1f} tok/s")

st.markdown("---")

# ---------------------------------------------------------------------------
# Throughput
# ---------------------------------------------------------------------------
st.subheader("Throughput")
throughput_df = filtered.melt(
    id_vars=["test_run_id", "harness", "model_short"],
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
    hover_data=["harness", "model_short"],
    labels={"test_run_id": "Run", "value": "Value", "metric": "Metric"},
)
fig.update_layout(height=420, legend_title_text="")
st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Latency
# ---------------------------------------------------------------------------
st.subheader("Latency")
latency_df = filtered.melt(
    id_vars=["test_run_id", "harness", "model_short"],
    value_vars=["ttft_mean_ms", "tpot_mean_ms", "latency_mean_ms"],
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
    hover_data=["harness", "model_short"],
    labels={"test_run_id": "Run", "ms": "Milliseconds", "metric": "Metric"},
)
fig.update_layout(height=420, legend_title_text="")
st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Outcomes and tail latency
# ---------------------------------------------------------------------------
left, right = st.columns(2)

with left:
    st.subheader("Request outcomes")
    outcomes = filtered[
        [
            "test_run_id",
            "requests_successful",
            "requests_failed",
            "requests_incomplete",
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
            "requests_incomplete": "Incomplete",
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
    st.subheader("Request latency percentiles")
    percentiles = filtered[
        ["test_run_id", "latency_p50_ms", "latency_p95_ms", "latency_p99_ms"]
    ].melt(
        id_vars=["test_run_id"],
        var_name="percentile",
        value_name="ms",
    )
    percentiles["percentile"] = percentiles["percentile"].map(
        {
            "latency_p50_ms": "P50",
            "latency_p95_ms": "P95",
            "latency_p99_ms": "P99",
        }
    )
    fig = px.bar(
        percentiles,
        x="test_run_id",
        y="ms",
        color="percentile",
        barmode="group",
        labels={"test_run_id": "Run", "ms": "Milliseconds"},
    )
    fig.update_layout(height=360, legend_title_text="")
    st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------
st.subheader("Report details")
table_columns = [
    "test_run_id",
    "harness",
    "harness_version",
    "namespace",
    "model_short",
    "stage",
    "rate_qps",
    "duration_seconds",
    "requests_total",
    "requests_successful",
    "requests_failed",
    "requests_incomplete",
    "throughput_rps",
    "throughput_tps",
    "output_throughput_tps",
    "ttft_mean_ms",
    "tpot_mean_ms",
    "latency_p95_ms",
]
st.dataframe(
    filtered[table_columns].sort_values(
        "throughput_tps", ascending=False
    ),
    width="stretch",
    hide_index=True,
)

with st.expander("Raw report paths"):
    st.dataframe(
        filtered[["test_run_id", "report_path"]],
        width="stretch",
        hide_index=True,
    )

st.caption(
    "Need per-stage drill-down, interactive comparisons, or run metadata? "
    "Use llm-d-prism for the full report browser."
)
