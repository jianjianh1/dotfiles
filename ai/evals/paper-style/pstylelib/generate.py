"""Generate samples for one (split, iteration, condition)."""
from __future__ import annotations

import concurrent.futures as cf
import json
import shutil

from . import common as C
from . import runner
from . import tasks as TK


def run_dir(split, iteration, condition, task_id, sample):
    return C.WORK / split / ("iteration-%s" % iteration) / task_id / condition / ("run-%d" % sample)


def load_tasks(split):
    return [t for t in (C.load_json(C.TASKS) or {}).get(split, [])]


def load_sheet(task_id):
    return C.load_json(TK.sheet_path(task_id))


def snapshot_skill(split, iteration):
    """Freeze the candidate skill and overlay for this iteration (reused on resume)."""
    snap = C.WORK / split / ("iteration-%s" % iteration) / "skill-snapshot"
    if not snap.exists():
        shutil.copytree(C.SKILL_DIR, snap / "paper-style",
                        ignore=shutil.ignore_patterns("*.tmp"))
        shutil.copy2(C.OVERLAY, snap / "pipeline-overlay.md")
    return snap / "paper-style", (snap / "pipeline-overlay.md").read_text(encoding="utf-8")


def _one(task, sheet, sample, condition, rdir, skill_src, overlay):
    proj = runner.make_project(condition == "skill", skill_src, overlay)
    prompt = TK.generation_prompt(sheet)
    try:
        res = None
        for _attempt in range(2):
            res = runner.claude_generate(prompt, proj, "generate-%s" % condition)
            if res["text"] and not res["is_error"]:
                break
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "outputs").mkdir(exist_ok=True)
        (rdir / "outputs" / "output.md").write_text(res["text"], encoding="utf-8")
        (rdir / "transcript.jsonl").write_text("".join(res["raw"]), encoding="utf-8")
        meta = {k: res[k] for k in ("skills", "tool_uses", "tool_errors", "tools_available",
                                    "mcp_servers", "cost", "duration_ms", "usage", "is_error",
                                    "num_turns", "returncode")}
        meta.update({"task": task["id"], "sample": sample, "condition": condition, "prompt": prompt})
        C.save_json(rdir / "meta.json", meta)
        return task["id"], sample, bool(res["text"])
    finally:
        shutil.rmtree(proj, ignore_errors=True)


def run(split, iteration, condition, samples=3, jobs=4, only=None):
    tasks = load_tasks(split)
    if only:
        tasks = [t for t in tasks if t["id"] in only]
    skill_src, overlay = (None, None)
    if condition == "skill":
        skill_src, overlay = snapshot_skill(split, iteration)
    work = []
    for t in tasks:
        sheet = load_sheet(t["id"])
        if not sheet:
            C.log("no fact sheet for", t["id"])
            continue
        for s in range(samples):
            rdir = run_dir(split, iteration, condition, t["id"], s)
            meta = C.load_json(rdir / "meta.json")
            if meta and not meta.get("is_error") and (rdir / "outputs" / "output.md").exists() and \
                    (rdir / "outputs" / "output.md").read_text(encoding="utf-8").strip():
                continue
            for stale in ("judge.json", "claims.json"):      # judged an error or an older draft
                if (rdir / stale).exists():
                    (rdir / stale).unlink()
            work.append((t, sheet, s, rdir))
    C.log("generating %d runs (%s, iteration %s, %s)" % (len(work), split, iteration, condition))
    done = 0
    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = [ex.submit(_one, t, sheet, s, condition, rdir, skill_src, overlay)
                for t, sheet, s, rdir in work]
        for fut in cf.as_completed(futs):
            tid, s, ok = fut.result()
            done += 1
            C.log("  [%d/%d] %s run-%d %s" % (done, len(work), tid, s, "ok" if ok else "EMPTY"))
    return 0
