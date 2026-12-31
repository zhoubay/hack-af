"""White-box protein backbone predictor using GOR-IV/Kirkwood SS and two-stage biophysical beam search."""
import argparse
from functools import lru_cache
import json
from pathlib import Path
import re

import numpy as np

AA = 'ACDEFGHIKLMNPQRSTVWY'
AA_IDX = {a: i for i, a in enumerate(AA)}
NAMES = dict(zip(AA, 'ALA CYS ASP GLU PHE GLY HIS ILE LYS LEU MET ASN PRO GLN ARG SER THR VAL TRP TYR'.split()))

# Textbook biophysical scales (zero fitting to development scores):
# Kyte-Doolittle (1982) hydropathy normalized to [-0.90, +1.00].
KD_NORM = {
    'I': 1.00, 'V': 0.93, 'L': 0.85, 'F': 0.72, 'C': 0.60, 'M': 0.50, 'A': 0.40,
    'W': 0.45, 'Y': 0.25, 'G': 0.00, 'T': -0.10, 'S': -0.15, 'P': -0.25,
    'H': -0.45, 'N': -0.60, 'Q': -0.60, 'D': -0.75, 'E': -0.75, 'K': -0.85, 'R': -0.90,
}
# Eisenberg (1984) consensus hydrophobicity for amphipathic helical/strand moments.
EIS = {
    'I': 1.38, 'F': 1.19, 'V': 1.08, 'L': 1.06, 'W': 0.81, 'M': 0.64, 'A': 0.62,
    'G': 0.48, 'C': 0.29, 'Y': 0.26, 'P': 0.12, 'T': -0.05, 'S': -0.18,
    'H': -0.40, 'E': -0.74, 'N': -0.78, 'Q': -0.85, 'D': -0.90, 'K': -1.50, 'R': -2.53,
}
# Biochemical residue partitions matching tools/verify_ss_counts.py.
CHEM11_GROUPS = ['IV', 'LM', 'FWY', 'A', 'C', 'ST', 'NQH', 'DE', 'KR', 'G', 'P']
CHEM11 = {a: gi for gi, grp in enumerate(CHEM11_GROUPS) for a in grp}
CHEM6_GROUPS = ['ILVMFWY', 'AC', 'STNQH', 'DE', 'KR', 'GP']
CHEM6 = {a: gi for gi, grp in enumerate(CHEM6_GROUPS) for a in grp}

# Miyazawa-Jernigan (1996, J. Mol. Biol. 256:623-644, Table 3) statistical contact energies.
_MJ_ORDER = 'CMFILVWYAGTSNQDEHRKP'
_MJ_UPPER = [
    [-5.44, -4.99, -5.80, -5.50, -5.83, -4.96, -4.95, -4.16, -3.57, -3.16, -3.11, -2.86, -2.59, -2.85, -2.41, -2.27, -3.60, -2.57, -1.95, -3.07],
    [-5.46, -6.56, -6.02, -6.41, -5.32, -5.55, -4.91, -3.94, -3.39, -3.51, -3.03, -2.95, -3.30, -2.57, -2.89, -3.98, -3.12, -2.48, -3.45],
    [-7.26, -6.84, -7.28, -6.29, -6.16, -5.66, -4.81, -4.13, -4.28, -4.02, -3.75, -4.10, -3.48, -3.56, -4.77, -3.98, -3.36, -4.25],
    [-6.54, -7.04, -6.05, -5.78, -5.25, -4.58, -3.78, -4.03, -3.52, -3.24, -3.67, -3.17, -3.27, -4.14, -3.63, -3.01, -3.76],
    [-7.37, -6.48, -6.14, -5.67, -4.91, -4.16, -4.34, -3.92, -3.74, -4.04, -3.40, -3.59, -4.54, -4.03, -3.37, -4.20],
    [-5.52, -5.18, -4.62, -4.04, -3.38, -3.46, -3.05, -2.83, -3.07, -2.48, -2.67, -3.58, -3.07, -2.49, -3.32],
    [-5.06, -4.66, -3.82, -3.42, -3.22, -2.99, -3.07, -3.11, -2.84, -2.99, -3.98, -3.41, -2.69, -3.73],
    [-4.17, -3.36, -3.01, -3.01, -2.78, -2.76, -2.97, -2.76, -2.79, -3.52, -3.16, -2.60, -3.19],
    [-2.72, -2.31, -2.32, -2.01, -1.84, -1.89, -1.70, -1.51, -2.41, -1.83, -1.31, -2.03],
    [-2.24, -2.08, -1.82, -1.74, -1.66, -1.59, -1.22, -2.15, -1.72, -1.15, -1.87],
    [-2.12, -1.96, -1.88, -1.90, -1.80, -1.74, -2.42, -1.90, -1.31, -1.90],
    [-1.67, -1.58, -1.49, -1.63, -1.48, -2.11, -1.62, -1.05, -1.57],
    [-1.68, -1.71, -1.68, -1.51, -2.08, -1.64, -1.21, -1.53],
    [-1.54, -1.46, -1.42, -1.98, -1.80, -1.29, -1.73],
    [-1.21, -1.02, -2.32, -2.29, -1.68, -1.33],
    [-0.91, -2.15, -2.27, -1.80, -1.26],
    [-3.05, -2.16, -1.35, -2.25],
    [-1.55, -0.59, -1.70],
    [-0.12, -0.97],
    [-1.75],
]
MJ = np.zeros((20, 20), dtype=float)
for _im, _row in enumerate(_MJ_UPPER):
    _ai = AA_IDX[_MJ_ORDER[_im]]
    for _off, _val in enumerate(_row):
        _aj = AA_IDX[_MJ_ORDER[_im + _off]]
        MJ[_ai, _aj] = MJ[_aj, _ai] = _val


# ---------------------------------------------------------------------------
# Inherited R001-R007 baseline helpers (preserved for regression compatibility)
# ---------------------------------------------------------------------------

def secondary(sequence):
    """Classify a residue using a window of positional frequency ratios."""
    n = len(sequence)
    tables = json.loads(Path(__file__).with_name('counts.json').read_text())
    counts = np.array([[[row[r] for r in AA] for row in tables[s]]
                       for s in 'HEC'], dtype=float) + 8
    rates = counts / counts.sum(axis=2, keepdims=True)
    ratios = np.log(rates[:2] / rates[2:])
    index = np.array([AA.index(a) for a in sequence])
    odds = np.zeros((2, n))
    for j in range(-6, 7):
        sites = np.arange(max(-j, 0), min(n - j, n))
        odds[:, sites] += ratios[:, j + 6, index[sites + j]] * (1 - 0.065 * abs(j))
    h = np.convolve(odds[0], [0.12, 0.2, 0.36, 0.2, 0.12], 'same')
    e = np.convolve(odds[1], [0.2, 0.6, 0.2], 'same')
    helix = h - 0.02 - 0.25 * np.maximum(e, 0)
    strand = e - 0.15 - 0.32 * np.maximum(h, 0)
    labels = revise_segments(sequence, helix, strand)
    return extend_helix_ends(sequence, labels)


def extend_helix_ends(sequence, labels):
    """Allow up to two adjacent coil sites at either end of a long H run."""
    result = list(labels)
    for run in re.finditer('H{18,}', labels):
        for i, step in ((run.start() - 1, -1), (run.end(), 1)):
            for _ in range(2):
                if not 0 <= i < len(labels) or labels[i] != 'C' or sequence[i] == 'P':
                    break
                result[i] = 'H'
                i += step
    return ''.join(result)


def hydrophobic_core(sequence):
    """Mark the central 13 sites of each low-charge, nonpolar 19-site window."""
    if len(sequence) < 19:
        return np.zeros(len(sequence), dtype=bool)
    window = np.ones(19, dtype=int)
    nonpolar = np.array([aa in 'AILMFVWYC' for aa in sequence], dtype=int)
    charged = np.array([aa in 'DEKR' for aa in sequence], dtype=int)
    windows = ((np.convolve(nonpolar, window, 'valid') >= 12) &
               (np.convolve(charged, window, 'valid') <= 1))
    return np.pad(np.convolve(windows, np.ones(13, dtype=int), 'full') > 0, 3)


