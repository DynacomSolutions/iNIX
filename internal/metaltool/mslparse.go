package metaltool

import (
	"fmt"
	"regexp"
	"strings"
)

type mslTok struct {
	kind string // "num", "id", "op", "eof"
	val  string
}

// MSLType represents a parsed MSL type with qualifiers, base name, and optional template args.
type MSLType struct {
	Quals []string
	Base  string
	Targs []string // nil if no template args
}

// MSLAttr represents a parsed MSL [[name(args...)]] attribute.
type MSLAttr struct {
	Name string
	Args []string
}

// MSLField represents a field in an MSL struct.
type MSLField struct {
	Type  MSLType
	Name  string
	Attrs []MSLAttr
}

// MSLConst represents a top-level function constant declaration.
type MSLConst struct {
	Type  MSLType
	Name  string
	Attrs []MSLAttr
}

// MSLParam represents a function parameter.
type MSLParam struct {
	Type  MSLType
	Name  string
	Attrs []MSLAttr
}

// MSLFunc represents a parsed MSL entry function.
type MSLFunc struct {
	Kind   string
	Ret    MSLType
	Name   string
	Params []MSLParam
	Body   []MSLNode
}

// MSLModule is the AST returned by ParseMSL.
type MSLModule struct {
	Funcs   []MSLFunc
	Consts  []MSLConst
	Structs map[string][]MSLField
	Usings  map[string]MSLType
}

// MSLNode represents an expression or statement AST node.
// Kind matches the tuple tags in scripts/appletools/mslparse.py.
type MSLNode struct {
	Kind     string
	Text     string   // num, id, op (for assign/bin/un)
	Type     MSLType  // decl
	Name     string   // decl, mem
	ArrayLen *MSLNode // decl
	Init     *MSLNode // decl, for
	Cond     *MSLNode // if, for, sel
	Step     *MSLNode // for
	LHS      *MSLNode // bin, assign, idx, mem, call (callee)
	RHS      *MSLNode // bin, assign, idx, un (operand), return, expr, sel (b)
	Then     []MSLNode
	Else     []MSLNode
	Body     []MSLNode
	Args     []MSLNode // call, brace
	SelA     *MSLNode  // sel
}

func nodesEqual(a, b *MSLNode) bool {
	if a == nil && b == nil {
		return true
	}
	if a == nil || b == nil {
		return false
	}
	if a.Kind != b.Kind || a.Text != b.Text || a.Name != b.Name {
		return false
	}
	if !nodesEqual(a.ArrayLen, b.ArrayLen) || !nodesEqual(a.Init, b.Init) || !nodesEqual(a.Cond, b.Cond) || !nodesEqual(a.Step, b.Step) ||
		!nodesEqual(a.LHS, b.LHS) || !nodesEqual(a.RHS, b.RHS) || !nodesEqual(a.SelA, b.SelA) {
		return false
	}
	if !nodeSlicesEqual(a.Then, b.Then) || !nodeSlicesEqual(a.Else, b.Else) || !nodeSlicesEqual(a.Body, b.Body) || !nodeSlicesEqual(a.Args, b.Args) {
		return false
	}
	return mslTypeEqual(a.Type, b.Type)
}

func nodeSlicesEqual(a, b []MSLNode) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if !nodesEqual(&a[i], &b[i]) {
			return false
		}
	}
	return true
}

func mslTypeEqual(a, b MSLType) bool {
	if a.Base != b.Base || len(a.Quals) != len(b.Quals) || (a.Targs == nil) != (b.Targs == nil) || len(a.Targs) != len(b.Targs) {
		return false
	}
	for i := range a.Quals {
		if a.Quals[i] != b.Quals[i] {
			return false
		}
	}
	for i := range a.Targs {
		if a.Targs[i] != b.Targs[i] {
			return false
		}
	}
	return true
}

var (
	mslTokRE  = regexp.MustCompile(`(?s)^(?:\s+|//[^\n]*|/\*.*?\*/|(?P<num>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?[fFuUhH]?)|(?P<id>[A-Za-z_]\w*)|(?P<op>\[\[|\]\]|::|<<=|>>=|<<|>>|[-+*/&|^]=|==|!=|<=|>=|&&|\|\||[-+*/%&|^~!<>=?:;,.(){}\[\]#]))`)
	mslInclRE = regexp.MustCompile(`^\s*#\s*include\s*<metal_stdlib>\s*$`)
)

