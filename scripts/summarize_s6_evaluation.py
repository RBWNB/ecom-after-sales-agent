#!/usr/bin/env python3
"""Report S6 metrics from frozen JSON and verified evidence without calling services."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from tempfile import mkstemp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent" / "src"))

from after_sales_agent.evaluation.s6_metrics import summarize_evaluation


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("s6_input_json_invalid")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("s6_input_json_invalid")


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys,
                      parse_constant=_reject_constant)


def _publish(path: Path, payload: str) -> None:
    """Write a private report and publish it atomically without overwriting any path."""
    descriptor, temporary_name = mkstemp(prefix=".s6-report-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    """Return zero when a report is produced, irrespective of its assessment status."""
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--manifest", required=True, type=Path, help="Frozen S6 sample manifest JSON")
    parser.add_argument("--evidence", required=True, type=Path, help="Verified S6 evidence digest JSON")
    parser.add_argument("--output", type=Path, help="New report path in an existing directory (default: stdout)")
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError:
        print("s6_cli_arguments_invalid", file=sys.stderr)
        return 2
    try:
        manifest, evidence = _read_json(args.manifest), _read_json(args.evidence)
    except OSError:
        print("s6_input_unreadable", file=sys.stderr)
        return 2
    except (ValueError, RecursionError):
        print("s6_input_json_invalid", file=sys.stderr)
        return 2
    try:
        report = summarize_evaluation(manifest, evidence)
    except (TypeError, ValueError, RecursionError) as error:
        code = str(error)
        print(code if re.fullmatch(r"s6_[a-z_]{1,80}", code) else "s6_inputs_invalid", file=sys.stderr)
        return 2
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    try:
        if args.output is None:
            print(payload, end="", flush=True)
        else:
            _publish(args.output, payload)
    except FileExistsError:
        print("s6_output_exists", file=sys.stderr)
        return 2
    except OSError:
        print("s6_output_unwritable", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
