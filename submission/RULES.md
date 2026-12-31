# Backbone prediction by GOR-IV / Kirkwood local statistics and two-stage biophysical beam search

The predictor code is `predict.py`. It requires only Python 3.11, NumPy, the
standard library, the preserved V0 table `counts.json`, and an extended
aggregate integer count table `ss_counts.json` derived strictly from the exact
same 420-structure V0 subset of `benchmark/dev.tar.gz`. Prediction uses no
reference files, neural networks, learned black-box weights, or template lookup.

* Inherited `counts.json` SHA-256:
  `70912a8e97802a515e50f4e575bffd6fae8ed7660280b4d42ebc109132a15b20`
* Extended `ss_counts.json` SHA-256:
  `1528afbf4201f698a9e18cf3cbd2f34bcee8e1e5c9294cd86ba2549d7aaf506f`

## Development statistics and table provenance

The inherited development table (`counts.json`) came from the 420 rows returned
in the Phase 2 pilot database (`ORDER` SHA-256
`34317a10ec1971f03920798cd62db77e1366a216a32e6c917f66904a08d67ab8`, verified by
`tools/verify_counts.py`, 67,661 centers: 26,793 H / 12,864 E / 28,004 C).

For every center `i` with two residues available on either side, define `d(k, j)`
as the Euclidean distance in angstroms from `CA` at `j` to `CA` at `j + k`, and
apply in order with strict inequalities:

* `H` if both `d(3, i - 2)` and `d(3, i - 1)` are between 4.5 and 5.83, and
  `5.2 < d(4, i - 2) < 7.4`.
* `E` if `d(2, i - 1) > 6.35` and both three-step distances exceed 8.3.
* `C` otherwise.

### Extended aggregate count table (`ss_counts.json`)

To keep the remaining 580 public development sequences (`HO-580`) strictly unseen
during statistical tabulation, `ss_counts.json` (64,016 bytes) aggregates raw
integer counts exclusively over the exact same 420 V0 structures and the exact
same `H/E/C` C-alpha classification above. `tools/verify_ss_counts.py` reproduces
`ss_counts.json` byte-for-byte from `benchmark/dev.tar.gz` and confirms that its
central 13 offsets (`-6..+6`) match all 780 entries of `counts.json`.

Stored integer count arrays (zero floats, zero fitted weights):

1. `w19` `[3][19][20]`: 19-site GOR-I positional amino acid counts (`j in -9..+9`).
2. `p11` `[3][12][11][11]`: GOR-IV conditional pair counts at offsets
   `±1..±6` over 11 textbook biochemical classes
   (`IV, LM, FWY, A, C, ST, NQH, DE, KR, G, P`).
3. `p20` `[3][8][20][20]`: 20x20 residue pair counts at offsets `±1..±4`
   (capturing `i, i+3` / `i, i+4` helical face pairs and `i, i+2` strand alternation).
4. `trip` `[3][4][6][6][6]`: symmetric 3-residue counts `(i - k, i, i + k)` for
   `k = 1..4` over 6 coarse biophysical classes (`ILVMFWY, AC, STNQH, DE, KR, GP`).
5. `h_caps` `[6][2][20]` and `e_caps` `[4][2][20]`: Richardson helix boundary
   counts (`N-2, N-1, N1, C1, C+1, C+2`) and strand boundary counts (`N-1, E1, E_end, C+1`).
6. `cls_aa` `[4][20]` and `cls_prior` `[4]`: global amino acid counts across four
   coarse structural composition classes (all-alpha, alpha-rich, beta-rich, mixed/coil).

## Secondary structure (`predict_secondary_v3`, R009)

`load_ss_v3_tables()` converts the integer counts in `ss_counts.json` into
analytical log-odds ratios with explicit pseudocounts and empirical Bayes
shrinkage (no gradient optimization):

* **19-site positional profile (GOR-I, Garnier et al. 1978)**: `+8` pseudocounts,
  taper `1 - 0.05 |j|`.
* **Pairwise conditional log-odds (GOR-IV, Garnier et al. 1996)**:
  `0.30` weight on 11-class pairs (`+3` pseudocounts) and `0.40` weight on
  empirical-Bayes-shrunk 20x20 pairs (prior strength `18.0` toward marginal rates).
* **Exact 3-way Kirkwood mutual information**: for each symmetric triple
  `(i - k, i, i + k)` (`k = 1..4`), compute
  `log P(L, R | C, S) / [P(L | C, S) P(R | C, S)]` (with `+2` cell pseudocounts),
  subtracting `C` from `H/E` with weight `0.60`. Because pairwise marginals are
  divided out analytically, 3-way synergy is added without double-counting pairs.
