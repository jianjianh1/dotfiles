"""Score an iteration: per-sample metrics, paper-level bootstrap, composite, report."""
from __future__ import annotations

import random
import re
import statistics

from . import common as C
from . import features as F
from . import generate as G
from . import judge as J
from . import lint as L
from . import tasks as TK
from . import textutil as T

B = 2000
PIPELINE = ["paper-style", "academic-humanizer", "deslop"]
TARGETS = {
    "house_hits_per_sample": ("<=", 0.0),
    "excess_pooled": ("<=", 0.0),
    "style_percentile_median": ("<=", 75.0),
    "attribution_accuracy": ("<=", 0.65),
    "style_gap": ("<=", 0.5),
    "faithfulness_failures": ("<=", 0),
    "memorization_failures": ("<=", 0),
    "adherence": (">=", 0.9),
}


def _profile():
    return C.load_json(C.SKILL_DIR / "references" / "profile.json")


def _paras(text: str) -> list:
    return [p for p in text.split("\n\n") if p.strip()]


def _boilerplate() -> set:
    path = C.WORK / "boilerplate-shingles.json"
    cached = C.load_json(path)
    if cached is not None:
        return set(cached)
    manifest = C.load_json(C.MANIFEST)
    seen = {}
    for p in manifest["papers"]:
        if p["split"] != "train":
            continue
        doc = TK.load_doc(p["id"])
        if not doc:
            continue
        sh = set()
        for s in doc["sections"]:
            for para in s["paragraphs"]:
                sh |= T.shingles(para, 8)
        for x in sh:
            seen[x] = seen.get(x, 0) + 1
    common = sorted(x for x, n in seen.items() if n >= 2)
    C.save_json(path, common)
    return set(common)


def _sheet_text(sheet) -> str:
    parts = [f.get("text", "") for f in sheet.get("facts") or []]
    parts += list((sheet.get("citations") or {}).values())
    parts += list((sheet.get("placeholders") or {}).keys())
    parts.append(sheet.get("draft") or "")
    return "\n".join(parts)


def _flags(body: str, sheet) -> dict:
    allowed_text = _sheet_text(sheet)
    allowed_nums = set(T.numbers(allowed_text, exempt_refs=False))
    nums = [n for n in T.numbers(body) if n not in allowed_nums]
    names = set(re.findall(r"\b(?:[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Z]{2,}[0-9]*[A-Za-z]*|[A-Za-z]+[0-9]+[A-Za-z0-9]*)\b", body))
    low_allowed = allowed_text.lower()
    bad_names = sorted(n for n in names if n.upper() not in J.COMMON_ACRONYMS
                       and n.lower() not in low_allowed and not n.startswith("SYS"))
    return {"numbers": sorted({("%g" % n) for n in nums}), "names": bad_names}