func lexMSL(src string) ([]mslTok, error) {
	var out []mslTok
	pos := 0
	for pos < len(src) {
		idx := mslTokRE.FindStringSubmatchIndex(src[pos:])
		if idx == nil {
			end := pos + 20
			if end > len(src) {
				end = len(src)
			}
			return nil, fmt.Errorf("cannot read the source at offset %d: %q", pos, src[pos:end])
		}
		fullEnd := pos + idx[1]
		numStart, numEnd := idx[2], idx[3]
		idStart, idEnd := idx[4], idx[5]
		opStart, opEnd := idx[6], idx[7]
		switch {
		case numStart >= 0:
			out = append(out, mslTok{kind: "num", val: src[pos+numStart : pos+numEnd]})
		case idStart >= 0:
			out = append(out, mslTok{kind: "id", val: src[pos+idStart : pos+idEnd]})
		case opStart >= 0:
			out = append(out, mslTok{kind: "op", val: src[pos+opStart : pos+opEnd]})
		}
		pos = fullEnd
	}
	return out, nil
}

var (
	mslQual = map[string]bool{
		"device": true, "constant": true, "threadgroup": true, "thread": true,
		"const": true, "static": true, "inline": true, "object_data": true,
	}
	mslBinPrec = [][]string{
		{"||"},
		{"&&"},
		{"|"},
		{"^"},
		{"&"},
		{"==", "!="},
		{"<", ">", "<=", ">="},
		{"<<", ">>"},
		{"+", "-"},
		{"*", "/", "%"},
	}
	mslAssignOps = map[string]bool{
		"=": true, "+=": true, "-=": true, "*=": true, "/=": true,
		"%=": true, "&=": true, "|=": true, "^=": true, "<<=": true, ">>=": true,
	}
	mslTypeWords = map[string]bool{
		"float": true, "half": true, "int": true, "uint": true, "short": true, "ushort": true,
		"char": true, "uchar": true, "bool": true, "void": true, "long": true, "ulong": true,
		"float2": true, "float3": true, "float4": true,
		"half2": true, "half3": true, "half4": true,
		"int2": true, "int3": true, "int4": true,
		"uint2": true, "uint3": true, "uint4": true,
		"sampler": true, "size_t": true, "mesh_grid_properties": true,
	}
)

const maxMSLParseDepth = 256

type mslParser struct {
	t       []mslTok
	i       int
	depth   int
	structs map[string][]MSLField
	usings  map[string]MSLType
}

func (p *mslParser) enterDepth() error {
	p.depth++
	if p.depth > maxMSLParseDepth {
		return fmt.Errorf("expression nesting depth exceeds limit (%d)", maxMSLParseDepth)
	}
	return nil
}

func (p *mslParser) leaveDepth() {
	p.depth--
}

func newMSLParser(src string) (*mslParser, error) {
	lines := strings.Split(src, "\n")
	kept := make([]string, 0, len(lines))
	for _, l := range lines {
		trimmed := strings.TrimSpace(l)
		if strings.HasPrefix(trimmed, "#") {
			if !mslInclRE.MatchString(l) {
				return nil, fmt.Errorf("preprocessor line %q is not supported", trimmed)
			}
			continue
		}
		kept = append(kept, l)
	}
	toks, err := lexMSL(strings.Join(kept, "\n"))
	if err != nil {
		return nil, err
	}
	return &mslParser{
		t:       toks,
		structs: make(map[string][]MSLField),
		usings:  make(map[string]MSLType),
	}, nil
}

func (p *mslParser) peek(k int) mslTok {
	if p.i+k < len(p.t) {
		return p.t[p.i+k]
	}
	return mslTok{kind: "eof"}
}

func (p *mslParser) val(k int) string {
	return p.peek(k).val
}

