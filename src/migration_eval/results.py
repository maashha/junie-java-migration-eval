"""Result layout, schema helpers and the success definition.

    results/<project>/baseline/run-NN/      validation of the original Java 8 project
    results/<project>/<method>/run-NN/      one migration run (method: junie | openrewrite)

Run directories are created exclusively and files are opened with mode "x": an
existing result is never overwritten.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

RESULT_SCHEMA_VERSION = 1
_RUN_RE = re.compile(r"^run-(\d+)$")


def run_dir(results_dir: Path, project: str, method: str, run_id: int) -> Path:
    return results_dir / project / method / f"run-{run_id:02d}"


def existing_run_ids(*parents: Path) -> set[int]:
    ids: set[int] = set()
    for parent in parents:
        if parent.is_dir():
            for d in parent.iterdir():
                m = _RUN_RE.match(d.name)
                if m:
                    ids.add(int(m.group(1)))
    return ids


def next_run_id(results_dir: Path, work_dir: Path, project: str, method: str) -> int:
    """Next free id, considering both results and work copies (both must be new)."""
    used = existing_run_ids(results_dir / project / method, work_dir / project / method)
    return max(used, default=0) + 1


def write_json(path: Path, data: Any) -> None:
    with path.open("x", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=False, default=str)
        fh.write("\n")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def iter_results(results_dir: Path) -> Iterable[dict]:
    for p in sorted(results_dir.glob("*/*/run-*/result.json")):
        try:
            data = load_json(p)
        except (json.JSONDecodeError, OSError):
            continue
        data["_path"] = str(p.parent)
        yield data


def latest_baseline(results_dir: Path, project: str) -> dict | None:
    """Most recent completed baseline result for `project` (highest run id)."""
    base = results_dir / project / "baseline"
    for rid in sorted(existing_run_ids(base), reverse=True):
        p = run_dir(results_dir, project, "baseline", rid) / "result.json"
        if p.is_file():
            data = load_json(p)
            data["_path"] = str(p.parent)
            return data
    return None


# ------------------------------------------------------------------ definitions

FULL_SUCCESS_DEFINITION = (
    "full_success := build_success AND tests_failed == 0 AND tests_errors == 0 "
    "AND java17_verified AND NOT tests_weakened  (evaluated with JDK 17 by the common evaluator). "
    "Test files may be adapted, but tests_weakened is set if a file under src/test/ was deleted, "
    "a test file has fewer @Test methods or fewer assertion lines than before, @Ignore/@Disabled "
    "was added, or tests_total < baseline_tests_total"
)
STRICT_SUCCESS_DEFINITION = (
    "strict_success := full_success AND test_files_modified == 0 (no file under src/test/ added, "
    "deleted, renamed or changed in content; whitespace/line-ending changes and newly added "
    "test classes (*Test/*Tests/*IT/Test*.java) are allowed)"
)


TEST_PATH_MARKER = "src/test/"
NEW_TEST_CLASS_RE = re.compile(
    r"src/test/(java|kotlin|groovy)/.*/(Test\w*|\w*(Test|Tests|TestCase|IT))\.(java|kt|groovy)$")
TEST_METHOD_RE = re.compile(r"@(Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b")
ASSERTION_RE = re.compile(r"\b(assert\w*|verify\w*|fail|expect\w*)\s*\(")
DISABLED_RE = re.compile(r"@(Ignore|Disabled\w*)\b")


def _count(rx: re.Pattern, lines: list[str]) -> int:
    return sum(1 for x in lines if rx.search(x))


def _weakening(f: dict) -> list[str]:
    """Reasons why the change of one test file weakens the test suite (empty = not weakened)."""
    path = f["path"]
    if f["kind"] == "D":
        return [f"{path}: deleted"]
    reasons = []
    for label, rx in (("@Test methods", TEST_METHOD_RE), ("assertion lines", ASSERTION_RE)):
        before, after = _count(rx, f["minus_raw"]), _count(rx, f["plus_raw"])
        if after < before:
            reasons.append(f"{path}: {label} -{before - after}")
    added = _count(DISABLED_RE, f["plus_raw"]) - _count(DISABLED_RE, f["minus_raw"])
    if added > 0:
        reasons.append(f"{path}: @Ignore/@Disabled +{added}")
    return reasons


def analyse_test_changes(diff_text: str) -> dict:
    """Classify changed files under src/test/.

    Whitespace-only changes and new test classes do not count as modifications.
    A modification *weakens* the tests if a file is deleted, or a file loses @Test methods
    or assertion lines (counted on the changed lines), or gains @Ignore/@Disabled.
    """
    files: dict[str, dict] = {}
    cur: dict | None = None
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[-1]
            cur = files.setdefault(path, {"path": path, "kind": "M", "minus": [], "plus": [],
                                          "minus_raw": [], "plus_raw": []}) \
                if TEST_PATH_MARKER in line else None
            continue
        if cur is None:
            continue
        if line.startswith("new file mode"):
            cur["kind"] = "A"
        elif line.startswith("deleted file mode"):
            cur["kind"] = "D"
        elif line.startswith(("rename from", "copy from")):
            cur["kind"] = "R"
        elif line.startswith("Binary files"):
            cur["kind"] = "B"
        elif line.startswith(("+++", "---")):
            continue
        elif line.startswith("-"):
            cur["minus"].append("".join(line[1:].split()))
            cur["minus_raw"].append(line[1:])
        elif line.startswith("+"):
            cur["plus"].append("".join(line[1:].split()))
            cur["plus_raw"].append(line[1:])
    modified, whitespace_only, new_tests, weakening = [], [], [], []
    for f in files.values():
        entry = {"path": f["path"], "kind": f["kind"]}
        if f["kind"] == "A" and NEW_TEST_CLASS_RE.search(f["path"]):
            new_tests.append(entry)
        elif f["kind"] == "M" and sorted(x for x in f["minus"] if x) == sorted(x for x in f["plus"] if x):
            whitespace_only.append(entry)
        else:
            modified.append(entry)
            weakening += _weakening(f)
    return {"test_files_modified": len(modified),
            "test_files_deleted": sum(1 for f in modified if f["kind"] == "D"),
            "test_files_added": sum(1 for f in modified if f["kind"] == "A"),
            "test_classes_added": len(new_tests),
            "test_files_whitespace_only": len(whitespace_only),
            "test_weakening_reasons": weakening,
            "modified_test_files": [f["path"] for f in modified],
            "added_test_classes": [f["path"] for f in new_tests]}


def ensure_test_changes(r: dict) -> dict:
    """(Re)compute test-change fields from git.diff for results written before a field existed."""
    if r.get("test_weakening_reasons") is None and r.get("_path"):
        diff = Path(r["_path"]) / "git.diff"
        if diff.is_file():
            r.update(analyse_test_changes(diff.read_text(encoding="utf-8", errors="replace")))
    return r


def test_count_reduced(r: dict) -> bool:
    base = r.get("baseline_tests_total")
    return base is not None and (r.get("tests_total") or 0) < base


def tests_weakened(r: dict) -> bool:
    ensure_test_changes(r)
    return bool(r.get("test_weakening_reasons")) or test_count_reduced(r)


def tests_pass(r: dict) -> bool:
    return bool(r.get("build_success")) and r.get("tests_failed") == 0 and r.get("tests_errors") == 0


def is_full_success(r: dict) -> bool:
    ensure_test_changes(r)
    return tests_pass(r) and bool(r.get("java17_verified")) and r.get("test_weakening_reasons") is not None \
        and not tests_weakened(r)


def is_strict_success(r: dict) -> bool:
    return is_full_success(r) and r.get("test_files_modified") == 0


def test_failure_category(r: dict) -> str | None:
    """Category for a run whose only problem is the test suite (None if the tests are fine)."""
    if test_count_reduced(r):
        return "test_count_reduced"
    if tests_weakened(r):
        return "tests_weakened"
    return None
