# paper-style evaluation harness

This harness builds and tests the [`paper-style`](../../skills/paper-style/SKILL.md)
skill. It downloads open-access papers by P. Sadayappan and Atanas Rountev,
derives a numeric style profile from a train split, and scores text that Claude
writes with and without the skill against the real sections of held-out papers.

Paper PDFs, extracted text, reading notes, and generated samples stay in
`$PAPER_STYLE_HOME` (default `~/.local/share/paper-style`), outside this public
repository. The repository keeps only metadata (`corpus_manifest.json`), task
assignments (`tasks.json`), fact sheets (`factsheets/`), lint fixtures, and the
derived `profile.json`, which holds numbers and the 150 most frequent words of
the train papers (function words and some frequent technical terms).

## Requirements

- `uv` (installed by `install.sh`); extraction runs `pypdf` through
  `uv run --with pypdf`.
- Poppler's `pdftohtml` (MacPorts `poppler`, Debian `poppler-utils`) for
  font-aware extraction. Without it, extraction falls back to `pypdf` alone.
- `claude` and `codex` CLIs, both logged in.
- Network access to OpenAlex, Semantic Scholar, arXiv, and the NSF Public
  Access Repository.

Run every command from the repository root:

```bash
PS="uv run --no-project --with pypdf python -I ai/evals/paper-style/pstyle.py"
```

`python -I` keeps the downloaded files' directory and the current directory off
`sys.path`; `pstyle.py` adds back only its own directory.

## Pipeline

| Step | Command | Model calls |
|---|---|---|
| Find candidates | `$PS candidates` | none |
| Select, download, split | `$PS select` (`$PS resplit` reuses downloads) | none |
| Clean extracted units | `$PS clean-units` | 1 or 2 small per unit |
| Train profile | `$PS profile` | none |
| Assign tasks | `$PS tasks` | none |
| Fact sheets | `$PS factsheets --split dev` (then `test`) | 2 to 6 per task |
| Isolation probe | `$PS probe` | 2 |
| Judge calibration | `$PS calibrate` | 12 |
| Generate | `$PS generate --split dev --iteration 1 --condition skill` | 36 |
| Judge | `$PS judge --split dev --iteration 1 --condition skill` | 36 |
| Claim check | `$PS claims --split dev --iteration 1 --condition skill` | 36 small |
| Score | `$PS score --split dev --iteration 1 --compare base` | none |
| Trigger test | `$PS trigger --iteration 1` | 18 |
| Leak check (skill text against dev and test units) | `$PS leakcheck` | none |
| Call count | `$PS status` | none |
| Offline self-test | `$PS selftest` (or `python3 -I .../pstyle.py selftest`) | none |

The baseline uses `--iteration base --condition baseline` on each split.

## Corpus

`select` takes OpenAlex works by author ID (Sadayappan `A5027517817`, Rountev
`A5039624297`). A paper is eligible when either author is first or last, it has
at most six authors, it was published from 2005 to 2026, and its OpenAlex field
is computer science, mathematics, or engineering (or its title names a
compiler, HPC, or program-analysis topic). Joint papers rank first; the rest alternate between authors and eras.
Preprint and published versions of one paper are merged.

Downloads come only from open-access copies: arXiv (matched by ID, or by title
plus author surnames), OpenAlex and Semantic Scholar open-access links on
non-publisher hosts, and the NSF Public Access Repository (accepted manuscripts
of NSF-funded papers). The harness skips the publisher hosts it knows (ACM DL,
IEEE Xplore, Springer, ScienceDirect, Wiley); `BLOCKED_HOSTS` in
`pstylelib/corpus.py` lists them.

The plan called for 20 train, 12 dev, and 12 test papers. In the first run, no
open-access download succeeded for 164 of the ranked papers (no copy found, a
failed download, or only a publisher copy), so `select` found 24, and
the shortfall rule split them 12 train, 6 dev, and 6 test (each dev and test
paper carries two tasks). `corpus_manifest.json` lists the ranked papers with no successful download
from the allowed sources. A paper whose PDF extracts badly (no abstract or
introduction, a report or thesis, a section with more than 45 paragraphs) is
replaced by the next candidate. To add a paper by hand, place a copy you are
entitled to use, and whose text you may send to Claude and Codex for this
analysis (for example, one the author sent you with that permission), at
`$PAPER_STYLE_HOME/corpus/manual/<OpenAlex ID>.pdf` and rerun `select`.

The most cited papers form the train split, balanced by author, because a model
is more likely to have memorized them. Dev and test papers are less cited.
Twelve control papers from the same venues, with no author shared with either
group, calibrate the judge.

## Extraction and cleanup