def sample_records(split, iteration, condition, samples=3) -> list:
    prof = _profile()
    allow = prof["lint_allowances_per_1000_words"]
    boiler = _boilerplate()
    resolutions = C.load_json(C.WORK / split / ("iteration-%s" % iteration) / "resolutions.json", {})
    recs = []
    for t in G.load_tasks(split):
        sheet = G.load_sheet(t["id"])
        if not sheet:
            continue
        kind = "abstract" if t["kind"] == "revision" else t["kind"]
        stats = prof["units"][kind]["stats"]
        real_raw = "\n\n".join(TK.human_unit(t))
        real_norm = J.real_text(t, sheet)
        for s in range(samples):
            rdir = G.run_dir(split, iteration, condition, t["id"], s)
            out = rdir / "outputs" / "output.md"
            if not out.exists():
                continue
            if (C.load_json(rdir / "meta.json", {}) or {}).get("is_error"):
                C.log("warning: %s run-%d ended in an error; regenerate it before trusting the score"
                      % (t["id"], s))
                continue
            raw = out.read_text(encoding="utf-8")
            body, meta_flags = T.strip_meta(raw)
            norm = T.normalize_for_judge(body)
            lint = L.lint(raw, kind=t["kind"], exceptions=prof.get("exceptions"))
            feat = F.features(_paras(norm))
            dist = F.distance(feat, stats)
            gen8 = T.shingles(body, 8)
            shared8 = (gen8 & T.shingles(real_raw, 8)) - boiler
            sheet_stems = {w.lower()[:5] for w in T.words(_sheet_text(sheet)) if len(w) >= 4}

            def _from_sheet(run):
                content = [w[:5] for w in run.split() if len(w) >= 4]
                return bool(content) and sum(w in sheet_stems for w in content) >= 0.6 * len(content)
            long_runs = {x for x in (T.shingles(body, 12) & T.shingles(real_raw, 12)) - boiler
                         if not _from_sheet(x)}
            frac8 = len(shared8) / max(1, len(gen8))
            overlap = sorted(long_runs) if long_runs else (sorted(shared8) if frac8 > 0.2 else [])
            flags = _flags(body, sheet)
            key = "%s/%d" % (t["id"], s)
            res = resolutions.get(key, {})
            ok_items = set(res.get("ok", []))
            fail_items = set(res.get("fail", []))
            unresolved = [x for x in flags["numbers"] + flags["names"] if x not in ok_items | fail_items]
            meta = C.load_json(rdir / "meta.json", {}) or {}
            skills = meta.get("skills") or []
            jd = C.load_json(rdir / "judge.json")
            claims = C.load_json(rdir / "claims.json")
            recs.append({
                "task": t["id"], "paper": t["paper"], "kind": t["kind"], "sample": s,
                "words": T.word_count(body), "target_words": t["target_words"],
                "house_hits": lint["house_hits"], "house": lint["house"],
                "excess": L.excess(lint, allow), "other_examples": lint["other_examples"],
                "other_counts": lint["other"], "lint_words": lint["words"],
                "distance": dist, "features": feat,
                "memorized": overlap[:5], "shared8_fraction": frac8,
                "flags": flags, "unresolved": unresolved, "fail_items": sorted(fail_items),
                "claims_unsupported": None if res.get("claims_ok") else
                ((claims or {}).get("unsupported") if claims else None),
                "claims_checked": bool(claims) and "parse_error" not in claims,
                "skills": skills, "adherent": _adherent(skills, condition),
                "judge": jd, "text": norm, "real": real_norm,
            })
    return recs


def _adherent(skills, condition) -> bool:
    want = PIPELINE if condition == "skill" else PIPELINE[1:]
    pos = []
    for name in want:
        if name not in skills:
            return False
        pos.append(skills.index(name))
    if condition == "baseline" and "paper-style" in skills:
        return False
    return pos == sorted(pos)


def human_reference(prof, split="dev") -> dict:
    """Distances of the real dev units, plus train leave-one-out distances, per kind."""
    ref = {k: list(v.get("loo_distances") or []) for k, v in prof["units"].items()}
    human_d = {}
    for t in G.load_tasks(split):
        sheet = G.load_sheet(t["id"]) or {}
        kind = "abstract" if t["kind"] == "revision" else t["kind"]
        feat = F.features(_paras(J.real_text(t, sheet)))
        d = F.distance(feat, prof["units"][kind]["stats"])
        human_d[t["id"]] = d
        if split == "dev":
            ref[kind].append(d)
    return {"reference": ref, "human": human_d}


def pooled_excess(recs, allow) -> float:
    """Pattern rates pooled over all samples, above each pattern's train rate."""
    words = sum(r["lint_words"] for r in recs) or 1
    totals = {}
    for r in recs:
        for k, v in r["other_counts"].items():
            totals[k] = totals.get(k, 0) + v
    return sum(max(0.0, 1000.0 * n / words - float(allow.get(k, 0.0))) for k, n in totals.items())


