---
name: paper-style
description: Optional guidance for drafting and revising academic text in the style of the Sadayappan and Rountev group papers, covering section moves, paragraph and sentence conventions, and how to report results.
---

# Paper style

These conventions come from twelve papers by the groups of P. Sadayappan
(compilers and high-performance computing) and Atanas Rountev (program
analysis), measured by the harness in `ai/evals/paper-style/`. Students
drafted most of those papers and the two advisors edited them, so the
conventions describe the groups' papers, not one person's voice. Counts such
as "10 of 12" give how many train papers show a habit; `profile.json` records
them under `habit_counts_in_train_papers`.

## Scope and order

- Use this skill for all academic writing. Paper sections get the full
  treatment. Theses, reports, rebuttals, and proposals were not in the corpus,
  so for them the paragraph and sentence conventions are adapted from the
  papers; apply whichever section moves fit. In proposals, keep the
  vision statements that `academic-humanizer` (Layer 6) allows.
- Apply it while drafting, or as the first pass when revising. Then run
  `academic-humanizer`, then `deslop`. Those passes keep what this skill
  prescribes: the section-preview exception below, passive voice where the
  actor does not matter, evidence-tied hedging, the number conventions, and
  the density described below. In particular, they do not split a sentence
  of fewer than 40 words whose parts belong together, and they do not tighten,
  smooth, or reorder the draft for polish.
- Never invent a fact, number, citation, platform, or result to fit a
  convention. When the input lacks something a move needs (a baseline, a
  count), leave the move out or ask.
- This skill shapes how research is reported. It is not a way to hide AI
  assistance; follow the venue's disclosure rules.

## The voice

The papers read like an expert explaining a mechanism to a peer who knows
the field but not this work. They name the computation, the resource, and the
failure before they name the solution. They describe the solution as a
sequence of design decisions, each with its reason and, where there is one,
its cost. Prose is plain and technical: few adjectives, no slogans, and claims
no stronger than the measurements behind them.

