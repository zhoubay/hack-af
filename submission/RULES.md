# Backbone prediction by local statistics and discrete peptide growth

The only code is predict.py. It needs NumPy, the standard library and one table
of aggregate counts, counts.json. Prediction uses no reference files.
The inherited counts.json SHA-256 is
`70912a8e97802a515e50f4e575bffd6fae8ed7660280b4d42ebc109132a15b20`.

## Development statistics

The development metadata identifies AF2 as the model family. I inspected example
sequences, coordinate records and rough class frequencies. To obtain the table
I read the 420 rows returned in the supplied database by
`SELECT sequence,reference,fold_class FROM cases LIMIT 420`. The class column
was used only to summarize the prevalence of local shapes. No reference
sequences, identifiers, fragments or coordinate examples are stored here.

For every center i with two residues available on either side, define d(k,j)
as the Euclidean distance in angstroms from CA at j to CA at j+k.
Apply the following in order, with strict inequalities.

* H if both d(3,i-2) and d(3,i-1) are between 4.5 and 5.83, and
  5.2 < d(4,i-2) < 7.4.
* E if d(2,i-1) > 6.35 and both three-step distances exceed 8.3.
* C otherwise.

These are hand-chosen ranges around the distances expected in an ideal
alpha helix or an extended peptide. They are coarse shape labels.
For each center increment counts[label][6+j][amino acid at i+j] once for
each j from -6 through 6 for which i+j exists. Counts pool all structures.
Neither the development scores nor an optimizer set any parameters.

## Secondary structure

In secondary(), add eight pseudocounts per amino acid for stability and normalize
each row to a distribution. For H and E sum the natural log ratios against C
over available offsets, with a linear taper 1 - 0.065 |j| to reduce the influence
of the noisy outer positions. Smooth by symmetric five-site (H) and three-site
(E) averages whose coefficients are given in the two convolve calls.

Choose the maximum total score by prefix dynamic programming over disjoint
segments with at least two intervening coil positions. Coil scores zero.
A helix scores h - 0.02 - 0.25 max(e,0) per position, and a strand scores
e - 0.15 - 0.32 max(h,0). Each run pays 1.8. Strands have length 3 to 8
and pay 0.07 times the squared excess length above 5. Helices have length
at least 6, with no upper bound or extra length cost.

