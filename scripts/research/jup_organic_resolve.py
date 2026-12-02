#!/usr/bin/env python3
"""JUP-ORGANIC step 2: pinned graduation/age resolver + step-2a COUNTS-ONLY re-count.

Implements QP-RULING-1202-jup-organic-step2 section 1 (event definition, resolver, de-duplication),
section 1.3 (step 2a) and the K0/K1 lines of section 5. Nothing here reads or writes a price, a reserve,
or an outcome field.

Subcommands (each is a separate, offline-testable step):
  candidates  recorder rows -> events.jsonl (E1d / E2d, known_at = fetch_ts). No network.
  resolve     events.jsonl -> per-mint JSON + manifest (graduation on chain, pool creation time). Network.
  count       events + resolutions -> counts.json and the bar check (K0 / K1). No network.

Recorder rows are read through a whitelist (source, mint, ts, fetch_ts, and for each source the few
fields the event rules need). The recorder keeps no price field; the whitelist makes that a property of
this reader, not only of the recorder.

Graduation (section 1.1 step 1): the pump.fun bonding-curve PDA ["bonding-curve", mint] must exist with
complete == true (only that one byte is requested, dataSlice offset 48 length 1), and the canonical
PumpSwap pool must exist (owner PumpSwap, base = mint, quote = WSOL; only the base/quote keys are
requested). The curve reserves are never requested.

Pool creation time (section 1.1 step 2), first source available:
  (i)   the pool's creation row in the frozen tapecopy, supplied as a derived creations index
        (JSONL {"pool","created_ms"}) written by the pricer's reader into the out area OUTSIDE the tapecopy
        (the tapecopy holds closed-hour links only), optionally pinned by sha256. This script never opens a
        tape-* hour file: an index whose file name starts with "tape-" is refused.
  (ii)  Jupiter Tokens v2 search, 100 mints per call, call log kept; graduatedPool must equal the pool.
  (iii) RPC block_time of the oldest signature on the pool's lp_mint (low traffic: create/deposit/withdraw only), so
        age does not depend on trading after known-at. A page cap is reason sig_page_cap and BLOCKS (never a drop).
Cross-check: if fewer than 95% of the mints with both (i) and (ii) agree within 120 s (or there are no
such mints, which cannot show 95%), (ii) is banned and (iii) covers every mint not covered by (i).

Path rules (section 2.1): no tape hour file is ever opened; the creations index only from the out area; every other path is refused; the
refuse list is checked first on the absolute path and the realpath. The recorder input is read only
under /data2/mal/token-signals/out, outputs only under /data2/mal/scratch/jup-organic (never inside the
tapecopy).

The RPC URL comes from the environment variable named by --rpc-env (default JUP_ORGANIC_RPC_URL). It is
never printed or written."""
import argparse
import base64
import collections
import datetime as dt
import glob
import hashlib
import json
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request

TAPECOPY_ROOT = "/data2/mal/scratch/jup-organic/tapecopy"
SIGNALS_ROOT = "/data2/mal/token-signals/out"
OUT_ROOT = "/data2/mal/scratch/jup-organic"
REFUSED_PREFIXES = ("/var/lib/mal/sealed", "/var/lib/mal-live")
REFUSED_SUBSTR = ("arena/tape", "arena-mirror", "meta-capture", "walk2", "probe", "hv4", "q50",
                  "floor-cpmm", "floor-open-sim", "osb")

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMPSWAP_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
WSOL = "So11111111111111111111111111111111111111112"
CURVE_COMPLETE_OFFSET = 48     # disc 8 + five u64 (reserves, supply) = 48; then the bool `complete`
POOL_KEYS_OFFSET = 43          # disc 8, bump 1, index 2, creator 32 -> base_mint at 43, quote_mint at 75, lp_mint at 107
POOL_KEYS_LEN = 96

JUP_SEARCH = "https://api.jup.ag/tokens/v2/search"
BATCH = 100
AGE_MS = 24 * 3600 * 1000
REFRACTORY_MS = 24 * 3600 * 1000
MAX_START_GAP_S = 20 * 60
E1_ABSENT_CYCLES = 4
E2_LOOKBACK = 2
E2_LEVEL = 50.0
E2_SUBSET_LEVEL = 80.0
AGREE_MS = 120_000
AGREE_MIN = 0.95
UNRESOLVED_MAX = 0.10
BAR_MEDIAN = 3
SIG_PAGES_MAX = 60
DEFAULT_GAPS = (("2026-11-26T07:36:00Z", "2026-11-26T20:38:00Z"),)

# Recorder fields this reader may touch. Anything else in a row is never accessed.
LIST_FIELDS = ("list", "interval")
TOKEN_FIELDS = ("found", "organicScore")
HEADER_FIELDS = ("kind", "cycle_id", "start", "lists_ok", "capped", "errors", "lists_sha256",
                 "tool_sha256", "interrupted")
TOOL_SHA256 = "1ab8bfa428729b66d355577d77c3f4c85789af92f6a2912e0d1a4e745c1c3ccb"   # QP-RULING-1202 section 1.4
LIST_INTERVAL = "1h"
HOLDOUT_FILE_DAY = "20261203"      # signals files dated on or after this are never read (design mode)
RPS_DEFAULT = 4.0                  # shared Helius plan: at most about 5 rps
RPC_TRIES = 4
CREDITS_PER_CALL = {"getMultipleAccounts": 1, "getSignaturesForAddress": 1}   # ASSUMPTION: Helius standard RPC, 1 credit/call
NO_CURVE_MAX = 0.10                # of pump-suffix candidate mints
POOL_MISMATCH_MAX = 0.05           # of curve-complete mints


