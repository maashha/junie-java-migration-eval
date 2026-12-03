#!/usr/bin/env python3
"""Measure code readability (Scalabrino et al. model) for existing migration runs.

    python scripts/measure_readability.py --run results/tinify-java/junie/run-01
    python scripts/measure_readability.py --all            # every run without readability/

New migration runs are measured automatically by run_experiment.py. This script is
for runs made before the metric existed (or after installing the tool). It uses the
run's working copy and the file list from metadata.json, writes
`<run>/readability/` and leaves result.json untouched; summarize.py picks the
values up from `readability/readability.json`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _common import ROOT

from migration_eval import METHODS, readability
from migration_eval.config import ConfigError, load_experiment
from migration_eval.process import CommandRunner
from migration_eval.results import load_json


def measure_run(cfg, run: Path, dry_run: bool) -> str:
    result, meta = load_json(run / "result.json"), load_json(run / "metadata.json")
    if (run / readability.READABILITY_DIR).exists():
        return "skipped (readability/ already exists)"
    repo = Path(meta["work_copy"])
    files = (meta.get("diff") or {}).get("files")
    if files is None or not repo.is_dir():
        return f"skipped (no diff in metadata.json or working copy missing: {repo})"
    log = None if dry_run else run / readability.READABILITY_DIR / "commands.log"
    runner = CommandRunner(dry_run=dry_run, log_file=log)
    fields, _ = readability.measure(runner, cfg, repo, run, result["base_commit"], files)
    return (f"status={fields['readability_status']} paired={fields['readability_files_paired']} "
            f"before={fields['readability_before_mean']} after={fields['readability_after_mean']} "
            f"delta={fields['readability_delta_mean']}"
            + (f" error={fields['readability_error']}" if fields.get("readability_error") else ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--run", type=Path, action="append", help="results/<project>/<method>/run-NN (repeatable)")
    src.add_argument("--all", action="store_true", help="all migration runs in results_dir")
    ap.add_argument("--config", type=Path, default=ROOT / "config" / "experiment.yaml")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        cfg = load_experiment(args.config, ROOT)
    except ConfigError as e:
        sys.exit(f"configuration error: {e}")

    runs = args.run or sorted(d.parent for m in METHODS
                              for d in cfg.results_dir.glob(f"*/{m}/run-*/result.json"))
    for run in runs:
        print(f"{run}: {measure_run(cfg, run.resolve(), args.dry_run)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
