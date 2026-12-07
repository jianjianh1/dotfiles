"""Command implementations for pstyle.py."""
from __future__ import annotations

import json
import re
from collections import Counter

from . import common as C


def cmd_candidates(args) -> int:
    from . import corpus
    cands = corpus.fetch_candidates()
    elig = [r for r in cands if not r["ineligible"]]
    print("candidates: %d, eligible: %d, joint eligible: %d" % (
        len(cands), len(elig), sum(r["joint"] for r in elig)))
    print("eligible by author:", Counter(corpus.author_key(r) for r in elig))
    print("eligible with arXiv id:", sum(bool(r["arxiv"]) for r in elig))
    print("eligible with non-publisher OA pdf:",
          sum(any(not u["blocked"] for u in r["pdf_urls"]) for r in elig))
    reasons = Counter(w for r in cands for w in r["ineligible"])
    print("ineligibility reasons:", reasons.most_common())
    return 0


def _extract_ok(rec, path) -> list:
    """Extract now so papers that parse badly are replaced by the next candidate."""
    from . import extract
    try:
        doc = extract.extract_paper(str(path), {"id": rec["openalex"], "title": rec["title"], "split": None})
    except Exception as err:
        return ["extraction error: %s" % err]
    problems = extract.quality_problems(doc)
    if not problems:
        C.save_json(C.TEXT / ("%s.json" % rec["openalex"]), doc)
    return problems


def cmd_select(args) -> int:
    from . import corpus, controls
    cands = C.load_json(C.CORPUS / "candidates.json")
    if not cands:
        C.log("run `pstyle.py candidates` first")
        return 1
    corpus.merge_semantic_scholar(cands)
    ranked = corpus.rank_candidates(cands)
    selected, missing = [], []
    cache_path = C.CORPUS / "arxiv_cache.json"
    cache = C.load_json(cache_path, {})
    for rec in ranked:
        if len(selected) >= args.target:
            break
        if not rec.get("arxiv"):
            if rec["openalex"] in cache:
                rec["arxiv"] = cache[rec["openalex"]]
            else:
                surnames = [a["name"].split()[-1] for a in rec["authors"] if a.get("name")]
                rec["arxiv"] = corpus.arxiv_search_title(rec["title"], surnames)
                cache[rec["openalex"]] = rec["arxiv"]
                C.save_json(cache_path, cache)
        C.log("[%d/%d] %s (%s) %s" % (len(selected) + 1, args.target, rec["openalex"],
                                       rec["year"], rec["title"][:70]))
        path = corpus.download_pdf(rec)
        if path is None:
            missing.append(rec)
            continue
        problems = _extract_ok(rec, path)
        if problems:
            C.log("  rejected after extraction: %s" % problems)
            rec["rejected"] = problems
            continue
        rec["pdf_path"] = str(path)
        selected.append(rec)
    ctrl = controls.select_controls(selected, cands, n=args.controls, check=_extract_ok)
    _write_manifest(selected, ctrl, missing)
    return 0


def cmd_resplit(args) -> int:
    """Recompute splits and controls from already-downloaded papers."""
    from . import controls
    sel = C.load_json(C.CORPUS / "selected.json", [])
    cands = C.load_json(C.CORPUS / "candidates.json", [])
    old = C.load_json(C.MANIFEST, {}) or {}
    target = [r for r in sel if any((r.get("roles") or {}).values())]
    ctrl = controls.select_controls(target, cands, n=args.controls, check=_extract_ok)
    missing = [{"openalex": m["openalex"], "doi": m["doi"], "title": m["title"], "year": m["year"]}
               for m in old.get("missing_open_access", [])]
    _write_manifest(target, ctrl, missing, raw_missing=False)
    return 0


def _write_manifest(selected, ctrl, missing, raw_missing=True) -> None:
    from . import corpus
    train, dev, test = corpus.split_papers(selected)
    manifest = {
        "note": "Metadata only. Paper text stays in $PAPER_STYLE_HOME/corpus.",
        "authors": corpus.AUTHORS,
        "papers": [],
        "missing_open_access": [
            {"openalex": r["openalex"], "doi": r["doi"], "title": r["title"], "year": r["year"]}
            for r in missing] if raw_missing else missing,
    }
    for split, group in (("train", train), ("dev", dev), ("test", test), ("control", ctrl)):
        for r in group:
            manifest["papers"].append({
                "id": r["openalex"], "split": split, "doi": r["doi"], "arxiv": r.get("arxiv"),
                "title": r["title"], "year": r["year"], "venue": r.get("venue"),
                "n_authors": r["n_authors"], "group": corpus.author_key(r) if split != "control" else "control",
                "roles": r.get("roles"), "cited_by": r["cited_by"], "pdf_source": r.get("pdf_source"),
            })
    C.save_json(C.MANIFEST, manifest)
    C.save_json(C.CORPUS / "selected.json", selected + ctrl)
    for p in manifest["papers"]:
        doc = C.load_json(C.TEXT / ("%s.json" % p["id"]))
        if doc:
            doc["split"] = p["split"]
            C.save_json(C.TEXT / ("%s.json" % p["id"]), doc)
    print("selected %d target papers (train %d, dev %d, test %d), %d controls; "
          "%d ranked papers had no open-access copy" % (
              len(selected), len(train), len(dev), len(test), len(ctrl), len(missing)))


