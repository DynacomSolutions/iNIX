package metaltool

import (
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
)

// LLType is an interned-by-value representation of an LLVM IR type.
// Key() produces a unique canonical string for map lookups.
type LLType struct {
	Kind      string // "void", "float", "half", "meta", "label", "int", "ptr", "vec", "array", "struct", "named", "fn"
	Width     int    // int width, vec/array len, ptr addrspace
	Name      string // named struct
	Packed    bool   // struct packed
	VarArg    bool   // fn vararg
	Elem      *LLType
	Params    []LLType
	keyCached string
}

var (
	llVoid  = LLType{Kind: "void", keyCached: "void"}
	llFloat = LLType{Kind: "float", keyCached: "float"}
	llHalf  = LLType{Kind: "half", keyCached: "half"}
	llMeta  = LLType{Kind: "meta", keyCached: "meta"}
	llLabel = LLType{Kind: "label", keyCached: "label"}
)

func llInt(w int) LLType {
	return LLType{Kind: "int", Width: w, keyCached: fmt.Sprintf("i%d", w)}
}

func llPtr(elem LLType, addrspace int) LLType {
	e := elem
	return LLType{Kind: "ptr", Width: addrspace, Elem: &e, keyCached: fmt.Sprintf("(%s)*%d", e.Key(), addrspace)}
}

func llVec(n int, elem LLType) LLType {
	e := elem
	return LLType{Kind: "vec", Width: n, Elem: &e, keyCached: fmt.Sprintf("<%dx%s>", n, e.Key())}
}

func llArray(n int, elem LLType) LLType {
	e := elem
	return LLType{Kind: "array", Width: n, Elem: &e, keyCached: fmt.Sprintf("[%dx%s]", n, e.Key())}
}

func llStruct(elts []LLType, packed bool) LLType {
	var b strings.Builder
	if packed {
		b.WriteString("<{")
	} else {
		b.WriteByte('{')
	}
	for i, e := range elts {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteString(e.Key())
	}
	if packed {
		b.WriteString("}>")
	} else {
		b.WriteByte('}')
	}
	cp := make([]LLType, len(elts))
	copy(cp, elts)
	return LLType{Kind: "struct", Packed: packed, Params: cp, keyCached: b.String()}
}

func llNamed(name string) LLType {
	return LLType{Kind: "named", Name: name, keyCached: "%" + name}
}

func llFn(ret LLType, params []LLType, vararg bool) LLType {
	r := ret
	var b strings.Builder
	b.WriteString("fn(")
	b.WriteString(r.Key())
	b.WriteByte('|')
	for i, p := range params {
		if i > 0 {
			b.WriteByte(',')
		}
		b.WriteString(p.Key())
	}
	if vararg {
		b.WriteString(",...")
	}
	b.WriteByte(')')
	cp := make([]LLType, len(params))
	copy(cp, params)
	return LLType{Kind: "fn", Elem: &r, Params: cp, VarArg: vararg, keyCached: b.String()}
}

func (t LLType) Key() string {
	if t.keyCached != "" {
		return t.keyCached
	}
	return t.Kind
}

func (t LLType) Equal(o LLType) bool {
	return t.Key() == o.Key()
}

// LLConst represents an LLVM constant value.
type LLConst struct {
	Kind      string // "int", "fp", "null", "undef", "poison", "zero", "vec", "array", "struct", "global", "bitcast"
	Ty        LLType
	IntVal    int64
	FPVal     float64
	FPBits    uint64 // preserved for exact key including -0.0
	StrVal    string // global name or bitcast target name
	SrcTy     LLType // bitcast source type
	Elems     []LLConst
	keyCached string
}

func (c LLConst) Key() string {
	if c.keyCached != "" {
		return c.keyCached
	}
	var b strings.Builder
	b.WriteString(c.Kind)
	b.WriteByte(':')
	b.WriteString(c.Ty.Key())
	b.WriteByte(':')
	switch c.Kind {
	case "int":
		b.WriteString(strconv.FormatInt(c.IntVal, 10))
	case "fp":
		b.WriteString(strconv.FormatUint(math.Float64bits(c.FPVal), 16))
	case "global":
		b.WriteString(c.StrVal)
	case "bitcast":
		b.WriteString(c.SrcTy.Key())
		b.WriteByte(':')
		b.WriteString(c.StrVal)
	case "vec", "array", "struct":
		for i, e := range c.Elems {
			if i > 0 {
				b.WriteByte(',')
			}
			b.WriteString(e.Key())
		}
	}
	return b.String()
}

func (c LLConst) isZeroPositiveFP() bool {
	return c.FPVal == 0.0 && !math.Signbit(c.FPVal)
}

type llGlobal struct {
	name      string
	linkage   string
	vis       string
	unnamed   string
	addrspace int
	extInit   bool
	isConst   bool
	section   string
	align     int
	vty       LLType
	hasInit   bool
	init      LLConst
}

type llFunc struct {
	name    string
	decl    bool
	linkage string
	vis     string
	unnamed string
	section string
	align   int
	ret     LLType
	params  []LLType
	pattrs  [][]string
	hasAttr bool
	attrID  int
	fty     LLType
	alid    int
	blocks  [][]*llInst
	nvalues int
}

type llOp struct {
	kind  string // "local", "global", "const", "bb"
	str   string // local key (%0) or global name
	ty    LLType
	c     LLConst
	bbNum int
}

