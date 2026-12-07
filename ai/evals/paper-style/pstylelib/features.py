"""Stylometric features, the train profile, distances, and Burrows' Delta."""
from __future__ import annotations

import math
import re
import statistics
from collections import Counter

from . import textutil as T

CONNECTIVES = re.compile(
    r"^(however|thus|therefore|hence|further|furthermore|moreover|in addition|additionally|also|"
    r"finally|first|second|third|next|then|consequently|in contrast|on the other hand|for example|"
    r"for instance|in particular|specifically|similarly|instead|as a result|to this end|"
    r"note that|unlike|while|although|since|because|in this paper|in this work|in this section)\b", re.I)
HEDGES = re.compile(
    r"\b(may|might|could|likely|possibly|potentially|generally|typically|often|usually|"
    r"approximately|roughly|suggests?|appears?|seems?|somewhat|relatively|fairly|perhaps|arguably)\b", re.I)
PASSIVE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:\w+ly\s+)?(?:not\s+)?"
    r"(?!(?:often|even|then|when|between|open|seven|ten|eleven|token|kitchen|garden)\b)"
    r"(\w+ed|\w+en|built|done|made|shown|given|known|seen|found|taken|written|chosen|run|set|"
    r"put|kept|held|led|left|met|paid|said|sent|spent|told|thought|understood|brought|bought|"
    r"caught|taught|fed|felt|lost|meant|read|split|spread|cast|cut|hit|let|bound|laid|sought|"
    r"stuck|struck|sold|split)\b", re.I)
CROSSREF = re.compile(r"\b(Section|Sections|Sec\.|Figure|Figures|Fig\.|Figs\.|Table|Tables|"
                      r"Tab\.|Equation|Eq\.|Algorithm|Listing)\s*\(?\d", re.I)
CITE = re.compile(r"\[[^\]]{1,40}\]")

FEATURES = ["sent_len_mean", "sent_len_sd", "word_len_mean", "long_word_ratio", "we_rate",
            "we_start_ratio", "this_start_ratio", "passive_ratio", "connective_start_ratio",
            "hedge_rate", "number_rate", "crossref_rate", "citation_rate", "paren_rate",
            "comma_per_sentence", "eg_ie_rate"]


def features(paragraphs) -> dict:
    text = "\n\n".join(paragraphs)
    sents = [s for p in paragraphs for s in T.split_sentences(p)]
    toks = T.words(text)
    n_w = max(1, len(toks))
    n_s = max(1, len(sents))
    lens = [len(T.words(s)) for s in sents if T.words(s)]
    per100 = 100.0 / n_w
    out = {
        "sent_len_mean": statistics.mean(lens) if lens else 0.0,
        "sent_len_sd": statistics.pstdev(lens) if len(lens) >= 3 else None,
        "word_len_mean": statistics.mean(len(t) for t in toks) if toks else 0.0,
        "long_word_ratio": sum(1 for t in toks if len(t) >= 9) / n_w,
        "we_rate": sum(1 for t in toks if t.lower() in ("we", "our", "us")) * per100,
        "we_start_ratio": sum(1 for s in sents if re.match(r"^We\b", s)) / n_s,
        "this_start_ratio": sum(1 for s in sents if re.match(r"^(This|These)\b", s)) / n_s,
        "passive_ratio": sum(1 for s in sents if PASSIVE.search(s)) / n_s,
        "connective_start_ratio": sum(1 for s in sents if CONNECTIVES.search(s)) / n_s,
        "hedge_rate": len(HEDGES.findall(text)) * per100,
        "number_rate": len(T.numbers(text)) * per100,
        "crossref_rate": len(CROSSREF.findall(text)) * per100,
        "citation_rate": len(CITE.findall(text)) * per100,
        "paren_rate": text.count("(") * per100,
        "comma_per_sentence": text.count(",") / n_s,
        "eg_ie_rate": len(re.findall(r"\b(e\.g\.|i\.e\.)", text)) * per100,
        "words": len(toks),
        "sentences": len(sents),
    }
    return out


def summarize(rows) -> dict:
    """Mean and standard deviation of each feature over rows of features()."""
    stats = {}
    for f in FEATURES + ["words", "sentences"]:
        vals = [r[f] for r in rows if r.get(f) is not None]
        if len(vals) >= 2:
            stats[f] = {"mean": statistics.mean(vals), "sd": statistics.pstdev(vals),
                        "p10": sorted(vals)[int(0.1 * (len(vals) - 1))],
                        "p90": sorted(vals)[int(0.9 * (len(vals) - 1))], "n": len(vals)}
    return stats


def distance(feat: dict, stats: dict) -> float:
    """Mean absolute z-score over features (each clipped at 5)."""
    zs = []
    for f in FEATURES:
        v, s = feat.get(f), stats.get(f)
        if v is None or not s:
            continue
        sd = s["sd"] if s["sd"] > 1e-9 else 1e-9
        zs.append(min(5.0, abs(v - s["mean"]) / sd))
    return statistics.mean(zs) if zs else 0.0


def percentile(value: float, reference) -> float:
    ref = sorted(reference)
    if not ref:
        return 50.0
    below = sum(1 for r in ref if r < value) + 0.5 * sum(1 for r in ref if r == value)
    return 100.0 * below / len(ref)


# ----------------------------------------------------------- Burrows' Delta

def word_freqs(text: str) -> Counter:
    return Counter(w.lower() for w in T.words(text))


def delta_basis(docs, top: int = 150) -> dict:
    """Most frequent words over docs, with per-doc relative-frequency mean/sd."""
    total = Counter()
    rel = []
    for d in docs:
        c = word_freqs(d)
        n = max(1, sum(c.values()))
        total.update(c)
        rel.append({w: k / n for w, k in c.items()})
    vocab = [w for w, _ in total.most_common(top)]
    basis = {}
    for w in vocab:
        vals = [r.get(w, 0.0) for r in rel]
        basis[w] = {"mean": statistics.mean(vals), "sd": statistics.pstdev(vals) or 1e-9}
    return basis


def delta(text_a: str, text_b: str, basis: dict) -> float:
    ca, cb = word_freqs(text_a), word_freqs(text_b)
    na, nb = max(1, sum(ca.values())), max(1, sum(cb.values()))
    diffs = []
    for w, s in basis.items():
        za = (ca.get(w, 0) / na - s["mean"]) / s["sd"]
        zb = (cb.get(w, 0) / nb - s["mean"]) / s["sd"]
        diffs.append(abs(za - zb))
    return statistics.mean(diffs) if diffs else math.nan
