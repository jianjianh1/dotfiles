"""Task assignment, fact sheets and their verification, sloppy drafts, prompts."""
from __future__ import annotations

import hashlib
import json
import random
import re

from . import common as C
from . import runner
from . import textutil as T
from . import units as U

MIX = [("contributions", 1), ("related_opening", 1), ("eval_results", 2),
       ("approach_overview", 2), ("intro_opening", 2), ("revision", 1), ("abstract", 3)]
KIND_DESC = {
    "abstract": "paper abstract",
    "intro_opening": "opening of the introduction",
    "contributions": "contributions statement from the introduction",
    "approach_overview": "opening overview of the approach section",
    "eval_results": "results discussion from the evaluation section",
    "related_opening": "opening of the related-work section",
    "revision": "paper abstract",
}
KIND_PROMPT = {
    "abstract": "Write the abstract for my research paper from the notes below.",
    "intro_opening": ("Write the opening paragraphs of the introduction of my research paper from the "
                      "notes below. These paragraphs set up the problem; do not include the "
                      "contributions list or an outline of the paper."),
    "contributions": ("Write the part of my paper's introduction that states our contributions, "
                      "from the notes below."),
    "approach_overview": ("Write the opening of the approach section of my paper, the overview that "
                          "comes before the details, from the notes below."),
    "eval_results": ("Write the paragraph or paragraphs of my paper's evaluation section that report "
                     "and interpret these results, from the notes below."),
    "related_opening": "Write the opening of the related-work section of my paper from the notes below.",
    "revision": "Revise this draft abstract for my research paper.",
}
SHEET_SCHEMA_HINT = ('{"area": "one line naming the research area", '
                     '"placeholders": {"SYS-A": "name"}, '
                     '"citations": {"c1": "what the cited work is"}, '
                     '"facts": [{"text": "...", "source": "P1"}]}')
VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "unsupported": {"type": "array", "items": {"type": "integer"}},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["unsupported", "missing"],
    "additionalProperties": False,
}


def sheet_path(task_id: str):
    return C.HERE / "factsheets" / ("%s.json" % task_id)


def load_doc(paper_id: str):
    return C.load_json(C.TEXT / ("%s.json" % paper_id))


SUBSTITUTES = ["eval_results", "abstract", "approach_overview", "related_opening", "intro_opening"]


def assign(split: str, seed: int = 3) -> list:
    """Spread the task mix over the split's papers, using only units that pass
    the automatic checks. A kind with no clean unit is replaced by a substitute."""
    manifest = C.load_json(C.MANIFEST)
    papers = [p for p in manifest["papers"] if p["split"] == split]
    docs = {p["id"]: load_doc(p["id"]) for p in papers}
    docs = {k: v for k, v in docs.items() if v}
    rng = random.Random(seed)
    load = {pid: 0 for pid in docs}
    tasks = []

    def options_for(kind):
        out = []
        for pid in docs:
            paras = U.unit(docs[pid], kind)
            if not paras or U.unit_problems(paras):
                continue
            if any(t["paper"] == pid and U.GROUP_OF_KIND[t["kind"]] == U.GROUP_OF_KIND[kind] for t in tasks):
                continue
            out.append(pid)
        return out

    for kind, count in MIX:
        for _ in range(count):
            chosen_kind, options = kind, options_for(kind)
            for sub in ([] if options else SUBSTITUTES):
                options = options_for(sub)
                if options:
                    C.log("%s: no clean %s unit; using %s instead" % (split, kind, sub))
                    chosen_kind = sub
                    break
            if not options:
                C.log("no %s paper available for %s" % (split, kind))
                continue
            low = min(load[p] for p in options)
            pick = rng.choice(sorted(p for p in options if load[p] == low))
            load[pick] += 1
            paras = U.unit(docs[pick], chosen_kind)
            tasks.append({"paper": pick, "kind": chosen_kind,
                          "target_words": int(round(sum(T.word_count(p) for p in paras), -1))})
    for i, t in enumerate(tasks, 1):
        t["id"] = "%s-%02d" % (split, i)
    return tasks