type llPhiIn struct {
	val   llOp
	bbNum int
}

type llMDAttach struct {
	kind string
	nid  int
}

type llInst struct {
	op         string
	hasTy      bool
	ty         LLType
	hasNum     bool
	num        int
	flags      []string
	tail       bool
	align      int
	pred       string
	inbounds   bool
	srcel      LLType
	allocty    LLType
	ops        []llOp
	phiOps     []llPhiIn
	idx        []int
	callee     string
	hasAttr    bool
	attrID     int
	paramAttrs [][]string
	alid       int
	md         []llMDAttach
}

type llMDOp struct {
	kind string // "md", "str", "val"
	id   int
	str  string
	ty   LLType
	c    LLConst
}

type llMDNode struct {
	distinct bool
	ops      []llMDOp
}

type llNamedMD struct {
	name string
	ids  []int
}

type llModule struct {
	triple         string
	datalayout     string
	sourceFilename string
	namedTypes     map[string]*LLType // nil means opaque
	globals        []*llGlobal
	funcs          []*llFunc
	attrGroups     map[int]string
	md             map[int]llMDNode
	named          []llNamedMD
}

// --- lexer ---
type llTok struct {
	kind string // "str", "local", "glob", "md", "attr", "num", "word", "p", "eof"
	val  string
}

var llTokRE = regexp.MustCompile(`^\s*(?:(?P<str>c?"(?:[^"\\]|\\.)*")|(?P<local>%(?:"[^"]*"|[\w.$-]+))|(?P<glob>@(?:"[^"]*"|[\w.$-]+))|(?P<md>!(?:"(?:[^"\\]|\\.)*"|[\w.-]*))|(?P<attr>#\d+)|(?P<num>-?\d+\.\d+e[-+]\d+|-?0xH[0-9A-Fa-f]+|-?0x[0-9A-Fa-f]+|-?\d+)|(?P<word>[A-Za-z_][\w.]*)|(?P<p>\.\.\.|[(){}\[\]<>,=*:]))`)

func lexLLIR(s string) ([]llTok, error) {
	s = strings.TrimRight(s, " \t\r\n")
	var out []llTok
	pos := 0
	for pos < len(s) {
		idx := llTokRE.FindStringSubmatchIndex(s[pos:])
		if idx == nil || idx[1] == 0 {
			end := pos + 30
			if end > len(s) {
				end = len(s)
			}
			return nil, fmt.Errorf("llir: cannot tokenise at %q", s[pos:end])
		}
		groups := []string{"", "str", "local", "glob", "md", "attr", "num", "word", "p"}
		for g := 1; g < len(groups); g++ {
			if idx[2*g] >= 0 {
				out = append(out, llTok{kind: groups[g], val: s[pos+idx[2*g] : pos+idx[2*g+1]]})
				break
			}
		}
		pos += idx[1]
	}
	return out, nil
}

type llTS struct {
	t []llTok
	i int
}

func (ts *llTS) peek(k int) llTok {
	if ts.i+k < len(ts.t) {
		return ts.t[ts.i+k]
	}
	return llTok{kind: "eof"}
}
func (ts *llTS) val(k int) string  { return ts.peek(k).val }
func (ts *llTS) kind(k int) string { return ts.peek(k).kind }
func (ts *llTS) next() llTok       { tok := ts.peek(0); ts.i++; return tok }
func (ts *llTS) eof() bool         { return ts.i >= len(ts.t) }
func (ts *llTS) accept(v string) bool {
	if ts.val(0) == v {
		ts.i++
		return true
	}
	return false
}
func (ts *llTS) eat(v string) error {
	if ts.val(0) != v {
		return fmt.Errorf("llir: expected %q, found %q at token %d", v, ts.val(0), ts.i)
	}
	ts.i++
	return nil
}

func llUnquote(s string) string {
	if len(s) >= 2 {
		s = s[1 : len(s)-1]
	}
	if !strings.ContainsRune(s, '\\') {
		return s
	}
	u, err := strconv.Unquote(`"` + s + `"`)
	if err != nil {
		return s
	}
	return u
}

func llSName(tok string) string {
	if len(tok) > 0 {
		tok = tok[1:]
	}
	return strings.Trim(tok, `"`)
}

var llParamAttrs = map[string]bool{
	"nocapture": true, "noundef": true, "readonly": true, "writeonly": true,
	"readnone": true, "nonnull": true, "noalias": true, "align": true,
	"dereferenceable": true, "immarg": true, "nest": true,
}

var llLinkages = map[string]bool{
	"internal": true, "private": true, "linkonce_odr": true, "linkonce": true,
	"weak": true, "weak_odr": true, "appending": true, "external": true,
	"common": true, "available_externally": true,
}

var llIntTypeRE = regexp.MustCompile(`^i\d+$`)

