# Backbone prediction by local statistics and discrete peptide growth

The only code is predict.py. It needs NumPy, the standard library and one table
of aggregate counts, counts.json. Prediction uses no reference files.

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
e - 0.15 - 0.32 max(h,0). Each pays 1.8 plus 0.07 times squared excess length
above 15 for H or 5 for E. Allowed lengths are 6 to 25 and 3 to 8 respectively.
These are my heuristics to suppress isolated calls and prefer continuous helices
and shorter strands when there is weak or overlapping evidence.

## Geometry and search

rotation(), residue() and extend() advance the N-CA bond frame by ordinary
internal-coordinate rotations. Distances N-CA, CA-C, C-N and C-O are conventional
idealized peptide values 1.458, 1.525, 1.329 and 1.231 angstroms. Angles N-CA-C,
CA-C-N, C-N-CA and CA-C-O are 111.2, 116.2, 121.7 and 120.8 degrees.
Peptide bonds are trans. Oxygen is placed opposite the following N in the
peptide plane. STATES contains my discrete phi/psi examples near the helical,
extended, polyproline-like and turn regions of the Ramachandran map.

blocks() groups a run with its preceding turn and splits off seven-residue
chunks of long coils. candidates() samples 48 alternatives per block from
the explicit lists of state indices, with repetitions specifying relative
frequencies. Helices have small torsion variation, strands somewhat more,
and coils have a wider choice with positive phi favored for Gly and restricted
phi for Pro. predict() seeds NumPy with the supplied integer modulo 2^32.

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
After nine failures discard that walk.
The search sizes are hand-set runtime limits. Energy scales and torsion mixtures
are hand-chosen qualitative preferences, with no fitted weights.

## Choosing a complete backbone

A single early turn can redirect every later block. To reduce sensitivity
to that draw, sample_backbone() runs up to nine walks with the same labels
and one advancing random stream. The first walk uses the original draw.
Only complete walks vote. If none succeeds, return the original emergency
ideal helix. With one or two successes, keep the first. For chains shorter
than eight residues there is no eligible gap, so stop at the first success.

For each gap g = 4, 8, 16, ... with 2g <= chain length, consensus() computes
the CA distance between positions i and i+g in every successful walk. Take
the median across walks separately for each pair. For each walk, cap its
absolute deviation from that median at 6 angstroms and average over i.
Sum these averages over gaps and choose the lowest loss, breaking ties in
generation order. Distances are invariant to rigid motion. Returning the
entire selected walk preserves the existing backbone and clash checks.

The gap starts beyond immediate neighbors and doubles to cover several
scales with equal weight, always retaining at least half the chain as
starting positions. The cap limits the effect of a displaced segment.
Nine walks and the cap are hand choices. Consensus can reinforce shared
packing errors and costs up to nine growth attempts per chain. To ablate
selection, take the first complete walk from the same draws. No extra
statistics or references are used. The contributor requested a fresh cloud
experiment. OpenAI Codex (GPT-6) chose this rule and wrote the changes.

## Limitations

Local composition and ideal geometry cannot recover unique long-range contacts.
The search is greedy, with no explicit sheet pairing, side chains, hydrogen
bonds or domain placement. It can overcompact flexible regions or misestimate
turns. The emergency helix has little fold information. Public development
checks exercise the interface and geometry and can overlap the aggregate
statistics sample. They do not estimate performance on unseen structures.