# ---------------------------------------------------------------- paths
def _under(p, root):
    return p == root or p.startswith(root.rstrip("/") + "/")


def refusal(path, roots):
    """None if the path may be read/written, else a reason. Pure string and realpath checks."""
    for p in {os.path.abspath(path), os.path.realpath(path)}:
        for r in REFUSED_PREFIXES:
            if _under(p, r):
                return "refused path (under %s): %s" % (r, p)
        for s in REFUSED_SUBSTR:
            if s in p:
                return "refused path (contains %r): %s" % (s, p)
        if any(c.startswith("forward-") for c in p.split("/")):
            return "refused path (component forward-*): %s" % p
    for p in (os.path.abspath(path), os.path.realpath(path)):
        if not any(_under(p, r) for r in roots):
            return "refused path (not under an allowed root %s): %s" % (list(roots), p)
    return None


def require_ok(path, roots):
    why = refusal(path, roots)
    if why:
        raise SystemExit(why)


def tape_index_ok(path, out_root=OUT_ROOT, tapecopy_root=TAPECOPY_ROOT):
    """The creations index (derived by the pricer's reader) is a file in the out area OUTSIDE the tapecopy:
    the tapecopy holds closed hour links only (section 2.1), so nothing can be written there. A tape-* name is refused."""
    why = refusal(path, (out_root,))
    if why:
        return why
    for p in (os.path.abspath(path), os.path.realpath(path)):
        if _under(p, tapecopy_root):
            return "refused: the creations index must be outside the tapecopy: %s" % p
    if os.path.basename(path).startswith("tape-"):
        return "refused: a tape-* hour file is never opened by the resolver: %s" % path
    return None


def out_ok(path, out_root=OUT_ROOT, tapecopy_root=TAPECOPY_ROOT):
    why = refusal(path, (out_root,))
    if why:
        return why
    for p in (os.path.abspath(path), os.path.realpath(path)):
        if _under(p, tapecopy_root):
            return "refused: output inside the tapecopy: %s" % p
    return None