func parseLLType(ts *llTS) (LLType, error) {
	tok := ts.next()
	var t LLType
	switch {
	case tok.kind == "word":
		switch tok.val {
		case "void":
			t = llVoid
		case "float":
			t = llFloat
		case "half":
			t = llHalf
		case "metadata":
			t = llMeta
		case "label":
			t = llLabel
		default:
			if llIntTypeRE.MatchString(tok.val) {
				w, _ := strconv.Atoi(tok.val[1:])
				t = llInt(w)
			} else {
				return LLType{}, fmt.Errorf("llir: unknown type %s", tok.val)
			}
		}
	case tok.kind == "local":
		t = llNamed(llSName(tok.val))
	case tok.val == "<":
		if ts.val(0) == "{" {
			if err := ts.eat("{"); err != nil {
				return LLType{}, err
			}
			elts, err := parseLLTypeList(ts, "}")
			if err != nil {
				return LLType{}, err
			}
			if err := ts.eat(">"); err != nil {
				return LLType{}, err
			}
			t = llStruct(elts, true)
		} else {
			n, err := strconv.Atoi(ts.next().val)
			if err != nil {
				return LLType{}, err
			}
			if err := ts.eat("x"); err != nil {
				return LLType{}, err
			}
			e, err := parseLLType(ts)
			if err != nil {
				return LLType{}, err
			}
			if err := ts.eat(">"); err != nil {
				return LLType{}, err
			}
			t = llVec(n, e)
		}
	case tok.val == "[":
		n, err := strconv.Atoi(ts.next().val)
		if err != nil {
			return LLType{}, err
		}
		if err := ts.eat("x"); err != nil {
			return LLType{}, err
		}
		e, err := parseLLType(ts)
		if err != nil {
			return LLType{}, err
		}
		if err := ts.eat("]"); err != nil {
			return LLType{}, err
		}
		t = llArray(n, e)
	case tok.val == "{":
		elts, err := parseLLTypeList(ts, "}")
		if err != nil {
			return LLType{}, err
		}
		t = llStruct(elts, false)
	default:
		return LLType{}, fmt.Errorf("llir: cannot read type at %s %s", tok.kind, tok.val)
	}
	for {
		switch {
		case ts.val(0) == "addrspace" && ts.val(1) == "(":
			ts.i += 2
			a, err := strconv.Atoi(ts.next().val)
			if err != nil {
				return LLType{}, err
			}
			if err := ts.eat(")"); err != nil {
				return LLType{}, err
			}
			if err := ts.eat("*"); err != nil {
				return LLType{}, err
			}
			t = llPtr(t, a)
		case ts.val(0) == "*":
			ts.i++
			t = llPtr(t, 0)
		case ts.val(0) == "(" && ts.kind(0) == "p":
			ts.i++
			var ps []LLType
			va := false
			for ts.val(0) != ")" {
				if ts.val(0) == "..." {
					ts.next()
					va = true
				} else {
					pt, err := parseLLType(ts)
					if err != nil {
						return LLType{}, err
					}
					ps = append(ps, pt)
					for (ts.kind(0) == "word" && llParamAttrs[ts.val(0)]) || ts.kind(0) == "str" {
						ts.next()
					}
				}
				ts.accept(",")
			}
			if err := ts.eat(")"); err != nil {
				return LLType{}, err
			}
			t = llFn(t, ps, va)
		default:
			return t, nil
		}
	}
}

func parseLLTypeList(ts *llTS, closeTok string) ([]LLType, error) {
	var out []LLType
	for ts.val(0) != closeTok {
		if ts.eof() {
			return nil, fmt.Errorf("llir: unterminated type list expecting %q", closeTok)
		}
		t, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		out = append(out, t)
		ts.accept(",")
	}
	if err := ts.eat(closeTok); err != nil {
		return nil, err
	}
	return out, nil
}

func parseLLNumber(s string, ty LLType) (float64, error) {
	if ty.Kind == "float" || ty.Kind == "half" {
		neg := strings.HasPrefix(s, "-")
		s2 := strings.TrimLeft(s, "-")
		var v float64
		if strings.HasPrefix(s2, "0xH") {
			u, err := strconv.ParseUint(s2[3:], 16, 16)
			if err != nil {
				return 0, err
			}
			v = float16ToFloat64(uint16(u))
		} else if strings.HasPrefix(strings.ToLower(s2), "0x") {
			u, err := strconv.ParseUint(s2[2:], 16, 64)
			if err != nil {
				return 0, err
			}
			v = math.Float64frombits(u)
		} else {
			var err error
			v, err = strconv.ParseFloat(s2, 64)
			if err != nil {
				return 0, err
			}
		}
		if neg {
			return -v, nil
		}
		return v, nil
	}
	return 0, fmt.Errorf("llir: expected float type")
}

func float16ToFloat64(h uint16) float64 {
	sign := uint32((h >> 15) & 1)
	exp := uint32((h >> 10) & 0x1f)
	frac := uint32(h & 0x3ff)
	var f32bits uint32
	switch exp {
	case 0:
		if frac == 0 {
			f32bits = sign << 31
		} else {
			e := uint32(127 - 14)
			for (frac & 0x400) == 0 {
				frac <<= 1
				e--
			}
			frac &= 0x3ff
			f32bits = (sign << 31) | (e << 23) | (frac << 13)
		}
	case 31:
		f32bits = (sign << 31) | 0x7f800000 | (frac << 13)
	default:
		f32bits = (sign << 31) | ((exp + 127 - 15) << 23) | (frac << 13)
	}
	return float64(math.Float32frombits(f32bits))
}

func float32ToFloat16(f float32) uint16 {
	bits := math.Float32bits(f)
	sign := uint16((bits >> 16) & 0x8000)
	exp := int((bits>>23)&0xff) - 127 + 15
	frac := bits & 0x7fffff
	if exp <= 0 {
		if exp < -10 {
			return sign
		}
		frac |= 0x800000
		shift := uint(14 - exp)
		return sign | uint16(frac>>shift)
	}
	if exp >= 31 {
		return sign | 0x7c00
	}
	return sign | uint16(exp<<10) | uint16(frac>>13)
}