func (p *mslParser) eat(v, kind string) (string, error) {
	tok := p.peek(0)
	if (v != "" && tok.val != v) || (kind != "" && tok.kind != kind) {
		want := v
		if want == "" {
			want = kind
		}
		return "", fmt.Errorf("expected %q, found %q (token %d)", want, tok.val, p.i)
	}
	p.i++
	return tok.val, nil
}

func (p *mslParser) accept(v string) bool {
	if p.val(0) == v {
		p.i++
		return true
	}
	return false
}

func (p *mslParser) attrs() ([]MSLAttr, error) {
	var out []MSLAttr
	for p.val(0) == "[[" {
		if _, err := p.eat("[[", ""); err != nil {
			return nil, err
		}
		for {
			name, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			if p.accept("::") {
				sub, err := p.eat("", "id")
				if err != nil {
					return nil, err
				}
				name += "::" + sub
			}
			var args []string
			if p.accept("(") {
				for p.val(0) != ")" && p.peek(0).kind != "eof" {
					a, err := p.eat("", "")
					if err != nil {
						return nil, err
					}
					args = append(args, a)
					p.accept(",")
				}
				if _, err := p.eat(")", ""); err != nil {
					return nil, err
				}
			}
			out = append(out, MSLAttr{Name: name, Args: args})
			if !p.accept(",") {
				break
			}
		}
		if _, err := p.eat("]]", ""); err != nil {
			return nil, err
		}
	}
	return out, nil
}

func (p *mslParser) parseType() (MSLType, error) {
	var quals []string
	for mslQual[p.val(0)] {
		q, _ := p.eat("", "")
		quals = append(quals, q)
	}
	base, err := p.eat("", "id")
	if err != nil {
		return MSLType{}, err
	}
	for p.val(0) == "::" {
		p.i++
		sub, err := p.eat("", "id")
		if err != nil {
			return MSLType{}, err
		}
		base += "::" + sub
	}
	var targs []string
	if p.val(0) == "<" {
		p.i++
		targs = []string{}
		var cur strings.Builder
		depth := 0
		for {
			v, err := p.eat("", "")
			if err != nil {
				return MSLType{}, err
			}
			if v == "" {
				return MSLType{}, fmt.Errorf("unterminated template argument list")
			}
			if v == "<" {
				depth++
			}
			if v == ">" && depth == 0 {
				break
			}
			if v == ">" {
				depth--
			}
			if v == "," && depth == 0 {
				targs = append(targs, strings.TrimSpace(cur.String()))
				cur.Reset()
				continue
			}
			cur.WriteString(v)
			if v == "," {
				cur.WriteByte(' ')
			}
		}
		targs = append(targs, strings.TrimSpace(cur.String()))
	}
	for mslQual[p.val(0)] {
		q, _ := p.eat("", "")
		quals = append(quals, q)
	}
	return MSLType{Quals: quals, Base: base, Targs: targs}, nil
}

func (p *mslParser) isDecl() bool {
	v := p.val(0)
	if mslQual[v] {
		return true
	}
	if p.peek(0).kind != "id" {
		return false
	}
	_, inStruct := p.structs[v]
	_, inUsing := p.usings[v]
	if mslTypeWords[v] || inStruct || inUsing {
		return p.peek(1).kind == "id" || p.val(1) == "*" || p.val(1) == "&"
	}
	return false
}

func (p *mslParser) expr(prec int) (*MSLNode, error) {
	if prec == len(mslBinPrec) {
		return p.unary()
	}
	left, err := p.expr(prec + 1)
	if err != nil {
		return nil, err
	}
	ops := mslBinPrec[prec]
	for p.peek(0).kind == "op" {
		found := false
		for _, o := range ops {
			if p.val(0) == o {
				found = true
				break
			}
		}
		if !found {
			break
		}
		op, _ := p.eat("", "")
		right, err := p.expr(prec + 1)
		if err != nil {
			return nil, err
		}
		left = &MSLNode{Kind: "bin", Text: op, LHS: left, RHS: right}
	}
	return left, nil
}

