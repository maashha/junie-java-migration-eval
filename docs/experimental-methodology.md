# Experimental Methodology

Rendered versions: [SVG](experimental-methodology.svg), [PNG](experimental-methodology.png).

```mermaid
%%{init: {"theme": "base", "themeVariables": {"background": "#ffffff", "primaryColor": "#ffffff", "primaryTextColor": "#000000", "primaryBorderColor": "#000000", "lineColor": "#000000", "fontFamily": "Arial, Helvetica, sans-serif", "fontSize": "18px"}}}%%
flowchart LR
    SEL["<b>Repository selection</b><br/>MigrationBench"]
    BASE["<b>Baseline validation</b><br/>Java 8"]
    JUN["<b>Junie</b>"]
    OR["<b>OpenRewrite</b>"]
    VER["<b>Independent verification</b><br/>Java 17"]
    COR["<b>Correctness</b>"]
    REA["<b>Readability</b>"]
    EFF["<b>Efficiency</b>"]
    CMP["<b>Comparison</b>"]

    SEL --> BASE
    BASE --> JUN & OR
    JUN & OR --> VER
    VER --> COR & REA & EFF
    COR & REA & EFF --> CMP
```

## Correspondence to the implementation

Details behind each box (not shown on the slide):

| Step | Implementation |
|---|---|
| Repository selection | `config/projects.yaml` — 18 Maven projects from `AmazonScience/migration-bench-java-selected`, each pinned to its MigrationBench `base_commit` (`scripts/prepare.py`, `git.py`) |
| Baseline validation | `pipeline.run_baseline` — original project under JDK 8, `mvn -B -ntp clean test`; projects without a valid baseline get no migration runs |
| Isolated checkout per run | `git.create_checkout` — fresh `git clone --no-hardlinks` of `base_commit` for every run, verified HEAD and clean tree |
| Junie | `junie.py` — Junie CLI, model `gpt-6.1-sol`, effort `medium`, prompt `prompts/java8-to-java17.txt` |
| OpenRewrite | `openrewrite.py` — `rewrite-maven-plugin` 6.46.1, recipe `org.openrewrite.java.migrate.UpgradeToJava17` |
| Independent verification | `evaluator.evaluate` (same for both methods, JDK 17): `mvn clean test`, Surefire/Failsafe reports, Java 17 check via effective POM + class-file major version 61 (`java_target.py`); test-file changes from `git.diff` (`results.analyse_test_changes`) |
| Correctness | `build_success`, tests passed, `java17_verified`, `full_success` (tests may be adapted but not weakened: no deleted test files, no fewer `@Test` methods or assertions, no `@Ignore`/`@Disabled`, test count ≥ baseline), `strict_success` (additionally no test file changed) — `results.py` |
| Readability | `readability.py` — Scalabrino et al. model (`rsm.jar`) on changed Java files, `base_commit` vs migrated version |
| Efficiency | `migration_duration_seconds`, `time_to_success_seconds`, `llm_cost_usd` (Junie `llmUsage`; OpenRewrite = 0) — `pipeline.py`, `summary.py` |
| Comparison | `summary.py` / `scripts/summarize.py` — side-by-side Junie vs OpenRewrite (`summary.md`, `summary.csv`, `runs.csv`) |