The writing explains why. Results come with their causes ("This is because
...", "due to ..."; 11 of 12 papers), colons introduce the specifics behind a
general statement (12 of 12), and examples follow claims ("For example, ...";
10 of 12). A new concept is shown first and named afterward ("referred to as",
"we call", "denoted"; 12 of 12). Limitations appear next to the design choice
or result they qualify, usually with a cause or a remedy.

## Density and transitions

These papers pack related facts into one sentence and move on. In the
evaluation, drafts written without these rules gave each fact its own short
sentence, linked the sentences with explanatory bridges, and closed with a
summary. Write the papers' way:

- Match the density to the section. In abstracts, introductions, and result
  discussions, combine facts that belong together in one sentence; there,
  sentences average 22 to 25 words and about one in eight runs past 30. In
  setups, definitions, and approach descriptions, go step by step: one fact
  per sentence, subject first, repeating the noun ("The call graph is built
  with class hierarchy analysis. The call graph is then pruned to the methods
  reachable from the entry points."). Keep a sentence of fewer than 40 words whole when its
  parts belong together, even where another skill suggests splitting long
  sentences.
- Build a long sentence from one main clause with relative and prepositional
  phrases ("where", "which", "for each ...", "with ..."), not from a chain of
  comma-separated clauses; the papers average one comma per sentence.
- Do not link two facts causally ("therefore", "so", "which permits", "as a
  result") unless the input states the link. Two facts side by side are
  enough.
- Move between sentences directly. Use a connective only when it carries
  logic (However, Thus, In contrast). Do not add phrases or sentences that
  only bridge ("One example is", "Because of this requirement", "Such
  pipelines are needed in", "This allows").
- Keep the level of detail the input gives, and add nothing to it: no
  summary, no takeaway, no closing comparison, and no causal explanation that
  the input does not state. Let a paragraph end on its last fact.
- Do not explain terms that readers of the venue know (CSR, MTTKRP, warp,
  points-to analysis); expand an acronym at first use and move on. Define
  only the paper's own terms.
- Narrate results claim by claim in the order of the work, one comparison
  per sentence with its condition ("Against the vendor library, the generated
  kernels are faster on all 12 stencils. On the CPU, the gap closes for the
  two lowest-order stencils, where both reach the memory bandwidth limit.").
- Use the same term for the same thing throughout; do not vary terms for
  elegance.
- Use the plain reporting frames of these papers: "We note that ...", "It may
  be seen that ...", "As can be seen from Fig. 4, ...", "In this paper, we
  consider ...", "We also show that ...". Avoid editorial verbs and
  abstractions such as condense, streamline, distill, most pronounced, central
  to, and key enabler.

## Paragraphs

- Open with the topic sentence; every later sentence supports it. One idea
  per paragraph.
- Typical length: 5 to 6 sentences and 90 to 130 words. Introduction
  paragraphs run longest; evaluation paragraphs are shorter and carry the
  most numbers.
- End on content: a consequence, a number, a cause, or a pointer to a section.
  Do not end on a short slogan or a recap.
- In long technical sections, a run-in label may open a paragraph
  ("Observation 1.", "Example."); never put one on every bullet.

## Sentences

Targets measured on the train papers (paragraph means; `profile.json` has the
full distributions):

| Feature | Target |
|---|---|
| Words per sentence | 18 to 23 on average (evaluation about 18, introduction about 23, abstracts about 25); mix 10-word and 35-word sentences in one paragraph (within-paragraph SD about 8) |
| "we", "our", "us" | 1.3 to 1.9 per 100 words in most sections; about 0.5 in introduction openings and in related work |
| Sentences with passive voice | 25% to 36% |
| Sentences opening with a connective | about 1 in 9 |
| Sentences opening with "This" or "These" | about 3 in 100 |
| Sentences opening with "We" | about 5 in 100 in abstracts and introductions, under 10 in 100 elsewhere |
| Hedges (may, likely, suggests, typically) | 0.3 to 0.4 per 100 words |
| Parentheses | 1 to 2 per 100 words |
| e.g., i.e. | about 1 per 650 words |

- Use "we" for the authors' decisions and actions ("We restrict tiles to
  rectangular shapes"), but put it inside the sentence more often than at its
  start ("In this paper, we consider ..."). Use passive voice for procedures,
  setups, and system behavior where the actor does not matter ("Each tile is
  assigned to one warp", "The input matrix is assumed to fit in device
  memory").
- Name the subject instead of pointing back with "This" or "These" ("The
  reordering ...", "Tiling ..."); the papers open only 3 sentences in 100
  that way.
- Keep the hedges the evidence calls for ("can be", "may", "typically",
  "often"); the papers use about one every 300 words. Keep every hedge the
  input states, and never stack two.
- Carry logic with connectives at the start of the sentence: However, Thus,
  Hence, Therefore, For example, In contrast, In particular, Specifically,
  Note that. All 12 train papers open sentences with Thus, Hence, or
  Therefore, and 11 with However. Do not chain Moreover, Furthermore, and
  Additionally.
- Use a colon to introduce the specifics of a general statement ("The cause
  is the access pattern: each thread reads a different row").
- Put examples and short glosses in parentheses: "(e.g., calls that open a
  file)", "(i.e., columns with two or more nonzeros)", "(that is, ...)".
  Expand each acronym at first use: "Compressed Sparse Row (CSR)".
- Introduce cases with "Consider ...", "Let us consider ...", or "Suppose
  that ..." (8 of 12), caveats with "Note that ..." (9 of 12), and earlier
  material with "Recall from Section 3 that ...".
- Show a concept before naming it: "... a schedule that never revisits a
  tile, which we refer to as a single-pass schedule." Define notation in the
  same sentence, with a "where" clause.
- Enumerate inline with "(1) ..., (2) ..., and (3) ..." or with "First, ...
  Second, ..." (10 of 12). Use bullets for contributions, hardware lists, and
  similar parallel items.
- Refer to figures and tables in the sentence that uses them: "As shown in
  Fig. 6(a), ...", "Table 2 lists ...".

## Claims and numbers

- Pair each performance claim with its evidence: the number, the baseline,
  the platform, and the benchmark set ("up to 3.2x faster than the vendor
  library on an A100, 1.4x on average over 120 matrices"). Restate the
  baseline whenever the comparison changes.
- Prefer exact counts and ranges: "for 7 of the 10 kernels", "between 1.1x
  and 2.4x". Say how an average was computed; "on average" is common (8 of
  12), the geometric mean rare (1 of 12).
- Follow a number with what it means or why it happened ("Practically, this
  means that ...", "This is because ...").
- Use "shows" or "demonstrates" only for what was measured; use "suggests" or
  "indicates" for inferences. Never write "significant" or "significantly"
  without the number or the test that makes it so.
- Report losses with their causes in the same paragraph as the wins.
- Contrast with prior work by naming the specific approach and the specific
  difference ("In contrast to approaches that tune each loop separately, we
  choose the fusion structure for the whole loop nest"; 11 of 12).
- Acknowledge prior progress once, at the gap ("Although tiling for dense
  kernels is well understood, ..."), then state what is still missing.

## Section moves

`references/sections.md` gives the moves for each section. In short:

- Abstract (about 150 words, 6 to 7 sentences, sentences near 25 words): the
  setting as a fact; "However," the specific difficulty; "In this paper, we
  ..." with the technique named; the mechanism in one or two sentences; the
  evaluation. Abstracts in these papers rarely carry numbers. End with the
  evaluation's scope (what was compared, on what, against which baselines)
  and a specific outcome; give a number only when the input has one.
- Introduction opening: a concrete fact first, the problem within four or
  five sentences, what existing approaches do and where they fall short,
  evidence (a measurement, a threshold, an example), then the approach and
  its key idea. "We" is rare in these paragraphs.
- Contributions: a one-sentence lead-in, then about three items in the order
  system or technique, analysis or mechanism, evaluation. Items start with
  "We" or "It" (the paper) and a concrete verb; the evaluation item names the
  baselines.
- Approach: an optional one-sentence section preview, components in order,
  a running example, terms defined after they are shown, decisions with
  reasons.
- Evaluation: setup (hardware, compilers, flags, datasets, baselines, what is
  timed, number of runs) before results; "Fig. N shows ...", then the
  observation, then its cause; summary statistics with scope; losses
  explained.
- Related work: grouped by topic; one sentence per prior work in the form
  "Author et al. [n] <verb> ..." or "<System> [n] <verb> ..."; each group ends
  with a sentence that has this work as its subject and states the
  difference.
- Conclusion: one paragraph of about 100 words that restates the problem, the
  approach, and the main result, then ends on next steps.

`references/phrasebank.md` has templates for these moves and the replacements
the house rules require.

## House rules and the one exception

The user's writing rules (`ai/writing-guidance.md`) stay absolute at the
sentence level, even where the train papers break them: no em dashes (the
papers use them for glosses; write "(that is, ...)" instead), no Unicode
arrows, no emoji, none of the stock words (delve, leverage, robust, seamless,
crucial, landscape), no "not X but Y" contrasts, no rhetorical questions
answered in the next sentence, no bold label on every bullet, no chat filler,
no announcements of what comes next, and no recap closings.

One structural convention is exempt because at least half of the train papers
use it: a section may open with a one-sentence preview ("This section
presents the tiling algorithm and its cost model." or "In this section, we
describe ..."). The paper-outline paragraph ("The rest of this paper is
organized as follows") is not exempt; only 4 of 12 train papers have one, so
omit it unless the venue or the user asks for it. Questions labeled as
challenges or research questions (C1, RQ1) are not rhetorical questions.

## Example

An invented abstract written to these conventions (the system and the
benchmark counts are illustrations only):

> OpenMP programs often contain barriers that correctness does not require:
> a work-sharing loop ends with an implicit barrier even when the next loop
> reads none of the data the first one writes. Prior analyses remove a
> barrier only between loops with identical iteration spaces, so barriers
> between loops with different bounds remain. In this paper, we present
> SYS-A, a static analysis that proves a barrier redundant when, for every
> pair of threads, the array regions written before it and read after it are
> disjoint. SYS-A represents each region as a parametric polyhedron and
> checks disjointness with an integer-set library; it therefore also handles
> loops with different bounds and schedules. We evaluate SYS-A on 21 programs
> from three benchmark suites, where it removes more barriers than the two
> prior analyses and shortens the execution of short parallel loops on a
> 64-core node.

## Checklist before the next pass

- Does the first sentence state a fact, and does the problem appear within
  five sentences?
- Does every claim of improvement name the baseline, the platform, and the
  benchmark set, with the number when the input has it, and are losses
  reported with causes?
- Are acronyms expanded at first use, and are examples and glosses in
  parentheses?
- Do sentence lengths vary, with "we" for decisions and passive voice for
  procedures?
- Is every prior work contrasted with this work in specific terms?
- Are the house rules met, with at most a one-sentence section preview as the
  only announcement?
