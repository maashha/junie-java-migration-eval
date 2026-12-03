# Migration results chart

![Migration results](migration-results-chart.png) — [SVG](migration-results-chart.svg)

Colour version: [PNG](migration-results-chart-color.png), [SVG](migration-results-chart-color.svg) — Junie `#257de0` (blue), OpenRewrite `#f47230` (orange); colour-blind safe pair (validated, CVD ΔE 26.6), values are direct-labelled.

Share of projects per tool for five migration metrics. One run per (project, tool),
17 projects with a valid Java 8 baseline. Bar labels are the exact counts.

| Metric | Junie | OpenRewrite | Definition (`runs.csv` column) |
|---|---|---|---|
| Build success | 17/17 | 4/17 | `build_success` — `mvn clean test` exits 0 under JDK 17 |
| Tests passed | 17/17 | 4/17 | build success and `tests_failed == 0` and `tests_errors == 0` |
| Java 17 verified | 15/17 | 12/17 | `java17_verified` — effective POM targets 17 and all main classes have major version 61 |
| Full success | 15/17 | 4/17 | `full_success` — all of the above and tests not weakened |
| Strict success | 9/17 | 3/17 | `strict_success` — full success and no test file changed |

**Source:** `results/_summaries/20261203T212509Z/runs.csv`, built by
`scripts/summarize.py` from `results/<project>/<tool>/run-NN/result.json`.

**Note on the data.** `tinify-java/junie/run-01` is excluded. It was a pilot run that
stopped at once with `Cannot find authorization` (no API key was set), so Junie made
no changes. The valid Junie run for this project is `run-02`. With the pilot
included, the Junie counts are out of 18: 18, 18, 15, 15, 9. The project
`coda-calibration-tool` is not in the chart because its baseline failed under JDK 8.