# ---------------------------------------------------------------- time
def parse_iso_ms(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return int(round(d.timestamp() * 1000))


def day_of(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%d")


def day_start_ms(day):
    return parse_iso_ms(day + "T00:00:00Z")


# ---------------------------------------------------------------- recorder rows (whitelisted reads)
def _pick(fields, keys):
    """Read only the named keys with .get (no iteration, no other key is touched)."""
    return {k: fields.get(k) for k in keys}


def parse_row(d):
    """-> dict with only whitelisted values, or None. Never accesses other keys of `fields`."""
    src = d.get("source")
    mint = d.get("mint")
    fields = d.get("fields")
    if src == "recorder":
        if not isinstance(fields, dict):
            return None
        h = _pick(fields, HEADER_FIELDS)
        if h["kind"] != "cycle" or not isinstance(h["start"], str):
            return None
        tool_ok = h["tool_sha256"] == TOOL_SHA256
        base_valid = bool(h["lists_ok"] == [True, True] and not h["capped"] and not h["errors"] and h["lists_sha256"])
        return {"source": "recorder", "start_ms": parse_iso_ms(h["start"]), "cycle_id": h["cycle_id"],
                "valid": base_valid and tool_ok, "bad_tool": not tool_ok, "interrupted": bool(h["interrupted"])}
    if src not in ("jupiter_list", "jupiter_token"):
        return None
    ts = d.get("fetch_ts")                  # known-at is fetch_ts and nothing else (QP-1473 item 1, ruling 1.2)
    if not isinstance(mint, str) or not isinstance(fields, dict):
        return None
    if not isinstance(ts, str):
        return {"source": "refused", "why": "no_fetch_ts"}
    if src == "jupiter_list":
        lf = _pick(fields, LIST_FIELDS)
        if lf["interval"] != LIST_INTERVAL:
            return {"source": "refused", "why": "list_interval_not_1h"}
        return {"source": src, "mint": mint, "known_ms": parse_iso_ms(ts), "list": lf["list"]}
    if src == "jupiter_token":
        t = _pick(fields, TOKEN_FIELDS)
        return {"source": src, "mint": mint, "known_ms": parse_iso_ms(ts), "found": bool(t["found"]),
                "score": t["organicScore"] if isinstance(t["organicScore"], (int, float)) else None}
    return None


def signals_file_day(fn):
    b = os.path.basename(fn)
    return b[len("signals-"):len("signals-") + 8]


def iter_rows(signals_dir, roots=(SIGNALS_ROOT,), stats=None):
    """Design mode: files dated HOLDOUT_FILE_DAY or later are never opened (counted in stats)."""
    require_ok(signals_dir, roots)
    for fn in sorted(glob.glob(os.path.join(signals_dir, "signals-*.jsonl"))):
        if signals_file_day(fn) >= HOLDOUT_FILE_DAY:
            if stats is not None:
                stats["files_skipped_holdout_day"] += 1
            continue
        require_ok(fn, roots)
        with open(fn) as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    r = parse_row(d)
                    if r:
                        yield r


# ---------------------------------------------------------------- event detection
class Detector:
    """Feed rows in file order; a recorder header closes a cycle (rows before it belong to it)."""

    def __init__(self):
        self.hist = collections.deque(maxlen=E1_ABSENT_CYCLES)   # prior cycles, oldest first
        self.events = []
        self.cur_list = []
        self.cur_tok = []
        self.n_cycles = 0
        self.starts = []
        self.stats = collections.Counter()

    def feed(self, r):
        if r["source"] == "jupiter_list":
            self.cur_list.append(r)
        elif r["source"] == "jupiter_token":
            self.cur_tok.append(r)
        elif r["source"] == "recorder":
            self._close(r)
        elif r["source"] == "refused":
            self.stats["rows_refused_" + r["why"]] += 1

    def _contig(self, cycles):
        """all valid and consecutive starts <= MAX_START_GAP_S apart"""
        if not all(c["valid"] for c in cycles):
            return False
        return all(0 < (b["start_ms"] - a["start_ms"]) / 1000 <= MAX_START_GAP_S for a, b in zip(cycles, cycles[1:]))

    def _close(self, h):
        trend = {}
        for r in self.cur_list:
            if r["list"] == "toptrending":
                trend.setdefault(r["mint"], r["known_ms"])
        tok = {}
        for r in self.cur_tok:
            tok[r["mint"]] = (r["known_ms"], r["found"], r["score"])
        cyc = {"start_ms": h["start_ms"], "valid": h["valid"], "cycle_id": h["cycle_id"],
               "trend": set(trend), "tok": {m: (f, s) for m, (_, f, s) in tok.items()}}
        self.n_cycles += 1
        self.stats["cycles_bad_tool_sha256"] += int(h["bad_tool"])
        self.stats["cycles_interrupted"] += int(h["interrupted"])
        self.stats["cycles_invalid"] += int(not h["valid"])
        self.starts.append(h["start_ms"])
        hist = list(self.hist)
        if h["valid"]:
            # E1d: absent from toptrending in each of the 4 preceding cycles, all 4 + this one valid and contiguous
            if len(hist) == E1_ABSENT_CYCLES and self._contig(hist + [cyc]):
                for m, kms in trend.items():
                    if all(m not in c["trend"] for c in hist):
                        prior_tok = any(m in c["tok"] and c["tok"][m][0] for c in hist[-E2_LOOKBACK:])
                        self.events.append({"type": "E1d", "mint": m, "known_ms": kms,
                                            "cycle_id": h["cycle_id"], "had_prior_token": prior_tok})
            # E2d: latest prior token row (c-1, else c-2) found with score < 50, current found with score >= 50
            for m, (kms, found, score) in tok.items():
                if not found or score is None or score < E2_LEVEL:
                    continue
                for k in range(1, E2_LOOKBACK + 1):
                    if len(hist) < k:
                        break
                    prior = hist[-k]
                    if m in prior["tok"]:
                        pf, ps = prior["tok"][m]
                        if pf and ps is not None and ps < E2_LEVEL and self._contig(hist[-k:] + [cyc]):
                            self.events.append({"type": "E2d", "mint": m, "known_ms": kms,
                                                "cycle_id": h["cycle_id"], "ge80": score >= E2_SUBSET_LEVEL})
                        break
        self.hist.append(cyc)
        self.cur_list = []
        self.cur_tok = []


def detect(rows):
    d = Detector()
    for r in rows:
        d.feed(r)
    return d


def in_gap(ms, gaps):
    return any(a <= ms < b for a, b in gaps)


def parse_gaps(items):
    out = []
    for it in items:
        a, b = it.split("/")
        out.append((parse_iso_ms(a), parse_iso_ms(b)))
    return out


def window_events(events, d0_ms, end_ms, gaps):
    return sorted((e for e in events if d0_ms <= e["known_ms"] < end_ms and not in_gap(e["known_ms"], gaps)),
                  key=lambda e: (e["known_ms"], e["mint"], e["type"]))


# ---------------------------------------------------------------- resolver
class Derive:
    """Real PDA derivation and base58 via solders (imported lazily)."""

    def __init__(self):
        from solders.pubkey import Pubkey
        self.P = Pubkey

    def curve_pda(self, mint):
        return str(self.P.find_program_address([b"bonding-curve", bytes(self.P.from_string(mint))],
                                               self.P.from_string(PUMP_PROGRAM))[0])

    def pool_pda(self, mint):
        m = self.P.from_string(mint)
        creator = self.P.find_program_address([b"pool-authority", bytes(m)], self.P.from_string(PUMP_PROGRAM))[0]
        return str(self.P.find_program_address(
            [b"pool", (0).to_bytes(2, "little"), bytes(creator), bytes(m), bytes(self.P.from_string(WSOL))],
            self.P.from_string(PUMPSWAP_PROGRAM))[0])

    def b58(self, raw):
        return str(self.P.from_bytes(raw))


class Net:
    """RPC and HTTP access with a rate limit, bounded retries with backoff, and call accounting.
    The Helius plan is shared with the live FLOOR follower: default 4 rps, never above about 5."""

    def __init__(self, rpc_url=None, http_delay=2.5, rps=RPS_DEFAULT, sleep=time.sleep, clock=time.monotonic):
        if rps <= 0:
            raise ValueError("rps must be > 0")
        self.rpc_url = rpc_url
        self.http_delay = http_delay
        self.min_interval = 1.0 / rps
        self.rps = rps
        self.sleep = sleep
        self.clock = clock
        self._last = None
        self.rpc_calls = collections.Counter()     # HTTP attempts per method (each spends credits)
        self.rpc_retries = 0
        self.jup_log = []

    def _throttle(self):
        if self._last is not None:
            wait = self._last + self.min_interval - self.clock()
            if wait > 0:
                self.sleep(wait)
        self._last = self.clock()

    def _send(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.rpc_url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            out = json.loads(r.read())
        if "error" in out:
            raise RuntimeError("rpc %s: %s" % (method, str(out["error"])[:80]))
        return out["result"]

    def rpc(self, method, params):
        last = None
        for attempt in range(RPC_TRIES):
            if attempt:
                self.rpc_retries += 1
                self.sleep(2 ** (attempt - 1))          # 1 s, 2 s, 4 s
            self._throttle()
            self.rpc_calls[method] += 1
            try:
                return self._send(method, params)
            except Exception as e:                      # message only, never the URL
                last = type(e).__name__
        raise RuntimeError("rpc %s failed after %d tries (%s)" % (method, RPC_TRIES, last))

    def jup_search(self, mints):
        url = JUP_SEARCH + "?query=" + urllib.parse.quote(",".join(mints), safe=",")
        time.sleep(self.http_delay)
        entry = {"n_mints": len(mints), "ts": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "jup-organic-resolve/1.0 (research; polite)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                entry["status"] = r.status
                data = json.loads(r.read())
        except Exception as e:  # logged, the mints fall through to the next source
            entry["status"] = type(e).__name__
            self.jup_log.append(entry)
            return None
        self.jup_log.append(entry)
        return data if isinstance(data, list) else None


def _acct(v):
    """-> (owner, bytes) from a getMultipleAccounts value, or None if the account is absent"""
    if v is None:
        return None
    data = v.get("data")
    raw = base64.b64decode(data[0]) if isinstance(data, list) and data else b""
    return v.get("owner"), raw


def _multi(net, keys, offset, length):
    """getMultipleAccounts with a dataSlice, one call per 100 keys -> list aligned with keys; raises on rpc error"""
    out = []
    for i in range(0, len(keys), BATCH):
        res = net.rpc("getMultipleAccounts", [keys[i:i + BATCH], {"encoding": "base64", "commitment": "finalized",
                                                                   "dataSlice": {"offset": offset, "length": length}}])
        vals = res.get("value") if isinstance(res, dict) else None
        if not isinstance(vals, list) or len(vals) != len(keys[i:i + BATCH]):
            raise RuntimeError("getMultipleAccounts shape")
        out.extend(vals)
    return out


def check_graduation(mints, net, derive):
    """-> {mint: {"status","reason","curve_complete","pool"}}. status: graduated / not_graduated / unresolved."""
    res = {}
    curve_of = {}
    for m in mints:
        try:
            curve_of[m] = derive.curve_pda(m)
        except Exception:
            res[m] = {"status": "unresolved", "reason": "bad_mint", "curve_complete": None, "pool": None}
    todo = [m for m in mints if m in curve_of]
    try:
        vals = _multi(net, [curve_of[m] for m in todo], CURVE_COMPLETE_OFFSET, 1)
    except Exception:
        for m in todo:
            res[m] = {"status": "unresolved", "reason": "rpc_error_curve", "curve_complete": None, "pool": None}
        return res
    done = []
    for m, v in zip(todo, vals):
        a = _acct(v)
        if a is None:
            res[m] = {"status": "not_graduated", "reason": "no_curve", "curve_complete": None, "pool": None}
        elif a[0] != PUMP_PROGRAM or len(a[1]) < 1:
            res[m] = {"status": "unresolved", "reason": "curve_bad_owner_or_size", "curve_complete": None, "pool": None}
        elif a[1][0] != 1:
            res[m] = {"status": "not_graduated", "reason": "curve_incomplete", "curve_complete": False, "pool": None}
        else:
            done.append(m)
    pool_of = {}
    for m in done:
        try:
            pool_of[m] = derive.pool_pda(m)
        except Exception:
            res[m] = {"status": "unresolved", "reason": "bad_mint", "curve_complete": True, "pool": None}
    done = [m for m in done if m in pool_of]
    try:
        pvals = _multi(net, [pool_of[m] for m in done], POOL_KEYS_OFFSET, POOL_KEYS_LEN)
    except Exception:
        for m in done:
            res[m] = {"status": "unresolved", "reason": "rpc_error_pool", "curve_complete": True, "pool": None}
        return res
    for m, v in zip(done, pvals):
        a = _acct(v)
        base = {"curve_complete": True, "pool": pool_of[m]}
        if a is None:
            res[m] = dict(base, status="not_graduated", reason="no_canonical_pool")
        elif a[0] != PUMPSWAP_PROGRAM or len(a[1]) < POOL_KEYS_LEN:
            res[m] = dict(base, status="not_graduated", reason="pool_bad_owner_or_size")
        elif derive.b58(a[1][:32]) != m or derive.b58(a[1][32:64]) != WSOL:
            res[m] = dict(base, status="not_graduated", reason="pool_not_wsol_pair_of_mint")
        else:
            res[m] = dict(base, status="graduated", reason=None, lp_mint=derive.b58(a[1][64:96]))
    return res


def load_tape_index(path, out_root=OUT_ROOT, tapecopy_root=TAPECOPY_ROOT, sha256=None):
    """JSONL {"pool","created_ms"} -> ({pool: created_ms}, file sha256); earliest value wins.
    The file lives in the out area outside the tapecopy; an optional sha256 pin must match."""
    why = tape_index_ok(path, out_root, tapecopy_root)
    if why:
        raise SystemExit(why)
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    digest = h.hexdigest()
    if sha256 and sha256 != digest:
        raise SystemExit("tape creations index sha256 mismatch")
    idx = {}
    with open(path) as fh:
        for line in fh:
            try:
                d = json.loads(line)
                p, c = d["pool"], int(d["created_ms"])
            except (ValueError, KeyError, TypeError):
                continue
            if p not in idx or c < idx[p]:
                idx[p] = c
    return idx, digest


def _jup_time_ms(v):
    if isinstance(v, str):
        try:
            return parse_iso_ms(v)
        except ValueError:
            return None
    if isinstance(v, (int, float)) and v > 0:
        return int(v if v > 1e11 else v * 1000)
    return None


def jup_created(net, mints_pools):
    """mints_pools {mint: pool} -> {mint: created_ms} for mints where Jupiter's graduatedPool equals our pool."""
    out = {}
    items = list(mints_pools)
    for i in range(0, len(items), BATCH):
        chunk = items[i:i + BATCH]
        data = net.jup_search(chunk)
        if not data:
            continue
        by = {t.get("id"): t for t in data if isinstance(t, dict)}
        for m in chunk:
            t = by.get(m)
            if not t:
                continue
            gp = t.get("graduatedPool")
            ms = _jup_time_ms(t.get("graduatedAt"))
            if ms is None and isinstance(t.get("firstPool"), dict):
                ms = _jup_time_ms(t["firstPool"].get("createdAt"))
                gp = gp or t["firstPool"].get("id")
            if gp == mints_pools[m] and ms is not None:
                out[m] = ms
    return out


def rpc_created(net, addr):
    """Oldest signature of `addr` (the pool's lp_mint: it only sees create/deposit/withdraw, so its history is short and
    does not depend on trading after known-at). -> (created_ms, reason, pages). reason is None on success, else one of
    rpc_error, sig_page_cap, no_created_time."""
    before = None
    last = None
    pages = 0
    for _ in range(SIG_PAGES_MAX):
        cfg = {"limit": 1000, "commitment": "finalized"}
        if before:
            cfg["before"] = before
        try:
            page = net.rpc("getSignaturesForAddress", [addr, cfg])
        except Exception:
            return None, "rpc_error", pages
        pages += 1
        if not isinstance(page, list):
            return None, "rpc_error", pages
        if not page:
            break
        last = page[-1]
        if len(page) < 1000:
            break
        before = last.get("signature")
    else:
        return None, "sig_page_cap", pages      # never reached the oldest signature
    bt = last.get("blockTime") if last else None
    if isinstance(bt, int):
        return bt * 1000, None, pages
    return None, "no_created_time", pages


REC_KEYS = ("mint", "status", "reason", "curve_complete", "pool", "lp_mint", "created_ms", "source", "agree", "credits_est")


def _credits(calls):
    return sum(CREDITS_PER_CALL.get(k, 1) * v for k, v in calls.items())


def reason_histogram(recs):
    h = collections.defaultdict(collections.Counter)
    for r in recs.values():
        h[r["status"]][r["reason"] or "ok"] += 1
    return {k: dict(v) for k, v in h.items()}


def resolve_mints(mints, net, derive, tape_index=None, cache=None, on_record=None):
    """-> (records {mint: record}, summary). Record keys are fixed and carry no price or reserve field.
    cache: {mint: record} from an earlier run; any record whose status is not unresolved is reused at no cost."""
    cache = cache or {}
    recs = {m: cache[m] for m in mints if m in cache and cache[m]["status"] != "unresolved"}
    reused = len(recs)
    new = [m for m in mints if m not in recs]
    calls0 = collections.Counter(net.rpc_calls)
    grad = check_graduation(new, net, derive) if new else {}
    grad_credits = _credits(net.rpc_calls - calls0)
    per_grad = grad_credits / len(new) if new else 0.0
    work = {}
    for m in new:
        g = grad[m]
        r = {"mint": m, "status": g["status"], "reason": g["reason"], "curve_complete": g["curve_complete"],
             "pool": g["pool"], "lp_mint": g.get("lp_mint"), "created_ms": None, "source": None, "agree": None,
             "credits_est": per_grad}
        work[m] = r
        if r["status"] != "graduated" and on_record:
            on_record(r)
    gm = {m: work[m]["pool"] for m in new if work[m]["status"] == "graduated"}
    tape = {}
    if tape_index:
        for m, p in gm.items():
            if p in tape_index:
                tape[m] = tape_index[p]
    jup = jup_created(net, gm) if gm else {}
    both = [m for m in gm if m in tape and m in jup]
    prior = [r["agree"] for r in recs.values() if r.get("agree") is not None]
    n_both = len(both) + len(prior)
    n_agree = sum(1 for m in both if abs(tape[m] - jup[m]) <= AGREE_MS) + sum(1 for a in prior if a)
    banned = (n_both == 0) or (n_agree / n_both < AGREE_MIN)
    for m in both:
        work[m]["agree"] = abs(tape[m] - jup[m]) <= AGREE_MS
    jup_credit = 0.0
    max_pages = 0
    n_rpc_age = 0
    # (ii)-vs-(iii) agreement is disclosed as information when no tape index exists (never decides anything)
    info_agree = collections.Counter()
    for m in gm:
        r = work[m]
        if m in tape:
            r["created_ms"], r["source"] = tape[m], "tape"
        elif m in jup and not banned:
            r["created_ms"], r["source"] = jup[m], "jupiter"
        else:
            c0 = collections.Counter(net.rpc_calls)
            ms, why, pages = rpc_created(net, r["lp_mint"]) if r["lp_mint"] else (None, "no_created_time", 0)
            r["credits_est"] += _credits(net.rpc_calls - c0)
            max_pages = max(max_pages, pages)
            n_rpc_age += 1
            if ms is not None:
                r["created_ms"], r["source"] = ms, "rpc_lp"
                if m in jup:
                    info_agree["both"] += 1
                    info_agree["agree"] += int(abs(ms - jup[m]) <= AGREE_MS)
            else:
                r["status"], r["reason"] = "unresolved", why
        if on_record:
            on_record(r)
    recs.update(work)
    total_new = _credits(net.rpc_calls)
    cs = [recs[m]["credits_est"] for m in new] or [0.0]
    summary = {"n_mints": len(mints), "reused_from_cache": reused, "n_new": len(new), "n_graduated_pre_time": len(gm),
               "n_tape": len(tape), "n_jupiter_avail": len(jup), "agree_n": n_both, "agree_ok": n_agree,
               "agree_rate": (n_agree / n_both) if n_both else None, "jupiter_banned": banned,
               "rpc_vs_jupiter_info": dict(info_agree),
               "rpc_calls": dict(net.rpc_calls), "rpc_retries": net.rpc_retries, "rps_cap": net.rps,
               "jupiter_calls": len(net.jup_log), "jupiter_call_log": net.jup_log,
               "age_rpc_mints": n_rpc_age, "max_pages_per_mint": max_pages,
               "credits_assumption": "per call: %s (Helius standard RPC; confirm against the plan)" % json.dumps(CREDITS_PER_CALL),
               "credits_est_total_this_run": total_new, "credits_est_per_new_mint_mean": sum(cs) / len(cs),
               "credits_est_per_new_mint_max": max(cs),
               "reason_histogram": reason_histogram({m: recs[m] for m in mints})}
    return recs, summary


def write_resolutions(recs, summary, out_dir):
    mdir = os.path.join(out_dir, "mints")
    os.makedirs(mdir, exist_ok=True)
    lines = []
    for m in sorted(recs):
        blob = json.dumps(recs[m], sort_keys=True, separators=(",", ":"))
        with open(os.path.join(mdir, m + ".json"), "w") as fh:
            fh.write(blob + "\n")
        lines.append("%s %s" % (m, hashlib.sha256((blob + "\n").encode()).hexdigest()))
    summary = dict(summary, mints_sha256=hashlib.sha256("\n".join(lines).encode()).hexdigest())
    with open(os.path.join(out_dir, "manifest.json"), "w") as fh:
        json.dump(summary, fh, indent=1, sort_keys=True)
    return summary


CACHE_NAME = "cache.jsonl"


def load_cache(out_dir):
    """Persistent per-mint cache: graduation/age results only, keyed by mint, later lines win."""
    out = {}
    path = os.path.join(out_dir, CACHE_NAME)
    if os.path.exists(path):
        with open(path) as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict) and isinstance(d.get("mint"), str) and set(d) == set(REC_KEYS):
                    out[d["mint"]] = d
    return out


def cache_writer(out_dir):
    fh = open(os.path.join(out_dir, CACHE_NAME), "a")

    def write(rec):
        fh.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
        fh.flush()
    return write, fh


def read_resolutions(out_dir):
    recs = {}
    mdir = os.path.join(out_dir, "mints")
    for fn in glob.glob(os.path.join(mdir, "*.json")):
        with open(fn) as fh:
            d = json.load(fh)
        recs[d["mint"]] = d
    return recs


# ---------------------------------------------------------------- step 2a counts
def complete_days(d0_ms, end_ms, gaps, extra_exclude=()):
    """UTC days wholly inside [d0, end), not touched by a declared gap window, not explicitly excluded"""
    days = []
    t = day_start_ms(day_of(d0_ms))
    if t < d0_ms:
        t += 86400_000
    while t + 86400_000 <= end_ms:
        d = day_of(t)
        if d not in extra_exclude and not any(a < t + 86400_000 and b > t for a, b in gaps):
            days.append(d)
        t += 86400_000
    return days


def count_events(events, recs, d0_ms, end_ms, gaps, extra_exclude=()):
    """events: in-window, sorted. -> counts dict (no price, no outcome)"""
    cdays = complete_days(d0_ms, end_ms, gaps, extra_exclude)
    per = collections.defaultdict(lambda: collections.Counter())
    mints_day = collections.defaultdict(lambda: collections.defaultdict(set))
    last_ms = {}
    n_prior_tok = collections.Counter()
    cand_mints = {e["mint"] for e in events}
    unresolved_mints = {m for m in cand_mints if recs.get(m, {}).get("status", "unresolved") == "unresolved"}
    for e in events:
        d = day_of(e["known_ms"])
        c = per[d]
        c["raw_" + e["type"]] += 1
        if e["type"] == "E2d" and e.get("ge80"):
            c["raw_E2d_ge80"] += 1
        if e["type"] == "E1d":
            n_prior_tok["E1d_total"] += 1
            n_prior_tok["E1d_with_prior_token_row"] += int(bool(e.get("had_prior_token")))
        mints_day[d]["raw"].add(e["mint"])
        r = recs.get(e["mint"])
        if r is None or r["status"] == "unresolved":
            c["unresolved_events"] += 1
            continue
        if r["status"] != "graduated":
            c["not_graduated_events"] += 1
            continue
        c["graduated_events"] += 1
        if r["created_ms"] is None or e["known_ms"] - r["created_ms"] < AGE_MS:
            c["young_events"] += 1
            continue
        c["aged_events"] += 1
        prev = last_ms.get(e["mint"])
        if prev is not None and e["known_ms"] - prev < REFRACTORY_MS:
            c["repeat_suppressed"] += 1
            continue
        last_ms[e["mint"]] = e["known_ms"]
        c["final_" + e["type"]] += 1
        c["final_total"] += 1
        if e["type"] == "E2d" and e.get("ge80"):
            c["final_E2d_ge80"] += 1
        mints_day[d]["final"].add(e["mint"])
    days_out = {}
    for d in sorted(per):
        row = dict(per[d])
        row["distinct_raw_mints"] = len(mints_day[d]["raw"])
        row["distinct_final_mints"] = len(mints_day[d]["final"])
        row["complete_day"] = d in cdays
        days_out[d] = row
    series = [per[d]["final_total"] for d in cdays]
    median = statistics.median(series) if series else None
    n_cand = len(cand_mints)
    frac = (len(unresolved_mints) / n_cand) if n_cand else None
    cand_recs = {m: recs[m] for m in cand_mints if m in recs}
    hist = reason_histogram(cand_recs)
    pump = [m for m in cand_mints if m.endswith("pump")]
    n_no_curve = sum(1 for m in pump if recs.get(m, {}).get("reason") == "no_curve")
    no_curve_frac = (n_no_curve / len(pump)) if pump else None
    curve_complete = [m for m in cand_recs if cand_recs[m].get("curve_complete") is True]
    n_mismatch = sum(1 for m in curve_complete if cand_recs[m].get("reason") in ("pool_bad_owner_or_size", "pool_not_wsol_pair_of_mint"))
    mismatch_frac = (n_mismatch / len(curve_complete)) if curve_complete else None
    n_with_curve = sum(1 for r in cand_recs.values() if r.get("reason") != "no_curve" and r["status"] != "unresolved"
                       or r["status"] == "unresolved" and r.get("curve_complete") is not None)
    n_sig_cap = sum(1 for r in cand_recs.values() if r.get("reason") == "sig_page_cap")
    checks = {"pump_suffix_candidate_mints": len(pump), "no_curve_fraction_of_pump_suffix": no_curve_frac,
              "curve_complete_mints": len(curve_complete), "pool_mismatch_fraction_of_curve_complete": mismatch_frac,
              "sig_page_cap_mints": n_sig_cap, "unresolved_over_mints_with_curve": (len(unresolved_mints) / n_with_curve) if n_with_curve else None}
    resolver_bad = (no_curve_frac is not None and no_curve_frac > NO_CURVE_MAX) or \
                   (mismatch_frac is not None and mismatch_frac > POOL_MISMATCH_MAX)
    if not cdays:
        verdict = "NO_COMPLETE_DAYS"
    elif frac is not None and frac > UNRESOLVED_MAX:
        verdict = "K1_BLOCKED_unresolved_over_10pct"
    elif resolver_bad:
        verdict = "BLOCKED_resolver_check_layout_or_seed"
    elif n_sig_cap:
        verdict = "BLOCKED_sig_page_cap_age_unknown"
    elif median < BAR_MEDIAN:
        verdict = "K0_KILL_median_below_3"
    else:
        verdict = "BAR_PASS_median_at_least_3"
    status_counts = collections.Counter(recs.get(m, {}).get("status", "unresolved") for m in cand_mints)
    src_counts = collections.Counter(recs[m]["source"] for m in cand_mints if m in recs and recs[m]["status"] == "graduated")
    return {"complete_days": cdays, "days": days_out, "median_final_per_complete_day": median,
            "bar_median": BAR_MEDIAN, "candidate_event_mints": n_cand, "unresolved_mints": len(unresolved_mints),
            "unresolved_fraction": frac, "mint_status": dict(status_counts), "created_time_source": dict(src_counts),
            "e1d_prior_token_disclosure": dict(n_prior_tok), "reason_histogram": hist,
            "resolver_checks": checks, "verdict": verdict,
            "drained_split": "omitted (reserve state needs the tape; step 2a is counts only)",
            "window_ms": [d0_ms, end_ms], "gaps_ms": [list(g) for g in gaps]}


# ---------------------------------------------------------------- CLI
def _write_json(path, obj):
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=1, sort_keys=True)


def cmd_candidates(a):
    out_why = out_ok(a.out_dir)
    if out_why:
        raise SystemExit(out_why)
    os.makedirs(a.out_dir, exist_ok=True)
    istats = collections.Counter()
    det = detect(iter_rows(a.signals_dir, stats=istats))
    gaps = parse_gaps(a.gap)
    ev = window_events(det.events, parse_iso_ms(a.d0), parse_iso_ms(a.end), gaps)
    with open(os.path.join(a.out_dir, "events.jsonl"), "w") as fh:
        for e in ev:
            fh.write(json.dumps(e, sort_keys=True, separators=(",", ":")) + "\n")
    st = dict(det.stats, **istats)
    _write_json(os.path.join(a.out_dir, "candidates_stats.json"), st)
    print("cycles=%d events_all=%d events_in_window=%d distinct_mints=%d guards=%s" % (
        det.n_cycles, len(det.events), len(ev), len({e["mint"] for e in ev}), json.dumps(st, sort_keys=True)))


def _read_events(out_dir):
    with open(os.path.join(out_dir, "events.jsonl")) as fh:
        return [json.loads(x) for x in fh if x.strip()]


def cmd_resolve(a):
    why = out_ok(a.out_dir)
    if why:
        raise SystemExit(why)
    url = os.environ.get(a.rpc_env)
    if not url:
        raise SystemExit("rpc url env var %s is not set" % a.rpc_env)
    idx, idx_sha = (load_tape_index(a.tape_creations, sha256=a.tape_creations_sha256)
                    if a.tape_creations else (None, None))
    mints = sorted({e["mint"] for e in _read_events(a.out_dir)})
    write, fh = cache_writer(a.out_dir)
    try:
        recs, summary = resolve_mints(mints, Net(url, http_delay=a.jup_delay, rps=a.rps), Derive(), idx,
                                      cache=load_cache(a.out_dir), on_record=write)
    finally:
        fh.close()
    summary["tape_creations_sha256"] = idx_sha
    summary = write_resolutions({m: recs[m] for m in mints}, summary, a.out_dir)
    print("resolved mints=%d (cache %d) graduated=%d unresolved=%d jupiter_banned=%s agree=%s/%s rpc_calls=%s credits_est=%s reasons=%s" % (
        len(mints), summary["reused_from_cache"], sum(recs[m]["status"] == "graduated" for m in mints),
        sum(recs[m]["status"] == "unresolved" for m in mints), summary["jupiter_banned"],
        summary["agree_ok"], summary["agree_n"], summary["rpc_calls"], summary["credits_est_total_this_run"],
        json.dumps(summary["reason_histogram"], sort_keys=True)))


def cmd_count(a):
    why = out_ok(a.out_dir)
    if why:
        raise SystemExit(why)
    d0, end, gaps = parse_iso_ms(a.d0), parse_iso_ms(a.end), parse_gaps(a.gap)
    res = count_events(_read_events(a.out_dir), read_resolutions(a.out_dir), d0, end, gaps, tuple(a.exclude_day))
    _write_json(os.path.join(a.out_dir, "counts.json"), res)
    print("verdict=%s median=%s complete_days=%s unresolved=%s/%s checks=%s reasons=%s" % (
        res["verdict"], res["median_final_per_complete_day"], len(res["complete_days"]),
        res["unresolved_mints"], res["candidate_event_mints"], json.dumps(res["resolver_checks"], sort_keys=True),
        json.dumps(res["reason_histogram"], sort_keys=True)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("candidates", cmd_candidates), ("resolve", cmd_resolve), ("count", cmd_count)):
        p = sub.add_parser(name)
        p.add_argument("--out-dir", required=True)
        p.set_defaults(fn=fn)
        if name in ("candidates", "count"):
            p.add_argument("--d0", required=True, help="D0 from the link manifest, ISO UTC, at or after 2026-11-21T00:00:00Z")
            p.add_argument("--end", default="2026-12-01T00:00:00Z")
            p.add_argument("--gap", action="append", default=["/".join(g) for g in DEFAULT_GAPS],
                           help="declared recorder gap START/END (ISO UTC); repeatable")
        if name == "candidates":
            p.add_argument("--signals-dir", default=SIGNALS_ROOT)
        if name == "resolve":
            p.add_argument("--rpc-env", default="JUP_ORGANIC_RPC_URL")
            p.add_argument("--tape-creations", help="creations index written by the pricer's reader into the out area "
                           "(outside the tapecopy); never a tape-* file")
            p.add_argument("--tape-creations-sha256", help="pin: refuse the index unless its sha256 matches")
            p.add_argument("--rps", type=float, default=RPS_DEFAULT, help="RPC rate cap (shared Helius plan; <= 5)")
            p.add_argument("--jup-delay", type=float, default=2.5, help="seconds before each Jupiter call")
        if name == "count":
            p.add_argument("--exclude-day", action="append", default=[])
    a = ap.parse_args(argv)
    if getattr(a, "rps", 0) > 5:
        raise SystemExit("--rps above 5 is refused (shared Helius plan)")
    if hasattr(a, "d0") and parse_iso_ms(a.d0) < parse_iso_ms("2026-11-21T00:00:00Z"):
        raise SystemExit("D0 must be >= 2026-11-21T00:00:00Z")
    a.fn(a)


if __name__ == "__main__":
    main()