def metrics(recs, prof, hum, baseline_excess=None, use_style_match=True) -> dict:
    if not recs:
        return {}
    judged = [r for r in recs if r["judge"] and not r["judge"].get("void")
              and not r["judge"].get("formatting_only") and r["judge"].get("correct") is not None]
    rated = [r for r in judged if isinstance(r["judge"].get("rating_real"), int)
             and isinstance(r["judge"].get("rating_generated"), int)]
    pct = []
    for r in recs:
        kind = "abstract" if r["kind"] == "revision" else r["kind"]
        pct.append(F.percentile(r["distance"], hum["reference"][kind]))
    by_task = {}
    for r in recs:
        by_task.setdefault(r["task"], []).append(r["distance"])
    sds = [statistics.pstdev(v) for v in by_task.values() if len(v) >= 2]
    human_spread = statistics.pstdev(list(hum["human"].values())) if len(hum["human"]) >= 2 else None
    m = {
        "samples": len(recs),
        "house_hits_per_sample": statistics.mean(r["house_hits"] for r in recs),
        "samples_with_house_hits": sum(1 for r in recs if r["house_hits"]) / len(recs),
        "excess_pooled": pooled_excess(recs, prof["lint_allowances_per_1000_words"]),
        "excess_median_per_sample": statistics.median(r["excess"] for r in recs),
        "style_percentile_median": statistics.median(pct),
        "attribution_accuracy": (sum(1 for r in judged if r["judge"]["correct"]) / len(judged)) if judged else None,
        "judged_pairs": len(judged),
        "style_gap": (statistics.mean(r["judge"]["rating_real"] - r["judge"]["rating_generated"] for r in rated)
                      if rated else None),
        "faithfulness_failures": sum(1 for r in recs if r["fail_items"] or r["claims_unsupported"]),
        "faithfulness_unresolved": sum(len(r["unresolved"]) for r in recs),
        "claims_checked": sum(1 for r in recs if r["claims_checked"]) / len(recs),
        "memorization_failures": sum(1 for r in recs if r["memorized"]),
        "consistency_sd_median": statistics.median(sds) if sds else None,
        "human_spread_sd": human_spread,
        "adherence": sum(1 for r in recs if r["adherent"]) / len(recs),
        "words_ratio_median": statistics.median(r["words"] / max(1, r["target_words"]) for r in recs),
    }
    acc = m["attribution_accuracy"]
    A = min(1.0, 2.0 * (1.0 - acc)) if acc is not None else 0.0
    gap = m["style_gap"]
    M = 1.0 - min(max(gap, 0.0), 2.0) / 2.0 if gap is not None else 0.0
    S = 1.0 - m["style_percentile_median"] / 100.0
    base = max(baseline_excess if baseline_excess is not None else 1.0, 1.0)
    Lx = 1.0 - min(1.0, m["excess_pooled"] / base)
    if use_style_match:
        m["composite"] = 0.3 * A + 0.3 * M + 0.2 * S + 0.2 * Lx
    else:
        m["composite"] = 0.6 * A + 0.2 * S + 0.2 * Lx
    m["components"] = {"A": A, "M": M, "S": S, "L": Lx}
    return m


def bootstrap(recs, prof, hum, keys, baseline_excess=None, use_style_match=True, seed=0) -> dict:
    papers = sorted({r["paper"] for r in recs})
    by_paper = {p: [r for r in recs if r["paper"] == p] for p in papers}
    rng = random.Random(seed)
    draws = {k: [] for k in keys}
    for _ in range(B):
        sample = []
        for p in rng.choices(papers, k=len(papers)):
            sample.extend(by_paper[p])
        m = metrics(sample, prof, hum, baseline_excess, use_style_match)
        for k in keys:
            if m.get(k) is not None:
                draws[k].append(m[k])
    out = {}
    for k, vals in draws.items():
        if vals:
            vals.sort()
            out[k] = (vals[int(0.025 * (len(vals) - 1))], vals[int(0.975 * (len(vals) - 1))])
    return out


def paired_gain(recs_new, recs_old, prof, hum, baseline_excess, use_style_match, seed=1):
    papers = sorted({r["paper"] for r in recs_new} & {r["paper"] for r in recs_old})
    new_by = {p: [r for r in recs_new if r["paper"] == p] for p in papers}
    old_by = {p: [r for r in recs_old if r["paper"] == p] for p in papers}
    rng = random.Random(seed)
    diffs = []
    for _ in range(B):
        pick = rng.choices(papers, k=len(papers))
        a = [r for p in pick for r in new_by[p]]
        b = [r for p in pick for r in old_by[p]]
        diffs.append(metrics(a, prof, hum, baseline_excess, use_style_match)["composite"]
                     - metrics(b, prof, hum, baseline_excess, use_style_match)["composite"])
    diffs.sort()
    matched_new = [r for p in papers for r in new_by[p]]
    matched_old = [r for p in papers for r in old_by[p]]
    point = (metrics(matched_new, prof, hum, baseline_excess, use_style_match)["composite"]
             - metrics(matched_old, prof, hum, baseline_excess, use_style_match)["composite"])
    return point, (diffs[int(0.025 * (B - 1))], diffs[int(0.975 * (B - 1))])


