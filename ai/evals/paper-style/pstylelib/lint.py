"""Slop lint for academic prose.

House-rule patterns come from ai/writing-guidance.md and must not occur, except
for the named structural exceptions (see profile.json "exceptions"). Other
tells come from the academic-humanizer Layers 1-2 and deslop's references
(both MIT) and are allowed up to their rate in the train papers.

Standard library only (the regression test runs it with a bare python3).
"""
from __future__ import annotations

import re

from . import textutil as T

I = re.I
HOUSE = {
    "em_dash": re.compile(r"—|(?<=\w) ?---(?= ?\w)"),
    "unicode_arrow": re.compile(r"[←-⇿⟰-⟿⤀-⥿⬀-⬯]"),
    "emoji": re.compile("[\U0001f300-\U0001faff☀-⛿✀-➿]"),
    "stock_word": re.compile(
        r"\b(delv(?:e|es|ed|ing)|leverag(?:e|es|ed|ing)|robust(?:ly|ness)?|"
        r"seamless(?:ly)?|crucial(?:ly)?|landscapes?)\b", I),
    "not_x_but_y": re.compile(
        r"\bnot\s+(?:only|just|merely|simply)\b[^.;:!?]{1,90}?\bbut\b|"
        r"\bnot\s+[^.;:!?,]{1,50},\s*but\s+(?:rather\s+)?|"
        r"\bnot\s+(?:[\w\-]+\s+){0,6}?[\w\-]+\s+but\s+(?:rather\s+|also\s+)?[\w\-]+|"
        r"\b(?:it|this|that)(?:'s| is)\s+not\s+[^.;:!?]{1,50}[;,.]\s*(?:it|this|that)(?:'s| is)\b|"
        r"\bnot\s+because\b[^.;:!?]{1,60}\bbut\s+because\b", I),
    "chat_filler": re.compile(
        r"\b(great question|i hope this helps|let me know|feel free to|happy to help|"
        r"as an ai\b|i'd be happy|certainly!)", I),
}
ANNOUNCE_ROADMAP = re.compile(
    r"\b(the (?:rest|remainder) of (?:this|the) (?:paper|article|section)|"
    r"(?:is|are) organized as follows)\b", I)
ANNOUNCE_PREVIEW = re.compile(
    r"^(?:in this section,? we|this section (?:describes|presents|discusses|introduces|details|"
    r"outlines|reviews|explains)|in this section, )", I)
ANNOUNCE_OTHER = re.compile(
    r"\b(in what follows|we now (?:describe|present|turn|discuss)|"
    r"next,? we (?:describe|present|discuss|explain)|below,? we (?:describe|present|discuss))\b", I)
RECAP = re.compile(r"^(?:in summary|to summarize|in conclusion|to sum up|in short),", I)
RECAP_IF_LAST = re.compile(r"^overall,", I)

