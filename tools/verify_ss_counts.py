"""Generate or verify submission/ss_counts.json strictly from the 420 V0 rows in benchmark/dev.tar.gz."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from hashlib import file_digest, sha256
import json
from math import dist
from pathlib import Path
import sqlite3
import tarfile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = "8cd455f7efde4ca6d6ebbfff3695ec48fbce45bb38d45a750667535b41d61d89"
INDEX = "422c7535b5dda03a312faab751d179df859d1d6778cfcd562f7a7f6f62ebdb6d"
ORDER = "34317a10ec1971f03920798cd62db77e1366a216a32e6c917f66904a08d67ab8"
TABLE = "1528afbf4201f698a9e18cf3cbd2f34bcee8e1e5c9294cd86ba2549d7aaf506f"

AA = "ACDEFGHIKLMNPQRSTVWY"
AA_IDX = {a: i for i, a in enumerate(AA)}
# 11 textbook biochemical classes separating beta-branched IV from helical LM, and G from P.
CHEM11_GROUPS = ["IV", "LM", "FWY", "A", "C", "ST", "NQH", "DE", "KR", "G", "P"]
CHEM11 = {a: gi for gi, grp in enumerate(CHEM11_GROUPS) for a in grp}
# 6 coarse biophysical classes for symmetric 3-way Kirkwood mutual information.
CHEM6_GROUPS = ["ILVMFWY", "AC", "STNQH", "DE", "KR", "GP"]
CHEM6 = {a: gi for gi, grp in enumerate(CHEM6_GROUPS) for a in grp}
P_OFFS = [-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6]
D_OFFS = [-4, -3, -2, -1, 1, 2, 3, 4]
SYM_KS = [1, 2, 3, 4]


def _zeros(*dims: int):
    if len(dims) == 1:
        return [0] * dims[0]
    return [_zeros(*dims[1:]) for _ in range(dims[0])]


def selection(db: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Replay the exact V0 420-row development selection in explicit ID order."""
    groups = {99: [], 149: [], 250: []}
    for name, length in db.execute("SELECT id, length(sequence) FROM cases"):
        groups[next(bound for bound in groups if length <= bound)].append(name)
    eligible = []
    for names, keep in zip(groups.values(), (149, 256, 575)):
        names.sort(key=lambda name: sha256(f"42:{name}".encode("ascii")).digest())
        eligible.extend(names[-keep:])
    chosen = {}
    for name in sorted(eligible)[:420]:
        path, sequence, digest = db.execute(
            "SELECT reference, sequence, sha256 FROM cases WHERE id=?", (name,)
        ).fetchone()
        chosen[path] = sequence, digest
    order = sha256("".join(path + "\n" for path in chosen).encode()).hexdigest()
    if len(chosen) != 420 or order != ORDER:
        raise ValueError("V0 sample order mismatch")
    return chosen


def classify_ca(structure: bytes, sequence: str) -> str:
    """Apply the exact C-alpha distance classification documented in submission/RULES.md."""
    coords = [
        tuple(float(line[q:q + 8]) for q in (30, 38, 46))
        for line in structure.splitlines()
        if line.startswith(b"ATOM  ") and line[12:16].strip() == b"CA"
    ]
    if len(coords) != len(sequence):
        raise ValueError("Unexpected backbone length")
    labels = ["C"] * len(coords)
    for center in range(2, len(coords) - 2):
        a, b, _, d, e = coords[center - 2:center + 3]
        near, far = sorted((dist(a, d), dist(b, e)))
        if 4.5 < near and far < 5.83 and 5.2 < dist(a, e) < 7.4:
            labels[center] = "H"
        elif dist(b, d) > 6.35 and near > 8.3:
            labels[center] = "E"
    return "".join(labels)


