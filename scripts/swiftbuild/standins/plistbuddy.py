#!/usr/bin/python3 -I
"""4.INIX-554: Linux stand-in for /usr/libexec/PlistBuddy, for Run Script phases inside the build sandbox (sandbox.sh binds it there).

  PlistBuddy [-x] [-c "<command>" ...] <file.plist>

Commands (case-insensitive): Print [<Entry>], Set <Entry> <Value>, Add <Entry> <Type> [<Value>], Delete <Entry>, Save, Exit, Help.
Entry: keys and zero-based array indices joined by `:`, with or without the leading `:`. Types: string, array, dict, bool, real, integer,
date, data. Input: XML, binary and OpenStep (project.pbxproj) property lists. Without -c the commands come from stdin, one per line.
With -c the file is written after the last command when one of them changed it.
Copy, Merge, Import, Clear and Revert are refused (`error: unsupported`): no corpus script uses them and they are not compared with Apple's.
What is compared, and the result, is plistbuddy_oracle.py and docs/research/inix-554-offline-inputs.md.
"""
import base64, datetime, plistlib, re, sys

USAGE = """Usage: PlistBuddy [-cxh] <file.plist>
    -c "<command>" execute command, otherwise run in interactive mode
    -x output will be in the form of an xml plist where appropriate
    -h print the complete help info, with command guide
"""


class Fail(Exception):
    pass


class CmdError(Exception):
    """A command that fails; PlistBuddy exits 1 (Xcode 26 and 27 oracle). An entry error goes to stderr and the later commands still run (and
    are saved); an unknown command or type goes to stdout and stops everything, with nothing saved (abort)."""
    def __init__(self, msg, stream="stderr", abort=False): super().__init__(msg); self.stream, self.abort = stream, abort


