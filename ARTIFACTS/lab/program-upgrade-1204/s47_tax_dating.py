"""QP-RULING-1204-a3-repin-dual-ADD1 item 1(1): date the write that set the pump Global block0_tax_bps (T_tax).

Route (disclosed deviation from the ruling's literal route): the ruling names getSignaturesForAddress on the Global
4wTV1...; every pump buy/sell also references Global, so paging it back ~20 h means millions of signatures on public RPC.
The pump IDL (docs pump.main.json) gives set_block0_tax_bps and set_params the accounts global (writable, PDA) and
authority (signer, relations ["global"], i.e. has_one: the authority stored in Global must sign). So every such write is
signed by Global's authority. This script reads that authority from Global (bytes 9..41: 8-byte discriminator, 1-byte
initialized, 32-byte authority), pages getSignaturesForAddress(authority) back to the slot of the 2026-12-04T07:30:01Z
W1 read (477290312), and for each successful signature prints slot, blockTime, top-level program ids and the pump
instruction names by discriminator (top level and inner). Public RPC, 0 Helius credits. Counts and names only: no
amounts, no args, no other account values are printed.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from common import OUT, LClient, m

W1_SLOT = 477290312
D = Path("/data2/mal/scratch/a3-repin-1204/docs")
idl = json.load(open(D / "pump.main.json"))
DISC = {bytes(i["discriminator"]): i["name"] for i in idl["instructions"]}
WANT = {"set_block0_tax_bps", "set_params"}

c = LClient(max_calls=600)
ai = c.call("getAccountInfo", [m.PUMP_GLOBAL, {"encoding": "base64", "commitment": "finalized"}])
import base64
raw = base64.b64decode(ai["value"]["data"][0])
authority = m.b58encode(raw[9:41])
read_slot = ai["context"]["slot"]
print("global_len", len(raw), "read_slot", read_slot, "authority_read", True)

sigs, before, pages = [], None, 0
while pages < 40:
    opts = {"limit": 1000, "commitment": "finalized"}
    if before:
        opts["before"] = before
    page = c.call("getSignaturesForAddress", [authority, opts]) or []
    pages += 1
    if not page:
        break
    sigs += [s for s in page if s["slot"] >= W1_SLOT]
    before = page[-1]["signature"]
    if page[-1]["slot"] < W1_SLOT:
        break
ok = [s for s in sigs if s.get("err") is None]
print("pages", pages, "sigs_since_w1_slot", len(sigs), "successful", len(ok))

rows = []
for s in sorted(ok, key=lambda x: x["slot"]):
    r = c.call("getTransaction", [s["signature"], {"encoding": "json", "commitment": "finalized", "maxSupportedTransactionVersion": 1}])
    if not r:
        rows.append({"slot": s["slot"], "blockTime": s.get("blockTime"), "status": "tx_missing"}); continue
    msg = r["transaction"]["message"]
    keys = list(msg["accountKeys"]) + list((r.get("meta") or {}).get("loadedAddresses", {}).get("writable", [])) + list((r.get("meta") or {}).get("loadedAddresses", {}).get("readonly", []))
    top_programs, pump_names = [], []
    for ix in msg["instructions"]:
        pid = keys[ix["programIdIndex"]]
        top_programs.append("pump" if pid == m.PUMP_PROGRAM else "pumpswap" if pid == m.PUMPSWAP_PROGRAM else pid[:6])
        if pid == m.PUMP_PROGRAM:
            pump_names.append(DISC.get(m.b58decode(ix["data"])[:8], "unknown_disc"))
    inner_names = []
    for grp in (r.get("meta") or {}).get("innerInstructions") or []:
        for ix in grp["instructions"]:
            if keys[ix["programIdIndex"]] == m.PUMP_PROGRAM:
                inner_names.append(DISC.get(m.b58decode(ix["data"])[:8], "unknown_disc"))
    bt = r.get("blockTime") or s.get("blockTime")
    rows.append({"slot": s["slot"], "blockTime": bt, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(bt)) if bt else None,
                 "top_programs": top_programs, "pump_top": pump_names, "pump_inner": inner_names})
for x in rows:
    print(json.dumps(x))
hits = [x for x in rows if WANT & set(x.get("pump_top", []) + x.get("pump_inner", []))]
tax = [x for x in hits if "set_block0_tax_bps" in x.get("pump_top", []) + x.get("pump_inner", [])]
res = {"w1_slot": W1_SLOT, "global_read_slot": read_slot, "pages": pages, "sigs_since_w1_slot": len(sigs), "successful": len(ok),
       "setter_hits": hits, "set_block0_tax_bps_hits": len(tax),
       "T_tax_candidate": (tax[0]["utc"] if len(tax) == 1 else None), "T_tax_slot_candidate": (tax[0]["slot"] if len(tax) == 1 else None),
       "rpc_calls": c.total_calls}
(OUT / "s47_tax_dating.json").write_text(json.dumps(res, indent=1))
print("SETTER_HITS", len(hits), "SET_BLOCK0_TAX_BPS", len(tax), "T_tax", res["T_tax_candidate"], "slot", res["T_tax_slot_candidate"], "rpc_calls", c.total_calls)
