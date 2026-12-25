import re,sys,os
def fix(src,dst):
    s=open(src).read()
    s=re.sub(r'arm64e\.x1-(macos|maccatalyst)', r'arm64e-\1', s)
    def f(m):
        items=[x.strip() for x in m.group(1).split(',') if x.strip()]; out=[]
        [out.append(i) for i in items if i not in out]
        return '[ '+', '.join(out)+' ]'
    s=re.sub(r'\[([^\]\[]*)\]', f, s, flags=re.S)
    os.makedirs(os.path.dirname(dst),exist_ok=True); open(dst,'w').write(s)
    return s
SDK,O=sys.argv[1],sys.argv[2]
for rel in sys.argv[3:]:
    s=fix(os.path.join(SDK,rel), os.path.join(O,rel))
    inst=re.search(r"install-name:\s*'?([^'\n]+)'?",s).group(1).strip()
    fix(os.path.join(SDK,rel), O+inst+".tbd")