def refine_helices(sequence, labels, core):
    """Distinguish long single stretches from separate nonpolar spans."""
    edges = np.flatnonzero(np.diff(core, prepend=False, append=False))
    result = list(labels)
    if len(edges) >= 4:
        for left, right in zip(edges[1::2], edges[2::2]):
            gap = right - left
            if gap >= 3 and labels[left - 6:right + 6] == 'H' * (gap + 12):
                result[left:right] = 'C' * gap
    elif len(edges):
        start = 0
        for span in sequence.split('P'):
            stop = start + len(span)
            local = labels[start:stop]
            if len(span) >= 40 and 3 * local.count('H') >= 2 * len(span):
                a, b = start + local.index('H'), start + local.rindex('H') + 1
                if core[a:b].any():
                    result[a:b] = 'H' * (b - a)
            start = stop + 1
    return ''.join(result)


def revise_segments(sequence, helix, strand):
    """Correct the initial decoding before evaluating helix continuity."""
    labels = decode(helix, strand)
    core = hydrophobic_core(sequence)
    if not core.any() and 5 * labels.count('H') >= 2 * len(sequence):
        labels = decode(helix + 0.15, strand)
    missed = sum(mark and label != 'H' for mark, label in zip(core, labels))
    if 10 * missed > len(sequence):
        h = np.where(core, np.maximum(helix, 1.), helix)
        e = np.where(core, np.minimum(strand, 0.), strand)
        labels = decode(h, e)
    elif 'P' not in sequence and 'E' not in labels and 'H' in labels:
        start = labels.index('H')
        stop = labels.rindex('H') + 1
        labels = labels[:start] + 'H' * (stop - start) + labels[stop:]
    return refine_helices(sequence, labels, core)


def decode(helix, strand):
    """Choose disjoint runs in linear time, with two coils between runs."""
    n = len(helix)
    energy = np.zeros(n + 1)
    trace = [None]
    h_score = -np.inf
    h_start = 0
    for stop in range(1, n + 1):
        best = (energy[stop - 1], stop - 1, 'C')
        if stop >= 6:
            start = stop - 6
            opened = energy[max(0, start - 2)] + helix[start:stop].sum() - 1.8
            h_score += helix[stop - 1]
            if opened >= h_score:
                h_score, h_start = opened, start
            if h_score > best[0]:
                best = (h_score, h_start, 'H')
        total = 0.
        for size in range(1, min(stop, 8) + 1):
            start = stop - size
            total += strand[start]
            if size >= 3:
                value = energy[max(0, start - 2)] + total - 1.8 - 0.07 * max(0, size - 5) ** 2
                if value > best[0]:
                    best = (value, start, 'E')
        energy[stop] = best[0]
        trace.append(best[1:])
    states = ['C'] * n
    while n:
        start, label = trace[n]
        states[start:n] = [label] * (n - start)
        n = start if label == 'C' else max(0, start - 2)
    return ''.join(states)


def rotation(angle, torsion):
    """Advance the orthonormal frame with x along the last bond."""
    a, t = np.deg2rad([180. - angle, torsion])
    c, s = np.cos(a), np.sin(a)
    u, v = np.cos(t), np.sin(t)
    return np.array([[c, -s, 0], [s * u, c * u, -v], [s * v, c * v, u]])


def residue(phi, psi):
    """Place a peptide group relative to current CA and N-CA frame."""
    frame_c = rotation(111.2, phi)
    frame_n = frame_c @ rotation(116.2, psi)
    omega = 179. if (phi, psi) in STATES[:3] else 180.
    frame_next = frame_n @ rotation(121.7, omega)
    carbon = 1.525 * frame_c[:, 0]
    oxygen = carbon + 1.231 * (frame_c @ rotation(120.8, psi + 180))[:, 0]
    nitrogen = carbon + 1.329 * frame_n[:, 0]
    next_ca = nitrogen + 1.458 * frame_next[:, 0]
    return np.array([[-1.458, 0, 0], [0, 0, 0], carbon, oxygen]), next_ca, frame_next


# Original discrete Ramachandran regions for helices, strands and turns.
STATES = [(-64, -42), (-62, -43), (-65, -40), (-117, 130), (-103, 120),
          (-134, 139), (-76, 145), (-82, -17), (-94, 8), (65, 27), (83, 8)]
ATOMS, STEP, FRAME = [np.array(v) for v in zip(*(residue(*s) for s in STATES))]


def extend(origin, axes, codes):
    """Generate several alternatives for one fragment together."""
    k, width = codes.shape
    out = np.empty((k, width, 4, 3))
    for j in range(width):
        ids = codes[:, j]
        out[:, j] = ATOMS[ids] @ axes + origin[..., None, :]
        origin = origin + (STEP[ids, None, :] @ axes)[:, 0, :]
        axes = FRAME[ids].transpose(0, 2, 1) @ axes
    return out, origin, axes


def candidates(s, labels, rng, retry):
    """Include short helical turns among the independent coil draws."""
    count = 48
    ids = np.empty((count, len(s)), dtype=int)
    for i, (aa, label) in enumerate(zip(s, labels)):
        if label == 'H':
            choices = [0, 0, 0, 1, 2]
        elif label == 'E':
            choices = [3, 3, 4, 5, 6]
        elif aa == 'G':
            choices = [0, 6, 7, 8, 9, 9, 10, 10, 3]
        elif aa == 'P':
            choices = [0, 6, 6, 7]
        else:
            choices = [0, 0, 0, 3, 4, 6, 6, 7, 7, 8, 9]
        ids[:, i] = np.array(choices)[rng.integers(len(choices), size=count)]
    if retry:
        width = min(3, len(s))
        ids[:, :width] = rng.integers(len(STATES), size=(count, width))
    else:
        row = 0
        copies = 1 if len(s) == 4 else 6
        for i in range(len(s) - 3):
            if labels[i:i + 4] == 'CCCC' and all(aa not in 'GP' for aa in s[i:i + 4]):
                ids[row:row + copies, i:i + 4] = 0
                row += copies
    return ids


def distances(x, y):
    """Squared distance array. Leading dimensions may index candidates."""
    return (np.sum(x * x, axis=-1)[..., :, None] + np.sum(y * y, axis=-1)[..., None, :]
            - 2 * (x @ y.swapaxes(-1, -2)))


def rank(old, options, buried):
    """Compact growth, emphasizing burial of nonpolar residues."""
    x = options[:, :, 1, :]
    m = len(old)
    w = x.shape[1]
    ca = old[:, 1, :]
    center = ca.mean(axis=0) if m else np.zeros(3)
    radius2 = np.sum((x - center) ** 2, axis=2)
    compact2 = radius2
    if not m:
        compact2 = np.sum((x - x.mean(axis=1, keepdims=True)) ** 2, axis=2)
    score = (compact2 * buried).sum(axis=1) * 0.012
    score += 0.1 * np.maximum(0, 1.7 * (m + w) ** (1 / 3) - np.sqrt(radius2[:, -1])) ** 2
    if m:
        d = distances(x, ca)
        d[:, 0, -1] = 100
        score += 0.45 * np.maximum(0, 23. - d).sum(axis=(1, 2))
    d = distances(x, x)
    mask = np.tril(np.ones((w, w), dtype=bool), -2)
    score += 0.45 * np.maximum(0, 23. - d[:, mask]).sum(axis=1)
    return np.argsort(score)


