"""Code readability of migrated code with the Scalabrino et al. readability model.

Tool: `rsm.jar` + `readability.classifier` from "A Comprehensive Model for Code
Readability" (Scalabrino, Linares-Vásquez, Oliveto, Poshyvanyk; JSEP 2018),
https://dibt.unimol.it/report/readability/. For a Java file the tool reports the mean
readability of its methods, a probability-like score in [0, 1] (higher = more
readable). Files without methods (e.g. constant interfaces) get `NaN` -> unscored.

What is measured per migration run: every `.java` file the migration changed
(`src/test/**` excluded unless `readability.include_test_sources`):

* modified files are scored *before* (content at base_commit) and *after* the
  migration, in a single tool invocation; the paired delta is the main signal;
* added (and renamed) files have no "before" and are reported separately;
* deleted files are ignored.

Validity caveat: the tool parses with Eclipse JDT at language level JLS8. Java 9+
syntax (records, switch expressions, text blocks, pattern matching, sealed types)
is parsed with error recovery, so scores of such files are less reliable. Those files
are flagged (`post_java8_syntax`) and an additional delta without them is reported.

Outputs in `<run>/readability/`: `readability.json` (summary + per-file rows),
`files.csv`, `scores.tsv` (raw tool output), `before/` (base versions), tool logs.
"""

from __future__ import annotations

import csv
import hashlib
import math
import re
import statistics
import tarfile
from pathlib import Path

from .config import ExperimentConfig, ReadabilityConfig
from .process import CommandRunner, java_env, utc_now
from .results import load_json, write_json

READABILITY_DIR = "readability"
TOOL_NAME = "Scalabrino et al. readability model (rsm.jar, JSEP 2018)"
_ARCHIVE_CHUNK = 200   # paths per `git archive` call (keeps the command line short)

# Java 9+ constructs the JLS8 parser cannot parse exactly (heuristic, comments not stripped).
POST_JAVA8_SYNTAX = {
    "text_block": re.compile(r'"""'),
    "record": re.compile(r"(?m)^\s*(?:(?:public|protected|private|static|final|abstract)\s+)*record\s+\w+\s*[(<]"),
    "switch_arrow": re.compile(r"(?m)^\s*(?:case\b[^\n;:]*|default\s*)->"),
    "yield": re.compile(r"(?m)^\s*yield\s+[^=;]"),
    "instanceof_pattern": re.compile(r"\binstanceof\s+(?:final\s+)?[\w.]+(?:<[^>]*>)?\s+[a-z_]\w*\s*[)&|;?:]"),
    "sealed": re.compile(r"\b(?:sealed|non-sealed)\s+(?:class|interface|abstract)|\bpermits\s+\w"),
}

RESULT_FIELDS = (
    "readability_status", "readability_java_files_changed", "readability_files_paired",
    "readability_before_mean", "readability_after_mean", "readability_delta_mean",
    "readability_delta_median", "readability_files_improved", "readability_files_worsened",
    "readability_added_files", "readability_added_mean", "readability_files_unscored",
    "readability_files_post_java8_syntax", "readability_delta_mean_java8_syntax_only",
    "readability_error",
)


def detect_post_java8_syntax(text: str) -> list[str]:
    return [name for name, rx in POST_JAVA8_SYNTAX.items() if rx.search(text)]


def select_files(diff_files: list[dict], include_tests: bool = False) -> tuple[list[str], list[str]]:
    """(modified, added) `.java` paths from DiffStats.files; renames count as added."""
    modified, added = [], []
    for f in diff_files:
        path, status = f["path"], (f.get("status") or "?")[:1]
        if not path.endswith(".java") or (not include_tests and "src/test/" in path):
            continue
        if status == "M":
            modified.append(path)
        elif status in ("A", "R", "C"):
            added.append(path)
    return sorted(modified), sorted(added)


def parse_scores(tsv: str) -> dict[str, float | None]:
    """Parse the tool's `file<TAB>readability` output; NaN/unparseable -> None."""
    scores: dict[str, float | None] = {}
    for line in tsv.splitlines():
        parts = line.rstrip("\r").rsplit("\t", 1)
        if len(parts) != 2 or parts[0] == "file":
            continue
        try:
            value = float(parts[1])
        except ValueError:
            continue
        scores[parts[0]] = value if math.isfinite(value) else None
    return scores