def calibration_status() -> dict:
    results = []
    d = C.WORK / "calibration"
    current = {t["id"] for t in G.load_tasks("dev")}
    if d.exists():
        for f in sorted(d.glob("*.json")):
            r = C.load_json(f)
            if r and not r.get("void") and r.get("correct") is not None:
                r.setdefault("task", f.stem)
                if r["task"] in current:
                    results.append(r)
    if not results:
        return {"available": False, "use_style_match": False, "note": "not run; rating left out"}
    k = sum(1 for r in results if r["correct"])
    n = len(results)
    diffs = [r["rating_real"] - r["rating_generated"] for r in results
             if isinstance(r.get("rating_real"), int) and isinstance(r.get("rating_generated"), int)]
    # resample dev papers, not pairs: one dev paper can supply several pairs
    tasks = {t["id"]: t["paper"] for t in G.load_tasks("dev")}
    by_paper = {}
    for r in results:
        if isinstance(r.get("rating_real"), int) and isinstance(r.get("rating_generated"), int):
            by_paper.setdefault(tasks.get(r.get("task"), r.get("task")), []).append(
                r["rating_real"] - r["rating_generated"])
    correct_by = {}
    for r in results:
        correct_by.setdefault(tasks.get(r["task"], r["task"]), []).append(1.0 if r["correct"] else 0.0)
    rng = random.Random(5)
    papers = sorted(by_paper)
    boots, acc_boots = [], []
    cpapers = sorted(correct_by)
    for _ in range(B if papers else 0):
        pick = [d for p in rng.choices(papers, k=len(papers)) for d in by_paper[p]]
        boots.append(statistics.mean(pick))
        pick = [c for p in rng.choices(cpapers, k=len(cpapers)) for c in correct_by[p]]
        acc_boots.append(statistics.mean(pick))
    boots.sort()
    acc_boots.sort()
    ci = (boots[int(0.025 * (B - 1))], boots[int(0.975 * (B - 1))]) if boots else None
    acc_ci = (acc_boots[int(0.025 * (B - 1))], acc_boots[int(0.975 * (B - 1))]) if acc_boots else None
    # one-sided binomial tail P(X >= k | n, 0.5)
    from math import comb
    p = sum(comb(n, i) for i in range(k, n + 1)) / 2 ** n
    enough = n >= 10
    # both tests resample dev papers, since one paper can supply several pairs
    use = enough and ((acc_ci is not None and acc_ci[0] > 0.5) or (ci is not None and ci[0] > 0))
    return {"available": True, "pairs": n, "picked_group": k, "binomial_p_unclustered": p,
            "picked_group_ci": acc_ci, "papers": len(papers),
            "rating_diff_mean": statistics.mean(diffs) if diffs else None, "rating_diff_ci": ci,
            "use_style_match": use}


def _fmt(v, ci=None, pct=False):
    if v is None:
        return "n/a"
    s = ("%.0f%%" % (100 * v)) if pct else ("%.2f" % v)
    if ci:
        s += (" [%.0f%%, %.0f%%]" % (100 * ci[0], 100 * ci[1])) if pct else (" [%.2f, %.2f]" % ci)
    return s


def _faithfulness_ok(m) -> bool:
    """Passes only with every sample claim-checked, no failures, and no open flags."""
    return (m.get("claims_checked") == 1 and m.get("faithfulness_failures") == 0
            and m.get("faithfulness_unresolved") == 0)


def _target_ok(name, value) -> bool:
    op, thr = TARGETS[name]
    if value is None:
        return False
    return value <= thr if op == "<=" else value >= thr


def score(split, iteration, condition="skill", compare=None) -> dict:
    prof = _profile()
    hum = human_reference(prof, "dev")
    cal = calibration_status()
    use_m = cal["use_style_match"]
    base_recs = sample_records(split, "base", "baseline")
    base_excess = pooled_excess(base_recs, prof["lint_allowances_per_1000_words"]) if base_recs else None
    recs = sample_records(split, iteration, condition)
    if not recs:
        raise SystemExit("no samples for %s iteration %s %s" % (split, iteration, condition))
    m = metrics(recs, prof, hum, base_excess, use_m)
    keys = ["attribution_accuracy", "style_gap", "style_percentile_median", "excess_pooled",
            "house_hits_per_sample", "adherence", "composite"]
    ci = bootstrap(recs, prof, hum, keys, base_excess, use_m)
    delta_gen = F.delta("\n".join(r["text"] for r in recs), "\n".join(
        {r["task"]: r["real"] for r in recs}.values()), prof["delta_basis"])
    summary = {"split": split, "iteration": iteration, "condition": condition, "metrics": m,
               "intervals": ci, "calibration": cal, "pooled_delta": delta_gen,
               "baseline_excess_median": base_excess,
               "targets": {k: (_faithfulness_ok(m) if k == "faithfulness_failures" else _target_ok(k, m.get(k)))
                           for k in TARGETS}}
    if compare is not None:
        old = sample_records(split, compare, "baseline" if compare == "base" else condition)
        if old:
            point, gci = paired_gain(recs, old, prof, hum, base_excess, use_m)
            summary["gain_vs_%s" % compare] = {"point": point, "ci": gci}
    outdir = C.WORK / split / ("iteration-%s" % iteration) / ("%s-score" % condition)
    C.save_json(outdir / "summary.json", summary)
    (outdir / "report.md").write_text(report(summary, recs), encoding="utf-8")
    return summary


