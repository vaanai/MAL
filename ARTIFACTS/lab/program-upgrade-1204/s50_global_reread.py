"""Stage 2 (QP-RULING-1204 ADD1 item 1(5)): Global re-read after the last A2 block: one getAccountInfo of the pump Global PDA (["global"] under pump), finalized; prints block0_tax_bps (offset
from the saved IDL, as s37) and the account sha256. Public RPC, 0 credits. Run only after the A2 fetch finished (fetch2.done). Structure only."""
import base64, hashlib, json, struct
from pathlib import Path
from common import OUT, LClient
from solders.pubkey import Pubkey
D = Path("/data2/mal/scratch/a3-repin-1204/docs")
new = json.load(open(D / "pump.main.json")); nt = {t["name"]: t for t in new["types"]}
PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
W = {"u8": 1, "bool": 1, "u64": 8, "i64": 8, "pubkey": 32}
def size(t):
    if isinstance(t, str): return W[t]
    if "array" in t: return size(t["array"][0]) * t["array"][1]
    raise ValueError(t)
off = 8; offs = {}
for f in nt["Global"]["type"]["fields"]: offs[f["name"]] = off; off += size(f["type"])
pda = str(Pubkey.find_program_address([b"global"], Pubkey.from_string(PUMP))[0])
c = LClient(max_calls=10)
r = c.call("getAccountInfo", [pda, {"encoding": "base64", "commitment": "finalized"}])
raw = base64.b64decode(r["value"]["data"][0])
res = {"Global_pda": pda, "ctx_slot": r["context"]["slot"], "owner": r["value"]["owner"], "len": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "disc": raw[:8].hex(),
       "block0_tax_bps": struct.unpack_from("<Q", raw, offs["block0_tax_bps"])[0], "block0_tax_bps_offset": offs["block0_tax_bps"], "rpc_attempts": c.total_calls}
import time; res["read_utc"] = time.strftime("%FT%TZ", time.gmtime())
(OUT / "s50_global_reread.json").write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))
