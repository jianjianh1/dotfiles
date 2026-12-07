"""Build profile.json from the train split: numbers and the 150 most frequent words, no source sentences."""
from __future__ import annotations

import re
import statistics

from . import common as C
from . import features as F
from . import lint as L
from . import textutil as T
from . import units as U

GROUPS = ["abstract", "introduction", "approach", "evaluation", "related"]
ROADMAP = re.compile(r"(rest|remainder) of (this|the) (paper|article)|organized as follows", re.I)
PREVIEW = re.compile(r"^(in this section|this section (describes|presents|discusses|introduces|details|"
                     r"outlines|reviews|explains))", re.I)
RECAP = re.compile(r"^(in this (paper|work|article),? we (have )?(presented|described|developed|proposed|introduced)|"
                   r"(this paper|we) (has |have )?(presented|described|developed|proposed|introduced))", re.I)


def load_split(split: str) -> list:
    manifest = C.load_json(C.MANIFEST)
    docs = []
    for p in manifest["papers"]:
        if p["split"] == split:
            doc = C.load_json(C.TEXT / ("%s.json" % p["id"]))
            if doc:
                docs.append(doc)
    return docs


def _conventions(docs) -> dict:
    """Share of train papers using each structural convention anywhere it belongs."""
    from . import textutil as TU
    n = max(1, len(docs))
    road = prev = recap = 0
    for d in docs:
        intro = [p for s in d["sections"] if s["group"] in ("introduction", "background")
                 for p in s["paragraphs"]]
        if any(ROADMAP.search(p) for p in intro):
            road += 1
        firsts = [s["paragraphs"][0] for s in d["sections"]
                  if s["group"] not in ("abstract", "introduction", "conclusion") and s["paragraphs"]]
        if any(PREVIEW.search(sent) for p in firsts for sent in TU.split_sentences(p)[:2]):
            prev += 1
        concl = [p for s in d["sections"] if s["group"] == "conclusion" for p in s["paragraphs"]]
        if any(RECAP.search(sent) for p in concl[:2] for sent in TU.split_sentences(p)[:2]):
            recap += 1
    return {"roadmap": road / n, "section_preview": prev / n, "recap_conclusion": recap / n}


HABITS = {
    "thus_hence_therefore_opener": re.compile(r"(?:^|\. )(?:Thus|Hence|Therefore),?"),
    "however_opener": re.compile(r"(?:^|\. )However,"),
    "for_example_opener": re.compile(r"(?:^|\. )For example,"),
    "eg_ie": re.compile(r"\b(?:e\.g\.|i\.e\.),"),
    "contrast_with_prior": re.compile(r"\b(?:In contrast|Unlike|unlike|In comparison|whereas)\b"),
    "inline_enumeration": re.compile(r"\(1\)[^.]{1,200}\(2\)"),
    "consider_suppose": re.compile(r"(?:^|\. )(?:Let us consider|Consider|Suppose)\b"),
    "note_that": re.compile(r"\bNote that\b"),
    "named_after_shown": re.compile(r"\b(?:referred to as|we refer to|we call|called|we use \S+ to denote|denoted)\b", re.I),
    "stated_cause": re.compile(r"\b(?:This is because|This is due to|due to the|since the)\b"),
    "colon_specifics": re.compile(r"\w: [a-z]"),
    "on_average": re.compile(r"\b(?:on average|average of|averaged)\b", re.I),
    "geometric_mean": re.compile(r"geometric mean|geomean", re.I),
    "limitations_or_scope": re.compile(r"\b(?:limitation|beyond the scope|future work|we leave)\b", re.I),
    "key_idea": re.compile(r"\bkey (?:idea|insight|observation)\b", re.I),
}
LABELED_ITEM = re.compile(r"^- [A-Z][\w\s\-/]{2,60}:")


def habit_counts(docs) -> dict:
    """How many train papers use each habit that SKILL.md cites with a count."""
    out = {}
    for name, rx in HABITS.items():
        out[name] = sum(1 for d in docs if rx.search(
            "\n".join(p for s in d["sections"] for p in s["paragraphs"])))
    intro = [[p for s in d["sections"] if s["group"] == "introduction" for p in s["paragraphs"]] for d in docs]
    out["intro_unlabeled_bullets"] = sum(1 for ps in intro
                                         if sum(1 for p in ps if p.startswith("- ") and not LABELED_ITEM.match(p)) >= 2)
    out["intro_labeled_bullets"] = sum(1 for ps in intro if sum(1 for p in ps if LABELED_ITEM.match(p)) >= 2)
    return out