def clear(old, candidate):
    """Test every non-neighbor pair, including across the fragment join."""
    w = len(candidate)
    x = candidate.reshape(-1, 3)
    if len(old):
        d = distances(x, old.reshape(-1, 3))
        d[:4, -4:] = 100
        if d.min() < 2.05 ** 2:
            return False
    d = distances(x, x).reshape(w, 4, w, 4).min(axis=(1, 3))
    return not np.any(np.tril(d < 2.05 ** 2, -2))


def blocks(labels):
    """Group each regular run with its preceding turn."""
    begin = 0
    while begin < len(labels):
        stop = begin
        while stop < len(labels) and labels[stop] == 'C' and stop - begin < 7:
            stop += 1
        if stop < len(labels) and stop - begin < 7:
            kind = labels[stop]
            while stop < len(labels) and labels[stop] == kind:
                stop += 1
        yield begin, stop
        begin = stop


def build(sequence, labels, rng):
    """Greedily pack fragments. Backtrack across a trapped junction."""
    coords = np.zeros((len(sequence), 4, 3))
    weight = np.array([1.45 if r in 'AILMFVWYC' else 0.75 for r in sequence])
    spans = list(blocks(labels))
    history = [(np.zeros(3), np.eye(3))]
    j = failures = 0
    while j < len(spans) and failures < 9:
        a, b = spans[j]
        for retry in range(2):
            codes = candidates(sequence[a:b], labels[a:b], rng, retry)
            options, end, frame = extend(*history[-1], codes)
            order = rank(coords[:a], options, weight[a:b])
            choice = next((i for i in order[:12] if clear(coords[:a], options[i])), None)
            if choice is not None:
                coords[a:b] = options[choice]
                history.append((end[choice], frame[choice]))
                j += 1
                break
        else:
            failures += 1
            j = max(0, j - 2)
            history = history[:j + 1]
    if j < len(spans):
        return extend(np.zeros(3), np.eye(3), np.zeros((1, len(sequence)), int))[0][0]
    return coords


# ---------------------------------------------------------------------------
# R009: Secondary structure via GOR-IV pairs, Kirkwood 3-way MI, and caps
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def load_ss_v3_tables():
    """Load integer counts from ss_counts.json (V0-420 only) and derive exact log-odds."""
    raw = json.loads(Path(__file__).with_name('ss_counts.json').read_text(encoding='utf-8'))

    w19 = np.asarray(raw['w19'], dtype=float) + 8.0
    r19 = w19 / w19.sum(axis=2, keepdims=True)
    l19 = np.log(r19[:2] / r19[2:])

    p11_raw = np.asarray(raw['p11'], dtype=float)
    p11_c = (p11_raw + 3.0) / (p11_raw.sum(axis=3, keepdims=True) + 33.0)
    p11_m = p11_raw.sum(axis=2)
    p11_b = (p11_m + 3.0) / (p11_m.sum(axis=2, keepdims=True) + 33.0)
    l_p11 = np.log(p11_c[:2] / p11_b[:2, :, None, :]) - np.log(p11_c[2:] / p11_b[2:, :, None, :])

    p20_raw = np.asarray(raw['p20'], dtype=float)
    p20_m = p20_raw.sum(axis=2)
    p20_b = (p20_m + 1.0) / (p20_m.sum(axis=2, keepdims=True) + 20.0)
    p20_c = (p20_raw + 18.0 * p20_b[:, :, None, :]) / (p20_raw.sum(axis=3, keepdims=True) + 18.0)
    l_p20 = np.log(p20_c[:2] / p20_b[:2, :, None, :]) - np.log(p20_c[2:] / p20_b[2:, :, None, :])

    # Exact Kirkwood 3-way interaction: log P(L,R|C,S) / [P(L|C,S) P(R|C,S)] (no pair double-counting).
    trip_raw = np.asarray(raw['trip'], dtype=float)
    p_lr_c = (trip_raw + 2.0) / (trip_raw.sum(axis=(2, 4), keepdims=True) + 72.0)
    rl = trip_raw.sum(axis=4)
    rr = trip_raw.sum(axis=2)
    p_l_c = (rl + 2.0) / (rl.sum(axis=2, keepdims=True) + 12.0)
    p_r_c = (rr + 2.0) / (rr.sum(axis=3, keepdims=True) + 12.0)
    inter3 = np.log(p_lr_c / (p_l_c[:, :, :, :, None] * p_r_c[:, :, None, :, :] + 1e-12))
    l_trip = inter3[:2] - inter3[2:]

    def cap_lr(arr):
        a = np.asarray(arr, dtype=float) + 2.0
        return np.log((a[0] / a[0].sum()) / (a[1] / a[1].sum()))

    h_caps = np.asarray(raw['h_caps'], dtype=float)
    e_caps = np.asarray(raw['e_caps'], dtype=float)
    cls_aa = np.asarray(raw['cls_aa'], dtype=float) + 5.0
    cls_prior = np.asarray(raw['cls_prior'], dtype=float)
    return {
        'l19': l19,
        'p_offs': list(raw['p_offs']),
        'l_p11': l_p11,
        'd_offs': list(raw['d_offs']),
        'l_p20': l_p20,
        't_ks': list(raw['sym_ks']),
        'l_trip': l_trip,
        'lh': [cap_lr(h_caps[k]) for k in range(6)],
        'le': [cap_lr(e_caps[k]) for k in range(4)],
        'cls_logp': np.log(cls_aa / cls_aa.sum(axis=1, keepdims=True)),
        'cls_lprior': np.log(cls_prior / cls_prior.sum()),
    }


def _window_mean(arr, width):
    """Exact centered running mean of length len(arr) for any sequence length >= 1."""
    n = len(arr)
    cs = np.concatenate([[0.0], np.cumsum(arr)])
    half = width // 2
    idx = np.arange(n)
    lo = np.maximum(0, idx - half)
    hi = np.minimum(n, idx + width - half)
    return (cs[hi] - cs[lo]) / (hi - lo)


def _centered_conv(arr, kernel):
    """Centered 1D convolution always returning length len(arr)."""
    n = len(arr)
    k = len(kernel)
    full = np.convolve(arr, kernel, mode='full')
    start = k // 2
    return full[start:start + n]


def decode_caps(ai, hh, ee, lh, le, cap_w=0.30):
    """Linear-time segment DP with Richardson helix/strand N-cap and C-cap log-odds."""
    n = len(hh)
    ps_h = np.concatenate([[0.0], np.cumsum(hh)])
    ps_e = np.concatenate([[0.0], np.cumsum(ee)])
    en = np.zeros(n + 1)
    tr = [None]
    bho = -np.inf
    bhs = 0
    for stop in range(1, n + 1):
        best = (en[stop - 1], stop - 1, 'C')
        if stop >= 6:
            s = stop - 6
            nc = ((lh[1][ai[s - 1]] if s > 0 else 0.0)
                  + 0.4 * (lh[0][ai[s - 2]] if s > 1 else 0.0)
                  + 0.6 * lh[2][ai[s]])
            ov = en[max(0, s - 2)] - ps_h[s] + cap_w * nc - 1.80
            if ov >= bho:
                bho, bhs = ov, s
            cc = ((lh[4][ai[stop]] if stop < n else 0.0)
                  + 0.4 * (lh[5][ai[stop + 1]] if stop + 1 < n else 0.0)
                  + 0.6 * lh[3][ai[stop - 1]])
            ch_v = bho + ps_h[stop] + cap_w * cc
            if ch_v > best[0]:
                best = (ch_v, bhs, 'H')
        for sz in range(3, min(stop, 10) + 1):
            s = stop - sz
            ec = ((le[0][ai[s - 1]] if s > 0 else 0.0)
                  + 0.5 * le[1][ai[s]]
                  + 0.5 * le[2][ai[stop - 1]]
                  + (le[3][ai[stop]] if stop < n else 0.0))
            val = (en[max(0, s - 2)] + (ps_e[stop] - ps_e[s])
                   + 0.25 * cap_w * ec - 1.60 - 0.05 * max(0, sz - 5) ** 2)
            if val > best[0]:
                best = (val, s, 'E')
        en[stop] = best[0]
        tr.append(best[1:])
    st = ['C'] * n
    cur = n
    while cur:
        s, lab = tr[cur]
        st[s:cur] = [lab] * (cur - s)
        cur = s if lab == 'C' else max(0, s - 2)
    return ''.join(st)


