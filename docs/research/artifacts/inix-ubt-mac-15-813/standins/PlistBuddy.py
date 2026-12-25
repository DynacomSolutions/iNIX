"""15.813 PlistBuddy stand-in: Print, Add, Set, Delete, Clear, Save, Exit on XML or binary plists.
Output format follows Apple PlistBuddy. Each call is appended to $PLISTBUDDY_LOG when set."""
import os, sys, plistlib, datetime

def log(msg):
    p = os.environ.get("PLISTBUDDY_LOG")
    if p:
        with open(p, "a") as f:
            f.write(msg + "\n")

def fmt(v, ind=0):
    pad = " " * ind
    if isinstance(v, dict):
        out = ["Dict {"]
        for k, x in v.items():
            out.append(pad + "    " + str(k) + " = " + fmt(x, ind + 4))
        out.append(pad + "}")
        return "\n".join(out)
    if isinstance(v, list):
        out = ["Array {"]
        for x in v:
            out.append(pad + "    " + fmt(x, ind + 4))
        out.append(pad + "}")
        return "\n".join(out)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, bytes):
        return v.decode("latin-1")
    return str(v)

def walk(root, path, create=False):
    parts = [p for p in path.split(":") if p != ""]
    cur = root
    for i, p in enumerate(parts):
        last = i == len(parts) - 1
        if isinstance(cur, list):
            cur = cur[int(p)]
        else:
            if p not in cur:
                raise KeyError(path)
            cur = cur[p]
    return cur

def parent(root, path):
    parts = [p for p in path.split(":") if p != ""]
    cur = root
    for p in parts[:-1]:
        cur = cur[int(p)] if isinstance(cur, list) else cur[p]
    return cur, (parts[-1] if parts else None)

def conv(t, s):
    t = t.lower()
    if t == "string": return s
    if t == "integer": return int(s)
    if t == "real": return float(s)
    if t == "bool": return s.lower() in ("true", "yes", "1")
    if t == "array": return []
    if t == "dict": return {}
    if t == "date": return datetime.datetime.fromisoformat(s)
    if t == "data": return s.encode()
    raise ValueError(t)

def main(argv):
    cmds, xml, file = [], False, None
    a = list(argv)
    while a:
        x = a.pop(0)
        if x == "-c": cmds.append(a.pop(0))
        elif x == "-x": xml = True
        elif x in ("-h", "--help"): print("Usage: PlistBuddy [-cxh] <file.plist>"); return 0
        else: file = x
    log("CALL " + repr(cmds) + " " + repr(file))
    if file is None: return 1
    data = None
    if os.path.exists(file) and os.path.getsize(file) > 0:
        with open(file, "rb") as f: data = plistlib.load(f)
    else:
        print("File Doesn't Exist, Will Create: " + file)
        data = {}
    dirty, rc = False, 0
    for c in cmds:
        sp = c.split(None, 1)
        op = sp[0].lower() if sp else ""
        rest = sp[1] if len(sp) > 1 else ""
        try:
            if op == "print":
                v = walk(data, rest.strip() or ":")
                print(fmt(v))
            elif op == "add":
                path, t, *val = rest.split(None, 2)
                val = val[0] if val else ""
                par, key = parent(data, path)
                if isinstance(par, list):
                    par.append(conv(t, val))
                else:
                    if key in par:
                        print("Add: \"%s\" Entry Already Exists" % path); rc = 1; continue
                    par[key] = conv(t, val)
                dirty = True
            elif op == "set":
                path, _, val = rest.partition(" ")
                par, key = parent(data, path)
                k = int(key) if isinstance(par, list) else key
                if not isinstance(par, list) and key not in par:
                    print("Set: Entry, \"%s\", Does Not Exist" % path); rc = 1; continue
                old = par[k]
                par[k] = conv("string" if isinstance(old, str) else "integer" if isinstance(old, int) and not isinstance(old, bool) else "bool" if isinstance(old, bool) else "string", val)
                dirty = True
            elif op == "delete":
                par, key = parent(data, rest.strip())
                del par[int(key) if isinstance(par, list) else key]
                dirty = True
            elif op == "clear":
                data = conv(rest.strip() or "dict", ""); dirty = True
            elif op in ("save", "exit"):
                if op == "exit": break
            else:
                print("Unrecognized Command"); rc = 1
        except (KeyError, IndexError, ValueError):
            print("%s: Entry, \"%s\", Does Not Exist" % (sp[0].capitalize(), rest.split()[0] if rest else "")); rc = 1
    if dirty:
        with open(file, "wb") as f: plistlib.dump(data, f)
    return rc

sys.exit(main(sys.argv[1:]))
