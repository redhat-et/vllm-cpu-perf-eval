"""End-to-end dry-run mapping for the llm-d-benchmark backend."""

from __future__ import annotations

import subprocess
import sys


def test_cli_dry_run_routes_concurrent_load_to_wrapper():
    command = [
        sys.executable,
        "-m",
        "cpueval",
        "run",
        "--suite",
        "concurrent-load",
        "--execution-backend",
        "llm-d-benchmark",
        "--model",
        "facebook/opt-125m",
        "--cores",
        "16",
        "--workload",
        "chat",
        "--extra",
        "llmdbenchmark_dut_node=fp1.example.com",
        "--extra",
        "llmdbenchmark_harness_node=fp2.example.com",
        "--extra",
        "llmdbenchmark_reuse_dut=true",
        "--dry-run",
        "--skip-doctor",
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "profile:" in result.stdout
    assert " run " in result.stdout
    assert " standup " not in result.stdout
    assert "workspace:" in result.stdout


def test_cli_dry_run_expands_matrix():
    command = [
        sys.executable,
        "-m",
        "cpueval",
        "run",
        "--suite",
        "concurrent-load",
        "--execution-backend",
        "llm-d-benchmark",
        "--models",
        "tiny",
        "--cores",
        "8,16",
        "--workloads",
        "chat",
        "--extra",
        "llmdbenchmark_dut_node=fp1.example.com",
        "--extra",
        "llmdbenchmark_harness_node=fp2.example.com",
        "--extra",
        "llmdbenchmark_reuse_dut=true",
        "--dry-run",
        "--skip-doctor",
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "2 combination(s)" in result.stdout
    assert result.stdout.count("profile:") == 2