def human_unit(task) -> list:
    return U.unit(load_doc(task["paper"]), task["kind"])


def unit_hash(task) -> str:
    paras = human_unit(task) or []
    return hashlib.sha1("\n\n".join(paras).encode("utf-8")).hexdigest()[:16]


VALIDATOR = 2   # 2: the 8-word overlap check also covers citation descriptions


def sheet_is_current(task) -> bool:
    """Current means same unit, accepted, and checked by this validator (or audited by hand)."""
    sheet = C.load_json(sheet_path(task["id"]))
    return bool(sheet) and sheet.get("paper") == task["paper"] and sheet.get("kind") == task["kind"] \
        and sheet.get("unit_hash") == unit_hash(task) and bool(sheet.get("accepted_clean")) \
        and (sheet.get("validator", 1) >= VALIDATOR or bool(sheet.get("audit")))


def _numbered(paras) -> str:
    return "\n\n".join("P%d: %s" % (i, p) for i, p in enumerate(paras, 1))


def _parse_json(text: str):
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        raise ValueError("no JSON object in reply")
    return json.loads(m.group(0))


def _sheet_prompt(task, paras, feedback: str = "") -> str:
    return (
        "You are preparing evaluation material. Below is a passage (the %s) from a published "
        "computer-science research paper, split into numbered paragraphs. Write a fact sheet that "
        "someone could use to rewrite the passage without seeing it.\n\n"
        "Rules:\n"
        "- List atomic facts as short bullets in neutral wording. Do not copy phrasing from the "
        "passage: no run of 5 or more consecutive words may match it. Keep technical terms, names, "
        "and numbers exactly.\n"
        "- Keep every number exactly as written, with its unit and what it measures.\n"
        "- Keep every cross-reference (Section 4, Figure 3, Table 2) as written, and turn each "
        "citation into a marker [c1], [c2], ... described in \"citations\".\n"
        "- Replace the names of the paper's own new systems, tools, frameworks, or algorithms with "
        "placeholders SYS-A, SYS-B, ... and list the mapping. Keep names of prior work, baselines, "
        "hardware, libraries, and benchmarks.\n"
        "- Cover every claim the passage makes and add nothing it does not state.\n"
        "- Give the paragraph number each fact came from.\n"
        "%s"
        "Return only JSON of this form: %s\n\nPassage:\n\n%s"
    ) % (KIND_DESC[task["kind"]], feedback, SHEET_SCHEMA_HINT, _numbered(paras))


def deterministic_problems(sheet, paras) -> list:
    problems = []
    source = {"P%d" % i: p for i, p in enumerate(paras, 1)}
    whole = "\n".join(paras)
    src_numbers = set(T.numbers(whole, exempt_refs=False))
    for i, f in enumerate(sheet.get("facts") or []):
        cited = source.get(str(f.get("source", "")).strip(), whole)
        para_nums = set(T.numbers(cited, exempt_refs=False))
        for n in T.numbers(f.get("text", ""), exempt_refs=False):
            if n not in para_nums and n not in src_numbers:
                problems.append("fact %d has number %g that is not in the passage" % (i, n))
    sheet_text = " ".join(f.get("text", "") for f in sheet.get("facts") or [])
    sheet_text += " " + " ".join(str(v) for v in (sheet.get("citations") or {}).values())
    overlap = T.shingles(sheet_text, 8) & T.shingles(whole, 8)
    if overlap:
        problems.append("copies passage wording: %s" % "; ".join(sorted(overlap)[:3]))
    return problems


