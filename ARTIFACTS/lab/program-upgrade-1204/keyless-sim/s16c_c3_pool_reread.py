"""s16c (manager24, 2026-12-04): QP-RULING-1204 Q1 (c3) pool re-read on the new PumpSwap binary, built from s16b (same pool discovery and age rule); NO simulation, NO transaction built. Original docstring follows.
(c2) keyless simulation for the A3 re-pin review of the 2026-11-15T17:20Z pump + PumpSwap redeploys.

QP-RULING-1115-a3-repin-dual Q1 (c2). Run from a CLEAN tree at the live executor commit (e5fd255b), cwd = tree root,
so that `tools.pumpswap_tx` is the module the lane executor imports:

    python -B -s s16_keyless_sim.py [--rpc URL] [--lane-pubkey PUBKEY]

Read-only. RPC methods used: getSlot, getBlock, getSignaturesForAddress, getAccountInfo, getMultipleAccounts,
getTokenAccountBalance, getBalance, simulateTransaction (sigVerify false, replaceRecentBlockhash true).
Nothing is signed or sent; no key file is opened; no lab file is read (pools and sellers come from recent public blocks).

What it does
  1. Reads recent finalized blocks and collects successful PumpSwap `sell` instructions, top-level or inner
     (discriminator 33e685a4017f83ad, 24 data bytes, 24 accounts, quote mint WSOL), whose user is the transaction's
     fee payer.
  2. Keeps pools that are the canonical migrated pool of their base mint (tools.pumpswap_tx.canonical_pool), are not
     mayhem, and are aged 24 h to 200 h. Age = now minus the block time of the newest signature on the mint's pump
     bonding-curve account (PDA ["bonding-curve", mint] under the pump program): after migration nothing writes
     that account, so its newest signature is the migration. This is the script's age rule (disclosed, chain-only).
  3. Sells: on 3 distinct such pools, user = the signer of one of those recent successful sells who still holds the
     token in the associated token account the executor would use and is a system-owned account with at least
     0.01 SOL; token amount = half of that balance (at least 1 raw unit); min out 0. These users are third parties,
     so a sell is never on a lane position.
  4. Buys: on 3 distinct such pools, user = --lane-pubkey (a PUBLIC key; must hold at least 0.05 SOL), spend
     0.01 SOL, min out 1 raw token unit (expected 2 at 5,000 bps slippage). Run 2 (job #2838) used min out 0 and
     the program refused all three buys with error 6001 ZeroBaseAmount (buy.rs:636), i.e. it refuses a zero
     minimum; 1 raw unit is the smallest value the instruction accepts. The lane executor never sends 0.
  5. Prints, per simulation, only: side, the instruction shape built (discriminator, data bytes, account count),
     err, units consumed, and log lines matching Error|failed. No amounts, no prices.
Bar (QP): 6 of 6 with err null.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
import urllib.request

from solders.pubkey import Pubkey

from tools import pumpswap_tx as tx

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"
SYSTEM = "11111111111111111111111111111111"
WSOL = str(tx.WSOL_MINT)
PAMM = str(tx.PUMPSWAP_PROGRAM)
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
D_SWAP = 469811067
ERR_RE = re.compile(r"Error|failed")


def b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = len(s) - len(s.lstrip("1"))
    return b"\x00" * pad + raw


class Rpc:
    def __init__(self, url: str):
        self.url = url
        self.calls = 0

    def __call__(self, method: str, params: list, tries: int = 6):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        last = None
        for i in range(tries):
            self.calls += 1
            try:
                req = urllib.request.Request(self.url, body, {"Content-Type": "application/json"})
                resp = json.load(urllib.request.urlopen(req, timeout=40))
            except Exception as exc:  # noqa: BLE001 - retry on any transport error (429 included)
                last = f"{type(exc).__name__}"
                time.sleep(1.5 * (i + 1))
                continue
            if "error" in resp:
                code = resp["error"].get("code")
                if code in (-32007, -32009, -32004):  # skipped / missing slot
                    return None
                last = f"rpc error {code}"
                time.sleep(1.5 * (i + 1))
                continue
            time.sleep(0.25)
            return resp["result"]
        raise SystemExit(f"rpc {method} failed after {tries} tries: {last}")


def b64(acc: dict | None) -> bytes | None:
    return None if not acc else base64.b64decode(acc["data"][0])


def collect_sells(rpc: Rpc, n_blocks: int, step: int) -> tuple[dict[str, list[str]], dict[str, str], int]:
    """pool -> [users], pool -> base mint, blocks read."""
    tip = rpc("getSlot", [{"commitment": "finalized"}])
    pools: dict[str, list[str]] = {}
    mints: dict[str, str] = {}
    read = 0
    slot = tip
    while read < n_blocks and slot > D_SWAP + 150:
        blk = rpc("getBlock", [slot, {"encoding": "json", "transactionDetails": "full", "rewards": False,
                                      "maxSupportedTransactionVersion": 1, "commitment": "finalized"}])
        slot -= step
        if not blk:
            continue
        read += 1
        for t in blk.get("transactions") or []:
            meta = t.get("meta") or {}
            if meta.get("err") is not None:
                continue
            msg = t["transaction"]["message"]
            keys = list(msg["accountKeys"])
            la = meta.get("loadedAddresses") or {}
            keys += list(la.get("writable") or []) + list(la.get("readonly") or [])
            ixs = list(msg.get("instructions") or [])
            for grp in meta.get("innerInstructions") or []:
                ixs += list(grp.get("instructions") or [])
            for ix in ixs:
                if keys[ix["programIdIndex"]] != PAMM:
                    continue
                acc = ix.get("accounts") or []
                if len(acc) != 24:
                    continue
                data = b58decode(ix.get("data") or "")
                if len(data) != 24 or data[:8] != tx.DISC_SELL:
                    continue
                a = [keys[i] for i in acc]
                if a[4] != WSOL or a[1] != keys[0]:
                    continue
                pools.setdefault(a[0], [])
                if a[1] not in pools[a[0]]:
                    pools[a[0]].append(a[1])
                mints[a[0]] = a[3]
    return pools, mints, read


def pool_age_h(rpc: Rpc, mint: str, now: float) -> float | None:
    bc = tx.pda([b"bonding-curve", bytes(Pubkey.from_string(mint))], tx.PUMP_PROGRAM)
    sigs = rpc("getSignaturesForAddress", [str(bc), {"limit": 1}])
    if not sigs or not sigs[0].get("blockTime"):
        return None
    return (now - sigs[0]["blockTime"]) / 3600.0


def pool_state(rpc: Rpc, pool: str, user: Pubkey) -> tx.PoolState | None:
    info = rpc("getAccountInfo", [pool, {"encoding": "base64"}])
    info = info and info.get("value")
    if not info or info["owner"] != PAMM:
        return None
    pdata = b64(info)
    if tx.pool_is_mayhem(pdata):
        return None
    p = tx.parse_pool_account(pdata)
    if str(p["quote_mint"]) != WSOL or str(tx.canonical_pool(p["base_mint"])) != pool:
        return None
    vals = rpc("getMultipleAccounts", [[str(tx.GLOBAL_CONFIG), str(p["base_mint"])], {"encoding": "base64"}])["value"]
    gc, mint = vals
    if not gc or not mint:
        return None
    gcb = b64(gc)
    cfg = tx.parse_global_config(gcb)
    return tx.pool_state_from_accounts(Pubkey.from_string(pool), pdata, base_token_program=Pubkey.from_string(mint["owner"]),
                                       protocol_fee_recipient=tx.fee_recipient(gcb, pdata, user),
                                       buyback_fee_recipient=cfg["buyback_fee_recipients"][0])


def simulate(rpc: Rpc, message) -> dict:
    wire = base64.b64encode(bytes(tx.unsigned_transaction(message))).decode()
    cfg = {"encoding": "base64", "sigVerify": False, "replaceRecentBlockhash": True, "commitment": "processed"}
    r = rpc("simulateTransaction", [wire, cfg])
    v = r["value"]; v["_ctx_slot"] = (r.get("context") or {}).get("slot")
    return v


def shape(message) -> str:
    keys = list(message.account_keys)
    for ix in message.instructions:
        if str(keys[ix.program_id_index]) == PAMM:
            d = bytes(ix.data)
            return f"disc {d[:8].hex()} data_bytes {len(d)} accounts {len(ix.accounts)}"
    return "no PumpSwap instruction"


D_PUMP = 477469970  # QP-RULING-1204 Q1 (ii): every simulation slot must be above the pump deploy slot
OPEN_MINT_SHA: set = set()


def report(side: str, i: int, age: float, message, sim: dict, extra: str = "") -> bool:
    err = sim.get("err")
    lines = [x for x in (sim.get("logs") or []) if ERR_RE.search(x)]
    cs = sim.get("_ctx_slot")
    print(f"SIM {side} {i} pool_age_h {age:.1f} shape [{shape(message)}] err {json.dumps(err)} units {sim.get('unitsConsumed')} "
          f"error_log_lines {len(lines)} sim_slot {cs} sim_slot_gt_477469970 {bool(cs and cs > D_PUMP)} {extra}")
    for x in lines[:6]:
        print("   log:", x[:200])
    return err is None


def main() -> int:
    import hashlib
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", default=PUBLIC_RPC)
    ap.add_argument("--blocks", type=int, default=320)
    ap.add_argument("--step", type=int, default=31)
    ap.add_argument("--lane-open-mints-sha-file", required=True)
    a = ap.parse_args()
    OPEN_MINT_SHA.update(x.strip() for x in open(a.lane_open_mints_sha_file) if x.strip())
    print("lane open-position mint digests loaded:", len(OPEN_MINT_SHA))
    rpc = Rpc(a.rpc); now = time.time()
    print("run_utc", time.strftime("%FT%TZ", time.gmtime(now)), "rpc", "public" if a.rpc == PUBLIC_RPC else "other")
    pools, mints, read = collect_sells(rpc, a.blocks, a.step)
    order = sorted(pools, key=lambda p: -len(pools[p]))
    print(f"blocks read {read}; pools with a matching WSOL sell (top-level or inner) {len(order)}")
    n = 0; ok_all = 0; n_age = 0; skipped_open = 0; tally = {}
    for p in order:
        if n >= 30 or n_age >= 400: break
        n_age += 1
        if hashlib.sha256(mints[p].encode()).hexdigest() in OPEN_MINT_SHA:
            skipped_open += 1; continue
        age = pool_age_h(rpc, mints[p], now)
        if age is None or not (24.0 <= age <= 200.0): continue
        info = rpc("getAccountInfo", [p, {"encoding": "base64", "commitment": "finalized"}], )
        ctx = (info or {}).get("context", {}).get("slot"); v = (info or {}).get("value")
        if not v: continue
        d = b64(v); n += 1
        owner_ok = v["owner"] == PAMM; ln = len(d); disc = d[:8].hex(); mayhem = bool(tx.pool_is_mayhem(d))
        try:
            pa = tx.parse_pool_account(d); parse_ok = True
            base_ok = str(pa["base_mint"]) == mints[p]; quote_wsol = str(pa["quote_mint"]) == WSOL
            canon_ok = str(tx.canonical_pool(pa["base_mint"])) == p
        except Exception as e:
            parse_ok = base_ok = quote_wsol = canon_ok = False
        good = owner_ok and parse_ok and base_ok and quote_wsol and canon_ok
        ok_all += int(good)
        key = f"len {ln} disc {disc} mayhem {mayhem}"; tally[key] = tally.get(key, 0) + 1
        print(f"C3 pool {n} age_h {age:.1f} read_slot_gt_477469970 {bool(ctx and ctx > 477469970)} owner_pumpswap {owner_ok} len {ln} disc {disc} "
              f"is_mayhem_mode {mayhem} parse_ok {parse_ok} base_mint_matches {base_ok} quote_wsol {quote_wsol} canonical_pool_matches {canon_ok}")
    print("C3 shapes", json.dumps(tally))
    print(f"C3 aged 24-200 h pools re-read {n}, all checks true {ok_all}, lane open skipped {skipped_open}, age-checked {n_age}, rpc_calls {rpc.calls} -> "
          f"{'MET' if n >= 12 and ok_all == n else 'NOT MET'} (bar >= 12)")
    return 0 if n >= 12 and ok_all == n else 1


if __name__ == "__main__":
    sys.exit(main())