func (p *mslParser) topExpr() (*MSLNode, error) {
	c, err := p.expr(0)
	if err != nil {
		return nil, err
	}
	if p.accept("?") {
		if err := p.enterDepth(); err != nil {
			return nil, err
		}
		defer p.leaveDepth()
		a, err := p.topExpr()
		if err != nil {
			return nil, err
		}
		if _, err := p.eat(":", ""); err != nil {
			return nil, err
		}
		b, err := p.topExpr()
		if err != nil {
			return nil, err
		}
		return &MSLNode{Kind: "sel", Cond: c, SelA: a, RHS: b}, nil
	}
	return c, nil
}

func (p *mslParser) unary() (*MSLNode, error) {
	v := p.val(0)
	if v == "-" || v == "!" || v == "~" || v == "+" {
		if err := p.enterDepth(); err != nil {
			return nil, err
		}
		defer p.leaveDepth()
		op, _ := p.eat("", "")
		e, err := p.unary()
		if err != nil {
			return nil, err
		}
		return &MSLNode{Kind: "un", Text: op, RHS: e}, nil
	}
	e, err := p.primary()
	if err != nil {
		return nil, err
	}
	for {
		switch p.val(0) {
		case "[":
			if err := p.enterDepth(); err != nil {
				return nil, err
			}
			p.i++
			idx, err := p.topExpr()
			p.leaveDepth()
			if err != nil {
				return nil, err
			}
			if _, err := p.eat("]", ""); err != nil {
				return nil, err
			}
			e = &MSLNode{Kind: "idx", LHS: e, RHS: idx}
		case ".":
			p.i++
			mem, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			e = &MSLNode{Kind: "mem", LHS: e, Name: mem}
		case "(":
			if err := p.enterDepth(); err != nil {
				return nil, err
			}
			p.i++
			var args []MSLNode
			for p.val(0) != ")" && p.peek(0).kind != "eof" {
				a, err := p.topExpr()
				if err != nil {
					p.leaveDepth()
					return nil, err
				}
				args = append(args, *a)
				p.accept(",")
			}
			p.leaveDepth()
			if _, err := p.eat(")", ""); err != nil {
				return nil, err
			}
			e = &MSLNode{Kind: "call", LHS: e, Args: args}
		default:
			return e, nil
		}
	}
}

func (p *mslParser) primary() (*MSLNode, error) {
	tok := p.peek(0)
	if tok.kind == "num" {
		p.i++
		return &MSLNode{Kind: "num", Text: tok.val}, nil
	}
	if tok.val == "(" {
		if err := p.enterDepth(); err != nil {
			return nil, err
		}
		defer p.leaveDepth()
		p.i++
		e, err := p.topExpr()
		if err != nil {
			return nil, err
		}
		if _, err := p.eat(")", ""); err != nil {
			return nil, err
		}
		return e, nil
	}
	if tok.val == "{" {
		if err := p.enterDepth(); err != nil {
			return nil, err
		}
		defer p.leaveDepth()
		p.i++
		var items []MSLNode
		for p.val(0) != "}" && p.peek(0).kind != "eof" {
			it, err := p.topExpr()
			if err != nil {
				return nil, err
			}
			items = append(items, *it)
			p.accept(",")
		}
		if _, err := p.eat("}", ""); err != nil {
			return nil, err
		}
		return &MSLNode{Kind: "brace", Args: items}, nil
	}
	if tok.kind == "id" {
		p.i++
		name := tok.val
		for p.val(0) == "::" {
			p.i++
			sub, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			name += "::" + sub
		}
		if p.val(0) == "<" && name == "texture2d" {
			return nil, fmt.Errorf("templated expression")
		}
		return &MSLNode{Kind: "id", Text: name}, nil
	}
	return nil, fmt.Errorf("unexpected %q in an expression (token %d)", tok.val, p.i)
}

func (p *mslParser) block() ([]MSLNode, error) {
	if _, err := p.eat("{", ""); err != nil {
		return nil, err
	}
	var out []MSLNode
	for p.val(0) != "}" {
		if p.peek(0).kind == "eof" {
			return nil, fmt.Errorf("expected '}', found eof")
		}
		s, err := p.stmt()
		if err != nil {
			return nil, err
		}
		out = append(out, s)
	}
	if _, err := p.eat("}", ""); err != nil {
		return nil, err
	}
	return out, nil
}

