import re,sys,statistics as st
t=open(sys.argv[1]).read()
runs=re.split(r'^--- run \d+\n',t,flags=re.M)[1:]
rows=[]
shape={}
for r in runs:
    ts={}
    for m in re.finditer(r'^T (\d+\.\d+) (\S+)',r,re.M): ts[m.group(2)]=float(m.group(1))
    out=[l for l in r.split('\n') if l and not l.startswith('T ') and not l.startswith('--- exit')]
    k=len(out); shape[k]=shape.get(k,0)+1
    g=lambda a,b:(ts[b]-ts[a])*1000 if a in ts and b in ts else None
    rows.append((g('begin','conn.start'),g('mon.start','mon.started'),g('mon.started','mon.cancelled'),g('mon.start','path'),g('begin','end')))
names=['begin->conn.start','mon.start->started','started->cancelled','mon.start->path','begin->end']
for i,n in enumerate(names):
    v=[r[i] for r in rows if r[i] is not None]
    print("%-20s n=%2d min %6.0f med %6.0f max %6.0f ms"%(n,len(v),min(v),st.median(v),max(v)) if v else "%-20s none"%n)
print("output lines per run:",dict(sorted(shape.items())))
