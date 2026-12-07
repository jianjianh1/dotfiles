# Phrasebank

Templates for constructions the train papers use often, written for this
skill (no sentence is copied from a paper). Angle brackets mark slots. Use a
template when it fits the content; do not force one in.

## Setting and problem

- <Technique> is widely used for <purpose> in <domain>.
- <Computation> arises in <application> and <application>, and its
  performance is limited by <resource> rather than <resource>.
- However, <specific property of the input or program> makes it difficult to
  <goal>.
- While <approach> works well for <regular case>, <irregular case> poses a
  different problem: <one-clause reason>.
- Existing <tools or analyses> <do X>; none of them <do Y>.

## Contribution and key idea

- In this paper, we <develop | present | propose> <name>, a <kind of
  artifact> that <does what> for <problem>.
- To address this problem, we <verb> <object>.
- The key idea is that <insight stated as a fact about the problem>.
- This paper makes the following contributions:
  - We <verb> <artifact>, which <what it enables>.
  - We evaluate <name> on <N> <benchmarks> and show that <result with number>.

## Positioning against prior work

- In contrast to <approaches that ...>, <name> <does ...>.
- Unlike <prior work> [<c>], which <assumption or limitation>, we <...>.
- <Work A> [<c>] and <Work B> [<c>] assume <...>, while our work <...>.
- <Group of approaches> differ from ours in two ways. First, <...>. Second,
  <...>.

## Exposition

- Consider <example> in Fig. <n>.
- Let us consider the execution of <algorithm> on <input>.
- Suppose that <condition>. Then <consequence>.
- Note that <caveat or boundary case>.
- Recall from Section <n> that <fact>.
- As shown in Fig. <n>, <observation>.
- Specifically, <detail>. / In particular, <case>.
- <Term> (<expansion or definition>) <predicate>.
- ... for some inputs (e.g., <example>) ... / ... the active columns (i.e.,
  columns with two or more nonzeros) ...
- The analysis has two steps: (1) <step>, and (2) <step>.

Sentence-initial connectives the papers use most: However, Thus, Hence,
Therefore, Further, In contrast, For example, In particular, Specifically,
Note that.

## Setup and results

- We ran all experiments on <CPU or GPU model> (<cores> cores at <GHz> GHz,
  <GB> GB memory), compiled with <compiler version> and <flags>.
- We time only <the kernel>; <preprocessing | data transfer> is reported
  separately in Section <n>.
- We report the average of <n> runs; the standard deviation was below <p>%.
- <Name> is up to <X>x faster than <baseline> on <platform>, with a geometric
  mean of <Y>x over <N> <benchmarks>.
- For <k> of the <N> <benchmarks>, <observation>.
- <Baseline> is faster for <cases>, because <cause>.
- The preprocessing takes between <a> and <b> times one <operation>, so it is
  amortized after <k> iterations.
- These results suggest that <inference>.

## Limitations and next steps

- <Name> targets <scope>; <other case> requires <...> and is left for future
  work.
- One limitation is that <...>.
- In the future, we plan to <...>.

## Replacements required by the house rules

The train papers use some words and marks that the user's writing rules ban.
Replace them as follows.

| Instead of | Write |
|---|---|
| leverage | use, exploit, build on |
| robust | the property itself ("handles all 840 matrices", "varies by less than 2%") |
| seamless, seamlessly | what is automatic ("without code changes", "in the same pass") |
| crucial | the consequence ("without it, the estimate is 2.5x worse") |
| em dash | a comma, a colon, parentheses, or a new sentence |
| not only X but also Y | X and Y, or two sentences |
| significant, significantly (with no number) | the number |
| novel (more than once) | what is new, stated once |
| extensive or comprehensive evaluation | the counts ("975 matrices, three platforms") |
| In recent years, ... | a concrete fact about the domain |
| It is worth noting that | Note that, or nothing |
| The rest of this paper is organized as follows | omit unless the venue requires it (4 of 12 train papers have one) |
| In summary, / In conclusion, | start with the content |