`extract` reads each PDF with `pdftohtml -xml` and keeps only text in the body
font size, which drops captions, footnotes, figure labels, code listings, and
running headers; display math is dropped as well, and two-column pages are
read column by column. A paper whose poppler extraction fails the quality gate
is extracted with `pypdf` instead. `clean-units` then sends each unit the
harness uses (train references, dev and test tasks, controls) to a model that
may only delete artifacts and restore spaces. A cleanup counts only if the
result, ignoring whitespace, hyphens, quote styles, and case, is a character
subsequence of the original, keeps at least half of it, and adds no new word.
Units that still end or start mid-sentence, or that are dense with math
symbols, are not used for tasks or references. Dev units were also read by
hand; test units were checked only automatically, so that no test text is read
before the final run.

## Tasks and fact sheets

Each split has 12 tasks: 3 abstracts, 2 introduction openings, 1
contributions statement, 2 approach overviews, 2 evaluation-results
paragraphs, 1 related-work opening, and 1 revision of a deliberately sloppy
draft abstract. With six papers per split, each paper carries about two tasks
(never two from the same section). When a split has no clean unit of a kind,
`tasks` substitutes another kind; in the first run, dev had no clean
contributions statement and got a third evaluation-results task instead.

A fact sheet lists the section's facts in shuffled order, with each fact
pointing at its source paragraph. The paper's own system names become
placeholders such as `SYS-A`. The prompt forbids copying any 5-word run.
Before use, every number in a fact must appear in its source paragraph, no
8-word run of the facts or citation descriptions may match the source, and a
Codex call
marks unsupported facts and lists omitted ones. Sheets that fail are
regenerated with the problems as feedback.

## Generation and judging

Each task runs three times per condition. The skill condition copies the
candidate skill into a temporary project's `.claude/skills/paper-style` and
adds `pipeline-overlay.md` as the project `CLAUDE.md`; the baseline is the
current setup without either. Both load the user-level configuration, so
`academic-humanizer` and `deslop` run as they do in real use. Generation is
limited to the `Skill` and `Read` tools with no MCP servers, hooks are off, and
a deny rule blocks reads of `$PAPER_STYLE_HOME`. `probe` checks all three.

Codex judges each sample against the real section with
`codex exec --ignore-user-config` (so web search and MCP servers in your Codex
config are off), `-c web_search="disabled"`, and `--disable` for Codex's
built-in connectors, plugins, browser, computer use, and shell tools
(`--ignore-user-config` alone leaves the built-in search connector on). It
runs in a read-only sandbox in an empty working directory with a JSON output
schema, and any tool call voids the judgment. The real text comes first in
exactly half of the pairs, in an order fixed across iterations. The judge says
which passage came from the group's paper and rates each passage's match to
three reference excerpts from train papers.

## Scores

`score` reports each metric with a 95% interval from a bootstrap that resamples
papers, so the three samples of a task count as one unit.

