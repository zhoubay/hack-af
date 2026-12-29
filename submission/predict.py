"""Estimate local conformations from counts and grow an idealized peptide."""
import argparse
import json
from pathlib import Path

import numpy as np

AA = 'ACDEFGHIKLMNPQRSTVWY'
NAMES = dict(zip(AA, 'ALA CYS ASP GLU PHE GLY HIS ILE LYS LEU MET ASN PRO GLN ARG SER THR VAL TRP TYR'.split()))


def secondary(sequence):
    """Classify a residue using a window of positional frequency ratios."""
    n = len(sequence)
    tables = json.loads(Path(__file__).with_name('counts.json').read_text())
    counts = np.array([[[row[r] for r in AA] for row in tables[s]]
                       for s in 'HEC'], dtype=float) + 8
    rates = counts / counts.sum(axis=2, keepdims=True)
    ratios = np.log(rates[:2] / rates[2:])
    # Taper the flanks, which contain less information than the central positions.
    index = np.array([AA.index(a) for a in sequence])
    odds = np.zeros((2, n))
    for j in range(-6,7):
        sites = np.arange(max(-j, 0), min(n-j, n))
        odds[:, sites] += ratios[:, j+6, index[sites+j]] * (1 - 0.065 * abs(j))
    # Prefer runs of like geometry. A rather broad helix is an economical
    # representation of turns and short interruptions in a long helix.
    h = np.convolve(odds[0], [0.12, 0.2, 0.36, 0.2, 0.12], 'same')
    e = np.convolve(odds[1], [0.2, 0.6, 0.2], 'same')
    return decode(sequence, h, e)


def face_bonus(nonpolar, lo, hi, step):
    """Reward an unusually one-sided nonpolar pattern at a fixed angular step."""
    n = len(nonpolar)
    bonus = np.zeros((hi + 1, n + 1))
    counts = np.r_[0, nonpolar.cumsum()]
    phase = np.exp(1j * np.deg2rad(step) * np.arange(hi))
    for size in range(lo, min(n, hi) + 1):
        k = counts[size:] - counts[:-size]
        mixed = (k >= 2) & (size - k >= 2)
        # Centering cancels any imbalance caused by an incomplete turn.
        kernel = phase[:size] - phase[:size].mean()
        power = np.abs(np.correlate(nonpolar, kernel, 'valid'))**2
        # Expected power under a uniform shuffle of the same k marked sites.
        expected = k * (size - k) * np.vdot(kernel, kernel).real / (size * (size - 1))
        ratio = np.divide(power, expected, out=np.zeros_like(power), where=mixed)
        bonus[size, size:] = 0.225 * np.clip(ratio - 2, 0, 2)
    return bonus


def decode(sequence, h, e):
    """Choose disjoint regular segments using local and whole-segment evidence."""
    n = len(sequence)
    # Semi-Markov segmentation. A coil has zero cost. Each regular segment
    # pays a start penalty and a small cost for very long runs.
    energy = np.zeros(n+1)
    trace = [None]
    regular = [
        ('H', h-0.02-0.25*np.maximum(e,0), 6, 25, 1.8, 15),
        ('E', e-0.15-0.32*np.maximum(h,0), 3, 8, 1.8, 5),
    ]
    nonpolar = np.array([aa in 'AILMFVWYC' for aa in sequence], dtype=float)
    bonus = {label: face_bonus(nonpolar, lo, hi, 100 if label == 'H' else 180)
             for label, _, lo, hi, _, _ in regular}
    for stop in range(1,n+1):
        best = (energy[stop-1], stop-1, 'C')
        for label, local, lo, hi, penalty, typical in regular:
            total = 0.
            for size in range(1,min(stop,hi)+1):
                start = stop-size
                total += local[start]
                if size >= lo:
                    value = energy[max(0,start-2)] + total - penalty - 0.07*max(0,size-typical)**2
                    value += bonus[label][size, stop]
                    if value > best[0]:
                        best = (value, start, label)
        energy[stop] = best[0]
        trace.append(best[1:])
    states = ['C'] * n
    while n:
        start, label = trace[n]
        states[start:n] = [label] * (n-start)
        n = start if label == 'C' else max(0,start-2)
    return ''.join(states)


def rotation(angle, torsion):
    """Advance the orthonormal frame with x along the last bond."""
    a, t = np.deg2rad([180.-angle, torsion])
    c, s = np.cos(a), np.sin(a)
    u, v = np.cos(t), np.sin(t)
    return np.array([[c,-s,0], [s*u,c*u,-v], [s*v,c*v,u]])


def residue(phi, psi):
    """Place a peptide group relative to current CA and N-CA frame."""
    frame_c = rotation(111.2, phi)
    frame_n = frame_c @ rotation(116.2, psi)
    frame_next = frame_n @ rotation(121.7, 180.)
    carbon = 1.525 * frame_c[:,0]
    oxygen = carbon + 1.231 * (frame_c @ rotation(120.8, psi+180))[:,0]
    nitrogen = carbon + 1.329 * frame_n[:,0]
    next_ca = nitrogen + 1.458 * frame_next[:,0]
    return np.array([[-1.458,0,0], [0,0,0], carbon, oxygen]), next_ca, frame_next


# Discrete Ramachandran regions for helices, strands and turns.
STATES = [(-64,-42), (-62,-43), (-65,-40), (-117,130), (-103,120),
          (-134,139), (-76,145), (-82,-17), (-94,8), (65,27), (83,8)]
