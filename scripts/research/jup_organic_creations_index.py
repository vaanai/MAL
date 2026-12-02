#!/usr/bin/env python3
"""JUP-ORGANIC creations-index reader (QP step-2a next step 3): the derived input of `jup_organic_resolve.py resolve --tape-creations`.

Reads the closed hours of the hard-link tapecopy through the pricer's own guarded tape reader (scripts/research/jup_organic_price.py: names-only listing,
no symlinks, ceiling, path refusals) and keeps ONE thing from each `pool_create` row (prog pumpswap, quote WSOL): the pool id and its creation time.
No price, reserve, mint or outcome field is kept. Output is a JSONL {"pool","created_ms"} (earliest wins, sorted by pool) in the scratch out area OUTSIDE
the tapecopy, plus <name>.sha256 and <name>.manifest.json (hour file names read, counts, ceiling). The resolver's format check is
jup_organic_resolve.load_tape_index (JSONL, keys pool and created_ms; a file name starting with tape- is refused).

Creation time = the row's block_time (seconds, integer) * 1000; else event_ts * 1000; a row with neither is counted and skipped. Only pools created at or after
the first linked hour are kept (the index cannot say anything about older pools; they fall back to Jupiter / RPC in the resolver).

Ceiling: design ceiling 2026-12-02T00Z. A later ceiling needs the holdout PICK lock (--pick FILE --pick-sha256 HASH), like the pricer.
Library first; tests use synthetic rows only. This reader was not run on real data."""
import argparse
import collections
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jup_organic_price as P  # noqa: E402
import jup_organic_resolve as J  # noqa: E402

INDEX_NAME = "creations_index.jsonl"


def row_created_ms(r):
    for k, mult in (("block_time", 1000), ("event_ts", 1000)):
        v = r.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v * mult
    return None


def build_index(tapecopy_root, ceiling_ms, lo_ms=0, hi_ms=None, stats=None):
    """-> ({pool: created_ms}, first_hour_ms, [hour names read], stats). Pools created before the first linked hour are dropped."""
    stats = stats if stats is not None else collections.Counter()
    hi = hi_ms if hi_ms is not None else ceiling_ms
    hours = P.list_hours(tapecopy_root, ceiling_ms, lo_ms, hi, stats)
    if not hours:
        raise P.Refused("no closed hour in the tapecopy below the ceiling")
    first = min(hours)
    idx = {}
    for h in sorted(hours):
        stats["hours_read"] += 1
        for r in P.iter_rows(hours[h], stats):
            if r.get("type") != "pool_create" or r.get("prog") != "pumpswap":
                continue
            if r.get("quote_mint") != P.PT.WSOL:
                stats["skipped_quote_not_wsol"] += 1
                continue
            pool = r.get("pool")
            c = row_created_ms(r)
            if not isinstance(pool, str) or not pool or c is None:
                stats["skipped_bad_row"] += 1
                continue
            if c < first:
                stats["skipped_before_first_hour"] += 1
                continue
            if c >= ceiling_ms:
                stats["skipped_after_ceiling"] += 1
                continue
            if pool not in idx or c < idx[pool]:
                idx[pool] = c
    names = [os.path.basename(hours[h]) for h in sorted(hours)]
    return idx, first, names, stats


def write_index(idx, first_hour_ms, names, stats, ceiling_ms, out_dir, out_root=J.OUT_ROOT, tapecopy_root=J.TAPECOPY_ROOT, name=INDEX_NAME):
    path = os.path.join(out_dir, name)
    why = J.tape_index_ok(path, out_root, tapecopy_root)
    if why:
        raise P.Refused(why)
    os.makedirs(out_dir, exist_ok=True)
    body = "".join(json.dumps({"pool": p, "created_ms": idx[p]}, sort_keys=True, separators=(",", ":")) + "\n" for p in sorted(idx))
    with open(path, "w") as fh:
        fh.write(body)
    sha = hashlib.sha256(body.encode()).hexdigest()
    with open(path + ".sha256", "w") as fh:
        fh.write("%s  %s\n" % (sha, name))
    man = {"index": name, "sha256": sha, "pools": len(idx), "first_hour": J.dt.datetime.fromtimestamp(first_hour_ms / 1000, J.dt.timezone.utc).strftime("%Y-%m-%dT%H"),
           "ceiling_ms": ceiling_ms, "hour_files_read": names, "stats": dict(stats)}
    with open(path + ".manifest.json", "w") as fh:
        json.dump(man, fh, indent=1, sort_keys=True)
    return path, sha, man


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tapecopy", default=J.TAPECOPY_ROOT)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--ceiling", default="2026-12-02T00:00:00Z")
    ap.add_argument("--pick")
    ap.add_argument("--pick-sha256")
    a = ap.parse_args(argv)
    try:
        why = J.refusal(a.tapecopy, (J.TAPECOPY_ROOT,))
        if why:
            raise P.Refused(why)
        ceiling = J.parse_iso_ms(a.ceiling)
        if ceiling > P.DESIGN_TAPE_CEILING_MS:
            P.load_pick(a.pick, a.pick_sha256)
        idx, first, names, st = build_index(a.tapecopy, ceiling)
        path, sha, man = write_index(idx, first, names, st, ceiling, a.out_dir)
    except P.Refused as ex:
        raise SystemExit("REFUSED: %s" % ex)
    print("creations_index pools=%d first_hour=%s hours=%d sha256=%s" % (man["pools"], man["first_hour"], len(names), sha))
    return 0


if __name__ == "__main__":
    sys.exit(main())
