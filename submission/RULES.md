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

rank() minimizes the sum of squared CA distances to the previous CA centroid
(or origin initially), scaled by 0.012 and weighted 1.45 for AILMFVWYC
and 0.75 otherwise to favor nonpolar burial. The tip pays 0.1 times squared
shortfall below radius 1.7 times the cube root of the current chain length to
leave room to continue growing. Each new nonadjacent CA pair pays 0.45 times
the positive part of 23 minus its squared distance to discourage close packing
below about 4.8 angstroms. clear() checks all new nonadjacent backbone atom
pairs at a stricter-than-required 2.05 angstrom minimum. Take the first clear
candidate among the best 12. On failure retry with all torsion states available
at the first three positions. If still trapped, back up two blocks and resample.
After nine failures use a single ideal helix to ensure a continuous chain.
The search sizes are hand-set runtime limits. Energy scales and torsion mixtures
are hand-chosen qualitative preferences, with no fitted weights.

## Whole-chain selection

R009 calls the same growth procedure five times for a single set of labels.
The attempts share one random number stream. The first attempt reproduces the
previous choice for the same seed and runtime. Five is a hand-set search budget
that gives an odd number of candidates and limits the extra work.

For each residue pair with j - i >= 3, take the median of the five CA distances.
The gap excludes neighbors and next-neighbors, where local geometry constrains
the distance. Score each candidate by its mean absolute distance from those
medians, giving every retained pair equal weight. Return the entire candidate
with the smallest error. Use the first candidate on a tie or if no pair qualifies.
This preserves the chosen backbone geometry and needs no coordinate alignment.

The rule assumes the candidates tend to agree on useful distances. A shared
mistake, especially several copies of the emergency helix, can win the vote.
Growth costs up to five attempts per input and distance maps use quadratic
space in sequence length. The rule adds no data or fitted parameters.

## Limitations

Local composition and ideal geometry cannot recover unique long-range contacts.
The search is greedy, with no explicit sheet pairing, side chains, hydrogen
bonds or domain placement. It can overcompact flexible regions or misestimate
turns. The emergency helix has little fold information. Public development
checks exercise the interface and geometry and can overlap the aggregate
statistics sample. They do not estimate performance on unseen structures.