func parseLLConst(ts *llTS, ty LLType) (LLConst, error) {
	tok := ts.peek(0)
	if tok.kind == "word" && (tok.val == "true" || tok.val == "false") {
		ts.next()
		v := int64(0)
		if tok.val == "true" {
			v = 1
		}
		return LLConst{Kind: "int", Ty: ty, IntVal: v}, nil
	}
	if tok.kind == "word" && (tok.val == "undef" || tok.val == "poison" || tok.val == "zeroinitializer" || tok.val == "null") {
		ts.next()
		kind := tok.val
		if kind == "zeroinitializer" {
			kind = "zero"
		}
		return LLConst{Kind: kind, Ty: ty}, nil
	}
	if tok.kind == "word" && tok.val == "bitcast" && ts.val(1) == "(" {
		ts.next()
		if err := ts.eat("("); err != nil {
			return LLConst{}, err
		}
		sty, err := parseLLType(ts)
		if err != nil {
			return LLConst{}, err
		}
		g := llSName(ts.next().val)
		if err := ts.eat("to"); err != nil {
			return LLConst{}, err
		}
		dty, err := parseLLType(ts)
		if err != nil {
			return LLConst{}, err
		}
		if err := ts.eat(")"); err != nil {
			return LLConst{}, err
		}
		return LLConst{Kind: "bitcast", Ty: dty, SrcTy: sty, StrVal: g}, nil
	}
	if tok.kind == "num" {
		ts.next()
		if ty.Kind == "int" {
			v, err := strconv.ParseInt(tok.val, 10, 64)
			if err != nil {
				return LLConst{}, err
			}
			return LLConst{Kind: "int", Ty: ty, IntVal: v}, nil
		}
		fv, err := parseLLNumber(tok.val, ty)
		if err != nil {
			return LLConst{}, err
		}
		return LLConst{Kind: "fp", Ty: ty, FPVal: fv}, nil
	}
	if tok.kind == "glob" {
		ts.next()
		return LLConst{Kind: "global", Ty: ty, StrVal: llSName(tok.val)}, nil
	}
	if tok.val == "<" && ty.Kind == "vec" {
		ts.i++
		var el []LLConst
		for ts.val(0) != ">" {
			et, err := parseLLType(ts)
			if err != nil {
				return LLConst{}, err
			}
			ec, err := parseLLConst(ts, et)
			if err != nil {
				return LLConst{}, err
			}
			el = append(el, ec)
			ts.accept(",")
		}
		if err := ts.eat(">"); err != nil {
			return LLConst{}, err
		}
		return LLConst{Kind: "vec", Ty: ty, Elems: el}, nil
	}
	if tok.val == "[" && ty.Kind == "array" {
		ts.i++
		var el []LLConst
		for ts.val(0) != "]" {
			et, err := parseLLType(ts)
			if err != nil {
				return LLConst{}, err
			}
			ec, err := parseLLConst(ts, et)
			if err != nil {
				return LLConst{}, err
			}
			el = append(el, ec)
			ts.accept(",")
		}
		if err := ts.eat("]"); err != nil {
			return LLConst{}, err
		}
		return LLConst{Kind: "array", Ty: ty, Elems: el}, nil
	}
	if tok.val == "{" && (ty.Kind == "struct" || ty.Kind == "named") {
		ts.i++
		var el []LLConst
		for ts.val(0) != "}" {
			et, err := parseLLType(ts)
			if err != nil {
				return LLConst{}, err
			}
			ec, err := parseLLConst(ts, et)
			if err != nil {
				return LLConst{}, err
			}
			el = append(el, ec)
			ts.accept(",")
		}
		if err := ts.eat("}"); err != nil {
			return LLConst{}, err
		}
		return LLConst{Kind: "struct", Ty: ty, Elems: el}, nil
	}
	return LLConst{}, fmt.Errorf("llir: cannot read constant of type %s at %s %s", ty.Key(), tok.kind, tok.val)
}

func parseLLMDOperand(ts *llTS) (llMDOp, error) {
	tok := ts.peek(0)
	if tok.kind == "md" && strings.HasPrefix(tok.val, `!"`) {
		ts.next()
		return llMDOp{kind: "str", str: llUnquote(tok.val[1:])}, nil
	}
	if tok.kind == "md" && tok.val == "!{" {
		return llMDOp{}, fmt.Errorf("llir: inline metadata node unsupported")
	}
	if tok.kind == "md" {
		ts.next()
		id, err := strconv.Atoi(tok.val[1:])
		if err != nil {
			return llMDOp{}, err
		}
		return llMDOp{kind: "md", id: id}, nil
	}
	ty, err := parseLLType(ts)
	if err != nil {
		return llMDOp{}, err
	}
	c, err := parseLLConst(ts, ty)
	if err != nil {
		return llMDOp{}, err
	}
	return llMDOp{kind: "val", ty: ty, c: c}, nil
}

var (
	llAttrLineRE  = regexp.MustCompile(`^attributes #(\d+) = \{ (.*) \}$`)
	llLabelRE     = regexp.MustCompile(`^(\d+):`)
	llAssignNumRE = regexp.MustCompile(`^%(\d+) = `)
	llMDNumRE     = regexp.MustCompile(`^!(\d+) = (distinct )?!\{(.*)\}$`)
	llMDNamedRE   = regexp.MustCompile(`^!([A-Za-z_][\w.]*) = !\{(.*)\}$`)
)