func (p *mslParser) body() ([]MSLNode, error) {
	if p.val(0) == "{" {
		return p.block()
	}
	s, err := p.stmt()
	if err != nil {
		return nil, err
	}
	return []MSLNode{s}, nil
}

func (p *mslParser) stmt() (MSLNode, error) {
	if err := p.enterDepth(); err != nil {
		return MSLNode{}, err
	}
	defer p.leaveDepth()
	switch p.val(0) {
	case "return":
		p.i++
		var e *MSLNode
		if p.val(0) != ";" {
			var err error
			e, err = p.topExpr()
			if err != nil {
				return MSLNode{}, err
			}
		}
		if _, err := p.eat(";", ""); err != nil {
			return MSLNode{}, err
		}
		return MSLNode{Kind: "return", RHS: e}, nil
	case "if":
		p.i++
		if _, err := p.eat("(", ""); err != nil {
			return MSLNode{}, err
		}
		c, err := p.topExpr()
		if err != nil {
			return MSLNode{}, err
		}
		if _, err := p.eat(")", ""); err != nil {
			return MSLNode{}, err
		}
		a, err := p.body()
		if err != nil {
			return MSLNode{}, err
		}
		var b []MSLNode
		if p.val(0) == "else" {
			p.i++
			b, err = p.body()
			if err != nil {
				return MSLNode{}, err
			}
		}
		return MSLNode{Kind: "if", Cond: c, Then: a, Else: b}, nil
	case "for":
		p.i++
		if _, err := p.eat("(", ""); err != nil {
			return MSLNode{}, err
		}
		init, err := p.simple()
		if err != nil {
			return MSLNode{}, err
		}
		if _, err := p.eat(";", ""); err != nil {
			return MSLNode{}, err
		}
		cond, err := p.topExpr()
		if err != nil {
			return MSLNode{}, err
		}
		if _, err := p.eat(";", ""); err != nil {
			return MSLNode{}, err
		}
		step, err := p.simple()
		if err != nil {
			return MSLNode{}, err
		}
		if _, err := p.eat(")", ""); err != nil {
			return MSLNode{}, err
		}
		bd, err := p.body()
		if err != nil {
			return MSLNode{}, err
		}
		return MSLNode{Kind: "for", Init: &init, Cond: cond, Step: &step, Body: bd}, nil
	default:
		s, err := p.simple()
		if err != nil {
			return MSLNode{}, err
		}
		if _, err := p.eat(";", ""); err != nil {
			return MSLNode{}, err
		}
		return s, nil
	}
}

func (p *mslParser) simple() (MSLNode, error) {
	if p.isDecl() {
		ty, err := p.parseType()
		if err != nil {
			return MSLNode{}, err
		}
		for p.val(0) == "*" || p.val(0) == "&" {
			q, _ := p.eat("", "")
			ty.Quals = append(ty.Quals, q)
		}
		name, err := p.eat("", "id")
		if err != nil {
			return MSLNode{}, err
		}
		var n *MSLNode
		if p.accept("[") {
			n, err = p.topExpr()
			if err != nil {
				return MSLNode{}, err
			}
			if _, err := p.eat("]", ""); err != nil {
				return MSLNode{}, err
			}
		}
		var init *MSLNode
		if p.accept("=") {
			init, err = p.topExpr()
			if err != nil {
				return MSLNode{}, err
			}
		}
		return MSLNode{Kind: "decl", Type: ty, Name: name, ArrayLen: n, Init: init}, nil
	}
	e, err := p.topExpr()
	if err != nil {
		return MSLNode{}, err
	}
	if mslAssignOps[p.val(0)] {
		op, _ := p.eat("", "")
		rhs, err := p.topExpr()
		if err != nil {
			return MSLNode{}, err
		}
		return MSLNode{Kind: "assign", Text: op, LHS: e, RHS: rhs}, nil
	}
	return MSLNode{Kind: "expr", RHS: e}, nil
}