ATOMS, STEP, FRAME = [np.array(v) for v in zip(*(residue(*s) for s in STATES))]


def extend(origin, axes, codes):
    """Generate several alternatives for one fragment together."""
    k, width = codes.shape
    out = np.empty((k,width,4,3))
    for j in range(width):
        ids = codes[:,j]
        out[:,j] = ATOMS[ids] @ axes + origin[...,None,:]
        origin = origin + (STEP[ids,None,:] @ axes)[:,0,:]
        axes = FRAME[ids].transpose(0,2,1) @ axes
    return out, origin, axes


def candidates(s, labels, rng, retry):
    """Vary coil torsions freely and regular runs conservatively."""
    count = 48
    ids = np.empty((count,len(s)), dtype=int)
    for i, (aa, label) in enumerate(zip(s, labels)):
        if label == 'H':
            choices = [0,0,0,1,2]
        elif label == 'E':
            choices = [3,3,4,5,6]
        elif aa == 'G':
            choices = [0,6,7,8,9,9,10,10,3]
        elif aa == 'P':
            choices = [0,6,6,7]
        else:
            choices = [0,0,0,3,4,6,6,7,7,8,9]
        ids[:,i] = np.array(choices)[rng.integers(len(choices), size=count)]
    if retry:
        width = min(3,len(s))
        ids[:,:width] = rng.integers(len(STATES), size=(count,width))
    return ids


def distances(x,y):
    """Squared distance array. Leading dimensions may index candidates."""
    return (np.sum(x*x,axis=-1)[..., :,None] + np.sum(y*y,axis=-1)[...,None,:]
            - 2*(x @ y.swapaxes(-1,-2)))


def rank(old, options, buried):
    """Compact growth, emphasizing burial of nonpolar residues."""
    x = options[:,:,1,:]
    m = len(old)
    w = x.shape[1]
    ca = old[:,1,:]
    center = ca.mean(axis=0) if m else np.zeros(3)
    radius2 = np.sum((x-center)**2,axis=2)
    # With no prefix, measure compactness about each block's own centroid.
    # Keep the original tip radius for the separate continuation penalty.
    compact2 = radius2
    if not m:
        compact2 = np.sum((x - x.mean(axis=1, keepdims=True))**2, axis=2)
    score = (compact2 * buried).sum(axis=1) * 0.012
    # Place a modest penalty on burying the end needed for future growth.
    score += 0.1*np.maximum(0, 1.7*(m+w)**(1/3) - np.sqrt(radius2[:,-1]))**2
    if m:
        d = distances(x,ca)
        d[:,0,-1] = 100
        score += 0.45*np.maximum(0,23.-d).sum(axis=(1,2))
    d = distances(x,x)
    mask = np.tril(np.ones((w,w),dtype=bool),-2)
    score += 0.45*np.maximum(0,23.-d[:,mask]).sum(axis=1)
    return np.argsort(score)


def clear(old, candidate):
    """Test every non-neighbor pair, including across the fragment join."""
    w = len(candidate)
    x = candidate.reshape(-1,3)
    if len(old):
        d = distances(x,old.reshape(-1,3))
        d[:4,-4:] = 100
        if d.min() < 2.05**2:
            return False
    d = distances(x,x).reshape(w,4,w,4).min(axis=(1,3))
    return not np.any(np.tril(d < 2.05**2, -2))


def blocks(labels):
    """Group each regular run with its preceding turn."""
    begin = 0
    while begin < len(labels):
        stop = begin
        while stop < len(labels) and labels[stop]=='C' and stop-begin<7:
            stop += 1
        if stop < len(labels) and stop-begin<7:
            kind = labels[stop]
            while stop < len(labels) and labels[stop] == kind:
                stop += 1
        yield begin,stop
        begin = stop


def build(sequence, labels, rng):
    """Greedily pack fragments. Backtrack across a trapped junction."""
    coords = np.zeros((len(sequence),4,3))
    weight = np.array([1.45 if r in 'AILMFVWYC' else 0.75 for r in sequence])
    spans = list(blocks(labels))
    history = [(np.zeros(3), np.eye(3))]
    j = failures = 0
    while j < len(spans) and failures < 9:
        a,b = spans[j]
        for retry in range(2):
            codes = candidates(sequence[a:b],labels[a:b],rng,retry)
            options, end, frame = extend(*history[-1],codes)
            order = rank(coords[:a], options, weight[a:b])
            choice = next((i for i in order[:12] if clear(coords[:a],options[i])),None)
            if choice is not None:
                coords[a:b] = options[choice]
                history.append((end[choice],frame[choice]))
                j += 1
                break
        else:
            failures += 1
            j = max(0,j-2)
            history = history[:j+1]
    if j < len(spans):
        return extend(np.zeros(3), np.eye(3), np.zeros((1,len(sequence)),int))[0][0]
    return coords


def predict(sequence: str, seed: int) -> str:
    rng = np.random.default_rng(seed % (2**32))
    labels = secondary(sequence)
    coords = build(sequence,labels,rng)
    lines = []
    for i, (aa, group) in enumerate(zip(sequence,coords),1):
        for name,(x,y,z) in zip(('N','CA','C','O'),group):
            lines.append(f'ATOM  {len(lines)+1:5d} {(" "+name):4s} {NAMES[aa]} A{i:4d}    '
                         f'{x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00          {name[0]:>2}')
    return '\n'.join(lines+['TER','END',''])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    sequence = "".join(args.input.read_text().splitlines()[1:]).strip().upper()
    args.output.write_text(predict(sequence,args.seed), encoding="ascii")
