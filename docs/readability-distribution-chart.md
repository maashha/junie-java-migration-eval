# Readability distribution chart

![Readability distribution](readability-distribution-chart.png) — [SVG](readability-distribution-chart.svg)

Colour version: [PNG](readability-distribution-chart-color.png), [SVG](readability-distribution-chart-color.svg) — Junie `#257de0` (blue), OpenRewrite `#f47230` (orange); colour-blind safe pair (validated, CVD ΔE 26.6), values are direct-labelled.

Per-file change of code readability, Δ = score after migration − score before
(Scalabrino et al. model, score in [0, 1], higher = more readable). Only Java files
that the tool changed in main sources and that got a score both before and after are
included. Test sources are excluded, and so are files without methods (no score).

- **Left: direction of change.** Share of files with Δ > 0 (improved), Δ = 0 (unchanged)
  and Δ < 0 (worsened). Bar labels are file counts.
- **Right: per-file Δ.** Each circle is one file (horizontal jitter only). The box is
  the interquartile range, the thick line is the median, and the whiskers go from
  minimum to maximum.

| | Junie | OpenRewrite |
|---|---|---|
| files (projects) | 25 (4) | 106 (12) |
| improved / unchanged / worsened | 1 / 23 / 1 | 26 / 51 / 29 |
| median Δ | 0.0000 | 0.0000 |
| interquartile range | 0.0000 … 0.0000 | −0.0007 … 0.0001 |
| min … max | −0.0040 … +0.0023 | −0.0568 … +0.0466 |

**Source:** `results/<project>/<tool>/run-NN/readability/readability.json`, field
`files[].delta` (scores rounded to 4 decimals by the harness). "Unchanged" means
Δ = 0.0000 exactly; no tolerance threshold is applied.

**Limitations.**
- Junie changed main-source Java files in only 4 of 17 projects. In most runs it
  edited only build files and tests, so its sample is small (25 files).
- The model parses Java at language level 8. Of the 22 OpenRewrite files with
  |Δ| ≥ 0.01, 20 contain Java 9+ syntax that OpenRewrite introduced (e.g. pattern
  matching for `instanceof`). Their scores are less reliable.
- All changes are small compared with the spread of scores between files (SD ≈ 0.17).