def predict_secondary_v3(sequence):
    """Predict H/E/C labels via GOR-IV pairs, Kirkwood 3-way MI, hydrophobic moments, and caps."""
    n = len(sequence)
    if n == 0:
        return ''
    tbl = load_ss_v3_tables()
    ai = np.array([AA_IDX[a] for a in sequence], dtype=int)
    c11 = np.array([CHEM11[a] for a in sequence], dtype=int)
    c6 = np.array([CHEM6[a] for a in sequence], dtype=int)
    odds = np.zeros((2, n))
    for j in range(-9, 10):
        sites = np.arange(max(-j, 0), min(n - j, n))
        if len(sites):
            odds[:, sites] += tbl['l19'][:, j + 9, ai[sites + j]] * (1.0 - 0.05 * abs(j))
    po = np.zeros((2, n))
    for oi, off in enumerate(tbl['p_offs']):
        sites = np.arange(max(-off, 0), min(n - off, n))
        if len(sites):
            po[:, sites] += tbl['l_p11'][:, oi, c11[sites], c11[sites + off]]
    odds += 0.30 * po
    do = np.zeros((2, n))
    for oi, off in enumerate(tbl['d_offs']):
        sites = np.arange(max(-off, 0), min(n - off, n))
        if len(sites):
            do[:, sites] += tbl['l_p20'][:, oi, ai[sites], ai[sites + off]]
    odds += 0.40 * do
    to = np.zeros((2, n))
    for ti, k in enumerate(tbl['t_ks']):
        if n > 2 * k:
            to[:, k:n - k] += tbl['l_trip'][:, ti, c6[:n - 2 * k], c6[k:n - k], c6[2 * k:]]
    odds += 0.60 * to

    # Eisenberg (1984) amphipathic hydrophobic moments at 100 deg (helix) and 180 deg (strand).
    hv = np.array([EIS[a] for a in sequence])
    k = np.arange(n)
    mu_h = np.sqrt(_window_mean(hv * np.cos(k * np.deg2rad(100.0)), 11) ** 2
                   + _window_mean(hv * np.sin(k * np.deg2rad(100.0)), 11) ** 2)
    mu_e = np.sqrt(_window_mean(hv * np.cos(k * np.deg2rad(180.0)), 7) ** 2
                   + _window_mean(hv * np.sin(k * np.deg2rad(180.0)), 7) ** 2)
    odds[0] += 0.40 * (mu_h - 0.34)
    odds[1] += 0.48 * (mu_e - 0.36)

    # Naive Bayes global structural-class prior from amino acid composition.
    lp = tbl['cls_lprior'] + 0.14 * tbl['cls_logp'][:, ai].sum(axis=1)
    lp -= lp.max()
    pr = np.exp(lp)
    pr /= pr.sum()
    odds[0] += 0.40 * (1.2 * pr[0] + 0.8 * pr[1] - 1.0 * pr[2])
    odds[1] += 0.56 * (1.2 * pr[2] - 1.0 * pr[0] - 0.6 * pr[1])

    h = _centered_conv(odds[0], [0.12, 0.20, 0.36, 0.20, 0.12])
    e = _centered_conv(odds[1], [0.20, 0.60, 0.20])
    hx = h - 0.05 - 0.25 * np.maximum(e, 0.0)
    ex = e - 0.08 - 0.32 * np.maximum(h, 0.0)

    lh, le = tbl['lh'], tbl['le']
    lab = decode_caps(ai, hx, ex, lh, le)
    core = hydrophobic_core(sequence)
    if not core.any() and 5 * lab.count('H') >= 2 * n:
        lab = decode_caps(ai, hx + 0.15, ex, lh, le)
    missed = sum(m and lbl != 'H' for m, lbl in zip(core, lab))
    if 10 * missed > n:
        lab = decode_caps(ai, np.where(core, np.maximum(hx, 1.0), hx),
                          np.where(core, np.minimum(ex, 0.0), ex), lh, le)
    elif 'P' not in sequence and 'E' not in lab and 'H' in lab:
        a, b = lab.index('H'), lab.rindex('H') + 1
        lab = lab[:a] + 'H' * (b - a) + lab[b:]
    return refine_helices(sequence, lab, core)


# ---------------------------------------------------------------------------
# R010: Extended Ramachandran alphabet, backward kinematics, and turn motifs
# ---------------------------------------------------------------------------

# 0..2: alpha-helix (omega=179); 3..5: clean beta-strand; 6: PPII;
# 7..10: inherited turn basins; 11..16: canonical Richardson type I/I'/II/II' turns.
EXT_STATES = [
    (-64, -42), (-62, -43), (-65, -40),
    (-118, 132), (-106, 124), (-132, 138),
    (-76, 145),
    (-82, -17), (-94, 8), (65, 27), (83, 8),
    (-60, -30), (-90, 0), (60, 30), (90, 0), (-60, 120), (60, -120),
]


def _make_ext_residue(phi, psi, is_helix):
    fc = rotation(111.2, phi)
    fn = fc @ rotation(116.2, psi)
    om = 179.0 if is_helix else 180.0
    fnext = fn @ rotation(121.7, om)
    c = 1.525 * fc[:, 0]
    o = c + 1.231 * (fc @ rotation(120.8, psi + 180.0))[:, 0]
    n = c + 1.329 * fn[:, 0]
    next_ca = n + 1.458 * fnext[:, 0]
    return np.array([[-1.458, 0.0, 0.0], [0.0, 0.0, 0.0], c, o]), next_ca, fnext


EXT_ATOMS, EXT_STEP, EXT_FRAME = [
    np.array(v) for v in zip(*(_make_ext_residue(p, q, i < 3) for i, (p, q) in enumerate(EXT_STATES)))
]


def extend_ext(origin, axes, codes):
    """Forward N->C fragment construction in full float64 precision."""
    k, width = codes.shape
    out = np.empty((k, width, 4, 3))
    for j in range(width):
        ids = codes[:, j]
        out[:, j] = EXT_ATOMS[ids] @ axes + origin[..., None, :]
        origin = origin + (EXT_STEP[ids, None, :] @ axes)[:, 0, :]
        axes = EXT_FRAME[ids].transpose(0, 2, 1) @ axes
    return out, origin, axes


def extend_bwd(origin_next, axes_next, codes):
    """Exact Lie-group inverse C->N kinematics preserving L-amino-acid geometry."""
    k, width = codes.shape
    out = np.empty((k, width, 4, 3))
    origin, axes = origin_next, axes_next
    for j in range(width - 1, -1, -1):
        ids = codes[:, j]
        axes = EXT_FRAME[ids] @ axes
        origin = origin - (EXT_STEP[ids, None, :] @ axes)[:, 0, :]
        out[:, j] = EXT_ATOMS[ids] @ axes + origin[..., None, :]
    return out, origin, axes


def virtual_cb(coords):
    """Tetrahedral L-amino-acid virtual C-beta position from backbone (N, CA, C)."""
    n_at = coords[..., 0, :]
    ca = coords[..., 1, :]
    c_at = coords[..., 2, :]
    b = ca - n_at
    c_ = c_at - ca
    a = np.cross(b, c_)
    return ca + (-0.58273431 * a + 0.56802827 * b - 0.54067466 * c_)


def blocks_hinge(labels):
    """Partition labels so every regular H/E segment keeps its junction-facing turn."""
    n = len(labels)
    begin = 0
    while begin < n:
        c_end = begin
        while c_end < n and labels[c_end] == 'C':
            c_end += 1
        c_len = c_end - begin
        if c_end == n:
            stop = min(n, begin + 7)
            yield begin, stop
            begin = stop
        elif c_len >= 7:
            chunk = min(7, max(3, c_len - 4))
            yield begin, begin + chunk
            begin += chunk
        else:
            kind = labels[c_end]
            stop = c_end
            while stop < n and labels[stop] == kind:
                stop += 1
            yield begin, stop
            begin = stop