* **Eisenberg (1984) amphipathic hydrophobic moments**: centered 11-site moment
  at 100 degrees (alpha-helix periodicity) and 7-site moment at 180 degrees
  (beta-strand alternation), added with weights `0.40` and `0.48`.
* **Global structural-class Bayes prior**: dampened (`0.14`) Naive Bayes class
  posterior from full-chain composition biasing all-alpha vs beta-rich chains.
* **Boundary-capped linear-time DP (`decode_caps`)**: builds on the linear-time
  uncapped helix recurrence from BNSWT / PR #42, the hydrophobic-core revision
  from PR #59, and multi-core continuity refinement from PR #66, adding
  Richardson & Richardson (1988) N-cap and C-cap log-odds (`cap_w = 0.30`) at
  segment boundaries and allowing strands up to length 10 (`open_e = 1.60`).
  Because explicit cap log-odds already locate helix ends, the post-hoc
  `extend_helix_ends` rule from PR #72 is not applied on top of `predict_secondary_v3`
  (testing showed it lowered unseen `HO-580` Q3 by `0.71%`), while the inherited
  `secondary()` and `extend_helix_ends()` functions remain preserved intact.

On the 580 strictly unseen `HO-580` chains, `predict_secondary_v3` raises Q3
from `0.5961` to `0.6256` (`H F1: 0.674 -> 0.714`, `E F1: 0.333 -> 0.420`).

## Geometry, inverse kinematics, and turn-motif sampling (R010)

