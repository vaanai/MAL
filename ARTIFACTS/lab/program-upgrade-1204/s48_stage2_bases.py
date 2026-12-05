"""Stage 2 (QP-RULING-1204 Q2, ADD1): build the combined cache directories the s06-s46 scripts read (A3_BASE layout: <base>/raw, <base>/raw_pre), from the stage-1 and stage-2
fetches, by SYMLINK (no raw file is copied, edited or re-fetched). Offline; no network; counts and structure only.
  s2a  A1 + A2 blocks, merged sample_index, migrate_index post = M + M2 (stage-1 order, then M2), pre = M_pre (stage 1); txs = union of the three tx caches.
  s2b  A2 blocks only (the post-T_tax subset: T_tax slot 477516894 < first A2 block, out/s47_tax_dating.json), migrate_index post = [], pre = M_pre.
  s2m  no blocks; migrate_index post = M2 only, pre = M_pre (for s11/s24/s25/s26/s41/s42/s43 on M2 under D2).
raw_pre is a symlink to the stage-1 control P. Usage: /data/mal/venv/bin/python -B s48_stage2_bases.py   (scratch root /data2/mal/scratch/a3-repin-1204)."""
import json, os, shutil
from pathlib import Path
S = Path(os.environ.get("A3_SCRATCH", "/data2/mal/scratch/a3-repin-1204"))
A1, A2, M2 = S / "raw", S / "raw_a2", S / "raw_m2"
a1_idx = json.load(open(A1 / "sample_index.json"))["a"]; a2_idx = json.load(open(A2 / "sample_index.json"))["a"]
m1 = json.load(open(A1 / "migrate_index.json")); m2 = json.load(open(M2 / "migrate_index.json"))
assert not (set(a1_idx) & set(a2_idx))


def link_dir(src_dirs, dst):
    dst.mkdir(parents=True, exist_ok=True); n = 0
    for sd in src_dirs:
        for p in sorted(sd.glob("*.json.gz")):
            t = dst / p.name
            if t.is_symlink() or t.exists(): continue
            t.symlink_to(p); n += 1
    return n


def build(name, block_srcs, tx_srcs, aidx, mig):
    base = S / name
    if base.exists(): shutil.rmtree(base)
    (base / "raw").mkdir(parents=True)
    nb = link_dir(block_srcs, base / "raw" / "blocks") if block_srcs else (base / "raw" / "blocks").mkdir() or 0
    nt = link_dir(tx_srcs, base / "raw" / "txs")
    (base / "raw" / "sample_index.json").write_text(json.dumps({"a": aidx})); (base / "raw" / "migrate_index.json").write_text(json.dumps(mig))
    if (A1 / "pool_age.json").exists(): shutil.copy(A1 / "pool_age.json", base / "raw" / "pool_age.json")   # s38/s44 cache (pool -> bonding-curve newest signature slot), extended by s38 itself
    (base / "raw_pre").symlink_to(S / "raw_pre")
    return {"base": str(base), "blocks": nb, "txs": nt, "n_a_txs": len(aidx), "migrate_post": len(mig["post"]), "migrate_pre": len(mig["pre"])}


out = {
    "s2a": build("s2a", [A1 / "blocks", A2 / "blocks"], [A1 / "txs", A2 / "txs", M2 / "txs"], {**a1_idx, **a2_idx}, {"post": m1["post"] + m2["post"], "pre": m1["pre"], "n_M": len(m1["post"]), "n_M2": len(m2["post"])}),
    "s2b": build("s2b", [A2 / "blocks"], [A1 / "txs"], a2_idx, {"post": [], "pre": m1["pre"]}),
    "s2m": build("s2m", [], [A1 / "txs", M2 / "txs"], {}, {"post": m2["post"], "pre": m1["pre"]}),
}
print(json.dumps(out, indent=1))
