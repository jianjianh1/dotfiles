# Section moves

Moves for each part of a compilers, HPC, or program-analysis paper, distilled
from twelve train papers by the Sadayappan and Rountev groups (2010 to 2020).
Counts such as "10 of 12" give how many of those papers use a move. Numeric
targets come from `profile.json`; the mean paragraph runs 90 to 130 words. Every example below is invented to show a move; none is
quoted from a paper, and its numbers are illustrations only.

## Abstract

One paragraph of 6 or 7 sentences (about 150 words, sentences near 25 words),
sometimes two paragraphs when the problem needs its own.

1. State the established setting or technique as a fact: what it is used for,
   or why it matters, in plain technical terms. No era framing ("In recent
   years", "In today's many-core era").
2. Turn to the difficulty with "However," or a "While X ..., Y ..." sentence.
   Name the specific property that causes it: an irregular access pattern, a
   missing analysis, an untested category of defect.
3. State the contribution with "In this paper, we ..." or "We propose ...",
   naming the technique and the problem it targets in one sentence.
4. Give the mechanism in one or two sentences, in the order it operates. A
   contrast with the closest alternative fits here ("In contrast to approaches
   that tune each loop separately, we ...").
5. Close with the evaluation: what was measured, on what (benchmark count,
   suite, platforms), against which baselines, and a specific outcome. Most
   train abstracts give no numbers here; when the input has one, it may
   appear ("up to 4.1x faster than the vendor library"). Never close on a bare
   "significant improvement".

## Introduction opening

The first two or three paragraphs, before any contributions list.

- The first sentence states a concrete fact about the domain or the technique.
  The problem appears within the first four sentences.
- The next paragraph says what existing approaches do and why that falls
  short, naming the approach ("Existing tile-size selection relies on an
  analytical cache model, which cannot capture conflict misses or contention
  for memory bandwidth.").
- Motivate with evidence when available: a small measurement ("Throughput
  rises until the tile width reaches 512 columns and falls beyond it"), a
  threshold from platform documentation, or a running example introduced with
  a figure reference.
- Then the approach: "To address these challenges, we ..." or "In this paper,
  we develop ...", followed by the key idea in one sentence ("The key idea is
  that ...", which 4 of 12 papers use).
- The introduction often previews the evaluation with numbers ("In our
  experiments, the analysis found 23 defects in 11 open-source applications").

## Contributions

Five of 12 papers list contributions as unlabeled bullets; others state them
in prose or pair them with numbered challenges (C1 to C3). Only one train
paper labels two or more of its contribution bullets; leave labels off.

- Lead in with one sentence ("This paper makes the following contributions:").
- Use about three items, in the order system or technique, analysis or
  mechanism, evaluation.
- Start each item with "We" or "It" (meaning the paper) and a concrete verb
  (develops, defines, presents, implements, evaluates), and name the
  artifact: the analysis, the data representation, the code generator.
- The evaluation item names the baselines and the benchmark set; it carries a
  number only when the input has one.
- When the introduction posed challenges or questions, map each contribution
  to one of them in the same order.

## Approach overview

- Opening with "This section presents ..." or "In this section, we ..." is a
  named exception to the general ban on announcements (6 of 12 train papers
  open sections this way). Keep it to one sentence and make it specific.
- Describe the components in the order they run or the order the reader needs
  them, with forward references to the subsections ("Section 4.2 describes
  how the tiles are scheduled").
- Introduce the running example early ("Consider the loop nest in Fig. 2")
  and refer back to it.
- Define each term and symbol when it first appears; expand acronyms at first
  use ("Compressed Sparse Row (CSR)").
- State design decisions with their reasons ("We restrict tiles to
  rectangular shapes because ...") and say what the restriction costs.

## Evaluation results

- Setup before results: hardware with model numbers and clock rates, memory,
  compiler and version with flags, benchmark sets with counts and selection
  criteria, baselines with versions, what is timed (kernel only, with or
  without preprocessing), how many runs, and how they are averaged.
- Walk through figures and tables: "Fig. 6(a) shows ... Each point represents
  ... As shown in Fig. 6(a), ...". Say what the axes or columns mean.
- Give each observation its cause in the next sentence ("This is because
  ...", "due to ..."; 11 of 12 papers).
- Report summary statistics with their scope: "up to 3.2x over the vendor
  library", "1.4x on average on the CPU", "for 7 of the 10 kernels",
  "11 of 14 applications reach a coverage of at least 0.9".
- Report losses and explain them ("For one kernel the generated code is 7%
  slower, because the extra index arithmetic offsets the saved memory
  traffic").
- Interpret with calibrated verbs: "shows" for what was measured, "suggests"
  or "indicates" for the inference.

## Related work

- Group by topic, with a run-in heading per group ("Sparse data layouts.") or
  an opening that names the groups ("Prior work on this problem falls into
  two groups: ...").
- Give each prior work one sentence, with the authors or the system as the
  subject: "Smith and Lee [c3] estimate frequencies when each user reports a
  single value." Present tense is common.
- End each group with the contrast: "In contrast, our approach ...",
  "Unlike this prior work, we ...", "Both approaches assume ..., while our
  work ...". Eleven of 12 train papers contrast this way.
- Cite the works you discuss; avoid bracket lists with no sentence about them.

## Conclusion

- Write one paragraph of about 100 words.
- Restate the problem and the approach in two or three sentences.
- Repeat the main result with its scope; numbers are optional.
- Name limitations and the next steps ("In the future, we plan to ..."); 10 of
  12 train papers state limitations, future work, or scope.
- Do not open with "In summary," or "In conclusion,"; the heading already
  says so.