func (p *mslParser) module() (*MSLModule, error) {
	var funcs []MSLFunc
	var consts []MSLConst
	for p.peek(0).kind != "eof" {
		v := p.val(0)
		if v == "using" {
			p.i++
			if p.val(0) == "namespace" {
				p.i++
				if _, err := p.eat("", "id"); err != nil {
					return nil, err
				}
				if _, err := p.eat(";", ""); err != nil {
					return nil, err
				}
				continue
			}
			name, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			if _, err := p.eat("=", ""); err != nil {
				return nil, err
			}
			ty, err := p.parseType()
			if err != nil {
				return nil, err
			}
			if _, err := p.eat(";", ""); err != nil {
				return nil, err
			}
			p.usings[name] = ty
			continue
		}
		if v == "struct" {
			p.i++
			name, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			if _, err := p.eat("{", ""); err != nil {
				return nil, err
			}
			var fields []MSLField
			for p.val(0) != "}" {
				ty, err := p.parseType()
				if err != nil {
					return nil, err
				}
				for p.val(0) == "*" || p.val(0) == "&" {
					q, _ := p.eat("", "")
					ty.Quals = append(ty.Quals, q)
				}
				fname, err := p.eat("", "id")
				if err != nil {
					return nil, err
				}
				at, err := p.attrs()
				if err != nil {
					return nil, err
				}
				if _, err := p.eat(";", ""); err != nil {
					return nil, err
				}
				fields = append(fields, MSLField{Type: ty, Name: fname, Attrs: at})
			}
			if _, err := p.eat("}", ""); err != nil {
				return nil, err
			}
			if _, err := p.eat(";", ""); err != nil {
				return nil, err
			}
			p.structs[name] = fields
			continue
		}
		if v == "constant" && mslTypeWords[p.val(1)] && p.peek(2).kind == "id" {
			ty, err := p.parseType()
			if err != nil {
				return nil, err
			}
			name, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			at, err := p.attrs()
			if err != nil {
				return nil, err
			}
			if _, err := p.eat(";", ""); err != nil {
				return nil, err
			}
			consts = append(consts, MSLConst{Type: ty, Name: name, Attrs: at})
			continue
		}
		pre, err := p.attrs()
		if err != nil {
			return nil, err
		}
		kind := ""
		if p.val(0) == "kernel" || p.val(0) == "vertex" || p.val(0) == "fragment" {
			kind, _ = p.eat("", "")
		}
		for _, a := range pre {
			if a.Name == "mesh" {
				kind = "mesh"
			}
			if a.Name == "object" {
				kind = "object"
			}
		}
		if kind == "" {
			return nil, fmt.Errorf("function without kernel, vertex, fragment or [[mesh]]: token %d %q", p.i, p.val(0))
		}
		ret, err := p.parseType()
		if err != nil {
			return nil, err
		}
		name, err := p.eat("", "id")
		if err != nil {
			return nil, err
		}
		if _, err := p.eat("(", ""); err != nil {
			return nil, err
		}
		var params []MSLParam
		for p.val(0) != ")" {
			ty, err := p.parseType()
			if err != nil {
				return nil, err
			}
			for p.val(0) == "*" || p.val(0) == "&" {
				q, _ := p.eat("", "")
				ty.Quals = append(ty.Quals, q)
			}
			pname, err := p.eat("", "id")
			if err != nil {
				return nil, err
			}
			at, err := p.attrs()
			if err != nil {
				return nil, err
			}
			params = append(params, MSLParam{Type: ty, Name: pname, Attrs: at})
			p.accept(",")
		}
		if _, err := p.eat(")", ""); err != nil {
			return nil, err
		}
		bd, err := p.block()
		if err != nil {
			return nil, err
		}
		funcs = append(funcs, MSLFunc{Kind: kind, Ret: ret, Name: name, Params: params, Body: bd})
	}
	return &MSLModule{
		Funcs:   funcs,
		Consts:  consts,
		Structs: p.structs,
		Usings:  p.usings,
	}, nil
}

// ParseMSL parses Metal Shading Language source into an MSLModule AST.
func ParseMSL(src string) (*MSLModule, error) {
	p, err := newMSLParser(src)
	if err != nil {
		return nil, err
	}
	return p.module()
}