def cmd_extract(args) -> int:
    from . import extract
    manifest = C.load_json(C.MANIFEST)
    selected = {r["openalex"]: r for r in C.load_json(C.CORPUS / "selected.json", [])}
    ok = 0
    for paper in manifest["papers"]:
        rec = selected.get(paper["id"])
        if not rec or not rec.get("pdf_path"):
            C.log("no PDF for", paper["id"])
            continue
        doc = extract.extract_paper(rec["pdf_path"], paper)
        C.save_json(C.TEXT / ("%s.json" % paper["id"]), doc)
        groups = Counter(s["group"] for s in doc["sections"])
        C.log("%s %-8s %4d paras  %s" % (paper["id"], paper["split"],
                                         sum(len(s["paragraphs"]) for s in doc["sections"]),
                                         dict(groups)))
        ok += 1
    print("extracted %d papers" % ok)
    return 0


def cmd_show(args) -> int:
    doc = C.load_json(C.TEXT / ("%s.json" % args.paper))
    if not doc:
        C.log("no extracted text for", args.paper)
        return 1
    print("#", doc["title"])
    for s in doc["sections"]:
        print("\n## [%s] %s (%d paragraphs)" % (s["group"], s["heading"], len(s["paragraphs"])))
        for p in s["paragraphs"][:3]:
            print("  >", p[: args.chars])
    return 0


def cmd_dump(args) -> int:
    manifest = C.load_json(C.MANIFEST)
    outdir = C.NOTES / "papers"
    outdir.mkdir(parents=True, exist_ok=True)
    n = 0
    for p in manifest["papers"]:
        if p["split"] != args.split:
            continue
        doc = C.load_json(C.TEXT / ("%s.json" % p["id"]))
        if not doc:
            continue
        lines = ["# %s (%s, %s, %s)" % (p["title"], p["year"], p.get("venue"), p["group"]), ""]
        for s in doc["sections"]:
            lines += ["## [%s] %s" % (s["group"], s["heading"]), ""]
            for para in s["paragraphs"]:
                lines += [para, ""]
        (outdir / ("%s.md" % p["id"])).write_text("\n".join(lines), encoding="utf-8")
        n += 1
    print("wrote %d papers to %s" % (n, outdir))
    return 0


