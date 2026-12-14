"""Normalize llm-d-benchmark BR0.2 reports for CPU hardware and TPOT parity.

``llm-d-benchmark`` writes BR0.2 reports that are biased toward GPU runs:

* ``scenario.stack[*].standardized.accelerator.model`` is filled from a GPU
  node label (for example ``nvidia.com/gpu.product``). CPU nodes have no such
  label, so the field is left empty and Prism renders "Unknown Hardware".
* GuideLLM reports ``inter_token_latency`` but not
  ``time_per_output_token``. Prism reads only the latter for TPOT, so
  GuideLLM runs show a blank TPOT.

This script fills those presentation gaps without changing measured values.
It is safe to run on existing workspaces and can be reused by the migration
wrapper before reports are copied to the shared results PVC.

Examples
--------
Normalize a workspace into a new directory::

    python normalize_br_v0_2.py \
        --input llmdbench-run \
        --output normalized \
        --hardware "Intel(R) Xeon(R) 6767P" \
        --machine-type "fp1.fm2aihpcsed.com"

Repair reports in place::

    python normalize_br_v0_2.py --input llmdbench-run --in-place \
        --hardware "Intel(R) Xeon(R) 6767P"
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import yaml

REPORT_GLOB = "benchmark_report_v0.2*"

_TPOT_ALIASES = (
    "inter_token_latency",
    "normalized_time_per_output_token",
)


def _as_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _latency_block(report: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    results = _as_dict(report.get("results"))
    performance = _as_dict(results.get("request_performance"))
    aggregate = _as_dict(performance.get("aggregate"))
    latency = aggregate.get("latency")
    if isinstance(latency, dict):
        return latency
    return None


def _fill_tpot(latency: Dict[str, Any]) -> Optional[str]:
    """Copy the best per-token latency block into ``time_per_output_token``.

    Returns the source key when a value was added, otherwise ``None``.
    Existing measured TPOT values are never overwritten.
    """
    existing = _as_dict(latency.get("time_per_output_token"))
    if existing.get("mean") is not None:
        return None

    for key in _TPOT_ALIASES:
        block = _as_dict(latency.get(key))
        if block.get("mean") is not None:
            latency["time_per_output_token"] = copy.deepcopy(block)
            return key
    return None


def normalize_report(
    report: Dict[str, Any],
    *,
    hardware: Optional[str] = None,
    machine_type: Optional[str] = None,
    accelerator_count: Optional[int] = None,
    replicas: Optional[int] = None,
) -> Dict[str, Any]:
    """Apply CPU metadata and TPOT fallbacks to one BR0.2 report.

    Mutates ``report`` and returns it for convenience.
    """
    scenario = _as_dict(report.get("scenario"))
    stack = scenario.get("stack")
    if isinstance(stack, list):
        for component in stack:
            if not isinstance(component, dict):
                continue
            standardized = _as_dict(component.get("standardized"))
            if not standardized:
                continue

            accelerator = standardized.get("accelerator")
            if not isinstance(accelerator, dict):
                accelerator = {}
                standardized["accelerator"] = accelerator

            if hardware:
                accelerator["model"] = hardware
            if accelerator_count is not None:
                accelerator["count"] = accelerator_count
            if replicas is not None:
                standardized["replicas"] = replicas
            if machine_type:
                standardized["machine_type"] = machine_type
                metadata = component.get("metadata")
                if not isinstance(metadata, dict):
                    metadata = {}
                    component["metadata"] = metadata
                metadata["machine_type"] = machine_type

    latency = _latency_block(report)
    if latency is not None:
        _fill_tpot(latency)

    return report


def iter_reports(root: Path) -> Iterable[Path]:
    if not root.exists():
        return []
    return sorted(
        path
        for path in root.rglob(REPORT_GLOB)
        if path.is_file()
    )


def _read_report(path: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(path) as handle:
            data = yaml.safe_load(handle)
    except (OSError, yaml.YAMLError) as exc:
        print(f"skip {path}: {exc}", file=sys.stderr)
        return None
    return data if isinstance(data, dict) else None


def _write_report(path: Path, report: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as handle:
        yaml.safe_dump(report, handle, sort_keys=False)


def normalize_tree(
    input_dir: Path,
    output_dir: Optional[Path] = None,
    *,
    in_place: bool = False,
    hardware: Optional[str] = None,
    machine_type: Optional[str] = None,
    accelerator_count: Optional[int] = None,
    replicas: Optional[int] = None,
) -> int:
    """Normalize every BR0.2 report under ``input_dir``.

    Without ``in_place``, ``output_dir`` is required and must differ from the
    input tree. Returns the number of reports written.
    """
    if not input_dir.is_dir():
        raise SystemExit(f"input directory not found: {input_dir}")
    if not in_place:
        if output_dir is None:
            raise SystemExit("--output is required unless --in-place is set")
        if output_dir.resolve() == input_dir.resolve():
            raise SystemExit("--output must differ from --input; use --in-place")

    written = 0
    for source in iter_reports(input_dir):
        report = _read_report(source)
        if report is None:
            continue
        normalize_report(
            report,
            hardware=hardware,
            machine_type=machine_type,
            accelerator_count=accelerator_count,
            replicas=replicas,
        )
        if in_place:
            destination = source
        else:
            destination = output_dir / source.relative_to(input_dir)
        _write_report(destination, report)
        written += 1
        print(f"normalized {source} -> {destination}")
    return written


def _parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize BR0.2 reports for CPU hardware and TPOT parity.",
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="Directory to scan recursively for benchmark_report_v0.2* files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Destination root. Required unless --in-place is set.",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Rewrite reports under --input instead of a separate output tree.",
    )
    parser.add_argument(
        "--hardware",
        help=(
            "Accelerator/hardware label, for example "
            "'Intel(R) Xeon(R) 6767P' or 'CPU'."
        ),
    )
    parser.add_argument(
        "--machine-type",
        help="Machine/node type recorded in scenario stack metadata.",
    )
    parser.add_argument(
        "--accelerator-count",
        type=int,
        help="Value for scenario.stack[*].standardized.accelerator.count.",
    )
    parser.add_argument(
        "--replicas",
        type=int,
        help="Value for scenario.stack[*].standardized.replicas.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    written = normalize_tree(
        args.input,
        args.output,
        in_place=args.in_place,
        hardware=args.hardware,
        machine_type=args.machine_type,
        accelerator_count=args.accelerator_count,
        replicas=args.replicas,
    )
    if written == 0:
        print(f"no BR0.2 reports found under {args.input}", file=sys.stderr)
        return 1
    print(f"normalized {written} report(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
