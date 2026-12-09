"""Research reports, company Before-vs-After Upgrade Scorecards, and Trait Genome exports."""
from md_harness.report.genome import build_trait_genome, diff_genomes
from md_harness.report.markdown import fmt_rate, render_run_report
from md_harness.report.scorecard import build_scorecard, render_scorecard_markdown

__all__ = [
    "build_scorecard",
    "build_trait_genome",
    "diff_genomes",
    "fmt_rate",
    "render_run_report",
    "render_scorecard_markdown",
]
