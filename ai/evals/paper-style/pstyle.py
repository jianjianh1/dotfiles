#!/usr/bin/env python3
"""paper-style evaluation harness. See README.md in this directory.

Run with: uv run --with pypdf python -I ai/evals/paper-style/pstyle.py <command>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# -I (isolated mode) leaves the script directory off sys.path; add it back
# explicitly so only this trusted directory is importable.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pstyle.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("candidates", help="fetch OpenAlex candidates for both authors")
    p = sub.add_parser("select", help="rank candidates, download open-access PDFs, split")
    p.add_argument("--target", type=int, default=44, help="target-group papers to keep")
    p.add_argument("--controls", type=int, default=12)
    p = sub.add_parser("resplit", help="recompute splits and controls from downloaded papers")
    p.add_argument("--controls", type=int, default=12)
    sub.add_parser("extract", help="extract sectioned text from downloaded PDFs")
    p = sub.add_parser("show", help="print an extracted paper's sections")
    p.add_argument("paper")
    p.add_argument("--chars", type=int, default=600)
    p = sub.add_parser("dump", help="write extracted papers as markdown under $PAPER_STYLE_HOME/notes/papers")
    p.add_argument("--split", default="train")
    p = sub.add_parser("clean-units", help="deletion-only model cleanup of extracted units")
    p.add_argument("--split", nargs="*", help="limit to these splits (default: all)")
    p.add_argument("--jobs", type=int, default=6)
    sub.add_parser("profile", help="compute profile.json from the train split")
    p = sub.add_parser("lint", help="lint text files for slop patterns")
    p.add_argument("files", nargs="+")
    p.add_argument("--json", action="store_true")
    sub.add_parser("tasks", help="assign eval tasks to dev and test papers")
    p = sub.add_parser("factsheets", help="write and verify fact sheets")
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--only", nargs="*")
    p.add_argument("--force", action="store_true")
    sub.add_parser("probe", help="check generator and judge isolation")
    p = sub.add_parser("generate", help="generate samples for one iteration")
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--iteration", required=True)
    p.add_argument("--condition", choices=["skill", "baseline"], required=True)
    p.add_argument("--samples", type=int, default=3)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--only", nargs="*")
    p = sub.add_parser("judge", help="blind-judge generated samples against real text")
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--iteration", required=True)
    p.add_argument("--condition", choices=["skill", "baseline"], required=True)
    p.add_argument("--jobs", type=int, default=4)
    p = sub.add_parser("calibrate", help="judge real dev sections against controls")
    p.add_argument("--jobs", type=int, default=4)
    p = sub.add_parser("claims", help="small-model claim check of every sample")
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--iteration", required=True)
    p.add_argument("--condition", choices=["skill", "baseline"], required=True)
    p.add_argument("--jobs", type=int, default=4)
    p = sub.add_parser("score", help="score an iteration and write its report")
    p.add_argument("--split", choices=["dev", "test"], required=True)
    p.add_argument("--iteration", required=True)
    p.add_argument("--condition", choices=["skill", "baseline"], default="skill")
    p.add_argument("--compare", help="earlier iteration for a paired comparison")
    p = sub.add_parser("trigger", help="check that paper-style triggers on academic prompts only")
    p.add_argument("--iteration", required=True)
    p.add_argument("--jobs", type=int, default=4)
    sub.add_parser("status", help="model-call counts so far")
    sub.add_parser("leakcheck", help="check the skill files for text shared with dev or test units")
    sub.add_parser("selftest", help="offline check: lint fixtures and profile.json (no network)")

    args = ap.parse_args(argv)
    from pstylelib import cli
    return cli.dispatch(args)


if __name__ == "__main__":
    sys.exit(main())