func parseLLIR(text string) (*llModule, error) {
	m := &llModule{
		namedTypes: make(map[string]*LLType),
		attrGroups: make(map[int]string),
		md:         make(map[int]llMDNode),
	}
	lines := strings.Split(text, "\n")
	for i := 0; i < len(lines); {
		ln := lines[i]
		i++
		s := strings.TrimSpace(ln)
		if s == "" || strings.HasPrefix(s, ";") {
			continue
		}
		if strings.HasPrefix(s, "source_filename") {
			_, rhs, _ := strings.Cut(s, "=")
			m.sourceFilename = llUnquote(strings.TrimSpace(rhs))
			continue
		}
		if strings.HasPrefix(s, "target datalayout") {
			_, rhs, _ := strings.Cut(s, "=")
			m.datalayout = llUnquote(strings.TrimSpace(rhs))
			continue
		}
		if strings.HasPrefix(s, "target triple") {
			_, rhs, _ := strings.Cut(s, "=")
			m.triple = llUnquote(strings.TrimSpace(rhs))
			continue
		}
		if strings.HasPrefix(s, "attributes #") {
			mm := llAttrLineRE.FindStringSubmatch(s)
			if mm == nil {
				return nil, fmt.Errorf("llir: invalid attribute line %s", s)
			}
			id, _ := strconv.Atoi(mm[1])
			m.attrGroups[id] = mm[2]
			continue
		}
		if strings.HasPrefix(s, "%") && strings.Contains(s, " = type ") {
			name, rest, _ := strings.Cut(s, " = type ")
			name = llSName(name)
			if strings.TrimSpace(rest) == "opaque" {
				m.namedTypes[name] = nil
			} else {
				toks, err := lexLLIR(rest)
				if err != nil {
					return nil, err
				}
				t, err := parseLLType(&llTS{t: toks})
				if err != nil {
					return nil, err
				}
				m.namedTypes[name] = &t
			}
			continue
		}
		if strings.HasPrefix(s, "@") {
			if err := parseLLGlobal(m, s); err != nil {
				return nil, err
			}
			continue
		}
		if strings.HasPrefix(s, "define ") || strings.HasPrefix(s, "declare ") {
			var body []string
			if strings.HasPrefix(s, "define ") {
				for i < len(lines) && !strings.HasPrefix(lines[i], "}") {
					body = append(body, lines[i])
					i++
				}
				i++
			}
			if err := parseLLFunc(m, s, body); err != nil {
				return nil, err
			}
			continue
		}
		if strings.HasPrefix(s, "!") {
			if err := parseLLMDLine(m, s); err != nil {
				return nil, err
			}
			continue
		}
		return nil, fmt.Errorf("llir: cannot read line %q", s)
	}
	return m, nil
}

func parseLLGlobal(m *llModule, s string) error {
	toks, err := lexLLIR(s)
	if err != nil {
		return err
	}
	ts := &llTS{t: toks}
	g := &llGlobal{
		name:    llSName(ts.next().val),
		linkage: "external",
		vis:     "default",
	}
	if err := ts.eat("="); err != nil {
		return err
	}
	for {
		v := ts.val(0)
		switch {
		case llLinkages[v]:
			g.linkage = ts.next().val
		case v == "hidden" || v == "protected":
			g.vis = ts.next().val
		case v == "unnamed_addr" || v == "local_unnamed_addr":
			g.unnamed = ts.next().val
		case v == "addrspace":
			ts.i++
			if err := ts.eat("("); err != nil {
				return err
			}
			g.addrspace, err = strconv.Atoi(ts.next().val)
			if err != nil {
				return err
			}
			if err := ts.eat(")"); err != nil {
				return err
			}
		case v == "externally_initialized":
			ts.next()
			g.extInit = true
		case v == "global" || v == "constant":
			g.isConst = ts.next().val == "constant"
			goto parsedKind
		default:
			return fmt.Errorf("llir: global %s: unexpected %s", g.name, v)
		}
	}
parsedKind:
	g.vty, err = parseLLType(ts)
	if err != nil {
		return err
	}
	if ts.val(0) != "," && !ts.eof() {
		g.init, err = parseLLConst(ts, g.vty)
		if err != nil {
			return err
		}
		g.hasInit = true
	}
	for ts.accept(",") {
		w := ts.next().val
		switch w {
		case "section":
			g.section = llUnquote(ts.next().val)
		case "align":
			g.align, err = strconv.Atoi(ts.next().val)
			if err != nil {
				return err
			}
		default:
			return fmt.Errorf("llir: global %s: unknown attr %s", g.name, w)
		}
	}
	m.globals = append(m.globals, g)
	return nil
}