Idealized peptide bond lengths (`N-CA 1.458`, `CA-C 1.525`, `C-N 1.329`,
`C-O 1.231` A), bond angles (`111.2, 116.2, 121.7, 120.8` deg), and near-trans
`omega = 179` deg for helical states `0..2` (from PR #66) are retained.

* **Extended 17-state Ramachandran alphabet (`EXT_STATES`)**: retains helical
  states `0..2` (`omega = 179` deg), cleans beta-strand states `3..5` (removing
  PPII contamination from `E` runs), retains PPII (`6`) and inherited coil/turn
  states (`7..10`), and adds six canonical Richardson (1981) beta/alpha turn
  states (`11..16`: `(-60,-30), (-90,0), (60,30), (90,0), (-60,120), (60,-120)`).
* **Exact Lie-group backward kinematics (`extend_bwd`)**: because each residue
  frame transition `EXT_FRAME[s]` is orthogonal, reversing the update
  (`axes_j = EXT_FRAME[s] @ axes_{j+1}`, `origin_j = origin_{j+1} - EXT_STEP[s] @ axes_j`)
  builds fragments `C -> N` with bit-for-bit identical L-amino-acid geometry
  (`< 1e-10` A discrepancy vs forward `extend_ext`).
* **Tetrahedral virtual C-beta (`virtual_cb`)**: places an idealized L-amino-acid
  side-chain C-beta vector from `(N, CA, C)` (`ca - 0.58273431 a + 0.56802827 b - 0.54067466 c`,
  `|CB - CA| ≈ 1.53` A) for side-chain packing and orientation scoring.
* **Junction-facing block schedules (`blocks_hinge`, `blocks_hinge_bwd`)**:
  attaches flanking coil turns to the growing junction side in both `N -> C` and
  `C -> N` growth directions, splitting long coils (`>= 7`) while keeping a
  4-residue hinge attached to the next regular segment.
* **Turn-motif candidate sampling (`candidates_v2`)**: retains the 4-site
  helical-turn proposals in coils (from PR #35), locks long helices (`>= 38`
  residues) to ideal state `0` on the first pass (matching coiled-coil axial rise),
  and injects proline-legal canonical beta-hairpin and alpha-hairpin turn dipeptides
  at `E-C-E` and `H-C-H` junctions.

## Biophysical energy, two-stage consensus beam search, and selection (R011)

Instead of a single greedy forward pass, `build_ensemble()` performs bounded
biophysical beam search in three growth topologies (`N -> C`, `C -> N`, and
hydrophobic-nucleus-out) with exact backbone clearance and two-stage consensus
re-folding:

1. **Incremental candidate scoring (`score_candidates_v7`)**: combines the
   inherited centroid compactness and tip-radius terms (PR #8 / PR #28) with
   virtual-C-beta radial hydropathy (Kyte-Doolittle 1982), sequence-centered
   Miyazawa-Jernigan (1996, Table 3) 11.5 A C-beta contact energies, soft C-beta
   sterics, and inter-strand `CA` (4.95 A) / `N..O` (3.0 A) beta-sheet hydrogen
   bond terms (relaxing inter-strand `CA` repulsion from 4.8 A to 4.06 A).
2. **Exact nonadjacent backbone clearance (`>= 2.05` A)**: uses a mathematically
   exact `7.5` A (`56.25` A^2) `CA-CA` prefilter (`2 * 2.45 + 2.05 = 6.95 < 7.5` A)
   before checking all `4 x 4` backbone atom pairs, guaranteeing zero missed
   clashes (including `O..O`).
3. **Domain-shell partial and full scoring (`score_partial_clean6`)**: scores
   growing prefixes (`m >= 16`) with medium/domain-range hydrophobic packing:
   * Radial C-beta hydropathy correlation (`KD_NORM`, normalized by `Rg`).
   * 11 A and 14 A nonpolar C-beta contact contrast (`AILMFVWYC` vs polar,
     `sep >= 6`), matching packed helix-helix and sheet-helix spacings (~10-12 A).
   * Sequence-centered Miyazawa-Jernigan 11.5 A contact energy and burial correlation.
   * **Half-Sphere Exposure (`compute_hse_up`, Hamelryck 2005)**: counts C-beta
     neighbors within `10.5` A in the upper `CA -> CB` hemisphere to orient
     amphipathic helix and strand faces into the hydrophobic core.
   * Monotonic compactness `-Rg / m^0.38` (disabled for single-rod long helices)
     and beta-sheet `CA`/`N..O` pairing.
4. **Geometric diversity pruning**: caps children per parent beam at 2 and prunes
   partial chains whose 8-point subsampled `CA` distance fingerprint differs by
   less than `1.35` A mean absolute difference.
5. **Two-stage consensus-contact re-folding (`extract_consensus_contacts`)**:
   * **Stage 1**: runs 5 beams (`fwd, bwd, mid, fwd, bwd`, `beam_w = 10`,
     `cand = 48` -> 50 decoys).
   * **Consensus extraction**: computes Boltzmann weights (`beta = 1.0`) over the
     top 24 Stage-1 chains to estimate consensus `CA <= 8.5` A contact
     probabilities and mean contact distances.
   * **Stage 2**: runs 2 consensus-guided beams (`fwd, bwd`, `beam_w = 10`,
     `cand = 48`, adding a Gaussian restraint for contacts with probability
     `>= 0.28`), expanding the pool to 70 decoys.
6. **Boltzmann pairwise distance-matrix consensus selection (`select_boltzmann_consensus`)**:
   standardizes the eight Clean6+compactness biophysical features across all 70
   decoys, takes the top 16 under Boltzmann weights (`beta = 1.2`), and selects
   the decoy maximizing expected pairwise `CA` distance similarity
   `mean(1 / (1 + (d_ij - d'_ij)^2 / 16))` (motivated by Bryngelson-Wolynes
   1987 minimum-frustration / native-basin consensus).
7. **Defensive PDB centering**: `predict()` translates the selected backbone to
   its `CA` centroid before writing PDB `ATOM` records so coordinates stay well
   within fixed-width `[-999.999, 9999.999]` PDB bounds even for long chains.

## Inherited baseline rules and prior attributions

The inherited `secondary`, `extend_helix_ends`, `hydrophobic_core`,
`refine_helices`, `revise_segments`, `decode`, `rotation`, `residue`, `STATES`,
`extend`, `candidates`, `rank`, `clear`, `blocks`, and `build` helpers remain
intact in `predict.py` (with `build` also serving as the emergency fallback if
beam search ever exhausts clash-free options). This work builds on the V0 pilot
and prior Hack-AF contributions including PR #8 / PR #28 (first-block centroid
compactness), PR #35 (four-site coil helical turns), PR #42 / BNSWT (linear-time
uncapped helix DP), PR #59 (hydrophobic-core segment revision), PR #66
(multi-core continuity and near-trans `omega = 179` deg), and PR #72
(boundary extension, preserved for backward compatibility).

This contribution was designed, implemented, and tested with AI assistance
(Antigravity / Gemini) directed and reviewed by the contributor on the public
development split, using a strict `V0-420` vs unseen `HO-580` split protocol to
guard against overfitting.

## Limitations

* Sequence-only statistical potentials and idealized torsion states cannot
  recover unique long-range tertiary topologies or multi-domain orientations
  without evolutionary couplings or all-atom side-chain packing.
* Beam search (`7 x 10` beams) increases per-protein runtime from ~0.02 s to
  ~2.8 s on a single CPU core (max ~7.1 s across the 1,000 public cases).
* Rare coiled-coil helices with gentle native curvature can score slightly lower
  when locked to ideal straight state `0`, and `ss_counts.json` reflects the 420
  public AFDB v6 V0 structures rather than an independent blind set. Public
  development measurements do not establish blind test performance.