def blocks_hinge_bwd(labels):
    """Mirror-symmetric block schedule for C->N growth keeping turns at the growing junction."""
    n = len(labels)
    return [(n - b, n - a) for a, b in blocks_hinge(labels[::-1])]


def candidates_v2(s, labels, prev_ss_kind, rng, retry, count=48):
    """Sample torsion alternatives with canonical beta-hairpin and alpha-hairpin turn motifs."""
    w = len(s)
    ids = np.empty((count, w), dtype=int)
    long_h = labels.count('H') >= 38
    for i, (aa, lab) in enumerate(zip(s, labels)):
        if lab == 'H':
            if long_h and not retry:
                ids[:, i] = 0
                continue
            choices = [0, 0, 0, 1, 2]
        elif lab == 'E':
            choices = [3, 3, 4, 5]
        elif aa == 'G':
            choices = [0, 6, 7, 8, 9, 9, 10, 10, 3, 13, 14]
        elif aa == 'P':
            choices = [0, 6, 6, 7, 15]
        else:
            choices = [0, 0, 0, 3, 4, 6, 6, 7, 7, 8, 9, 11, 12]
        ids[:, i] = np.array(choices)[rng.integers(len(choices), size=count)]

    if retry:
        width = min(3, w)
        ids[:, :width] = rng.integers(len(EXT_STATES), size=(count, width))
        return ids

    row = 0
    copies = 1 if w == 4 else 6
    for i in range(w - 3):
        if labels[i:i + 4] == 'CCCC' and all(aa not in 'GP' for aa in s[i:i + 4]):
            if row + copies <= count:
                ids[row:row + copies, i:i + 4] = 0
                row += copies

    c_len = 0
    while c_len < w and labels[c_len] == 'C':
        c_len += 1
    next_kind = labels[c_len] if c_len < w else 'C'

    if prev_ss_kind == 'E' and next_kind == 'E' and 2 <= c_len <= 6:
        turn_motifs = [(13, 14), (16, 12), (11, 12), (15, 14), (9, 10), (13, 10), (14, 13), (10, 9)]
        r_idx = max(row, count // 3)
        for m1, m2 in turn_motifs:
            for pos in range(max(0, c_len - 2) + 1):
                if r_idx + 2 <= count:
                    if ((s[pos] == 'P' and EXT_STATES[m1][0] > 0)
                            or (s[pos + 1] == 'P' and EXT_STATES[m2][0] > 0)):
                        continue
                    ids[r_idx:r_idx + 2, pos] = m1
                    ids[r_idx:r_idx + 2, pos + 1] = m2
                    ids[r_idx:r_idx + 2, c_len:] = 3
                    r_idx += 2
    elif prev_ss_kind == 'H' and next_kind == 'H' and 2 <= c_len <= 6:
        alpha_turns = [(14, 4), (9, 6), (10, 3), (14, 14), (12, 6),
                       (13, 14), (15, 14), (9, 3), (10, 4), (7, 14)]
        r_idx = max(row, count // 3)
        for m1, m2 in alpha_turns:
            for pos in range(min(3, c_len - 1)):
                if r_idx + 2 <= count:
                    if ((s[pos] == 'P' and EXT_STATES[m1][0] > 0)
                            or (s[pos + 1] == 'P' and EXT_STATES[m2][0] > 0)):
                        continue
                    ids[r_idx:r_idx + 2, pos] = m1
                    ids[r_idx:r_idx + 2, pos + 1] = m2
                    r_idx += 2
    return ids


# ---------------------------------------------------------------------------
# R011: Clean6 domain-shell energy, two-stage consensus beam search, selection
# ---------------------------------------------------------------------------

def _d2_blas(pts):
    sq = np.sum(pts * pts, axis=1)
    return np.maximum(sq[:, None] + sq[None, :] - 2.0 * (pts @ pts.T), 0.0)


def _get_runs(ss, kind, min_len):
    runs, i, n = [], 0, len(ss)
    while i < n:
        if ss[i] == kind:
            j = i
            while j < n and ss[j] == kind:
                j += 1
            if j - i >= min_len:
                runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def prep_context(sequence, labels):
    """Precompute sequence-only biophysical arrays and topology masks."""
    n = len(sequence)
    idx = np.array([AA_IDX[a] for a in sequence], dtype=int)
    h_vec = np.array([KD_NORM[a] for a in sequence], dtype=float)
    np_vec = np.array([1.0 if a in 'AILMFVWYC' else 0.0 for a in sequence], dtype=float)
    buried = np.array([1.45 if a in 'AILMFVWYC' else 0.75 for a in sequence], dtype=float)
    mj_mat = MJ[np.ix_(idx, idx)]
    ii, jj = np.triu_indices(n, k=6)
    mj_mean = float(np.mean(mj_mat[ii, jj])) if len(ii) else -2.5
    mj_cent = mj_mat - mj_mean

    is_e = np.array([c == 'E' for c in labels], dtype=bool)
    h_runs = _get_runs(labels, 'H', 5)
    sep_mat = np.abs(np.arange(n)[:, None] - np.arange(n)[None, :])
    nl6_mask = np.triu(sep_mat >= 6, k=6)
    nl4_sym = sep_mat >= 4
    ee4_mask = np.triu((is_e[:, None] & is_e[None, :]) & (sep_mat >= 4), k=4)

    max_h = max([b - a for a, b in h_runs], default=0)
    is_rod = (max_h >= 0.48 * n) or (
        max_h >= 55 and labels.count('H') >= 0.65 * n and labels.count('E') < 0.05 * n
    )
    return {
        'n': n, 'seq': sequence, 'labels': labels,
        'h_vec': h_vec, 'h_vec32': h_vec.astype(np.float32),
        'np_vec': np_vec,
        'buried': buried, 'buried32': buried.astype(np.float32),
        'mj_cent': mj_cent, 'mj_cent32': mj_cent.astype(np.float32),
        'is_e': is_e, 'is_rod': is_rod,
        'nl6_mask': nl6_mask, 'nl4_sym': nl4_sym, 'ee4_mask': ee4_mask,
    }


def compute_hse_up(ca, cb, d2_cb, nl_sym):
    """Half-Sphere Exposure (Hamelryck 2005): neighbors <= 10.5 A in the CA->CB upper hemisphere."""
    u = cb - ca
    u = u / (np.linalg.norm(u, axis=1, keepdims=True) + 1e-8)
    proj = (u @ cb.T) - np.sum(u * ca, axis=1, keepdims=True)
    in_up = (d2_cb <= 110.25) & (proj > 0.0) & nl_sym
    return in_up.sum(axis=1).astype(float)


def score_candidates_v7(placed_coords, placed_cb, placed_idx, options, cb_new, cand_idx,
                        ctx, cons_p=None, cons_d=None):
    """Incremental candidate fragment scorer (lower is better)."""
    w = options.shape[1]
    m = len(placed_coords)
    x = options[:, :, 1, :].astype(np.float32)
    buried_new = ctx['buried32'][cand_idx]
    if m == 0:
        cent = x.mean(axis=1, keepdims=True)
        compact2 = np.sum((x - cent) ** 2, axis=2)
        r2_orig = np.sum(x ** 2, axis=2)
        score = (compact2 * buried_new).sum(axis=1) * 0.012
        score += 0.1 * np.maximum(0.0, 1.7 * (w ** (1.0 / 3.0)) - np.sqrt(r2_orig[:, -1])) ** 2
        d_in = distances(x, x)
        mask = np.tril(np.ones((w, w), dtype=bool), -2)
        score += 0.45 * np.maximum(0.0, 23.0 - d_in[:, mask]).sum(axis=1)
        return score, None

    ca = placed_coords[:, 1, :].astype(np.float32)
    old_sum = ca.sum(axis=0)
    old_cent = old_sum / m
    new_cent = (old_sum[None, :] + x.sum(axis=1)) / (m + w)
    radius2 = np.sum((x - old_cent) ** 2, axis=2)

    tip_pos = -1 if cand_idx[-1] > placed_idx[-1] else 0
    score = (radius2 * buried_new).sum(axis=1) * 0.011
    score += 0.1 * np.maximum(0.0, 1.7 * ((m + w) ** (1.0 / 3.0)) - np.sqrt(radius2[:, tip_pos])) ** 2

    d_in = distances(x, x)
    mask_in = np.tril(np.ones((w, w), dtype=bool), -2)
    score += 0.45 * np.maximum(0.0, 23.0 - d_in[:, mask_in]).sum(axis=1)

    d2_ca = distances(x, ca)
    sep = np.abs(cand_idx[:, None] - placed_idx[None, :])
    d2_ca_m = np.where((sep <= 1)[None, :, :], np.float32(100.0), d2_ca)

    is_e_new, is_e_old = ctx['is_e'][cand_idx], ctx['is_e'][placed_idx]
    ee_mask = is_e_new[:, None] & is_e_old[None, :]
    thresh = np.where(ee_mask, np.float32(16.5), np.float32(23.0))
    score += 0.45 * np.maximum(np.float32(0.0), thresh[None, :, :] - d2_ca_m).sum(axis=(1, 2))

    nl = sep >= 6
    cb_n32, cb_o32 = cb_new.astype(np.float32), placed_cb.astype(np.float32)
    h_new = ctx['h_vec32'][cand_idx]
    r_cb_new = np.sqrt(np.sum((cb_n32 - new_cent[:, None, :]) ** 2, axis=2) + np.float32(1e-5))
    rg_approx = np.sqrt((np.sum((ca - old_cent) ** 2) + np.sum(radius2, axis=1)) / (m + w) + np.float32(1e-5))
    score += 0.42 * ((r_cb_new / rg_approx[:, None]) * h_new[None, :]).sum(axis=1)

    d_cb = distances(cb_n32, cb_o32)
    c_cb11 = np.clip((np.float32(132.0) - d_cb) * np.float32(1.0 / 68.0),
                     np.float32(0.0), np.float32(1.0)) * nl[None, :, :]
    mj_sub = ctx['mj_cent32'][np.ix_(cand_idx, placed_idx)]
    score += 0.11 * (c_cb11 * mj_sub[None, :, :]).sum(axis=(1, 2))
    d_cb_nl = np.where(nl[None, :, :], d_cb, np.float32(100.0))
    score += 0.25 * np.maximum(np.float32(0.0), np.float32(13.7) - d_cb_nl).sum(axis=(1, 2))

    ee_nl = ee_mask & (sep >= 4)
    if np.any(ee_nl):
        ei, ej = np.nonzero(ee_nl)
        d_ee = np.sqrt(np.maximum(d2_ca_m[:, ei, ej], np.float32(0.1)))
        w_ca = np.exp(-((d_ee - np.float32(4.95)) * np.float32(1.0 / 0.85)) ** 2)
        n_new = options[:, ei, 0, :].astype(np.float32)
        o_new = options[:, ei, 3, :].astype(np.float32)
        n_old = placed_coords[ej, 0, :].astype(np.float32)
        o_old = placed_coords[ej, 3, :].astype(np.float32)
        d2_no = np.minimum(np.sum((n_new - o_old[None, :, :]) ** 2, axis=-1),
                           np.sum((o_new - n_old[None, :, :]) ** 2, axis=-1))
        w_hb = np.exp(-((np.sqrt(np.maximum(d2_no, np.float32(0.1))) - np.float32(3.0))
                        * np.float32(1.0 / 0.90)) ** 2)
        score -= 1.55 * (w_ca + 0.8 * w_hb).sum(axis=1)

    if cons_p is not None:
        cp_sub = cons_p[np.ix_(cand_idx, placed_idx)]
        mask_c = (cp_sub >= 0.28) & nl
        if np.any(mask_c):
            ci, cj = np.nonzero(mask_c)
            d_cur = np.sqrt(np.maximum(d2_ca_m[:, ci, cj], np.float32(0.1)))
            d_tgt = cons_d[cand_idx[ci], placed_idx[cj]]
            w_c = cp_sub[ci, cj]
            score -= 0.90 * (w_c[None, :] * np.exp(
                -((d_cur - d_tgt[None, :]) * np.float32(1.0 / 2.4)) ** 2)).sum(axis=1)

    return score, d2_ca_m


def score_partial_clean6(coords, cb, lo, hi, ctx, cons_p=None, cons_d=None):
    """Domain-shell Clean6 biophysical score (higher is better): 11A/14A Cb, rad, MJ11, HSE-up, EE."""
    m = hi - lo
    if m < 10:
        return 0.0
    ca = coords[:, 1, :]
    h = ctx['h_vec'][lo:hi]
    h_c = h - h.mean()
    npv = ctx['np_vec'][lo:hi]

    cent = ca.mean(axis=0, keepdims=True)
    rg = float(np.sqrt(np.mean(np.sum((ca - cent) ** 2, axis=1)) + 1e-6))
    r_norm = np.linalg.norm(cb - cent, axis=1) / rg
    s_rad = -float(np.dot(r_norm, h_c)) / m

    d2_cb = _d2_blas(cb)
    nl = ctx['nl6_mask'][lo:hi, lo:hi]
    w_np = m * npv - npv.sum()

    near11 = (d2_cb <= 121.0) & nl
    s_c11 = float(np.dot(w_np, near11.sum(axis=1) + near11.sum(axis=0))) / (m * m + 1.0)
    near14 = (d2_cb <= 196.0) & nl
    s_c14 = float(np.dot(w_np, near14.sum(axis=1) + near14.sum(axis=0))) / (m * m + 1.0)

    c11 = np.clip((132.0 - d2_cb) * (1.0 / 68.0), 0.0, 1.0) * nl
    s_mj11 = -float(np.sum(c11 * ctx['mj_cent'][lo:hi, lo:hi])) / (m + 1.0)
    nb11 = c11.sum(axis=1) + c11.sum(axis=0)
    s_bur11 = float(np.dot(nb11 - nb11.mean(), h_c)) / (m + 1.0)

    hse = compute_hse_up(ca, cb, d2_cb, ctx['nl4_sym'][lo:hi, lo:hi])
    s_hse = float(np.dot(hse - hse.mean(), h_c)) / (m + 1.0)
    s_cmp = 0.0 if ctx['is_rod'] else -(rg / (m ** 0.38))

    d2_ca = None
    s_ee = 0.0
    ee_m = ctx['ee4_mask'][lo:hi, lo:hi]
    if np.any(ee_m):
        d2_ca = _d2_blas(ca)
        near_ee = ee_m & (d2_ca < 49.0)
        if np.any(near_ee):
            ea, eb = np.nonzero(near_ee)
            d_ee = np.sqrt(d2_ca[ea, eb] + 1e-8)
            n_at, o_at = coords[:, 0, :], coords[:, 3, :]
            d_no = np.minimum(np.linalg.norm(n_at[ea] - o_at[eb], axis=1),
                              np.linalg.norm(o_at[ea] - n_at[eb], axis=1))
            s_ee = float(np.sum(np.exp(-((d_ee - 4.95) / 0.85) ** 2)
                                + 0.8 * np.exp(-((d_no - 3.0) / 0.9) ** 2))) / (m + 1.0)

    s_cons = 0.0
    if cons_p is not None:
        cp_sub = cons_p[lo:hi, lo:hi]
        cm = (cp_sub >= 0.28) & nl
        if np.any(cm):
            if d2_ca is None:
                d2_ca = _d2_blas(ca)
            ca_i, ca_j = np.nonzero(cm)
            d_cur = np.sqrt(d2_ca[ca_i, ca_j] + 1e-8)
            d_tgt = cons_d[lo + ca_i, lo + ca_j]
            s_cons = 1.6 * float(np.sum(cp_sub[ca_i, ca_j]
                                        * np.exp(-((d_cur - d_tgt) / 2.4) ** 2))) / (m + 1.0)

    return (
        7.5 * s_rad
        + 4.5 * s_c11
        + 3.5 * s_c14
        + 0.26 * s_mj11
        + 0.20 * s_bur11
        + 0.35 * s_hse
        + 0.45 * s_cmp
        + 2.6 * s_ee
        + s_cons
    )


def _geom_fingerprint(coords):
    m = len(coords)
    pts = coords[np.linspace(0, m - 1, min(8, m), dtype=int), 1, :]
    d2 = _d2_blas(pts)
    iu = np.triu_indices(len(pts), k=1)
    return np.sqrt(d2[iu] + 1e-8)


def beam_fold(ctx, rng, direction, beam_w=10, cand_per_beam=48, cons_p=None, cons_d=None):
    """Bidirectional or hydrophobic-nucleus-out beam search with exact 2.05 A clearance."""
    sequence, labels, n = ctx['seq'], ctx['labels'], ctx['n']
    if direction == 'fwd':
        schedule = [(a, b, 'R') for a, b in blocks_hinge(labels)]
    elif direction == 'bwd':
        schedule = [(a, b, 'L') for a, b in blocks_hinge_bwd(labels)]
    else:
        spans = list(blocks_hinge(labels))
        best_s = max(
            range(len(spans)),
            key=lambda si: (float(np.maximum(0.0, ctx['h_vec'][spans[si][0]:spans[si][1]]).sum())
                            + 0.5 * sum(c in 'HE' for c in labels[spans[si][0]:spans[si][1]])),
        )
        nuc_a, nuc_b = spans[best_s]
        right_spans = [(nuc_b + a, nuc_b + b) for a, b in blocks_hinge(labels[nuc_b:])] if nuc_b < n else []
        left_spans = blocks_hinge_bwd(labels[:nuc_a]) if nuc_a > 0 else []
        schedule = [(nuc_a, nuc_b, 'R')]
        l_i = r_i = 0
        while l_i < len(left_spans) or r_i < len(right_spans):
            if r_i < len(right_spans):
                schedule.append((right_spans[r_i][0], right_spans[r_i][1], 'R'))
                r_i += 1
            if l_i < len(left_spans):
                schedule.append((left_spans[l_i][0], left_spans[l_i][1], 'L'))
                l_i += 1

    first_a = schedule[0][0]
    beam = [(0.0, np.zeros((0, 4, 3)), np.zeros((0, 3)), first_a, first_a,
             np.zeros(3), np.eye(3), np.zeros(3), np.eye(3), 0.0)]

    for step_idx, (a, b, side) in enumerate(schedule):
        cand_idx = np.arange(a, b)
        if side == 'R':
            adj_kind = labels[a - 1] if (step_idx > 0 and a > 0) else 'C'
        else:
            adj_kind = labels[b] if (step_idx > 0 and b < n) else 'C'
        next_pool = []
        for p_i, (_, p_coords, p_cb, lo, hi, o_l, a_l, o_r, a_r, cum_inc) in enumerate(beam):
            placed_idx = np.arange(lo, hi)
            found = 0
            for retry in range(2):
                if side == 'R':
                    codes = candidates_v2(sequence[a:b], labels[a:b], adj_kind, rng, retry, count=cand_per_beam)
                    options, new_or, new_ar = extend_ext(o_r, a_r, codes)
                    new_ol = new_al = None
                else:
                    codes_rev = candidates_v2(sequence[a:b][::-1], labels[a:b][::-1],
                                              adj_kind, rng, retry, count=cand_per_beam)
                    codes = codes_rev[:, ::-1]
                    options, new_ol, new_al = extend_bwd(o_l, a_l, codes)
                    new_or = new_ar = None
                cb_new = virtual_cb(options)
                sc, d2_all = score_candidates_v7(p_coords, p_cb, placed_idx, options, cb_new,
                                                 cand_idx, ctx, cons_p, cons_d)
                order = np.argsort(sc)
                for idx in order[:16]:
                    d2_row = None if d2_all is None else d2_all[idx]
                    ok = True
                    # 7.5 A CA prefilter (> 2*2.45 + 2.05 = 6.95 A) guarantees zero missed clashes.
                    if d2_row is not None and float(d2_row.min()) < 56.25:
                        ci, pi = np.nonzero(d2_row < 56.25)
                        diff = options[idx][ci, :, None, :] - p_coords[pi, None, :, :]
                        if float(np.sum(diff * diff, axis=-1).min()) < 2.05 ** 2:
                            ok = False
                    if ok:
                        w = len(options[idx])
                        x = options[idx].reshape(-1, 3)
                        d_in = distances(x, x).reshape(w, 4, w, 4).min(axis=(1, 3))
                        ok = not np.any(np.tril(d_in < 2.05 ** 2, -2))
                    if not ok:
                        continue

                    if len(p_coords) == 0:
                        nc, ncb, n_lo, n_hi = options[idx].copy(), cb_new[idx].copy(), a, b
                        if side == 'R':
                            n_ol, n_al, n_or, n_ar = o_l, a_l, new_or[idx], new_ar[idx]
                        else:
                            n_ol, n_al, n_or, n_ar = new_ol[idx], new_al[idx], o_r, a_r
                    elif side == 'R':
                        nc = np.concatenate([p_coords, options[idx]], axis=0)
                        ncb = np.concatenate([p_cb, cb_new[idx]], axis=0)
                        n_lo, n_hi = lo, b
                        n_ol, n_al, n_or, n_ar = o_l, a_l, new_or[idx], new_ar[idx]
                    else:
                        nc = np.concatenate([options[idx], p_coords], axis=0)
                        ncb = np.concatenate([cb_new[idx], p_cb], axis=0)
                        n_lo, n_hi = a, hi
                        n_ol, n_al, n_or, n_ar = new_ol[idx], new_al[idx], o_r, a_r
                    new_cum = float(cum_inc + sc[idx])
                    cur_m = n_hi - n_lo
                    if cur_m >= 16:
                        g_sc = score_partial_clean6(nc, ncb, n_lo, n_hi, ctx, cons_p, cons_d)
                        rkey = -g_sc + 0.45 * (new_cum / cur_m)
                    else:
                        rkey = new_cum / max(1, cur_m)
                    next_pool.append((rkey, p_i, nc, ncb, n_lo, n_hi, n_ol, n_al, n_or, n_ar, new_cum))
                    found += 1
                    if found >= 3:
                        break
                if found > 0:
                    break
        if not next_pool:
            return [build(sequence, labels, rng)]
        next_pool.sort(key=lambda item: item[0])
        selected, sel_fps, pcnt = [], [], {}
        for item in next_pool:
            pi = item[1]
            if pcnt.get(pi, 0) >= 2:
                continue
            if len(item[2]) >= 20:
                fp = _geom_fingerprint(item[2])
                if any(float(np.mean(np.abs(fp - sfp))) < 1.35 for sfp in sel_fps):
                    continue
                sel_fps.append(fp)
            selected.append((item[0], item[2], item[3], item[4], item[5],
                             item[6], item[7], item[8], item[9], item[10]))
            pcnt[pi] = pcnt.get(pi, 0) + 1
            if len(selected) >= beam_w:
                break
        if len(selected) < beam_w:
            for item in next_pool:
                if len(selected) >= beam_w:
                    break
                if all(item[2] is not s[1] for s in selected):
                    selected.append((item[0], item[2], item[3], item[4], item[5],
                                     item[6], item[7], item[8], item[9], item[10]))
        beam = selected
    return [b[1] for b in beam]


def extract_consensus_contacts(chains, ctx):
    """Extract Boltzmann-weighted CA contact probabilities and distances from Stage-1 decoys."""
    k = len(chains)
    n = ctx['n']
    s_vec = np.array([score_partial_clean6(c, virtual_cb(c), 0, n, ctx) for c in chains])
    top_n = min(k, 24)
    tidx = np.argsort(s_vec)[-top_n:]
    sub = s_vec[tidx]
    sd = float(np.std(sub))
    zs = (sub - float(np.mean(sub))) / sd if sd > 1e-9 else np.zeros(top_n)
    lw = 1.0 * zs
    lw -= lw.max()
    probs = np.exp(lw)
    probs /= probs.sum()
    cons_p = np.zeros((n, n), dtype=np.float32)
    cons_d = np.zeros((n, n), dtype=np.float32)
    for w, ci in zip(probs, tidx):
        ca = chains[int(ci)][:, 1, :]
        d = np.sqrt(_d2_blas(ca) + 1e-8).astype(np.float32)
        in_c = (d <= 8.5).astype(np.float32)
        cons_p += np.float32(w) * in_c
        cons_d += np.float32(w) * (d * in_c)
    cons_d = np.where(cons_p > 1e-4, cons_d / np.maximum(cons_p, np.float32(1e-4)), np.float32(7.0))
    return cons_p, cons_d


def select_boltzmann_consensus(chains, ctx):
    """Select the chain maximizing Boltzmann-weighted pairwise CA distance similarity."""
    k = len(chains)
    if k == 1:
        return chains[0]
    n = ctx['n']
    h = ctx['h_vec']
    h_c = h - h.mean()
    npv = ctx['np_vec']
    w_np = n * npv - npv.sum()
    nl = ctx['nl6_mask']
    nl4 = ctx['nl4_sym']
    ee_m = ctx['ee4_mask']
    has_ee = bool(np.any(ee_m))

    f_rad = np.zeros(k)
    f_c11 = np.zeros(k)
    f_c14 = np.zeros(k)
    f_mj11 = np.zeros(k)
    f_bur11 = np.zeros(k)
    f_hse = np.zeros(k)
    f_cmp = np.zeros(k)
    f_ee = np.zeros(k)
    cas = []
    for ci, coords in enumerate(chains):
        ca = coords[:, 1, :]
        cas.append(ca)
        cb = virtual_cb(coords)
        cent = ca.mean(axis=0, keepdims=True)
        rg = float(np.sqrt(np.mean(np.sum((ca - cent) ** 2, axis=1)) + 1e-6))
        f_rad[ci] = -float(np.dot(np.linalg.norm(cb - cent, axis=1) / rg, h_c)) / n
        d2_cb = _d2_blas(cb)
        n11 = (d2_cb <= 121.0) & nl
        f_c11[ci] = float(np.dot(w_np, n11.sum(axis=1) + n11.sum(axis=0)))
        n14 = (d2_cb <= 196.0) & nl
        f_c14[ci] = float(np.dot(w_np, n14.sum(axis=1) + n14.sum(axis=0)))
        c11 = np.clip((132.0 - d2_cb) * (1.0 / 68.0), 0.0, 1.0) * nl
        f_mj11[ci] = -float(np.sum(c11 * ctx['mj_cent']))
        nb11 = c11.sum(axis=1) + c11.sum(axis=0)
        f_bur11[ci] = float(np.dot(nb11 - nb11.mean(), h_c))
        hse = compute_hse_up(ca, cb, d2_cb, nl4)
        f_hse[ci] = float(np.dot(hse - hse.mean(), h_c))
        f_cmp[ci] = 0.0 if ctx['is_rod'] else -(rg / (n ** 0.38))
        if has_ee:
            d2_ca = _d2_blas(ca)
            near_ee = ee_m & (d2_ca < 49.0)
            if np.any(near_ee):
                ea, eb = np.nonzero(near_ee)
                d_ee = np.sqrt(d2_ca[ea, eb] + 1e-8)
                n_at, o_at = coords[:, 0, :], coords[:, 3, :]
                d_no = np.minimum(np.linalg.norm(n_at[ea] - o_at[eb], axis=1),
                                  np.linalg.norm(o_at[ea] - n_at[eb], axis=1))
                f_ee[ci] = float(np.sum(np.exp(-((d_ee - 4.95) / 0.85) ** 2)
                                        + 0.8 * np.exp(-((d_no - 3.0) / 0.9) ** 2)))

    def zscore(v):
        sd = float(np.std(v))
        return (v - float(np.mean(v))) / sd if sd > 1e-9 else np.zeros_like(v)

    s_clean6 = (1.0 * zscore(f_c11) + 1.0 * zscore(f_c14) + 1.0 * zscore(f_rad)
                + 0.8 * zscore(f_hse) + 0.8 * zscore(f_mj11) + 0.6 * zscore(f_ee))
    s_full = s_clean6 + 0.6 * zscore(f_bur11) + 0.8 * zscore(f_cmp)

    iu = np.triu_indices(n, k=6)
    if len(iu[0]) == 0:
        return chains[int(np.argmax(s_full))]

    top_n = min(k, 16)
    tidx = np.argsort(s_full)[-top_n:]
    sub = s_full[tidx]
    sd = float(np.std(sub))
    zs = (sub - float(np.mean(sub))) / sd if sd > 1e-9 else np.zeros(top_n)
    lw = 1.2 * zs
    lw -= lw.max()
    probs = np.exp(lw)
    probs /= probs.sum()

    dvecs = np.array([np.sqrt(_d2_blas(cas[int(i)])[iu] + 1e-8) for i in tidx], dtype=np.float32)
    dsim = np.eye(top_n, dtype=np.float32)
    for a in range(top_n):
        diff = dvecs[a:a + 1] - dvecs[a + 1:]
        vals = np.mean(np.float32(1.0) / (np.float32(1.0) + (diff * diff) * np.float32(1.0 / 16.0)), axis=1)
        dsim[a, a + 1:] = vals
        dsim[a + 1:, a] = vals
    return chains[int(tidx[int(np.argmax(dsim @ probs))])]


def build_ensemble(sequence, labels, rng):
    """Run Stage-1 bidirectional/nucleus-out beams + Stage-2 consensus-guided re-folding."""
    ctx = prep_context(sequence, labels)
    chains = []
    for direction in ('fwd', 'bwd', 'mid', 'fwd', 'bwd'):
        chains.extend(beam_fold(ctx, rng, direction, beam_w=10, cand_per_beam=48))
    cons_p, cons_d = extract_consensus_contacts(chains, ctx)
    for direction in ('fwd', 'bwd'):
        chains.extend(beam_fold(ctx, rng, direction, beam_w=10, cand_per_beam=48,
                                cons_p=cons_p, cons_d=cons_d))
    return select_boltzmann_consensus(chains, ctx)


def predict(sequence: str, seed: int) -> str:
    rng = np.random.default_rng(seed % (2 ** 32))
    labels = predict_secondary_v3(sequence)
    coords = build_ensemble(sequence, labels, rng)
    # Rigid translation to the CA centroid keeps PDB coordinates well within [-999, 9999].
    coords = coords - coords[:, 1, :].mean(axis=0, keepdims=True)[:, None, :]
    lines = []
    for i, (aa, group) in enumerate(zip(sequence, coords), 1):
        for name, (x, y, z) in zip(('N', 'CA', 'C', 'O'), group):
            lines.append(f'ATOM  {len(lines)+1:5d} {(" "+name):4s} {NAMES[aa]} A{i:4d}    '
                         f'{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00          {name[0]:>2}')
    return '\n'.join(lines + ['TER', 'END', ''])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    sequence = "".join(args.input.read_text().splitlines()[1:]).strip().upper()
    args.output.write_text(predict(sequence, args.seed), encoding="ascii")