# ---- OpenStep (NeXT) property lists: every scalar is a string, as CFPropertyList reads them
class OpenStep:
    TOKEN = re.compile(r"[A-Za-z0-9_$+/:.\-]+")

    def __init__(self, text): self.s, self.i = text, 0

    def ws(self):
        s = self.s
        while self.i < len(s):
            if s[self.i] in " \t\r\n": self.i += 1
            elif s.startswith("//", self.i):
                j = s.find("\n", self.i); self.i = len(s) if j < 0 else j
            elif s.startswith("/*", self.i):
                j = s.find("*/", self.i + 2)
                if j < 0: raise Fail("unterminated comment")
                self.i = j + 2
            else: break

    def value(self):
        self.ws(); s = self.s
        if self.i >= len(s): raise Fail("unexpected end of OpenStep property list")
        c = s[self.i]
        if c == "{":
            self.i += 1; d = {}
            while True:
                self.ws()
                if s[self.i] == "}": self.i += 1; return d
                k = self.value()
                if not isinstance(k, str): raise Fail("dictionary key is not a string")
                self.ws(); self.expect("=")
                d[k] = self.value(); self.ws(); self.expect(";")
        if c == "(":
            self.i += 1; a = []
            while True:
                self.ws()
                if s[self.i] == ")": self.i += 1; return a
                a.append(self.value()); self.ws()
                if s[self.i] == ",": self.i += 1
                elif s[self.i] != ")": raise Fail("expected , or ) in array")
        if c == "<":
            j = s.index(">", self.i); body = s[self.i + 1:j]; self.i = j + 1
            return bytes.fromhex(re.sub(r"\s", "", body))
        if c in "\"'":
            return self.quoted(c)
        m = self.TOKEN.match(s, self.i)
        if not m: raise Fail("unexpected character %r in OpenStep property list" % c)
        self.i = m.end(); return m.group(0)

    def expect(self, c):
        if self.s[self.i:self.i + 1] != c: raise Fail("expected %r in OpenStep property list" % c)
        self.i += 1

    def quoted(self, q):
        s, out = self.s, []
        self.i += 1
        while True:
            c = s[self.i]
            if c == q: self.i += 1; return "".join(out)
            if c != "\\": out.append(c); self.i += 1; continue
            e = s[self.i + 1]; self.i += 2
            if e in "01234567":
                m = re.match(r"[0-7]{1,3}", s[self.i - 1:]); out.append(chr(int(m.group(0), 8))); self.i += len(m.group(0)) - 1
            elif e in "Uu":
                m = re.match(r"[0-9A-Fa-f]{1,4}", s[self.i:]); out.append(chr(int(m.group(0), 16))); self.i += len(m.group(0))
            else: out.append({"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}.get(e, e))

    @classmethod
    def load(cls, data):
        p = cls(data.decode("utf-8")); v = p.value(); p.ws()
        if p.i != len(p.s): raise Fail("trailing text after OpenStep property list")
        return v


def load(path):
    """(root, format) of a property list file; format is xml, binary or openstep."""
    data = open(path, "rb").read()
    if data.startswith(b"bplist00"): return plistlib.loads(data, fmt=plistlib.FMT_BINARY), "binary"
    head = data.lstrip()[:64]
    if head.startswith(b"<?xml") or head.startswith(b"<plist") or head.startswith(b"<!DOCTYPE"): return plistlib.loads(data, fmt=plistlib.FMT_XML), "xml"
    return OpenStep.load(data), "openstep"


def dump(root):
    """PlistBuddy writes XML whatever the input was: binary and OpenStep files come back as XML (Xcode 26 and 27 oracle)."""
    x = plistlib.dumps(root, fmt=plistlib.FMT_XML, sort_keys=True)
    return re.sub(rb"<real>(-?\d+)\.0</real>", rb"<real>\1</real>", x)  # CF writes an integral real as 3, Python as 3.0 (oracle set-real-int)


# ---- Print
def scalar(v):
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, int): return str(v)
    if isinstance(v, float): return "%f" % v
    if isinstance(v, datetime.datetime):
        if v.tzinfo is None: v = v.replace(tzinfo=datetime.timezone.utc)
        return v.astimezone(datetime.timezone.utc).strftime("%a %b %d %H:%M:%S UTC %Y")
    if isinstance(v, bytes): return v.decode("latin-1")
    return v


def show(v, depth=0):
    pad = "    " * depth
    if isinstance(v, dict):
        lines = ["Dict {"] + ["%s    %s = %s" % (pad, k, show(x, depth + 1)) for k, x in v.items()] + [pad + "}"]
        return "\n".join(lines)
    if isinstance(v, list):
        return "\n".join(["Array {"] + ["%s    %s" % (pad, show(x, depth + 1)) for x in v] + [pad + "}"])
    return scalar(v)


# ---- entries
def split_entry(e):
    e = e[1:] if e.startswith(":") else e
    return [] if e == "" else e.split(":")


def step(node, key, create=False):
    if isinstance(node, dict):
        if key in node: return node[key]
        raise KeyError
    if isinstance(node, list):
        if re.fullmatch(r"\d+", key) and int(key) < len(node): return node[int(key)]
        raise KeyError
    raise KeyError


def lookup(root, parts):
    n = root
    for k in parts: n = step(n, k)
    return n


def typed(kind, text, cmd):
    kind = kind.lower()
    if kind == "string": return text
    if kind == "dict": return {}
    if kind == "array": return []
    if kind == "bool": return text.lower() in ("true", "yes", "1")  # anything else is false ("maybe" gives false)
    if kind == "integer":  # a leading number counts, as strtol reads it ("12abc" gives 12); no number at all is refused
        m = re.match(r"\s*[-+]?\d+", text)
        if not m: raise BadValue("Unrecognized Integer Format")
        return int(m.group(0))
    if kind == "real":
        m = re.match(r"\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text)
        if not m: raise BadValue("Unrecognized Real Format")
        return float(m.group(0))
    if kind == "date":
        for f in ("%a %b %d %H:%M:%S %Z %Y", "%Y-%m-%dT%H:%M:%SZ"):
            try: return datetime.datetime.strptime(text, f)
            except ValueError: pass
        raise Fail("error: unsupported date %r (4.INIX-554 stand-in)" % text)
    if kind == "data": return text.encode()
    raise CmdError("Unrecognized Type: %s" % kind, "stdout", abort=True)


class BadValue(Exception):
    """A value that does not parse: PlistBuddy prints the message on stdout, changes nothing and goes on (exit 0)."""


def kind_of(v):
    for t, k in ((bool, "bool"), (int, "integer"), (float, "real"), (str, "string"), (bytes, "data"), (datetime.datetime, "date"), (dict, "dict"), (list, "array")):
        if isinstance(v, t): return k


class Buddy:
    def __init__(self, path, xml):
        self.path, self.xml, self.dirty, self.failed, self.aborted = path, xml, False, False, False
        try:
            self.root, self.fmt = load(path)
        except FileNotFoundError:
            print("File Doesn't Exist, Will Create: %s" % path)
            self.root, self.fmt = {}, "xml"

    def out(self, s): sys.stdout.write(s + "\n")

    def run(self, line):
        """False to stop (Exit)."""
        try: return self.run1(line)
        except BadValue as e: self.out(str(e)); return True
        except CmdError as e:
            (sys.stderr if e.stream == "stderr" else sys.stdout).write(str(e) + "\n"); self.failed = True
            if e.abort: self.aborted = True; return False
            return True

    def run1(self, line):
        words = line.strip().split(None, 1)
        if not words: return True
        cmd, rest = words[0].lower(), (words[1] if len(words) > 1 else "")
        if cmd == "print": self.print_(rest.split(None, 1)[0] if rest.strip() else "")
        elif cmd == "set":
            p = rest.split(None, 1); self.set_(p[0] if p else "", p[1] if len(p) > 1 else "")
        elif cmd == "add":
            p = rest.split(None, 2)
            if len(p) < 2: raise CmdError("Unrecognized Type: ", "stdout", abort=True)
            self.add(p[0], p[1], p[2] if len(p) > 2 else "")
        elif cmd == "delete": self.delete(rest.split(None, 1)[0] if rest.strip() else "")
        elif cmd == "save": self.save(); self.out("Saving...")
        elif cmd == "exit": return False
        elif cmd == "help": self.out(__doc__)
        elif cmd in ("copy", "merge", "import", "clear", "revert"): raise Fail("error: unsupported command %s (4.INIX-554 stand-in)" % words[0])
        else: raise CmdError("Unrecognized Command", "stdout", abort=True)
        return True

    def missing(self, cmd, entry): raise CmdError('%s: Entry, "%s", Does Not Exist' % (cmd, entry))

    def print_(self, entry):
        try: v = lookup(self.root, split_entry(entry))
        except KeyError: return self.missing("Print", entry)
        if self.xml: sys.stdout.write(plistlib.dumps(v, fmt=plistlib.FMT_XML, sort_keys=True).decode())
        else: self.out(show(v))

    def set_(self, entry, value):
        parts = split_entry(entry)
        try: parent = lookup(self.root, parts[:-1]); cur = step(parent, parts[-1]) if parts else self.root
        except KeyError: return self.missing("Set", entry)
        if isinstance(cur, (dict, list)): raise CmdError("Set: Cannot Perform Set On Containers")
        new = typed(kind_of(cur), value, "Set")
        if isinstance(parent, dict): parent[parts[-1]] = new
        else: parent[int(parts[-1])] = new
        self.dirty = True

    def add(self, entry, kind, value):
        parts = split_entry(entry)
        if not parts: return self.out("Add: Entry Required")
        new = typed(kind, value, "Add")
        parent = self.root
        for i, key in enumerate(parts[:-1]):  # missing dictionaries on the way are created (oracle add-nested-missing)
            if isinstance(parent, dict) and key not in parent: parent[key] = {}
            try: parent = step(parent, key)
            except KeyError: return self.missing("Add", entry)
        k = parts[-1]
        if isinstance(parent, dict):
            if k in parent: raise CmdError('Add: ":%s" Entry Already Exists' % ":".join(parts))
            parent[k] = new
        elif isinstance(parent, list):
            if not re.fullmatch(r"\d+", k) or int(k) > len(parent): return self.missing("Add", entry)
            parent.insert(int(k), new)
        else: return self.missing("Add", entry)
        self.dirty = True

    def delete(self, entry):
        parts = split_entry(entry)
        try: parent = lookup(self.root, parts[:-1]); step(parent, parts[-1])
        except (KeyError, IndexError): return self.missing("Delete", entry)
        if isinstance(parent, dict): del parent[parts[-1]]
        else: del parent[int(parts[-1])]
        self.dirty = True

    def save(self):
        with open(self.path, "wb") as f: f.write(dump(self.root))
        self.dirty = False


def main(argv):
    cmds, xml, files, i = [], False, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "-c":
            if i + 1 >= len(argv): sys.stdout.write(USAGE); return 1
            cmds.append(argv[i + 1]); i += 2; continue
        if a == "-x": xml = True
        elif a == "-h": sys.stdout.write(USAGE + "\n" + __doc__); return 0
        elif a.startswith("-") and len(a) > 1: sys.stdout.write(USAGE); return 1
        else: files.append(a)
        i += 1
    if len(files) != 1: sys.stdout.write(USAGE); return 1
    try:
        b = Buddy(files[0], xml)
        if cmds:
            for c in cmds:  # Exit ends the list, and the changes are still saved (oracle exit-before-save)
                if not b.run(c): break
            if b.dirty and not b.aborted: b.save()
            return 1 if b.failed else 0
        for line in sys.stdin:
            sys.stdout.write("Command: ")
            if not b.run(line): break
        return 1 if b.failed else 0  # interactive: only Save writes (not compared with the Mac)
    except Fail as e:
        sys.stderr.write("PlistBuddy: %s\n" % e); return 1
    except (plistlib.InvalidFileException, ValueError, UnicodeDecodeError) as e:
        sys.stderr.write("Error Reading File: %s (%s)\n" % (files[0], e)); return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