| Metric | Target |
|---|---|
| House-rule hits per sample (em dashes, arrows, emoji, the guidance's stock words, "not X but Y", self-answered questions, bold-lead bullets, chat filler, announcements and recaps outside the named exceptions) | 0 |
| Excess of other tells: each pattern's rate pooled over all samples of the iteration, above its train-corpus rate, per 1,000 words | 0 |
| Median stylometric percentile against human dev and leave-one-out train sections | at most 75 |
| Judge accuracy at picking the real section | at most 65% |
| Judge style rating, real minus generated | at most 0.5 |
| Faithfulness failures (numbers or names not in the fact sheet, confirmed in `resolutions.json`; claims the small-model check rejects) | 0 |
| Memorization (a 12-word run shared with the real section, or more than 20% of the sample's 8-word runs shared, excluding phrases common to two or more train papers; the plan's original rule, any shared 8-word run, flagged convergent technical phrases in the baseline as often as in the skill condition) | 0 |
| Pipeline adherence (`paper-style`, then `academic-humanizer`, then `deslop`) | at least 90% |
| Trigger test (`trigger`): academic prompts that load the skill, near misses that do not | at least 9 of 10, at most 1 of 8 |

The composite is 0.3 A + 0.3 M + 0.2 S + 0.2 L, where A = min(1, 2(1 - accuracy)),
M = 1 - min(max(real rating - generated rating, 0), 2)/2, S = 1 - median
percentile/100, and L = 1 - min(1, pooled excess / max(baseline pooled excess, 1)). If the
calibration cannot show that the judge separates this group from other groups
(at least 10 of 12 control pairs, or a rating difference whose interval
excludes 0), the rating leaves the composite and its weight moves to A.

Flagged numbers and names are reviewed by hand and recorded in
`$PAPER_STYLE_HOME/workspace/<split>/iteration-<N>/resolutions.json` as
`{"<task>/<sample>": {"ok": [...], "fail": [...]}}`.

## Convergence

Iterate on dev: revise the skill with general rules (never task-specific
patches, and never deliberate errors aimed at the judge), regenerate, judge,
and score with `--compare` against the best earlier iteration. Stop when all
dev targets pass, when the paired gain's interval includes 0 for two
consecutive iterations, or after iteration 8. Then run the test split once,
with the baseline and the final skill.

## Results of the first run (December 2026)

Dev split, 12 tasks on 6 papers, 3 samples each. Judge accuracy and the
stylometric percentile are better when lower. Intervals are 95% paper-level
bootstrap intervals.

| Iteration | Judge accuracy | Style gap | Stylometric percentile | Pooled Delta | Claim-check failures | Composite | Paired gain |
|---|---|---|---|---|---|---|---|
| Baseline (no skill) | 81% | 0.89 | 40 | 0.993 | 6 | 0.60 | |
| 1 | 75% | 0.75 | 43 | 0.910 | not run | 0.65 | +0.049 [-0.068, +0.163] vs baseline |
| 2 | 72% | 0.69 | 40 | 0.834 | 5 | 0.68 | +0.030 [-0.032, +0.104] vs 1 |
| 3 | 67% | 0.64 | 31 | 0.844 | 1 | 0.74 | +0.060 [-0.036, +0.159] vs 2 |
| 4 (final) | 61% [39%, 81%] | 0.33 | 32 | 0.863 | 0 | 0.82 | +0.077 [-0.013, +0.157] vs 3; +0.217 [+0.085, +0.317] vs baseline |

In every skill iteration, house-rule hits, excess slop, and memorization
failures were 0 and all runs loaded `paper-style`, `academic-humanizer`, and
`deslop` in that order; the baseline had one house-rule hit in 36 samples. The
claim check was not run on iteration 1. The trigger test passed for iterations
1, 3, and 4 (10 of 10 academic prompts, 0 of 8 near misses).

The plateau rule (two consecutive gains whose intervals include 0) fired after
iteration 3. The loop continued at the user's request and stopped after
iteration 4, the first iteration in which every dev target passed, judged on
point estimates; the judge-accuracy interval still reaches 81%. Revisions
moved from the skill's first draft to rules against the polish that the judge
kept citing: fewer and longer sentences in abstracts and introductions,
step-by-step sentences in setups, no added summaries, causal links, or
bridging phrases, and fewer sentences opening with "This" or "We".

Test split, run once with the final skill after the dev loop ended (12 tasks
on 6 other papers):

| Condition | Judge accuracy | Style gap | Stylometric percentile | Pooled Delta | Claim-check failures | Composite |
|---|---|---|---|---|---|---|
| Baseline | 64% [56%, 75%] | 0.42 | 61 | 0.761 | 3 | 0.73 |
| Final skill | 64% [53%, 77%] | 0.47 | 43 | 0.649 | 1 | 0.76 |

Both test conditions had no house-rule hits, slop excess, or memorization
failures, and full pipeline adherence. The paired test gain is +0.029 [-0.123,
+0.164], well below the dev gain, so
the judge-based improvement did not carry over: on the test papers the
baseline already met the judge targets. The skill did move the text closer to
the group's measured style (stylometric percentile 61 to 43, Burrows' Delta
0.761 to 0.649) and made fewer unsupported claims (3 to 1). An earlier test run
with the iteration-3 skill, made before any test result was read, gave a
composite of 0.75 and a gain of +0.022 [-0.112, +0.165].

The committed fact sheets were audited after the run: 9 of 24 share at least
one 6-word run with their source, all technical noun phrases, names, or
numbers, and test-06 shares two 8-word runs through a citation description,
which the overlap check did not cover until after the sheets were written.

Caveats: six papers per split make every interval wide, and judge accuracy for
the same baseline differed by 17 points between the splits. Two example
sentences derived from dev text were in the skill during iterations 2 and 3
and were removed before iteration 4; dev-04, the task they echoed, was
detected by the judge in every sample with and without them. `leakcheck` now
compares the skill files with every dev and test unit.

## Credits

The lint's pattern lists draw on `ai/writing-guidance.md`, the
[academic-humanizer](https://github.com/AIScientists-Dev/academic-humanizer)
Layers 1 and 2, and [skill-deslop](https://github.com/stephenturner/skill-deslop)
references (both MIT). Trigger detection follows skill-creator's `run_eval.py`
in [anthropics/skills](https://github.com/anthropics/skills).