def compute_table(archive: Path = ROOT / "benchmark/dev.tar.gz") -> tuple[dict, Counter]:
    """Compute all exact integer count tables strictly from the 420 V0 rows."""
    st_i = {"H": 0, "E": 1, "C": 2}
    w19 = _zeros(3, 19, 20)
    p11 = _zeros(3, len(P_OFFS), 11, 11)
    p20 = _zeros(3, len(D_OFFS), 20, 20)
    trip = _zeros(3, len(SYM_KS), 6, 6, 6)
    h_caps = _zeros(6, 2, 20)
    e_caps = _zeros(4, 2, 20)
    cls_aa = _zeros(4, 20)
    cls_prior = _zeros(4)
    centers = Counter()

    with archive.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != ARCHIVE:
            raise ValueError("Unexpected public archive")
        stream.seek(0)
        remaining = None
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for member in tar:
                path = Path(member.name).as_posix()
                if path == "index.sqlite":
                    raw = tar.extractfile(member).read()
                    if sha256(raw).hexdigest() != INDEX:
                        raise ValueError("Unexpected public index")
                    with closing(sqlite3.connect(":memory:")) as db:
                        db.deserialize(raw)
                        remaining = selection(db)
                elif remaining and path in remaining:
                    sequence, digest = remaining.pop(path)
                    structure = tar.extractfile(member).read()
                    if sha256(structure).hexdigest() != digest:
                        raise ValueError("Selected reference differs from its index entry")
                    tss = classify_ca(structure, sequence)
                    n = len(sequence)
                    ai = [AA_IDX[a] for a in sequence]
                    c11 = [CHEM11[a] for a in sequence]
                    c6 = [CHEM6[a] for a in sequence]
                    fh = tss.count("H") / n
                    fe = tss.count("E") / n
                    if fh >= 0.65 and fe < 0.06:
                        cls = 0
                    elif fh >= 0.45 and fe < 0.12:
                        cls = 1
                    elif fe >= 0.24 and fh < 0.22:
                        cls = 2
                    else:
                        cls = 3
                    cls_prior[cls] += 1
                    for a in ai:
                        cls_aa[cls][a] += 1
                    for i in range(2, n - 2):
                        lab = tss[i]
                        centers[lab] += 1
                        s = st_i[lab]
                        for j in range(-9, 10):
                            if 0 <= i + j < n:
                                w19[s][j + 9][ai[i + j]] += 1
                        for oi, off in enumerate(P_OFFS):
                            if 0 <= i + off < n:
                                p11[s][oi][c11[i]][c11[i + off]] += 1
                        for oi, off in enumerate(D_OFFS):
                            if 0 <= i + off < n:
                                p20[s][oi][ai[i]][ai[i + off]] += 1
                        for ti, k in enumerate(SYM_KS):
                            if 0 <= i - k and i + k < n:
                                trip[s][ti][c6[i - k]][c6[i]][c6[i + k]] += 1
                        is_hs = lab == "H" and tss[i - 1] != "H"
                        is_he = lab == "H" and tss[i + 1] != "H"
                        h_caps[0][0 if is_hs else 1][ai[i - 2]] += 1
                        h_caps[1][0 if is_hs else 1][ai[i - 1]] += 1
                        if lab == "H":
                            h_caps[2][0 if is_hs else 1][ai[i]] += 1
                            h_caps[3][0 if is_he else 1][ai[i]] += 1
                        h_caps[4][0 if is_he else 1][ai[i + 1]] += 1
                        h_caps[5][0 if is_he else 1][ai[i + 2]] += 1
                        is_es = lab == "E" and tss[i - 1] != "E"
                        is_ee = lab == "E" and tss[i + 1] != "E"
                        e_caps[0][0 if is_es else 1][ai[i - 1]] += 1
                        if lab == "E":
                            e_caps[1][0 if is_es else 1][ai[i]] += 1
                            e_caps[2][0 if is_ee else 1][ai[i]] += 1
                        e_caps[3][0 if is_ee else 1][ai[i + 1]] += 1

    if remaining is None or remaining:
        raise ValueError("Incomplete V0 selection")

    payload = {
        "aa": AA,
        "chem11_groups": CHEM11_GROUPS,
        "chem6_groups": CHEM6_GROUPS,
        "p_offs": P_OFFS,
        "d_offs": D_OFFS,
        "sym_ks": SYM_KS,
        "w19": w19,
        "p11": p11,
        "p20": p20,
        "trip": trip,
        "h_caps": h_caps,
        "e_caps": e_caps,
        "cls_aa": cls_aa,
        "cls_prior": cls_prior,
    }
    return payload, centers


def serialize(payload: dict) -> bytes:
    return (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def verify(
    archive: Path = ROOT / "benchmark/dev.tar.gz",
    table: Path = ROOT / "submission/ss_counts.json",
    counts_v0: Path | None = ROOT / "submission/counts.json",
) -> dict:
    original = table.read_bytes()
    digest = sha256(original).hexdigest()
    if TABLE and digest != TABLE:
        raise ValueError(f"Expected ss_counts.json SHA-256 {TABLE}, got {digest}")
    payload, centers = compute_table(archive)
    expected = serialize(payload)
    if original != expected:
        raise ValueError("ss_counts.json differs from recomputed V0-420 integer counts")
    if counts_v0 is not None and counts_v0.is_file():
        v0_tbl = json.loads(counts_v0.read_text(encoding="utf-8"))
        for si, s in enumerate("HEC"):
            for j in range(13):
                row = [v0_tbl[s][j][a] for a in AA]
                if payload["w19"][si][j + 3] != row:
                    raise ValueError(f"Center window mismatch with V0 counts.json at {s} offset {j - 6}")
    return {
        "cases": 420,
        "centers": centers.total(),
        "centers_by_class": dict(centers),
        "bytes": len(original),
        "selection_order_sha256": ORDER,
        "table_sha256": digest,
        "source_index_sha256": INDEX,
        "archive_sha256": ARCHIVE,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write canonical submission/ss_counts.json")
    parser.add_argument("--archive", type=Path, default=ROOT / "benchmark/dev.tar.gz")
    parser.add_argument("--table", type=Path, default=ROOT / "submission/ss_counts.json")
    args = parser.parse_args()
    if args.write:
        payload, centers = compute_table(args.archive)
        raw = serialize(payload)
        args.table.write_bytes(raw)
        print(json.dumps({
            "written": str(args.table),
            "bytes": len(raw),
            "centers": centers.total(),
            "centers_by_class": dict(centers),
            "table_sha256": sha256(raw).hexdigest(),
        }, indent=2))
        return 0
    print(json.dumps(verify(archive=args.archive, table=args.table), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