def _verify_prompt(sheet, paras) -> str:
    facts = "\n".join("%d. %s" % (i, f.get("text", "")) for i, f in enumerate(sheet.get("facts") or []))
    mapping = ", ".join("%s = %s" % kv for kv in (sheet.get("placeholders") or {}).items()) or "none"
    return (
        "Check a fact sheet against its source passage. Placeholders: %s. Citation markers [c1], "
        "[c2] stand for the passage's citations.\n"
        "Return JSON with \"unsupported\": the indices of facts the passage does not state, and "
        "\"missing\": short descriptions of substantive facts, numbers, comparisons, or cross-references "
        "in the passage that the sheet omits (ignore wording, emphasis, and transitions). Do not run "
        "commands.\n\nPassage:\n%s\n\nFact sheet:\n%s" % (mapping, _numbered(paras), facts))


def make_sheet(task, max_attempts: int = 3) -> dict:
    paras = human_unit(task)
    feedback, history = "", []
    for attempt in range(1, max_attempts + 1):
        reply = runner.claude_utility(_sheet_prompt(task, paras, feedback), "factsheet")
        try:
            sheet = _parse_json(reply)
        except (ValueError, json.JSONDecodeError) as err:
            feedback = "- Your previous reply was not valid JSON (%s). Return JSON only.\n" % err
            continue
        problems = deterministic_problems(sheet, paras)
        verdict = runner.codex_json(_verify_prompt(sheet, paras), VERIFY_SCHEMA, "factsheet-verify")
        v = verdict.get("data") or {"unsupported": [], "missing": []}
        if verdict.get("error"):
            problems.append("verifier error: %s" % verdict["error"])
        if v["unsupported"]:
            problems.append("unsupported facts: %s" % v["unsupported"])
        if v["missing"]:
            problems.append("missing: %s" % "; ".join(v["missing"]))
        history.append({"attempt": attempt, "problems": problems})
        if not problems:
            break
        feedback = ("- A check of your previous sheet found these problems; fix them:\n  %s\n"
                    % "\n  ".join(problems))
    rng = random.Random(task["id"])
    facts = list(sheet.get("facts") or [])
    rng.shuffle(facts)
    sheet["facts"] = facts
    sheet.update({"task": task["id"], "paper": task["paper"], "kind": task["kind"],
                  "unit_hash": unit_hash(task), "validator": VALIDATOR,
                  "target_words": task["target_words"], "checks": history,
                  "accepted_clean": bool(history) and not history[-1]["problems"]})
    if task["kind"] == "revision":
        sheet["draft"] = sloppy_draft(sheet)
    return sheet


def sloppy_draft(sheet) -> str:
    facts = "\n".join("- " + f["text"] for f in sheet["facts"])
    prompt = (
        "This is test material for an editing tool. Write a deliberately weak, AI-sounding draft of "
        "a research-paper abstract of about %d words from the facts below. Use generic promotional "
        "phrasing (\"in today's rapidly evolving landscape\", \"novel\", \"leverage\", \"seamless\", "
        "\"pivotal\", \"paves the way\"), em dashes, a \"not only ... but also\" contrast, vague "
        "significance claims, stacked hedges, and a rule-of-three list. Keep every fact and number, "
        "keep placeholders such as SYS-A and citation markers such as [c1] as given, and add no new "
        "facts or numbers. Return only the draft.\n\nFacts:\n%s" % (sheet["target_words"], facts))
    return runner.claude_utility(prompt, "sloppy-draft").strip()


def generation_prompt(sheet) -> str:
    kind = sheet["kind"]
    lines = [KIND_PROMPT[kind], "", "Research area: %s." % sheet.get("area", "computer science")]
    if kind == "revision":
        lines += ["", "Keep every fact and number from the draft; do not add new ones.", "",
                  "Draft:", sheet["draft"]]
    else:
        lines += ["", "Notes:"] + ["- " + f["text"] for f in sheet["facts"]]
        cites = sheet.get("citations") or {}
        if cites:
            lines += ["", "Citation markers:"] + ["- [%s] %s" % (k, v) for k, v in cites.items()]
    lines += ["", "Target length: about %d words. Use the citation markers where prior work is "
              "cited and keep cross-references such as Section 4 or Figure 3 as given. Return only "
              "the final text, with no preamble, heading, or commentary." % sheet["target_words"]]
    return "\n".join(lines)