def _r(x: float | None) -> float | None:
    return round(x, 4) if x is not None else None


def _mean(xs: list[float]) -> float | None:
    return _r(statistics.fmean(xs)) if xs else None


def aggregate(rows: list[dict]) -> dict:
    """Run-level readability fields from per-file rows."""
    paired = [r for r in rows if r["kind"] == "modified" and r["before"] is not None and r["after"] is not None]
    added = [r for r in rows if r["kind"] == "added" and r["after"] is not None]
    deltas = [r["after"] - r["before"] for r in paired]
    clean = [r["after"] - r["before"] for r in paired if not r["post_java8_syntax"]]
    return {
        "readability_java_files_changed": len(rows),
        "readability_files_paired": len(paired),
        "readability_before_mean": _mean([r["before"] for r in paired]),
        "readability_after_mean": _mean([r["after"] for r in paired]),
        "readability_delta_mean": _mean(deltas),
        "readability_delta_median": _r(statistics.median(deltas)) if deltas else None,
        "readability_files_improved": sum(1 for d in deltas if d > 0),
        "readability_files_worsened": sum(1 for d in deltas if d < 0),
        "readability_added_files": sum(1 for r in rows if r["kind"] == "added"),
        "readability_added_mean": _mean([r["after"] for r in added]),
        "readability_files_unscored": sum(
            1 for r in rows if r["after"] is None or (r["kind"] == "modified" and r["before"] is None)),
        "readability_files_post_java8_syntax": sum(1 for r in rows if r["post_java8_syntax"]),
        "readability_delta_mean_java8_syntax_only": _mean(clean),
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_base_versions(runner: CommandRunner, repo: Path, base_commit: str, paths: list[str],
                           out_dir: Path) -> None:
    """Write the base_commit version of `paths` under `out_dir` (working copy untouched)."""
    out_dir.mkdir()
    for i in range(0, len(paths), _ARCHIVE_CHUNK):
        tar = out_dir.parent / f"before-{i // _ARCHIVE_CHUNK + 1:03d}.tar"
        res = runner.run(["git", "archive", "--format=tar", "-o", str(tar), base_commit, "--",
                          *paths[i:i + _ARCHIVE_CHUNK]], repo)
        if not res.ok:
            raise RuntimeError(f"git archive of base versions failed (exit {res.exit_code}, {res.error})")
        with tarfile.open(tar) as tf:
            if hasattr(tarfile, "data_filter"):
                tf.extractall(out_dir, filter="data")
            else:  # pragma: no cover - Python < 3.11.4
                tf.extractall(out_dir)
        tar.unlink()


def _run_tool(runner: CommandRunner, rc: ReadabilityConfig, java_home: Path, files: list[Path],
              out: Path, tag: str) -> tuple[dict, dict[str, float | None]]:
    list_file = out / f"{tag}.files.txt"
    list_file.write_text("".join(f"{p}\n" for p in files), encoding="utf-8")
    tsv = out / f"{tag}.tsv"
    env, overrides = java_env(java_home)
    # Run from the tool directory: it resolves resources relative to the working directory.
    res = runner.run([str(java_home / "bin" / "java"), *rc.jvm_args, "-jar", str(rc.jar),
                      f"--classifier={rc.classifier}", f"--outputFile={tsv}", f"--inputFile={list_file}"],
                     rc.jar.parent, stdout_path=out / f"{tag}.stdout.log", stderr_path=out / f"{tag}.stderr.log",
                     env=env, env_overrides_for_log=overrides, timeout=rc.timeout_minutes * 60)
    scores = parse_scores(tsv.read_text(encoding="utf-8", errors="replace")) if tsv.is_file() else {}
    return res.to_dict(), scores


def measure(runner: CommandRunner, cfg: ExperimentConfig, repo: Path, rdir: Path, base_commit: str,
            diff_files: list[dict]) -> tuple[dict, dict]:
    """Score changed Java files before/after. Returns (result fields, metadata).

    Never raises for tool problems: they are recorded in `readability_status`.
    """
    rc = cfg.readability
    fields: dict = {k: None for k in RESULT_FIELDS}
    if rc is None or not rc.enabled:
        fields["readability_status"] = "disabled"
        return fields, {}
    meta: dict = {"tool": TOOL_NAME, "jar": str(rc.jar), "classifier": str(rc.classifier),
                  "include_test_sources": rc.include_test_sources, "started_at": utc_now()}
    missing = [str(p) for p in (rc.jar, rc.classifier) if not p.is_file()]
    java_home = Path(rc.java_home or cfg.baseline_jdk or "$JAVA8_HOME")
    if not runner.dry_run and (missing or not (java_home / "bin" / "java").exists()):
        fields["readability_status"] = "tool_missing"
        fields["readability_error"] = ("not found: " + ", ".join(missing)) if missing \
            else f"java not found in {java_home}"
        return fields, meta

    modified, added = select_files(diff_files, rc.include_test_sources)
    if runner.dry_run:
        runner.run(["git", "archive", "--format=tar", "-o", "<before.tar>", base_commit, "--", *modified], repo)
        runner.run([str(java_home / "bin" / "java"), *rc.jvm_args, "-jar", str(rc.jar),
                    f"--classifier={rc.classifier}", "--outputFile=<scores.tsv>", "--inputFile=<files.txt>"],
                   rc.jar.parent)
        fields["readability_status"] = "dry_run"
        return fields, meta
    meta.update({"jar_sha256": _sha256(rc.jar), "classifier_sha256": _sha256(rc.classifier),
                 "java_home": str(java_home), "jvm_args": list(rc.jvm_args)})
    out = rdir / READABILITY_DIR
    out.mkdir(exist_ok=True)            # may already hold a commands.log (measure_readability.py)
    if (out / "readability.json").exists() or (out / "before").exists():
        raise FileExistsError(f"{out} already holds a readability measurement; results are never overwritten")
    if not modified and not added:
        fields.update(aggregate([]), readability_status="no_java_changes")
        write_json(out / "readability.json", {**fields, "tool": meta, "files": []})
        return fields, meta
    before_dir = out / "before"
    if modified:
        _extract_base_versions(runner, repo, base_commit, modified, before_dir)
    after = {p: repo / p for p in modified + added if (repo / p).is_file()}
    before = {p: before_dir / p for p in modified if (before_dir / p).is_file()}
    targets = [*after.values(), *before.values()]

    proc, scores = _run_tool(runner, rc, java_home, targets, out, "scores")
    attempts = [proc]
    pending = [t for t in targets if str(t) not in scores]
    if pending and scores:
        # The tool stops at the first file it cannot process; retry the rest one by one.
        for i, t in enumerate(pending):
            p, s = _run_tool(runner, rc, java_home, [t], out, f"retry-{i + 1:03d}")
            attempts.append(p)
            scores.update(s)
    meta["tool_runs"] = attempts

    rows = []
    for path in modified + added:
        kind = "modified" if path in modified else "added"
        a = scores.get(str(after[path])) if path in after else None
        b = scores.get(str(before[path])) if path in before else None
        text = after[path].read_text(encoding="utf-8", errors="replace") if path in after else ""
        rows.append({"path": path, "kind": kind, "before": _r(b), "after": _r(a),
                     "delta": _r(a - b) if a is not None and b is not None else None,
                     "post_java8_syntax": detect_post_java8_syntax(text)})
    fields.update(aggregate(rows))
    failed = [str(t) for t in targets if str(t) not in scores]
    if not scores:
        fields["readability_status"] = "tool_error"
        fields["readability_error"] = (f"tool produced no scores (exit {proc.get('exit_code')}, "
                                       f"timed_out={proc.get('timed_out')}); see {out}/scores.stderr.log")
    else:
        fields["readability_status"] = "partial" if failed else "ok"
        if failed:
            fields["readability_error"] = f"{len(failed)} file(s) could not be scored by the tool"
    meta.update({"failed_files": failed, "finished_at": utc_now()})

    write_json(out / "readability.json", {**fields, "tool": meta, "files": rows})
    with (out / "files.csv").open("x", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["path", "kind", "before", "after", "delta", "post_java8_syntax"])
        w.writeheader()
        for r in rows:
            w.writerow({**r, "post_java8_syntax": ";".join(r["post_java8_syntax"])})
    return fields, meta


def ensure_readability(r: dict) -> dict:
    """Fill readability fields for older results from `<run>/readability/readability.json`."""
    if r.get("readability_status") is None and r.get("_path"):
        p = Path(r["_path"]) / READABILITY_DIR / "readability.json"
        if p.is_file():
            data = load_json(p)
            r.update({k: data.get(k) for k in RESULT_FIELDS})
    return r