def build() -> dict:
    train = load_split("train")
    if not train:
        raise SystemExit("no extracted train papers; run select and extract first")
    groups = {}
    pooled = []
    for g in GROUPS:
        rows = []
        for d in train:
            for s in d["sections"]:
                if s["group"] == g:
                    rows.extend(F.features([T.normalize_for_judge(p)]) for p in s["paragraphs"] if not p.startswith("- "))
        pooled.extend(rows)
        groups[g] = {"n_paragraphs": len(rows), "stats": F.summarize(rows) if len(rows) >= 30 else None}
    pooled_stats = F.summarize(pooled)
    for g in GROUPS:
        if groups[g]["stats"] is None:
            groups[g]["stats"] = pooled_stats
            groups[g]["fallback"] = "pooled"

    units = {}
    for kind in U.KINDS:
        rows, owners = [], []
        for d in train:
            paras = U.unit(d, kind)
            if paras and not U.unit_problems(paras):
                norm = T.normalize_for_judge("\n\n".join(paras))
                rows.append(F.features([q for q in norm.split("\n\n") if q.strip()]))
                owners.append(d["id"])
        stats = F.summarize(rows)
        loo = []
        for i, row in enumerate(rows):
            others = [r for j, r in enumerate(rows) if owners[j] != owners[i]]
            if len(others) >= 3:
                loo.append(F.distance(row, F.summarize(others)))
        units[kind] = {"n": len(rows), "stats": stats, "loo_distances": loo}
    for kind, info in units.items():
        if info["n"] < 5 and kind != "intro_opening":
            # too few train examples: borrow the closest unit's statistics
            info.update({"fallback": "intro_opening", "stats": units["intro_opening"]["stats"],
                         "loo_distances": units["intro_opening"]["loo_distances"]})

    prose = ["\n\n".join(p for s in d["sections"] if s["group"] in GROUPS + ["background", "conclusion"]
                         for p in s["paragraphs"]) for d in train]
    lint_rows = [L.lint(t) for t in prose]
    words = sum(r["words"] for r in lint_rows)
    allow = {}
    for k in lint_rows[0]["other_rates"]:
        hits = sum(r["other"][k] for r in lint_rows)
        allow[k] = 1000.0 * hits / max(1, words)
    house_rates = {}
    for r in lint_rows:
        for k, v in r["house"].items():
            house_rates[k] = house_rates.get(k, 0) + len(v)
    house_rates = {k: 1000.0 * v / max(1, words) for k, v in house_rates.items()}
    conv = _conventions(train)
    profile = {
        "note": "Computed from the train split by pstyle.py profile: numbers and frequent words, no source sentences.",
        "n_train_papers": len(train),
        "paragraph_profile": groups,
        "units": units,
        "lint_allowances_per_1000_words": allow,
        "house_pattern_rates_in_train_per_1000_words": house_rates,
        "convention_share_of_train_papers": conv,
        "exceptions": {k: v >= 0.5 for k, v in conv.items()},
        "habit_counts_in_train_papers": habit_counts(train),
        "delta_basis": F.delta_basis(prose),
        "words_in_train_prose": words,
    }
    return profile


def summary_lines(profile) -> list:
    out = []
    for g, info in profile["paragraph_profile"].items():
        s = info["stats"]
        out.append("%-12s n=%-4d sent_len %.1f (sd %.1f)  para_words %.0f  we/100w %.2f  passive %.2f  hedge/100w %.2f" % (
            g, info["n_paragraphs"], s["sent_len_mean"]["mean"], s["sent_len_mean"]["sd"],
            s["words"]["mean"], s["we_rate"]["mean"], s["passive_ratio"]["mean"], s["hedge_rate"]["mean"]))
    for k, v in profile["units"].items():
        loo = v["loo_distances"]
        out.append("unit %-18s n=%-3d loo-dist median %.2f" % (k, v["n"], statistics.median(loo) if loo else float("nan")))
    out.append("conventions: %s" % profile["convention_share_of_train_papers"])
    out.append("allowances: %s" % {k: round(v, 2) for k, v in profile["lint_allowances_per_1000_words"].items()})
    out.append("house patterns in train: %s" % {k: round(v, 3) for k, v in profile["house_pattern_rates_in_train_per_1000_words"].items()})
    return out
