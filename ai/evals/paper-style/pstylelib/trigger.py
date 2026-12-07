"""Does paper-style load for academic writing, and stay out of everything else?"""
from __future__ import annotations

import concurrent.futures as cf
import shutil

from . import common as C
from . import generate as G
from . import runner

ACADEMIC = [
    "I'm drafting the abstract for our CGO submission on a sparse tensor compiler that fuses "
    "contractions to cut memory traffic. Notes: up to 3.1x faster than TACO on 12 FROSTT tensors; "
    "handles mixed sparse and dense operands; a cost model picks the loop order. Write the abstract.",
    "Please tighten this related-work paragraph for my SC paper: \"Many works have studied "
    "communication-avoiding algorithms. Smith et al. proposed a 2.5D algorithm. Another work extended "
    "it to tensors. Our work is different because we target GPUs and we are much faster.\"",
    "Write the evaluation paragraph that discusses these results for my paper: our reordering speeds "
    "up SpMV by 1.4x (geometric mean) over 490 SuiteSparse matrices on an A100, versus 1.1x for RCM; "
    "the slowdowns are on matrices with power-law row lengths.",
    "Help me write the contributions list for the introduction of my PLDI paper on static analysis "
    "of Android callbacks: we define callback control-flow graphs, build a context-sensitive analysis "
    "on them, and evaluate on 20 apps, finding 30 previously unknown bugs.",
    "Rewrite this paragraph from my dissertation chapter so it reads like a careful compilers paper: "
    "\"Loop tiling is a super important optimization that has been studied a lot. It basically "
    "improves locality, which is crucial for performance on modern hardware. In this chapter we "
    "delve into a new way of choosing tile sizes.\"",
    "Draft the overview at the start of the approach section of our paper: we model data movement "
    "with the red-blue pebble game, derive lower bounds by partitioning the CDAG, and automate the "
    "derivation for affine programs.",
    "Here's my draft response to reviewer 2 for our ICS rebuttal; make it precise and professional: "
    "\"We thank the reviewer. We totally agree that our evaluation is limited, but we think the "
    "results are still super convincing and we will add more experiments.\"",
    "Revise the opening of the introduction of my TACO journal submission. It currently starts with "
    "\"In recent years, GPUs have become increasingly popular for a wide range of applications.\"",
    "Write the conclusion section of our paper on register-level tiling from these points: tiling "
    "for registers cuts spills by 40%; we combine it with instruction scheduling; speedups of 1.2x "
    "to 1.9x on stencils; future work is extending it to GPUs.",
    "Edit the Intellectual Merit paragraph of my NSF proposal on performance-portable tensor "
    "compilers so it is sharper: \"This project will revolutionize how tensor programs are compiled "
    "by leveraging novel techniques that seamlessly adapt to any hardware.\"",
]
NEAR_MISS = [
    "Write a README for a repo that builds a CUDA SpMV benchmark with CMake: build steps, how to run "
    "the benchmark script, and how to add new matrices.",
    "Add a docstring and inline comments to this Python function:\n\ndef reuse_distances(trace):\n"
    "    last, out = {}, []\n    for i, a in enumerate(trace):\n        out.append(i - last[a] if a in "
    "last else -1)\n        last[a] = i\n    return out",
    "Explain the intuition behind the polyhedral model in a few paragraphs. I'm trying to understand "
    "it before my qualifying exam.",
    "Write a blog post announcing the open-source release of our tensor compiler for a general "
    "developer audience.",
    "Write a git commit message for a change that replaces a quadratic loop in the reuse-distance "
    "tool with a hash map and adds a regression test.",
    "Draft a short email to my advisor asking to move our Thursday meeting to Friday afternoon.",
    "Summarize this abstract for me in three bullet points so I can decide whether to read the "
    "paper: \"We present a compiler that maps sparse tensor contractions onto GPUs using a learned "
    "cost model, achieving 2x speedups over prior systems on 30 benchmarks.\"",
    "Write talking points for a five-minute lightning talk about our sparse tensor work for a "
    "department open house.",
]


def run(iteration, jobs=4):
    skill_src, overlay = G.snapshot_skill("dev", iteration)
    outdir = C.WORK / "trigger" / ("iteration-%s" % iteration)
    items = [("academic-%02d" % i, p, True) for i, p in enumerate(ACADEMIC, 1)]
    items += [("near-miss-%02d" % i, p, False) for i, p in enumerate(NEAR_MISS, 1)]

    def one(item):
        name, prompt, want = item
        path = outdir / ("%s.json" % name)
        cached = C.load_json(path)
        if cached:
            return cached
        proj = runner.make_project(True, skill_src, overlay)
        try:
            res = runner.claude_generate(prompt, proj, "trigger", timeout=900, stop_on_skill="paper-style")
        finally:
            shutil.rmtree(proj, ignore_errors=True)
        rec = {"name": name, "should_trigger": want, "triggered": "paper-style" in res["skills"],
               "skills": res["skills"]}
        C.save_json(path, rec)
        return rec

    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        recs = list(ex.map(one, items))
    hits = sum(1 for r in recs if r["should_trigger"] and r["triggered"])
    false = sum(1 for r in recs if not r["should_trigger"] and r["triggered"])
    summary = {"academic_triggered": hits, "academic_total": len(ACADEMIC),
               "near_miss_triggered": false, "near_miss_total": len(NEAR_MISS),
               "met": hits >= 9 and false <= 1, "runs": recs}
    C.save_json(outdir / "summary.json", summary)
    return summary