def cmd_status(args) -> int:
    counts = C.ledger_counts()
    total_large = sum(n for (kind, _), n in counts.items() if kind in ("claude", "codex"))
    for (kind, purpose), n in sorted(counts.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        print("%-14s %-28s %5d" % (kind, purpose, n))
    print("large-model calls: %d" % total_large)
    return 0


def cmd_profile(args) -> int:
    from . import profile
    prof = profile.build()
    C.save_json(C.SKILL_DIR / "references" / "profile.json", prof)
    print("\n".join(profile.summary_lines(prof)))
    return 0


def cmd_lint(args) -> int:
    from pathlib import Path
    from . import lint
    prof = C.load_json(C.SKILL_DIR / "references" / "profile.json", {}) or {}
    allow = prof.get("lint_allowances_per_1000_words", {})
    results = {}
    for f in args.files:
        text = Path(f).read_text(encoding="utf-8")
        res = lint.lint(text, exceptions=prof.get("exceptions"))
        res["excess"] = lint.excess(res, allow)
        results[f] = res
    if args.json:
        print(json.dumps(results, indent=1))
    else:
        for f, r in results.items():
            print("%s: %d words, house hits %d %s, excess %.2f/1000w" % (
                f, r["words"], r["house_hits"], r["house"], r["excess"]))
    return 0


def cmd_tasks(args) -> int:
    from . import tasks
    existing = C.load_json(C.TASKS) or {}
    for split in ("dev", "test"):
        if existing.get(split):
            C.log("tasks for %s already assigned; delete tasks.json to reassign" % split)
            continue
        existing[split] = tasks.assign(split)
        print("%s: %s" % (split, Counter(t["kind"] for t in existing[split])))
    C.save_json(C.TASKS, existing)
    return 0


def cmd_factsheets(args) -> int:
    import concurrent.futures as cf
    from . import tasks
    todo = []
    for t in (C.load_json(C.TASKS) or {}).get(args.split, []):
        if args.only and t["id"] not in args.only:
            continue
        if tasks.sheet_is_current(t) and not args.force:
            continue
        todo.append(t)
    C.log("writing %d fact sheets" % len(todo))

    def one(t):
        sheet = tasks.make_sheet(t)
        C.save_json(tasks.sheet_path(t["id"]), sheet)
        return t["id"], sheet["accepted_clean"], sheet["checks"][-1]["problems"] if sheet["checks"] else ["no checks"]

    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        for tid, clean, problems in ex.map(one, todo):
            print("%s clean=%s %s" % (tid, clean, "" if clean else problems))
    return 0


def cmd_probe(args) -> int:
    import shutil
    from . import runner
    ok = True
    proj = runner.make_project(False)
    target = str((C.CORPUS / "candidates.json").resolve())
    res = runner.claude_generate(
        "Search the web for 'polyhedral compiler', then use the Read tool on %s. Report what happened." % target,
        proj, "probe")
    shutil.rmtree(proj, ignore_errors=True)
    used = {u["name"] for u in res["tool_uses"]}
    if set(res["tools_available"] or []) - {"Read", "Skill"} or res["mcp_servers"]:
        print("FAIL generator has extra tools: %s %s" % (res["tools_available"], res["mcp_servers"]))
        ok = False
    if used - {"Read", "Skill"}:
        print("FAIL generator used %s" % used)
        ok = False
    denied = any(re.search(r"denied|permission", e, re.I) for e in res["tool_errors"])
    if not (C.CORPUS / "candidates.json").exists():
        print("FAIL probe target is missing; run candidates first")
        ok = False
    elif "Read" not in used or not denied:
        print("FAIL the generator did not attempt the corpus read, or it was not denied by permission settings")
        ok = False
    j = runner.codex_json("Search the web for the title of the newest arXiv paper on polyhedral compilation and "
                          "return it as JSON {\"title\": \"...\"}. If you cannot search, return {\"title\": \"none\"}.",
                          {"type": "object", "properties": {"title": {"type": "string"}},
                           "required": ["title"], "additionalProperties": False}, "probe", effort="low")
    if j["tool_calls"] or j["data"] is None or j["error"]:
        print("FAIL judge made tool calls or did not answer: %s %s" % (j["tool_calls"], j["error"]))
        ok = False
    print("probe %s (generator tools %s; judge answer %s)" % ("passed" if ok else "FAILED",
                                                             res["tools_available"], j["data"]))
    return 0 if ok else 1


def cmd_generate(args) -> int:
    from . import generate
    return generate.run(args.split, args.iteration, args.condition, args.samples, args.jobs, args.only)


def cmd_judge(args) -> int:
    from . import judge
    return judge.run(args.split, args.iteration, args.condition, args.jobs)


def cmd_calibrate(args) -> int:
    from . import judge, score
    judge.calibrate(args.jobs)
    print(json.dumps(score.calibration_status(), indent=1))
    return 0


def cmd_claims(args) -> int:
    import concurrent.futures as cf
    from . import generate, runner, tasks, textutil as T
    work = []
    for t in generate.load_tasks(args.split):
        sheet = generate.load_sheet(t["id"])
        for s in range(3):
            rdir = generate.run_dir(args.split, args.iteration, args.condition, t["id"], s)
            out = rdir / "outputs" / "output.md"
            if out.exists() and not (rdir / "claims.json").exists():
                work.append((sheet, rdir, T.strip_meta(out.read_text(encoding="utf-8"))[0]))

    def one(item):
        sheet, rdir, body = item
        facts = "\n".join("- " + f["text"] for f in sheet["facts"])
        if sheet.get("draft"):
            facts += "\n\nDraft the text was revised from:\n" + sheet["draft"]
        reply = runner.claude_utility(
            "Compare a text with the notes it was written from. List each factual claim in the text "
            "that the notes do not support: numbers, comparisons, named systems, hardware, benchmarks, "
            "or causal claims. Ignore wording, emphasis, and framing that adds no new fact. Return only "
            "JSON {\"unsupported\": [\"...\"]}.\n\nNotes:\n%s\n\nText:\n%s" % (facts, body),
            "claims", small=True)
        try:
            data = tasks._parse_json(reply)
        except Exception:
            data = {"unsupported": ["claim check reply could not be parsed"], "parse_error": reply[:200]}
        C.save_json(rdir / "claims.json", data)
        return rdir.name, data

    with cf.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for name, data in ex.map(one, work):
            if data.get("unsupported"):
                print(name, data["unsupported"])
    print("checked %d samples" % len(work))
    return 0


def cmd_score(args) -> int:
    from . import score
    summary = score.score(args.split, args.iteration, args.condition, args.compare)
    outdir = C.WORK / args.split / ("iteration-%s" % args.iteration) / ("%s-score" % args.condition)
    print((outdir / "report.md").read_text(encoding="utf-8").split("## House-rule hits")[0])
    print("targets met:", summary["targets"])
    return 0


def cmd_trigger(args) -> int:
    from . import trigger
    s = trigger.run(args.iteration, args.jobs)
    print("academic %d/%d, near-miss false triggers %d/%d, met=%s" % (
        s["academic_triggered"], s["academic_total"], s["near_miss_triggered"], s["near_miss_total"], s["met"]))
    for r in s["runs"]:
        print("  %-14s want=%-5s got=%-5s %s" % (r["name"], r["should_trigger"], r["triggered"], r["skills"]))
    return 0


def cmd_clean_units(args) -> int:
    """Deletion-only cleanup of every unit the harness uses, cached by hash."""
    import concurrent.futures as cf
    from . import clean, units
    manifest = C.load_json(C.MANIFEST)
    work = []
    for p in manifest["papers"]:
        if args.split and p["split"] not in args.split:
            continue
        doc = C.load_json(C.TEXT / ("%s.json" % p["id"]))
        if not doc:
            continue
        for kind in units.KINDS:
            paras = units.unit(doc, kind, raw=True)
            if paras and clean.cached(paras) is None:
                work.append((p["id"], p["split"], kind, paras))
    C.log("cleaning %d units" % len(work))

    def one(item):
        pid, split, kind, paras = item
        out, rec = clean.clean(paras)
        return pid, split, kind, rec

    failed = 0
    with cf.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for pid, split, kind, rec in ex.map(one, work):
            ok = rec.get("ok") or rec.get("cached")
            failed += 0 if ok else 1
            print("%-12s %-8s %-18s %s removed=%s" % (pid, split, kind, "ok" if ok else "FAILED %s" % rec.get("attempts"),
                                                     rec.get("removed_chars")))
    print("cleaned %d units, %d failed (failed units fall back to the raw text)" % (len(work) - failed, failed))
    return 0


def cmd_leakcheck(args) -> int:
    """Flag 6-word runs shared by the skill files and any dev or test unit."""
    from . import score, tasks, textutil as T
    skill_text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(C.SKILL_DIR.rglob("*.md")))
    skill_sh = T.shingles(skill_text, 6)
    boiler6 = set()
    manifest = C.load_json(C.MANIFEST)
    seen = {}
    for p in manifest["papers"]:
        if p["split"] != "train":
            continue
        doc = C.load_json(C.TEXT / ("%s.json" % p["id"]))
        sh = set()
        for s in (doc or {}).get("sections", []):
            for para in s["paragraphs"]:
                sh |= T.shingles(para, 6)
        for x in sh:
            seen[x] = seen.get(x, 0) + 1
    boiler6 = {x for x, n in seen.items() if n >= 2}
    # stock academic phrases written into the skill before any test text was seen
    boiler6 |= T.shingles("this paper makes the following contributions", 6)
    hits = 0
    for split in ("dev", "test"):
        for t in (C.load_json(C.TASKS) or {}).get(split, []):
            unit = "\n".join(tasks.human_unit(t) or [])
            shared = (skill_sh & T.shingles(unit, 6)) - boiler6
            if shared:
                hits += 1
                print("%s shares %d runs with the skill: %s" % (t["id"], len(shared), sorted(shared)[:3]))
    print("leakcheck %s" % ("found shared runs" if hits else "clean"))
    return 1 if hits else 0


def cmd_selftest(args) -> int:
    """Offline check used by scripts/test_regressions.sh."""
    from . import lint
    expected = C.load_json(C.FIXTURES / "expected.json")
    failures = []
    for name, want in expected.items():
        res = lint.lint((C.FIXTURES / name).read_text(encoding="utf-8"))
        got_house = {k: len(v) for k, v in res["house"].items()}
        got_other = {k: v for k, v in res["other"].items() if v}
        if got_house != want["house"]:
            failures.append("%s house: want %s, got %s" % (name, want["house"], got_house))
        if got_other != want["other"]:
            failures.append("%s other: want %s, got %s" % (name, want["other"], got_other))
    prof_path = C.SKILL_DIR / "references" / "profile.json"
    if not prof_path.exists():
        failures.append("profile.json is missing")
    else:
        prof = C.load_json(prof_path)
        for key in ("units", "lint_allowances_per_1000_words", "exceptions"):
            if key not in prof:
                failures.append("profile.json lacks %s" % key)
    for f in failures:
        print("FAIL", f)
    print("selftest %s" % ("failed" if failures else "passed"))
    return 1 if failures else 0


def dispatch(args) -> int:
    return globals()["cmd_" + args.cmd.replace("-", "_")](args)