func parseLLFunc(m *llModule, s string, body []string) error {
	toks, err := lexLLIR(s)
	if err != nil {
		return err
	}
	ts := &llTS{t: toks}
	decl := ts.next().val == "declare"
	f := &llFunc{
		decl:    decl,
		linkage: "external",
		vis:     "default",
	}
	for llLinkages[ts.val(0)] || ts.val(0) == "hidden" || ts.val(0) == "protected" || ts.val(0) == "fastcc" {
		w := ts.next().val
		if llLinkages[w] {
			f.linkage = w
		} else if w == "hidden" || w == "protected" {
			f.vis = w
		}
	}
	f.ret, err = parseLLType(ts)
	if err != nil {
		return err
	}
	f.name = llSName(ts.next().val)
	if err := ts.eat("("); err != nil {
		return err
	}
	var names []string
	for ts.val(0) != ")" {
		if ts.val(0) == "..." {
			ts.next()
			continue
		}
		t, err := parseLLType(ts)
		if err != nil {
			return err
		}
		var at []string
		for ts.kind(0) == "word" || ts.kind(0) == "str" {
			w := ts.next().val
			switch w {
			case "align":
				at = append(at, "align "+ts.next().val)
			case "dereferenceable":
				if err := ts.eat("("); err != nil {
					return err
				}
				at = append(at, "dereferenceable("+ts.next().val+")")
				if err := ts.eat(")"); err != nil {
					return err
				}
			default:
				at = append(at, w)
			}
		}
		nm := ""
		if ts.kind(0) == "local" {
			nm = ts.next().val
		}
		f.params = append(f.params, t)
		f.pattrs = append(f.pattrs, at)
		names = append(names, nm)
		ts.accept(",")
	}
	if err := ts.eat(")"); err != nil {
		return err
	}
	for ts.val(0) == "local_unnamed_addr" || ts.val(0) == "unnamed_addr" {
		f.unnamed = ts.next().val
	}
	if ts.kind(0) == "attr" {
		f.hasAttr = true
		f.attrID, _ = strconv.Atoi(ts.next().val[1:])
	}
	if ts.val(0) == "section" {
		ts.next()
		f.section = llUnquote(ts.next().val)
	}
	f.fty = llFn(f.ret, f.params, false)
	if !decl {
		if err := parseLLFuncBody(m, f, body, names); err != nil {
			return err
		}
	}
	m.funcs = append(m.funcs, f)
	return nil
}

func parseLLFuncBody(m *llModule, f *llFunc, body []string, argNames []string) error {
	localTy := make(map[string]LLType, len(f.params))
	for i, t := range f.params {
		key := argNames[i]
		if key == "" {
			key = fmt.Sprintf("%%%d", i)
		}
		localTy[key] = t
	}
	type rawBB struct {
		insts []string
		num   int
	}
	blocks := []rawBB{{num: len(f.params)}}
	for _, ln := range body {
		s := strings.TrimSpace(ln)
		if s == "" {
			continue
		}
		if llLabelRE.MatchString(s) {
			blocks = append(blocks, rawBB{})
			continue
		}
		blocks[len(blocks)-1].insts = append(blocks[len(blocks)-1].insts, s)
	}
	num := len(f.params)
	for bi := range blocks {
		blocks[bi].num = num
		num++
		for _, s := range blocks[bi].insts {
			if mm := llAssignNumRE.FindStringSubmatch(s); mm != nil {
				got, _ := strconv.Atoi(mm[1])
				if got != num {
					return fmt.Errorf("llir: value numbering %q expected %%%d", s, num)
				}
				num++
			}
		}
	}
	f.blocks = make([][]*llInst, len(blocks))
	num = len(f.params)
	for bi, bb := range blocks {
		num++
		out := make([]*llInst, 0, len(bb.insts))
		for _, s := range bb.insts {
			ins, err := parseLLInst(m, s, localTy)
			if err != nil {
				return err
			}
			if ins.hasNum {
				localTy[fmt.Sprintf("%%%d", ins.num)] = ins.ty
				num++
			}
			out = append(out, ins)
		}
		f.blocks[bi] = out
	}
	f.nvalues = num
	return nil
}

func parseLLVal(ts *llTS, ty LLType, localTy map[string]LLType) (llOp, error) {
	tok := ts.peek(0)
	if tok.kind == "local" {
		ts.next()
		vty := ty
		if t, ok := localTy[tok.val]; ok {
			vty = t
		}
		return llOp{kind: "local", str: tok.val, ty: vty}, nil
	}
	if tok.kind == "glob" {
		ts.next()
		return llOp{kind: "global", str: llSName(tok.val), ty: ty}, nil
	}
	c, err := parseLLConst(ts, ty)
	if err != nil {
		return llOp{}, err
	}
	return llOp{kind: "const", ty: c.Ty, c: c}, nil
}

var llInstFlags = map[string]bool{
	"fast": true, "nnan": true, "ninf": true, "nsz": true, "arcp": true,
	"contract": true, "afn": true, "reassoc": true, "nsw": true, "nuw": true,
	"exact": true, "inbounds": true,
}