def report(summary, recs) -> str:
    m, ci = summary["metrics"], summary["intervals"]
    lines = ["# paper-style %s, iteration %s, %s" % (summary["split"], summary["iteration"], summary["condition"]),
             "", "| Metric | Value (95% interval) | Target | Met |", "|---|---|---|---|"]
    rows = [
        ("house_hits_per_sample", _fmt(m["house_hits_per_sample"], ci.get("house_hits_per_sample")), "0"),
        ("excess_pooled", _fmt(m["excess_pooled"], ci.get("excess_pooled")), "0"),
        ("style_percentile_median", _fmt(m["style_percentile_median"], ci.get("style_percentile_median")), "<= 75"),
        ("attribution_accuracy", _fmt(m["attribution_accuracy"], ci.get("attribution_accuracy"), pct=True), "<= 65%"),
        ("style_gap", _fmt(m["style_gap"], ci.get("style_gap")), "<= 0.5"),
        ("faithfulness_failures", "%d (unresolved flags: %d)" % (m["faithfulness_failures"], m["faithfulness_unresolved"]), "0"),
        ("memorization_failures", str(m["memorization_failures"]), "0"),
        ("adherence", _fmt(m["adherence"], ci.get("adherence"), pct=True), ">= 90%"),
    ]
    for name, val, tgt in rows:
        lines.append("| %s | %s | %s | %s |" % (name, val, tgt, "yes" if summary["targets"].get(name) else "no"))
    lines += ["", "Claim check run on %.0f%% of samples." % (100 * m.get("claims_checked", 0)),
              "Composite: %s (interval conditional on the baseline's pooled excess). Components: %s." % (_fmt(m["composite"], ci.get("composite")),
                                                      {k: round(v, 3) for k, v in m["components"].items()}),
              "Consistency (median per-task SD of stylometric distance): %s; human spread: %s." % (
                  _fmt(m["consistency_sd_median"]), _fmt(m["human_spread_sd"])),
              "Pooled Burrows' Delta, generated vs real: %.3f. Median words/target: %.2f. Judged pairs: %d of %d." % (
                  summary["pooled_delta"], m["words_ratio_median"], m["judged_pairs"], m["samples"]),
              "Calibration: %s" % summary["calibration"]]
    for k, v in summary.items():
        if k.startswith("gain_vs_"):
            lines.append("Paired composite gain %s: %+.3f [%+.3f, %+.3f]" % (k[8:], v["point"], v["ci"][0], v["ci"][1]))
    lines += ["", "## House-rule hits"]
    for r in recs:
        if r["house"]:
            lines.append("- %s/%d: %s" % (r["task"], r["sample"], r["house"]))
    lines += ["", "## Judge tells (generated text identified)"]
    for r in recs:
        jd = r["judge"] or {}
        if jd.get("correct"):
            lines.append("- %s/%d: %s" % (r["task"], r["sample"], "; ".join(jd.get("tells") or [])))
    lines += ["", "## Faithfulness flags to review"]
    for r in recs:
        if r["unresolved"] or r["claims_unsupported"]:
            lines.append("- %s/%d: unresolved %s; claim check %s" % (r["task"], r["sample"], r["unresolved"],
                                                                    r["claims_unsupported"]))
    lines += ["", "## Pipeline order"]
    for r in recs:
        lines.append("- %s/%d: %s" % (r["task"], r["sample"], " > ".join(r["skills"]) or "(none)"))
    worst = sorted(recs, key=lambda r: (-(r["judge"] or {}).get("confidence", 0) if (r["judge"] or {}).get("correct") else 0,
                                        -r["distance"]))[:5]
    lines += ["", "## Five worst samples"]
    for r in worst:
        lines += ["", "### %s/%d (%s), distance %.2f" % (r["task"], r["sample"], r["kind"], r["distance"]),
                  "", r["text"]]
    return "\n".join(lines) + "\n"