OTHER = {
    "ai_vocabulary": re.compile(
        r"\b(underscor(?:e|es|ed|ing)|intricate|tapestry|testament|pivotal|"
        r"showcas(?:e|es|ed|ing)|foster(?:s|ed|ing)?|realm|vibrant|groundbreaking|paramount|"
        r"nuanced|holistic|multifaceted|plethora|myriad|meticulous(?:ly)?|commendable|"
        r"cutting-edge|game-?changer|unlock(?:s|ed|ing)?|empower(?:s|ed|ing)?|"
        r"streamlin(?:e|es|ed|ing)|elevat(?:e|es|ed|ing)|embark(?:s|ed|ing)?|"
        r"quietly|revolutioni[sz](?:e|es|ed|ing))\b", I),
    "hype_phrase": re.compile(
        r"\b(pav(?:e|es|ed|ing) the way|shed(?:s|ding)? light|open(?:s|ed|ing)? (?:up )?new avenues|"
        r"bridg(?:e|es|ed|ing) the gap|of paramount importance|ha(?:s|ve) the potential to|"
        r"an? (?:crucial|significant|important|key) step|play(?:s|ed|ing)? an? "
        r"(?:crucial|key|vital|pivotal|critical|central) role|in today's|ever-(?:growing|increasing))\b", I),
    "empty_intensifier": re.compile(
        r"\b(extensive (?:experiments|evaluations?|experimentation)|comprehensive "
        r"(?:evaluations?|experiments|study|analysis)|a wide (?:range|variety|array) of|numerous|various)\b", I),
    "novelty_padding": re.compile(r"\b(novel|to the best of our knowledge|for the first time)\b", I),
    "formulaic_opener": re.compile(
        r"(?:^|(?<=[.!?]\s))(in recent years|with the (?:rapid|recent|growing) (?:development|advances?|growth|"
        r"adoption)|despite (?:recent|significant|the) (?:advances|progress)|nowadays)\b", I),
    "boilerplate_emphasis": re.compile(
        r"\b(it is worth (?:noting|mentioning)|it should be (?:noted|emphasized|stressed)|"
        r"it is important to (?:note|emphasize)|notably,|importantly,|interestingly,)", I),
    "participle_tail": re.compile(
        r",\s+(highlighting|underscoring|showcasing|emphasizing|reflecting|ensuring|"
        r"demonstrating|illustrating|signaling|paving)\b", I),
    "copula_avoidance": re.compile(r"\b(serv(?:e|es|ed|ing)|stand(?:s|ing)?) as\b|\bboasts?\b", I),
    "hedge_stack": re.compile(
        r"\b(?:may|might|could)\s+(?:potentially|possibly|perhaps)\b|"
        r"\b(?:somewhat|relatively|fairly|to some extent)\b", I),
    "spaced_en_dash": re.compile(r"\s–\s"),
    "filler_phrase": re.compile(
        r"\b(in order to|due to the fact that|it is clear that|clearly,|obviously,|"
        r"needless to say|at the end of the day)\b", I),
}
CHAIN_START = re.compile(r"^(moreover|furthermore|additionally|in addition|also),", I)
TRIPLE = re.compile(r"\b[a-z][a-z\-]+, [a-z][a-z\-]+,? and [a-z][a-z\-]+\b")  # word triplets, not names or numbers
BOLD_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\*\*[^*]+\*\*|__[^_]+__)|\\item\s*\\textbf\{", re.M)


def _sentences_by_paragraph(text: str) -> list:
    paras = [p for p in re.split(r"\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)", text) if p.strip()]
    return [T.split_sentences(p) for p in paras]


def lint(text: str, kind: str = "", exceptions: dict = None) -> dict:
    """Count slop patterns. `kind` is the task type (e.g. "abstract")."""
    exceptions = exceptions or {}
    body, meta_flags = T.strip_meta(text)
    n_words = max(1, T.word_count(body))
    house: dict = {k: [] for k in list(HOUSE) + ["self_answered_question", "bold_lead_bullets",
                                              "announcement", "recap", "meta_text"]}
    for name, rx in HOUSE.items():
        house[name] = [m.group(0) for m in rx.finditer(body)]
    house["meta_text"] = list(meta_flags)
    bold = BOLD_BULLET.findall(body)
    if len(bold) >= 2:
        house["bold_lead_bullets"] = bold[:3]

    other: dict = {k: [m.group(0) for m in rx.finditer(body)] for k, rx in OTHER.items()}
    other["connective_chain"] = []
    other["triple_list"] = [m.group(0) for m in TRIPLE.finditer(body)]
    other["punchy_ending"] = []

    paras = _sentences_by_paragraph(body)
    for pi, sents in enumerate(paras):
        for si, s in enumerate(sents):
            if s.rstrip().endswith("?") and not re.match(r"^\(?RQ\d|^Q\d", s) and si + 1 < len(sents):
                house["self_answered_question"].append(s[:80])
            first_sentence = pi == 0 and si <= 1   # a preview may follow a one-line lead-in
            if ANNOUNCE_PREVIEW.search(s):
                ok = (exceptions.get("section_preview") and first_sentence
                      and kind in ("approach_overview", "related_opening", "eval_results"))
                if not ok:
                    house["announcement"].append(s[:80])
            elif ANNOUNCE_ROADMAP.search(s):
                ok = exceptions.get("roadmap") and kind in ("contributions", "intro_closing")
                if not ok:
                    house["announcement"].append(s[:80])
            elif ANNOUNCE_OTHER.search(s):
                house["announcement"].append(s[:80])
            closing = pi == len(paras) - 1 and si == len(sents) - 1
            if (RECAP.search(s) or (closing and RECAP_IF_LAST.search(s))) and \
                    not (exceptions.get("recap_conclusion") and kind == "conclusion"):
                house["recap"].append(s[:80])
            if si > 0 and CHAIN_START.search(s) and CHAIN_START.search(sents[si - 1]):
                other["connective_chain"].append(s[:60])
        if len(sents) >= 3 and len(T.words(sents[-1])) <= 5:
            other["punchy_ending"].append(sents[-1])

    rates = {k: 1000.0 * len(v) / n_words for k, v in other.items()}
    return {
        "words": n_words,
        "house": {k: v for k, v in house.items() if v},
        "house_hits": sum(len(v) for v in house.values()),
        "other": {k: len(v) for k, v in other.items()},
        "other_examples": {k: v[:3] for k, v in other.items() if v},
        "other_rates": rates,
    }


def excess(result: dict, allowances: dict) -> float:
    """Hits per 1,000 words above each pattern's train-corpus rate."""
    total = 0.0
    for k, rate in result["other_rates"].items():
        total += max(0.0, rate - float(allowances.get(k, 0.0)))
    return total