func parseLLInst(m *llModule, s string, localTy map[string]LLType) (*llInst, error) {
	toks, err := lexLLIR(s)
	if err != nil {
		return nil, err
	}
	ts := &llTS{t: toks}
	ins := &llInst{}
	if ts.kind(0) == "local" && ts.val(1) == "=" {
		ins.hasNum = true
		ins.num, _ = strconv.Atoi(ts.next().val[1:])
		if err := ts.eat("="); err != nil {
			return nil, err
		}
	}
	if ts.val(0) == "tail" {
		ts.next()
		ins.tail = true
	}
	ins.op = ts.next().val
	for llInstFlags[ts.val(0)] {
		ins.flags = append(ins.flags, ts.next().val)
	}
	v := func(ty LLType) (llOp, error) { return parseLLVal(ts, ty, localTy) }
	mdAttach := func() error {
		for ts.accept(",") {
			if ts.val(0) == "align" {
				ts.next()
				ins.align, err = strconv.Atoi(ts.next().val)
				if err != nil {
					return err
				}
				continue
			}
			if ts.kind(0) == "md" && strings.HasPrefix(ts.val(0), "!") && ts.val(1) != "" {
				kind := ts.next().val[1:]
				ref := ts.next().val
				nid, err := strconv.Atoi(ref[1:])
				if err != nil {
					return err
				}
				ins.md = append(ins.md, llMDAttach{kind: kind, nid: nid})
			} else {
				return fmt.Errorf("llir: trailing %v in %s", ts.peek(0), s)
			}
		}
		return nil
	}
	switch ins.op {
	case "fadd", "fsub", "fmul", "fdiv", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr", "frem", "urem", "srem":
		ty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(ty)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		b, err := v(ty)
		if err != nil {
			return nil, err
		}
		ins.ty, ins.hasTy = ty, true
		ins.ops = []llOp{a, b}
	case "zext", "sext", "trunc", "bitcast", "fpext", "fptrunc", "sitofp", "uitofp", "fptosi", "fptoui", "ptrtoint", "inttoptr":
		sty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(sty)
		if err != nil {
			return nil, err
		}
		if err := ts.eat("to"); err != nil {
			return nil, err
		}
		dty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		ins.ty, ins.hasTy = dty, true
		ins.ops = []llOp{a}
	case "icmp", "fcmp":
		ins.pred = ts.next().val
		ty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(ty)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		b, err := v(ty)
		if err != nil {
			return nil, err
		}
		ins.ops = []llOp{a, b}
		if ty.Kind == "vec" {
			ins.ty = llVec(ty.Width, llInt(1))
		} else {
			ins.ty = llInt(1)
		}
		ins.hasTy = true
	case "select":
		cty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		c, err := v(cty)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		ty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(ty)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		ty2, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(ty2)
		if err != nil {
			return nil, err
		}
		ins.ty, ins.hasTy = ty, true
		ins.ops = []llOp{c, a, b}
	case "getelementptr":
		ins.inbounds = hasStr(ins.flags, "inbounds")
		ins.srcel, err = parseLLType(ts)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		var ops []llOp
		for {
			ty, err := parseLLType(ts)
			if err != nil {
				return nil, err
			}
			op, err := v(ty)
			if err != nil {
				return nil, err
			}
			op.ty = ty
			ops = append(ops, op)
			if ts.val(0) != "," {
				break
			}
			ts.next()
			if ts.kind(0) == "md" || ts.val(0) == "align" {
				ts.i--
				break
			}
		}
		ins.ops = ops
		ptrTy := ops[0].ty
		t := ins.srcel
		for _, idx := range ops[2:] {
			if t.Kind == "named" {
				if nt := m.namedTypes[t.Name]; nt != nil {
					t = *nt
				}
			}
			if t.Kind == "array" || t.Kind == "vec" {
				t = *t.Elem
			} else if t.Kind == "struct" {
				fi := 0
				if idx.kind == "const" {
					fi = int(idx.c.IntVal)
				}
				t = t.Params[fi]
			} else {
				return nil, fmt.Errorf("llir: gep into %s", t.Key())
			}
		}
		ins.ty = llPtr(t, ptrTy.Width)
		ins.hasTy = true
	case "load":
		ty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		pty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(pty)
		if err != nil {
			return nil, err
		}
		a.ty = pty
		ins.ty, ins.hasTy = ty, true
		ins.ops = []llOp{a}
	case "store":
		vty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(vty)
		if err != nil {
			return nil, err
		}
		a.ty = vty
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		pty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(pty)
		if err != nil {
			return nil, err
		}
		b.ty = pty
		ins.ops = []llOp{a, b}
	case "alloca":
		ins.allocty, err = parseLLType(ts)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		if ts.val(0) == "align" {
			ts.next()
			ins.align, err = strconv.Atoi(ts.next().val)
			if err != nil {
				return nil, err
			}
		}
		ins.ty = llPtr(ins.allocty, 0)
		ins.hasTy = true
	case "ret":
		if ts.val(0) == "void" {
			ts.next()
		} else {
			ty, err := parseLLType(ts)
			if err != nil {
				return nil, err
			}
			a, err := v(ty)
			if err != nil {
				return nil, err
			}
			a.ty = ty
			ins.ops = []llOp{a}
		}
	case "br":
		if ts.val(0) == "label" {
			ts.next()
			bb, _ := strconv.Atoi(ts.next().val[1:])
			ins.ops = []llOp{{kind: "bb", bbNum: bb}}
		} else {
			ts.next() // i1
			c, err := v(llInt(1))
			if err != nil {
				return nil, err
			}
			if err := ts.eat(","); err != nil {
				return nil, err
			}
			if err := ts.eat("label"); err != nil {
				return nil, err
			}
			t1, _ := strconv.Atoi(ts.next().val[1:])
			if err := ts.eat(","); err != nil {
				return nil, err
			}
			if err := ts.eat("label"); err != nil {
				return nil, err
			}
			t2, _ := strconv.Atoi(ts.next().val[1:])
			ins.ops = []llOp{c, {kind: "bb", bbNum: t1}, {kind: "bb", bbNum: t2}}
		}
	case "phi":
		ty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		ins.ty, ins.hasTy = ty, true
		for {
			if err := ts.eat("["); err != nil {
				return nil, err
			}
			a, err := v(ty)
			if err != nil {
				return nil, err
			}
			if err := ts.eat(","); err != nil {
				return nil, err
			}
			bb, _ := strconv.Atoi(ts.next().val[1:])
			if err := ts.eat("]"); err != nil {
				return nil, err
			}
			ins.phiOps = append(ins.phiOps, llPhiIn{val: a, bbNum: bb})
			if !ts.accept(",") {
				break
			}
		}
	case "shufflevector":
		t1, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(t1)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		t2, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(t2)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		mty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		mk, err := v(mty)
		if err != nil {
			return nil, err
		}
		ins.ops = []llOp{a, b, mk}
		ins.ty = llVec(mty.Width, *t1.Elem)
		ins.hasTy = true
	case "insertelement":
		t1, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(t1)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		t2, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(t2)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		t3, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		c, err := v(t3)
		if err != nil {
			return nil, err
		}
		ins.ops = []llOp{a, b, c}
		ins.ty, ins.hasTy = t1, true
	case "extractelement":
		t1, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(t1)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		t2, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(t2)
		if err != nil {
			return nil, err
		}
		ins.ops = []llOp{a, b}
		ins.ty, ins.hasTy = *t1.Elem, true
	case "extractvalue":
		t1, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(t1)
		if err != nil {
			return nil, err
		}
		var idxs []int
		for ts.accept(",") {
			ix, _ := strconv.Atoi(ts.next().val)
			idxs = append(idxs, ix)
		}
		t := t1
		for _, ix := range idxs {
			if t.Kind == "named" {
				if nt := m.namedTypes[t.Name]; nt != nil {
					t = *nt
				}
			}
			if t.Kind == "struct" {
				t = t.Params[ix]
			} else {
				t = *t.Elem
			}
		}
		ins.ops = []llOp{a}
		ins.idx = idxs
		ins.ty, ins.hasTy = t, true
		return ins, nil
	case "insertvalue":
		t1, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		a, err := v(t1)
		if err != nil {
			return nil, err
		}
		if err := ts.eat(","); err != nil {
			return nil, err
		}
		t2, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		b, err := v(t2)
		if err != nil {
			return nil, err
		}
		var idxs []int
		for ts.accept(",") {
			ix, _ := strconv.Atoi(ts.next().val)
			idxs = append(idxs, ix)
		}
		ins.ops = []llOp{a, b}
		ins.idx = idxs
		ins.ty, ins.hasTy = t1, true
		return ins, nil
	case "call":
		rty, err := parseLLType(ts)
		if err != nil {
			return nil, err
		}
		callee := ts.next()
		if callee.kind != "glob" {
			return nil, fmt.Errorf("llir: indirect call")
		}
		if err := ts.eat("("); err != nil {
			return nil, err
		}
		var args []llOp
		var pat [][]string
		for ts.val(0) != ")" {
			aty, err := parseLLType(ts)
			if err != nil {
				return nil, err
			}
			var at []string
			for ts.kind(0) == "word" && llParamAttrs[ts.val(0)] {
				w := ts.next().val
				if w == "align" {
					at = append(at, "align "+ts.next().val)
				} else {
					at = append(at, w)
				}
			}
			arg, err := v(aty)
			if err != nil {
				return nil, err
			}
			arg.ty = aty
			pat = append(pat, at)
			args = append(args, arg)
			ts.accept(",")
		}
		if err := ts.eat(")"); err != nil {
			return nil, err
		}
		ins.callee = llSName(callee.val)
		ins.ops = args
		if rty.Kind != "void" {
			ins.ty, ins.hasTy = rty, true
		} else {
			ins.hasNum = false
		}
		if ts.kind(0) == "attr" {
			ins.hasAttr = true
			ins.attrID, _ = strconv.Atoi(ts.next().val[1:])
		}
		ins.paramAttrs = pat
	default:
		return nil, fmt.Errorf("llir: unsupported instruction %s", ins.op)
	}
	if err := mdAttach(); err != nil {
		return nil, err
	}
	return ins, nil
}

func parseLLMDLine(m *llModule, s string) error {
	if mm := llMDNumRE.FindStringSubmatch(s); mm != nil {
		id, _ := strconv.Atoi(mm[1])
		toks, err := lexLLIR(mm[3])
		if err != nil {
			return err
		}
		ts := &llTS{t: toks}
		var ops []llMDOp
		for !ts.eof() {
			op, err := parseLLMDOperand(ts)
			if err != nil {
				return err
			}
			ops = append(ops, op)
			ts.accept(",")
		}
		m.md[id] = llMDNode{distinct: mm[2] != "", ops: ops}
		return nil
	}
	if mm := llMDNamedRE.FindStringSubmatch(s); mm != nil {
		var ids []int
		if strings.TrimSpace(mm[2]) != "" {
			for _, part := range strings.Split(mm[2], ",") {
				p := strings.TrimSpace(part)
				if p == "" {
					continue
				}
				id, err := strconv.Atoi(p[1:])
				if err != nil {
					return err
				}
				ids = append(ids, id)
			}
		}
		m.named = append(m.named, llNamedMD{name: mm[1], ids: ids})
		return nil
	}
	return fmt.Errorf("llir: invalid metadata line %q", s)
}