The long-helix scoring idea comes from [BNSWT's experiment](https://github.com/BNSWT/hack-af/commit/3f0ad86eb5eccfc4a9032b70e528dab105ec7d82).
The dev decoder penalized H after 15 sites and forced a break after 25,
even when support remained strong. This implementation uses a new
linear-time recurrence instead of testing each possible helix length.

For a prefix of length t, let D(t) be the best overall score and H(t)
the best score ending in a helix. H(t) is unavailable before t = 6.
At each later step, take the larger of two scores.

* Open a six-site helix with D(max(0, t - 8)) plus the last six helix
  scores minus 1.8. The extra two positions allow the required coil gap.
* Extend H(t - 1) by the current helix score, keeping its start position.

All longer helices add the same increment, so only the best previous H
ending matters, even if it lost to a coil or strand at that step. On exact
ties prefer the shorter helix, then use the existing C, H, E priority.
Strand enumeration stays bounded at eight sites. Only decoding has this
linear cost. A long block can still be expensive to place and can bridge a
real turn. Compare against full length enumeration on synthetic scores to
check the recurrence, allowing for rounding differences near ties. Compare
against dev at the same seed to measure the effect of the scoring change.

OpenAI Codex (GPT-6) selected the published hypothesis, designed the
recurrence and wrote the implementation and tests for a user-requested
comparison. No new data, fitted weights or changes to sampling were used.

### Reconsidering runs after decoding

Start with the decoding above, including the no-core second pass described
below when applicable. Apply at most one of the following two inherited
corrections in order, then evaluate continuity before growing coordinates.

1. Scan every window of 19 residues. When at least 12 residues belong
   to AILMFVWYC (the existing burial group) and at most one belongs to
   DEKR, mark the central 13 positions. Take the union of the marks.
   Count marked positions that the first pass did not label H. If this
   count exceeds one tenth of the whole sequence length, raise the
   marked H scores to at least 1 and cap the marked E scores at 0.
   Return a second decoding with those scores and the same run costs.
2. Otherwise, if the sequence lacks proline and the first pass contains
   H but no E, fill the interval from the first H through the last H
   with H. Keep any terminal coil. Other labels stay unchanged.

The first hypothesis is that a long nonpolar, low-charge stretch can
support a helix even when local evidence is weak. Keeping three sites
free at each end allows uncertain boundaries. The second hypothesis
is that a coil interruption may split one continuous helix when
neither proline nor a predicted strand suggests a break. Both can
incorrectly join real turns. The second affected few development cases.

OpenAI Codex (GPT-6) proposed, implemented and tested these manual
rules using public development feedback. The disagreement cutoff was
chosen after inspecting the first full comparison. The window, residue
groups and score bounds are heuristic. The comparison with and without
each correction uses the same public data. No fitted model, new table,
sample identifier or reference geometry is used for prediction.

### Helix continuity by nonpolar span count

This experiment builds on the uncapped decoder from #42 and the two
corrections from #59. It reuses the same nonpolar window mask. A core
means one contiguous run of marked sites. No new table is used.

* With no core and at least 40% H in the initial decode, add 0.15 per
  site to the H scores and repeat the decode before the proline-free
  correction above. The increment matches the magnitude of the existing
  E offset. The 40% cutoff comes from exploratory development groups where
  a uniform bonus hurt weak-H chains in combination with the geometry change.
* With one core, after the earlier corrections, examine each maximal span
  containing no proline. If it has at least 40 sites and at least two thirds
  are H, fill from its first through its last H with H, including any E,
  only if that interval overlaps the core. Forty approximates two 19-site
  windows. Two thirds asks for a clear majority. These are heuristics.
* With multiple cores, turn the gap between successive cores into coil
  only when it is at least three sites long and the gap and six sites on
  each side are all H. Three allows space to turn. Six preserves the
  decoder's minimum run length on both sides.

The one-core gate was chosen after broader bridging produced frequent
losses. Missing a true turn can extend a helix across a loop or strand.
Nonpolar patches can also split a real long helix. Verify the alternatives
by removing each correction on the same panel, including all regressions.

OpenAI Codex (GPT-6) proposed, implemented and tested these changes and
the near-trans geometry below in a user-requested development experiment.
Choices were informed by public feedback. No fit to case identity,
external sequence data, learned weights or new reference tables enter
prediction.

### Local boundary extension after segment revision

After all corrections above, read the resulting labels once. For each
maximal H run of at least 18 sites, extend each end by at most two
consecutive C sites. Stop that end at a proline, a non-C label or the
chain edge. Use the original labels for all decisions. Two extensions can
meet, but a newly joined run cannot trigger another extension.

The hypothesis is that hard segment boundaries can put a random turn too
close to an otherwise regular stretch. The length threshold is three
times the existing six-site minimum. The two-site margin matches the
decoder's minimum gap. Both are hand-chosen heuristics. This correction
can remove a real turn, including a gap created by the earlier multi-core
rule, and can change the placement of all following blocks.

OpenAI Codex proposed and tested this rule on the public development
panel at the user's request. It builds on the decoder in #42 and the
corrections in #59 and #66. Screening favored both ends over either end
alone and led to dropping a provisional restriction on the number of
marked cores. This is development-set selection. The predictor uses no
case IDs, extra tables, fitted weights, new data or extra sampling budget.

## Geometry and search

For the three helical torsion states (indices 0 through 2), use a
near-trans peptide dihedral omega of 179 degrees instead of 180. This
applies whenever the state is drawn, including coil or retry draws.
All other states retain 180 degrees. In development analysis the original
helical states advanced roughly 1.53 to 1.55 angstroms per site versus
roughly 1.50 to 1.51 for seven-step CA chords divided by seven in long
reference helices. A one-degree decrease shortens the axial step and
slightly increases the twist. The alternative 178.5 degrees gave a smaller
overall gain. Both choices were evaluated against the public panel.
Small frame changes can alter discrete packing decisions even in short
blocks. Restoring 180 degrees isolates this change at fixed labels.

rotation(), residue() and extend() advance the N-CA bond frame by ordinary
internal-coordinate rotations. Distances N-CA, CA-C, C-N and C-O are conventional
idealized peptide values 1.458, 1.525, 1.329 and 1.231 angstroms. Angles N-CA-C,
CA-C-N, C-N-CA and CA-C-O are 111.2, 116.2, 121.7 and 120.8 degrees.
Oxygen is placed opposite the following N in the
peptide plane. STATES contains my discrete phi/psi examples near the helical,
extended, polyproline-like and turn regions of the Ramachandran map.

blocks() groups a run with its preceding turn and splits off seven-residue
chunks of long coils. candidates() samples 48 alternatives per block from
the explicit lists of state indices, with repetitions specifying relative
frequencies. Helices have small torsion variation, strands somewhat more,
and coils have a wider choice with positive phi favored for Gly and restricted
phi for Pro. predict() seeds NumPy with the supplied integer modulo 2^32.

On the first attempt, include short helical turns in predicted coil. The
minimum H segment length is six. A shorter helical stretch could be missed,
and independent draws give state 0 at four consecutive ordinary coil sites
with probability (3/11)^4 per candidate. For each four-site C window without
Gly or Pro, in order, set those four positions to state 0 in six separate
rows, retaining the other sampled positions. A block of exactly four residues
needs only one such row because there is no surrounding context to vary.
The seven-site coil limit gives at most four windows, so at least 24 of 48
rows remain independent draws. Retries keep the original sampler. This
hand-set allocation consumes no extra random numbers or search slots.

An actual loop may need to reverse direction, and compactness may favor
too many short helices. Compare against independent sampling with the same
seed to test whether including these turns helps. No new data or fitting
was used. OpenAI Codex (GPT-6) proposed this sampling change, wrote the
implementation and designed the regression checks for a user-requested
independent experiment.

rank() minimizes a weighted sum of squared CA distances. For the first
block, each candidate uses its own unweighted CA centroid for compactness.
Later blocks use the previous CA centroid. The scale is 0.012 and the weights
are 1.45 for AILMFVWYC and 0.75 otherwise to favor nonpolar burial.
The tip independently uses the origin for the first block and the previous
CA centroid thereafter. It pays 0.1 times squared shortfall below radius
1.7 times the cube root of the current chain length to leave room to continue
growing.

This first-block heuristic adapts the centroid idea from hack-af PR #8.
It removes the preference for compactness around the first CA while retaining
the pilot's endpoint penalty. PR #8 used the candidate centroid for both
terms. The distinction can be tested by restoring origin-based compactness
alone. A compact first block may be inappropriate for extended segments,
and the retained endpoint preference may still bias growth. No new data
or fitted parameters are used. OpenAI Codex (GPT-6.3 Astra) proposed this
variant, wrote the implementation and designed its regression checks. Each new nonadjacent CA pair pays 0.45 times
the positive part of 23 minus its squared distance to discourage close packing
below about 4.8 angstroms. clear() checks all new nonadjacent backbone atom
pairs at a stricter-than-required 2.05 angstrom minimum. Take the first clear
candidate among the best 12. On failure retry with all torsion states available
at the first three positions. If still trapped, back up two blocks and resample.
After nine failures use a single ideal helix to ensure a continuous chain.
The search sizes are hand-set runtime limits. Energy scales and torsion mixtures
are hand-chosen qualitative preferences, with no fitted weights.

## Choosing a complete backbone

Generate five intact chains with the same labels and successive draws from
one seeded generator. The first chain follows the original single-build path.
The hypothesis is that a chain which buries nonpolar sites preferentially
has more plausible packing. Use the existing nonpolar group AILMFVWYC.

Count a contact once for each pair of CA atoms at most 8 angstroms apart
whose sequence indices differ by at least six. The distance is a hand-set
neighborhood radius. The gap excludes the nearest turns of a helix.
If n is chain length, h the number of nonpolar sites and b(i) their 0/1
indicator, a contact (i,j) contributes n times (b(i) + b(j)) minus 2h.
Summing gives h times (n - h) times the difference between the two groups'
mean contact counts per site (nonpolar minus other), when both groups exist.
An equal increase in both means cancels. A single-class sequence scores zero.

Take the first chain attaining the largest positive sum. If no sum is
positive, use the first chain. Keep every atom of the chosen chain.
To disable selection, return the first draw. For a compute-matched test,
keep all five builds and compare this choice with a median-distance vote.

As a check on the premise, count these contacts on the 420 public AFDB v6
chains selected in [the table audit](../rules/provenance.md), using the
[credited development data](../benchmark/ATTRIBUTION.md). Nonpolar sites
had a higher mean in 384 chains, equal in 16 and lower in 20. This
observation cannot establish that the rule can rank generated models.
The choice may favor an incorrect collapsed core or miss exposed nonpolar
surfaces. It uses five builds and a quadratic contact scan per chain.

This experiment uses the five-draw budget of zhoubay's
[PR #2](https://github.com/zhoubay/hack-af/pull/2) and replaces its
distance-map consensus with a sequence-dependent score. It also differs
from zhoubay's [multiscale consensus](https://github.com/zhoubay/hack-af/commit/4bc36f33c98349448abe42a1d6fc452512a7fbd4)
and [prefix contact reward](https://github.com/zhoubay/hack-af/commit/18ea93b251ac8f29b6c693ab9ffa00e253f18adf).
The latter also uses a six-site gap. Here each completed chain is scored
on its own and the fragment ranking stays unchanged. OpenAI Codex (GPT-6)
proposed the rule, checked aggregate contacts and wrote the implementation
and tests for a user-requested independent experiment. No new tables or
fitted parameters are used.

## Limitations

Local composition and ideal geometry cannot recover unique long-range contacts.
The search is greedy, with no explicit sheet pairing, side chains, hydrogen
bonds or domain placement. It can overcompact flexible regions or misestimate
turns. The emergency helix has little fold information. Public development
checks exercise the interface and geometry and can overlap the aggregate
statistics sample. They do not estimate performance on unseen structures.
