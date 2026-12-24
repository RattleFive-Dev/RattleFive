"""Sample public blocks from one blockchain at several dates.   python chains/sample.py CHAIN
CHAIN is ethereum, base, robinhood, solana or bitcoin. Writes chains/samples/CHAIN.csv: days ago, block, sender, destination, whether it was a call.
The samples hold people's addresses, so they stay on your computer (.gitignore)."""
import json,sys,time,csv,pathlib,urllib.request
from concurrent.futures import ThreadPoolExecutor
def http(u,data=None,tries=5):
    for i in range(tries):
        try:
            r=urllib.request.Request(u,json.dumps(data).encode() if data else None,{"Content-Type":"application/json","User-Agent":"Mozilla/5.0"})
            return json.loads(urllib.request.urlopen(r,timeout=40).read())
        except Exception as e: err=e; time.sleep(1.5*(i+1))
    print('fail',u,str(err)[:80],file=sys.stderr); return None
def q(m,p,i=1): return dict(jsonrpc="2.0",id=i,method=m,params=p)
chain=sys.argv[1]; rows=[]
EVM={'ethereum':("https://eth.drpc.org",[(0,50),(7,50),(30,50),(90,50),(150,50)],1,1),
     'base':("https://mainnet.base.org",[(0,120),(7,120),(30,120),(90,60),(150,60)],1,1),
     'robinhood':("https://robinhood-rpc.publicnode.com",[(0,60),(7,60),(30,60),(90,60),(150,60)],20,20)}
if chain in EVM:
    u,eps,run,batch=EVM[chain]
    n=int(http(u,q("eth_blockNumber",[]))['result'],16)-20
    ts=lambda b:int(http(u,q("eth_getBlockByNumber",[hex(b),False]))['result']['timestamp'],16)
    t0=ts(n)
    def find(t):
        lo,hi=1,n
        while hi-lo>1:
            m=(lo+hi)//2
            if ts(m)<=t: lo=m
            else: hi=m
        return lo
    def ends(d): return (find(t0-d*86400-86400), n if d==0 else find(t0-d*86400))
    with ThreadPoolExecutor(3) as ex: E=list(ex.map(lambda e:ends(e[0]),eps))
    jobs=[(d,[a+(b-a)*k//c+j for j in range(run)]) for (d,c),(a,b) in zip(eps,E) for k in range(c)]
    def go(job):
        d,bs=job; r=http(u,[q("eth_getBlockByNumber",[hex(b),True],i) for i,b in enumerate(bs)] if batch>1 else q("eth_getBlockByNumber",[hex(bs[0]),True]))
        out=[]
        for x in (r if isinstance(r,list) else [r]):
            blk=(x or {}).get('result')
            if not blk: continue
            for t in blk['transactions']:
                if t.get('type') in('0x7e','0x6a') or not t.get('to'): continue
                out.append((d,int(blk['number'],16),t['from'],t['to'],int(t['input'] not in('0x',''))))
        return out
    with ThreadPoolExecutor(4) as ex:
        for o in ex.map(go,jobs): rows+=o
elif chain=='solana':
    u="https://api.mainnet-beta.solana.com"; s=http(u,q("getSlot",[]))['result']-100
    now=time.time(); skip={'Vote111111111111111111111111111111111111111','ComputeBudget111111111111111111111111111111'}
    def bt(x):
        for k in range(8):
            r=http(u,q("getBlockTime",[x+k]));time.sleep(.3)
            if r and r.get('result'): return r['result']
    for d in (0,30,90):
        x=s
        if d:
            rate=.4
            for _ in range(4):
                e=bt(x)-(now-d*86400); x-=int(e/rate)
        for k in range(8):
            for j in range(5):
                r=http(u,q("getBlock",[x-k*27000-j,dict(encoding="json",maxSupportedTransactionVersion=1,rewards=False,transactionDetails="full")]));time.sleep(1.5)
                if r and r.get('result'): break
            else: print('miss',d,k,str(r)[:150],file=sys.stderr); continue
            for t in r['result']['transactions']:
                m=t['transaction']['message']; ks=m['accountKeys']+(t['meta'].get('loadedAddresses') or {}).get('writable',[])+(t['meta'].get('loadedAddresses') or {}).get('readonly',[])
                for p in {ks[i['programIdIndex']] for i in m['instructions']}-skip: rows.append((d,x-k*27000,ks[0],p,1))
elif chain=='bitcoin':
    n=http("https://blockchain.info/latestblock")['height']
    jobs=[(d,n-d*144-k*18) for d in (0,30,90) for k in range(8)]
    def go(j):
        r=http(f"https://blockchain.info/block-height/{j[1]}?format=json"); out=[]
        if not r: return out
        for t in r['blocks'][0]['tx'][1:]:
            f=t['inputs'][0].get('prev_out',{}) or {}; f=f.get('addr','?'); ins={(i.get('prev_out') or {}).get('addr') for i in t['inputs']}
            for a in {o.get('addr') for o in t['out']}-ins-{None}: out.append((j[0],j[1],f,a,0))
        return out
    with ThreadPoolExecutor(3) as ex:
        for o in ex.map(go,jobs): rows+=o
S=pathlib.Path(__file__).parent/'samples'; S.mkdir(exist_ok=True); csv.writer(open(S/f'{chain}.csv','w',newline='')).writerows(rows)
from collections import Counter
print(chain,len(rows),dict(Counter(r[0] for r in rows)),'%.0fs'%time.perf_counter())
