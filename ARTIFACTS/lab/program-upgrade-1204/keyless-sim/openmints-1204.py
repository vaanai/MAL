import json,hashlib,sys
P='/var/lib/mal-live/floor-lane/state-v4-b58c512e/bridge-log-live.jsonl'
mint={}; landed=set(); sold=set()
for l in open(P):
    try: r=json.loads(l)
    except ValueError: continue
    k=r.get('kind'); o=r.get('order_id')
    if k=='buy_sent' and o and r.get('mint'): mint[o]=r['mint']
    elif k=='buy_landed' and o: landed.add(o)
    elif k=='sell_landed' and o: sold.add(o)
d=sorted({hashlib.sha256(mint[o].encode()).hexdigest() for o in landed-sold if o in mint})
open(sys.argv[1],'w').write(''.join(x+'\n' for x in d)); print('open positions digested', len(d))
