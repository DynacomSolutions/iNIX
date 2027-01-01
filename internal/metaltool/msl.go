package metaltool

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

const (
	airDataLayout = "e-p:64:64:64-i1:8:8-i8:8:8-i16:16:16-i32:32:32-i64:64:64-f32:32:32-f64:64:64-v16:16:16-v24:32:32-v32:32:32-v48:64:64-v64:64:64-v96:128:128-v128:128:128-v192:256:256-v256:256:256-v512:512:512-v1024:1024:1024-n8:16:32"
	airAttrTail   = `"approx-func-fp-math"="true" "frame-pointer"="all" "min-legal-vector-width"="%d" "no-builtins" "no-infs-fp-math"="true" "no-nans-fp-math"="true" "no-signed-zeros-fp-math"="true" "no-trapping-math"="true" "stack-protector-buffer-size"="8" "unsafe-fp-math"="true"`

	texTypeName  = "%struct._texture_2d_t"
	sampTypeName = "%struct._sampler_t"
	meshTypeName = "%struct._mesh_t"
	gridTypeName = "%struct._mesh_grid_properties_t"
)

var (
	mslLLT = map[string]string{
		"float": "float", "int": "i32", "uint": "i32", "bool": "i8",
		"float2": "<2 x float>", "float4": "<4 x float>", "uint2": "<2 x i32>",
	}
	mslSize = map[string]int{
		"float": 4, "int": 4, "uint": 4, "bool": 1,
		"float2": 8, "float4": 16, "uint2": 8,
	}
	mslMangle = map[string]string{
		"float": "f", "float2": "Dv2_f", "float3": "Dv3_f", "float4": "Dv4_f",
	}
	roleAttr = map[string]string{
		"thread_position_in_grid":      "air.thread_position_in_grid",
		"thread_index_in_threadgroup":  "air.thread_index_in_threadgroup",
		"threadgroup_position_in_grid": "air.threadgroup_position_in_grid",
		"threads_per_threadgroup":      "air.threads_per_threadgroup",
		"vertex_id":                    "air.vertex_id",
	}
	roleOrder = []string{
		"thread_position_in_grid",
		"thread_index_in_threadgroup",
		"threadgroup_position_in_grid",
		"threads_per_threadgroup",
		"vertex_id",
	}
	callAttrRE = regexp.MustCompile(`#CA\(([^)]*)\)`)
	osverRE    = regexp.MustCompile(`(apple-(?:macosx|ios|tvos|xros))\d+(?:\.\d+)*`)
)

func formatFloat(x string) (string, error) {
	s := strings.TrimRight(x, "fFhH")
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return "", fmt.Errorf("msl: float constant %s is not printable as LLVM prints it", x)
	}
	f32 := float64(float32(v))
	formatted := fmt.Sprintf("%.6e", v)
	reparsed, _ := strconv.ParseFloat(formatted, 64)
	if f32 != v || reparsed != v {
		return "", fmt.Errorf("msl: float constant %s is not printable as LLVM prints it", x)
	}
	return formatted, nil
}

func formatFloatVal(v float64) (string, error) {
	formatted := fmt.Sprintf("%.6e", v)
	reparsed, _ := strconv.ParseFloat(formatted, 64)
	if float64(float32(v)) != v || reparsed != v {
		return "", fmt.Errorf("msl: float constant %g is not printable as LLVM prints it", v)
	}
	return formatted, nil
}

type mdTable struct {
	rows []string
	seen map[string]int
}

func newMDTable() *mdTable {
	return &mdTable{seen: make(map[string]int)}
}

func (m *mdTable) node(text string) int {
	if id, ok := m.seen[text]; ok {
		return id
	}
	id := len(m.rows)
	m.rows = append(m.rows, text)
	m.seen[text] = id
	return id
}

func (m *mdTable) distinct(fmtStr string) int {
	id := len(m.rows)
	m.rows = append(m.rows, "distinct "+strings.ReplaceAll(fmtStr, "§", fmt.Sprintf("!%d", id)))
	return id
}

type lowerItem struct {
	kind  string // "define" or "declare"
	text  string
	flags string
	width int
}

type lowerCtx struct {
	platform   string
	src        string
	pl         Platform
	v41        bool
	md         *mdTable
	items      []lowerItem
	pending    []lowerItem
	deferred   []lowerItem
	entryOrder []string
	entries    map[string][]int
	types      []string
	globals    []string
	fconsts    []int
	tcache     map[string]int
	declared   map[string]bool
	fcUsers    map[string][]FunctionConst
}

type lowerSnap struct {
	items    int
	globals  int
	types    int
	mdRows   int
	mdSeen   map[string]int
	entries  map[string]int
	declared map[string]bool
	deferred int
	tcache   map[string]int
}

func (c *lowerCtx) snapshot() lowerSnap {
	seen := make(map[string]int, len(c.md.seen))
	for k, v := range c.md.seen {
		seen[k] = v
	}
	ents := make(map[string]int, len(c.entries))
	for k, v := range c.entries {
		ents[k] = len(v)
	}
	decl := make(map[string]bool, len(c.declared))
	for k, v := range c.declared {
		decl[k] = v
	}
	tc := make(map[string]int, len(c.tcache))
	for k, v := range c.tcache {
		tc[k] = v
	}
	return lowerSnap{
		items:    len(c.items),
		globals:  len(c.globals),
		types:    len(c.types),
		mdRows:   len(c.md.rows),
		mdSeen:   seen,
		entries:  ents,
		declared: decl,
		deferred: len(c.deferred),
		tcache:   tc,
	}
}

func (c *lowerCtx) restore(s lowerSnap) {
	c.items = c.items[:s.items]
	c.globals = c.globals[:s.globals]
	c.types = c.types[:s.types]
	c.md.rows = c.md.rows[:s.mdRows]
	c.md.seen = s.mdSeen
	for k, n := range s.entries {
		c.entries[k] = c.entries[k][:n]
	}
	for k := range c.entries {
		if _, ok := s.entries[k]; !ok {
			delete(c.entries, k)
		}
	}
	c.declared = s.declared
	c.deferred = c.deferred[:s.deferred]
	c.tcache = s.tcache
	c.pending = nil
}

func newLowerCtx(platform, src, osver string) (*lowerCtx, error) {
	pl, ok := Platforms[platform]
	if !ok {
		return nil, fmt.Errorf("metal: unknown platform %q", platform)
	}
	if osver != "" {
		parts := strings.Split(osver, ".")
		if len(parts) > 3 {
			return nil, fmt.Errorf("metal: invalid os-version %q", osver)
		}
		var ints []int
		for _, part := range parts {
			if part == "" {
				return nil, fmt.Errorf("metal: invalid os-version %q", osver)
			}
			v, err := strconv.Atoi(part)
			if err != nil || v < 0 || v > 65535 {
				return nil, fmt.Errorf("metal: invalid os-version %q (components must be 0..65535)", osver)
			}
			ints = append(ints, v)
		}
		if len(ints) > 0 {
			for len(ints) < 3 {
				ints = append(ints, 0)
			}
			pl.OSVer = uint32(ints[0])
			ovStr := fmt.Sprintf("%d.%d.%d", ints[0], ints[1], ints[2])
			pl.Triple = osverRE.ReplaceAllString(pl.Triple, "${1}"+ovStr)
		}
	}
	return &lowerCtx{
		platform: platform,
		src:      src,
		pl:       pl,
		v41:      pl.LangMinor >= 1,
		md:       newMDTable(),
		entries:  make(map[string][]int),
		tcache:   make(map[string]int),
		declared: make(map[string]bool),
		fcUsers:  make(map[string][]FunctionConst),
	}, nil
}

func (c *lowerCtx) tbaa(ty string) int {
	if id, ok := c.tcache[ty]; ok {
		return id
	}
	root := c.md.node(`!{!"Simple C++ TBAA"}`)
	char := c.md.node(fmt.Sprintf(`!{!"omnipotent char", !%d, i64 0}`, root))
	scalar := ty
	switch ty {
	case "float2", "float4":
		scalar = "float"
	case "uint":
		scalar = "int"
	}
	var node int
	if (scalar == "float" || scalar == "int" || scalar == "bool") && (ty == scalar || c.v41) {
		node = c.md.node(fmt.Sprintf(`!{!"%s", !%d, i64 0}`, scalar, char))
	} else {
		node = char
	}
	id := c.md.node(fmt.Sprintf(`!{!%d, !%d, i64 0}`, node, node))
	c.tcache[ty] = id
	return id
}

func (c *lowerCtx) addType(line string) {
	for _, t := range c.types {
		if t == line {
			return
		}
	}
	c.types = append(c.types, line)
}

func (c *lowerCtx) addFunc(text, flags string, width int) {
	c.items = append(c.items, lowerItem{kind: "define", text: text, flags: flags, width: width})
}

func (c *lowerCtx) addDecl(name, text, flags string, deferred bool) {
	if c.declared[name] {
		return
	}
	c.declared[name] = true
	item := lowerItem{kind: "declare", text: text, flags: flags}
	if deferred {
		c.deferred = append(c.deferred, item)
	} else {
		c.pending = append(c.pending, item)
	}
}

func (c *lowerCtx) addEntry(kind, name, fty string, outs, ins []string) {
	empty := c.md.node("!{}")
	o := empty
	if len(outs) > 0 {
		parts := make([]string, len(outs))
		for i, x := range outs {
			parts[i] = fmt.Sprintf("!%d", c.md.node(x))
		}
		o = c.md.node("!{" + strings.Join(parts, ", ") + "}")
	}
	in := empty
	if len(ins) > 0 {
		parts := make([]string, len(ins))
		for i, x := range ins {
			parts[i] = fmt.Sprintf("!%d", c.md.node(x))
		}
		in = c.md.node("!{" + strings.Join(parts, ", ") + "}")
	}
	nodeID := c.md.node(fmt.Sprintf(`!{%s @%s, !%d, !%d}`, fty, name, o, in))
	if _, exists := c.entries[kind]; !exists {
		c.entryOrder = append(c.entryOrder, kind)
	}
	c.entries[kind] = append(c.entries[kind], nodeID)
}

func sortWords(flags string) string {
	words := strings.Fields(flags)
	sort.Strings(words)
	return strings.Join(words, " ")
}

func callAttrMarker(flags string) string {
	return "#CA(" + sortWords(flags) + ")"
}

func fnAttrsComment(flags string) string {
	return "; Function Attrs: " + sortWords(flags)
}

type paramInfo struct {
	i     int
	name  string
	base  string
	targs []string
	quals []string
	attrs map[string][]string
	isCst bool
	role  string
	loc   int
}

func hasStr(slice []string, target string) bool {
	for _, s := range slice {
		if s == target {
			return true
		}
	}
	return false
}

func classifyParams(fn *MSLFunc, usings map[string]MSLType) ([]paramInfo, error) {
	out := make([]paramInfo, 0, len(fn.Params))
	for i, p := range fn.Params {
		at := make(map[string][]string, len(p.Attrs))
		for _, a := range p.Attrs {
			at[a.Name] = a.Args
		}
		r := paramInfo{
			i:     i,
			name:  p.Name,
			base:  p.Type.Base,
			targs: p.Type.Targs,
			quals: p.Type.Quals,
			attrs: at,
			isCst: hasStr(p.Type.Quals, "const"),
		}
		ptr := hasStr(p.Type.Quals, "*")
		ref := hasStr(p.Type.Quals, "&")
		switch {
		case at["stage_in"] != nil || hasAttr(at, "stage_in"):
			r.role = "stage_in"
		case p.Type.Base == "texture2d":
			if !hasAttr(at, "texture") || len(at["texture"]) == 0 {
				return nil, fmt.Errorf("parameter %s: missing [[texture(n)]]", p.Name)
			}
			r.role = "texture"
			loc, err := strconv.Atoi(at["texture"][0])
			if err != nil {
				return nil, fmt.Errorf("parameter %s: invalid texture index", p.Name)
			}
			r.loc = loc
		case p.Type.Base == "sampler":
			if !hasAttr(at, "sampler") || len(at["sampler"]) == 0 {
				return nil, fmt.Errorf("parameter %s: missing [[sampler(n)]]", p.Name)
			}
			r.role = "sampler"
			loc, err := strconv.Atoi(at["sampler"][0])
			if err != nil {
				return nil, fmt.Errorf("parameter %s: invalid sampler index", p.Name)
			}
			r.loc = loc
		default:
			matchedRole := ""
			for _, rk := range roleOrder {
				if hasAttr(at, rk) {
					matchedRole = rk
					break
				}
			}
			switch {
			case matchedRole != "":
				r.role = matchedRole
			case hasAttr(at, "buffer") && hasStr(p.Type.Quals, "device"):
				if ptr {
					r.role = "dev_ptr"
				} else if ref {
					r.role = "dev_ref"
				}
				if len(at["buffer"]) == 0 {
					return nil, fmt.Errorf("parameter %s: missing buffer index in [[buffer(...)]]", p.Name)
				}
				loc, err := strconv.Atoi(at["buffer"][0])
				if err != nil {
					return nil, fmt.Errorf("parameter %s: invalid buffer index", p.Name)
				}
				r.loc = loc
			case hasAttr(at, "buffer") && hasStr(p.Type.Quals, "constant"):
				if ptr {
					r.role = "const_ptr"
				} else if ref {
					r.role = "const_ref"
				}
				if len(at["buffer"]) == 0 {
					return nil, fmt.Errorf("parameter %s: missing buffer index in [[buffer(...)]]", p.Name)
				}
				loc, err := strconv.Atoi(at["buffer"][0])
				if err != nil {
					return nil, fmt.Errorf("parameter %s: invalid buffer index", p.Name)
				}
				r.loc = loc
			case hasAttr(at, "threadgroup") && hasStr(p.Type.Quals, "threadgroup") && ptr:
				r.role = "tg_ptr"
				if len(at["threadgroup"]) == 0 {
					return nil, fmt.Errorf("parameter %s: missing threadgroup index in [[threadgroup(...)]]", p.Name)
				}
				loc, err := strconv.Atoi(at["threadgroup"][0])
				if err != nil {
					return nil, fmt.Errorf("parameter %s: invalid threadgroup index", p.Name)
				}
				r.loc = loc
			case hasAttr(at, "payload"):
				r.role = "payload"
			case len(at) == 0 && p.Type.Base == "mesh_grid_properties":
				r.role = "mesh_grid"
			case len(at) == 0:
				if u, ok := usings[p.Type.Base]; ok && u.Base == "mesh" {
					r.role = "mesh"
				}
			}
		}
		if r.role == "" {
			keys := make([]string, 0, len(at))
			for k := range at {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			return nil, fmt.Errorf("parameter %s: no supported role (attributes %v)", p.Name, keys)
		}
		out = append(out, r)
	}
	return out, nil
}

func hasAttr(m map[string][]string, k string) bool {
	_, ok := m[k]
	return ok
}

func bufferMD(r paramInfo) (string, error) {
	s, ok := mslSize[r.base]
	if !ok {
		return "", fmt.Errorf("buffer element type %s", r.base)
	}
	tail := fmt.Sprintf(`!"air.arg_type_size", i32 %d, !"air.arg_type_align_size", i32 %d, !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"`, s, s, r.base, r.name)
	switch r.role {
	case "dev_ptr":
		acc := "air.read_write"
		if r.isCst {
			acc = "air.read"
		}
		return fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.location_index", i32 %d, i32 1, !"%s", !"air.address_space", i32 1, %s}`, r.i, r.loc, acc, tail), nil
	case "const_ref":
		return fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.buffer_size", i32 %d, !"air.location_index", i32 %d, i32 1, !"air.read", !"air.address_space", i32 2, %s}`, r.i, s, r.loc, tail), nil
	case "const_ptr":
		return fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.location_index", i32 %d, i32 1, !"air.read", !"air.address_space", i32 2, %s}`, r.i, r.loc, tail), nil
	case "tg_ptr":
		return fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.location_index", i32 %d, i32 1, !"air.read_write", !"air.address_space", i32 3, %s}`, r.i, r.loc, tail), nil
	default:
		return "", fmt.Errorf("buffer role %s", r.role)
	}
}

func argMD(r paramInfo) (string, error) {
	if attr, ok := roleAttr[r.role]; ok {
		return fmt.Sprintf(`!{i32 %d, !"%s", !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, r.i, attr, r.base, r.name), nil
	}
	return bufferMD(r)
}

func paramTy(r paramInfo) (string, error) {
	ll, ok := mslLLT[r.base]
	if !ok {
		return "", fmt.Errorf("metal: unsupported parameter type %q for %s", r.base, r.name)
	}
	if _, ok := roleAttr[r.role]; ok {
		return ll, nil
	}
	sp := 1
	switch r.role {
	case "const_ptr", "const_ref":
		sp = 2
	case "tg_ptr":
		sp = 3
	}
	return fmt.Sprintf("%s addrspace(%d)*", ll, sp), nil
}

type aliasScopes struct {
	ctx   *lowerCtx
	order []int
	sc    map[int]int
}

func newAliasScopes(ctx *lowerCtx, fname string, idx []int) *aliasScopes {
	dom := ctx.md.distinct(fmt.Sprintf(`!{§, !"air-alias-scopes(%s)"}`, fname))
	sc := make(map[int]int, len(idx))
	for _, i := range idx {
		sc[i] = ctx.md.distinct(fmt.Sprintf(`!{§, !%d, !"air-alias-scope-arg(%d)"}`, dom, i))
	}
	return &aliasScopes{ctx: ctx, order: idx, sc: sc}
}

func (a *aliasScopes) tail(i int, ty string, align int, withTBAA bool) string {
	own := a.ctx.md.node(fmt.Sprintf(`!{!%d}`, a.sc[i]))
	var others []string
	for _, j := range a.order {
		if j != i {
			others = append(others, fmt.Sprintf("!%d", a.sc[j]))
		}
	}
	s := fmt.Sprintf(", align %d", align)
	if withTBAA {
		s += fmt.Sprintf(", !tbaa !%d", a.ctx.tbaa(ty))
	}
	s += fmt.Sprintf(", !alias.scope !%d", own)
	if len(others) > 0 {
		noa := a.ctx.md.node("!{" + strings.Join(others, ", ") + "}")
		s += fmt.Sprintf(", !noalias !%d", noa)
	}
	return s
}

func constFloat(e *MSLNode) (float64, error) {
	if e == nil {
		return 0, fmt.Errorf("a constant is expected here")
	}
	if e.Kind == "num" {
		return strconv.ParseFloat(strings.TrimRight(e.Text, "fF"), 64)
	}
	if e.Kind == "un" && e.Text == "-" && e.RHS != nil && e.RHS.Kind == "num" {
		v, err := strconv.ParseFloat(strings.TrimRight(e.RHS.Text, "fF"), 64)
		if err != nil {
			return 0, err
		}
		return -v, nil
	}
	return 0, fmt.Errorf("a constant is expected here")
}

func lowerScalarKernel(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo) error {
	if len(fn.Body) != 1 || fn.Body[0].Kind != "assign" || fn.Body[0].Text != "=" {
		return fmt.Errorf("a scalar kernel body is one assignment `out[tid] = expr;`")
	}
	var tids []paramInfo
	for _, r := range ps {
		if r.role == "thread_position_in_grid" {
			tids = append(tids, r)
		}
	}
	if len(tids) != 1 || ps[len(ps)-1].i != tids[0].i || tids[0].base != "uint" {
		return fmt.Errorf("expected one uint thread_position_in_grid parameter, last")
	}
	tid := tids[0].name
	bufs := make(map[string]paramInfo)
	for _, r := range ps {
		if r.role == "dev_ptr" || r.role == "const_ref" {
			if r.base != "float" {
				return fmt.Errorf("only float device pointers and constant references besides the thread index")
			}
			bufs[r.name] = r
		}
	}
	if len(bufs)+1 != len(ps) {
		return fmt.Errorf("only float device pointers and constant references besides the thread index")
	}
	lhs, rhs := fn.Body[0].LHS, fn.Body[0].RHS
	if lhs == nil || lhs.Kind != "idx" || lhs.LHS == nil || lhs.LHS.Kind != "id" || lhs.RHS == nil || lhs.RHS.Kind != "id" || lhs.RHS.Text != tid {
		return fmt.Errorf("the result must be stored to a non-const device buffer at the thread index")
	}
	outBuf, ok := bufs[lhs.LHS.Text]
	if !ok || outBuf.role != "dev_ptr" || outBuf.isCst {
		return fmt.Errorf("the result must be stored to a non-const device buffer at the thread index")
	}

	n := len(ps) - 1
	idxList := make([]int, n)
	for i := range n {
		idxList[i] = i
	}
	sc := newAliasScopes(ctx, fn.Name, idxList)
	var lines []string
	nextV := n + 2
	z := ""
	loaded := make(map[int]bool)
	devRead := false

	newV := func() string {
		s := fmt.Sprintf("%%%d", nextV)
		nextV++
		return s
	}
	zx := func() string {
		if z == "" {
			z = newV()
			lines = append(lines, fmt.Sprintf("  %s = zext i32 %%%d to i64", z, n))
		}
		return z
	}
	var ev func(e *MSLNode) (string, string, error)
	ev = func(e *MSLNode) (string, string, error) {
		if e == nil {
			return "", "", fmt.Errorf("nil expression")
		}
		if e.Kind == "idx" && e.LHS != nil && e.LHS.Kind == "id" && e.RHS != nil && e.RHS.Kind == "id" && e.RHS.Text == tid {
			if r, ok := bufs[e.LHS.Text]; ok {
				zv := zx()
				g := newV()
				v := newV()
				loaded[r.i] = true
				devRead = true
				lines = append(lines, fmt.Sprintf("  %s = getelementptr inbounds float, float addrspace(1)* %%%d, i64 %s", g, r.i, zv))
				lines = append(lines, fmt.Sprintf("  %s = load float, float addrspace(1)* %s%s", v, g, sc.tail(r.i, "float", 4, true)))
				return v, "load", nil
			}
		}
		if e.Kind == "id" {
			if r, ok := bufs[e.Text]; ok && r.role == "const_ref" {
				v := newV()
				lines = append(lines, fmt.Sprintf("  %s = load float, float addrspace(2)* %%%d%s", v, r.i, sc.tail(r.i, "float", 4, true)))
				return v, "load", nil
			}
		}
		if e.Kind == "bin" && strings.Contains("+-*/", e.Text) {
			a, ca, err := ev(e.LHS)
			if err != nil {
				return "", "", err
			}
			b, cb, err := ev(e.RHS)
			if err != nil {
				return "", "", err
			}
			if ca == "op" && cb == "op" {
				return "", "", fmt.Errorf("two computed operands: operand order is not known")
			}
			if strings.Contains("+*", e.Text) && ((ca == "load" && cb == "load") || (ca == "load" && cb == "op")) {
				a, b = b, a
			}
			var op string
			switch e.Text {
			case "+":
				op = "fadd"
			case "-":
				op = "fsub"
			case "*":
				op = "fmul"
			case "/":
				op = "fdiv"
			}
			v := newV()
			lines = append(lines, fmt.Sprintf("  %s = %s fast float %s, %s", v, op, a, b))
			return v, "op", nil
		}
		return "", "", fmt.Errorf("expression form %s", e.Kind)
	}

	val, _, err := ev(rhs)
	if err != nil {
		return err
	}
	zv := zx()
	g := newV()
	lines = append(lines, fmt.Sprintf("  %s = getelementptr inbounds float, float addrspace(1)* %%%d, i64 %s", g, outBuf.i, zv))
	lines = append(lines, fmt.Sprintf("  store float %s, float addrspace(1)* %s%s", val, g, sc.tail(outBuf.i, "float", 4, true)))
	lines = append(lines, "  ret void")

	params := make([]string, len(ps))
	ptys := make([]string, len(ps))
	ins := make([]string, len(ps))
	for i, r := range ps {
		pt, err := paramTy(r)
		if err != nil {
			return err
		}
		ptys[i] = pt
		m, err := argMD(r)
		if err != nil {
			return err
		}
		ins[i] = m
		switch r.role {
		case "thread_position_in_grid":
			params[i] = fmt.Sprintf("i32 noundef %%%d", r.i)
		case "const_ref":
			params[i] = fmt.Sprintf(`float addrspace(2)* nocapture noundef readonly align 4 dereferenceable(4) "air-buffer-no-alias" %%%d`, r.i)
		default:
			acc := ""
			if r.isCst {
				acc = "readonly "
			} else if !loaded[r.i] {
				acc = "writeonly "
			}
			params[i] = fmt.Sprintf(`float addrspace(1)* nocapture noundef %s"air-buffer-no-alias" %%%d`, acc, r.i)
		}
	}
	flags := "argmemonly mustprogress nofree norecurse nosync nounwind willreturn"
	if !devRead {
		flags += " writeonly"
	}
	fnText := fmt.Sprintf("%s\ndefine void @%s(%s) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, strings.Join(params, ", "), strings.Join(lines, "\n"))
	ctx.addFunc(fnText, flags, 0)
	ctx.addEntry("air.kernel", fn.Name, "void ("+strings.Join(ptys, ", ")+")*", nil, ins)
	return nil
}

func declBarrier(ctx *lowerCtx) string {
	if ctx.v41 {
		ctx.addDecl("barrier", "declare void @air.wg.barrier(i32, i32, i32) local_unnamed_addr #FA", "convergent mustprogress nounwind willreturn", false)
		return "tail call void @air.wg.barrier(i32 2, i32 5, i32 1) " + callAttrMarker("convergent nounwind willreturn")
	}
	ctx.addDecl("barrier", "declare void @air.wg.barrier(i32, i32) local_unnamed_addr #FA", "convergent mustprogress nounwind willreturn", false)
	return "tail call void @air.wg.barrier(i32 2, i32 1) " + callAttrMarker("convergent nounwind willreturn")
}

// pattern matching helpers for reduction, fconst, argbuf, fragment, mesh, object
func compilePattern(src string) ([]MSLNode, error) {
	p, err := newMSLParser("kernel void f(){" + src + "}")
	if err != nil {
		return nil, err
	}
	p.structs["V"] = nil
	p.structs["P_V"] = nil
	p.usings["P_M"] = MSLType{}
	for _, tok := range []string{"kernel", "void", "f", "(", ")"} {
		if _, err := p.eat(tok, ""); err != nil {
			return nil, err
		}
	}
	return p.block()
}

func matchNodes(pat, ast []MSLNode, binds map[string]MSLNode) bool {
	if len(pat) != len(ast) {
		return false
	}
	for i := range pat {
		if !matchNode(&pat[i], &ast[i], binds) {
			return false
		}
	}
	return true
}

func matchName(pat, actual string, binds map[string]MSLNode) bool {
	if strings.HasPrefix(pat, "P_") {
		want := MSLNode{Kind: "id", Text: actual}
		if prev, ok := binds[pat]; ok {
			return nodesEqual(&prev, &want)
		}
		binds[pat] = want
		return true
	}
	return pat == actual
}

func matchNode(pat, ast *MSLNode, binds map[string]MSLNode) bool {
	if pat == nil && ast == nil {
		return true
	}
	if pat == nil || ast == nil {
		return false
	}
	if pat.Kind == "id" && strings.HasPrefix(pat.Text, "P_") {
		if prev, ok := binds[pat.Text]; ok {
			return nodesEqual(&prev, ast)
		}
		binds[pat.Text] = *ast
		return true
	}
	if (pat.Kind == "id" || pat.Kind == "num") && strings.HasPrefix(pat.Text, "N_") {
		var v string
		if ast.Kind == "un" && ast.Text == "-" && ast.RHS != nil && ast.RHS.Kind == "num" {
			v = "-" + ast.RHS.Text
		} else if ast.Kind == "num" {
			v = ast.Text
		} else {
			return false
		}
		want := MSLNode{Kind: "num", Text: v}
		if prev, ok := binds[pat.Text]; ok {
			return prev.Text == v
		}
		binds[pat.Text] = want
		return true
	}
	if pat.Kind != ast.Kind {
		return false
	}
	if !matchName(pat.Text, ast.Text, binds) || !matchName(pat.Name, ast.Name, binds) {
		return false
	}
	if pat.Kind == "decl" {
		if !matchName(pat.Type.Base, ast.Type.Base, binds) || len(pat.Type.Quals) != len(ast.Type.Quals) {
			return false
		}
		for i := range pat.Type.Quals {
			if pat.Type.Quals[i] != ast.Type.Quals[i] {
				return false
			}
		}
	}
	return matchNode(pat.ArrayLen, ast.ArrayLen, binds) &&
		matchNode(pat.Init, ast.Init, binds) &&
		matchNode(pat.Cond, ast.Cond, binds) &&
		matchNode(pat.Step, ast.Step, binds) &&
		matchNode(pat.LHS, ast.LHS, binds) &&
		matchNode(pat.RHS, ast.RHS, binds) &&
		matchNode(pat.SelA, ast.SelA, binds) &&
		matchNodes(pat.Then, ast.Then, binds) &&
		matchNodes(pat.Else, ast.Else, binds) &&
		matchNodes(pat.Body, ast.Body, binds) &&
		matchNodes(pat.Args, ast.Args, binds)
}

func bindName(b map[string]MSLNode, k string) string {
	return b[k].Text
}

func bindNum(b map[string]MSLNode, k string) (float64, error) {
	raw := b[k].Text
	s := raw
	if n := len(s); n > 0 && (s[n-1] == 'f' || s[n-1] == 'F' || s[n-1] == 'u' || s[n-1] == 'U') {
		s = s[:n-1]
	}
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return 0, fmt.Errorf("metal: invalid numeric literal %q", raw)
	}
	return v, nil
}

func bindInt(b map[string]MSLNode, k string) (int, error) {
	raw := b[k].Text
	s := raw
	if n := len(s); n > 0 && (s[n-1] == 'u' || s[n-1] == 'U') {
		s = s[:n-1]
	}
	v, err := strconv.ParseInt(s, 10, 32)
	if err != nil {
		return 0, fmt.Errorf("metal: invalid integer literal %q", raw)
	}
	return int(v), nil
}

func parseNonNegInt(raw, what string) (int, error) {
	v, err := strconv.Atoi(raw)
	if err != nil || v < 0 {
		return 0, fmt.Errorf("metal: invalid %s %q", what, raw)
	}
	return v, nil
}

var (
	patReduce      []MSLNode
	patFConst      []MSLNode
	patArgBuf      []MSLNode
	patSample      []MSLNode
	patRetBuf      []MSLNode
	patRetConst    []MSLNode
	patMesh        []MSLNode
	patObject      []MSLNode
	patMeshPayload []MSLNode
)

func init() {
	var err error
	must := func(s string) []MSLNode {
		n, e := compilePattern(s)
		if e != nil {
			err = e
			panic("metaltool: invalid pattern: " + e.Error())
		}
		return n
	}
	patReduce = must("P_scr[P_tid] = P_in[P_gid * P_n + P_tid]; threadgroup_barrier(mem_flags::mem_threadgroup);" +
		"for (uint P_s = P_n / N_two; P_s > N_zero; P_s >>= N_one) { if (P_tid < P_s) P_scr[P_tid] += P_scr[P_tid + P_s]; threadgroup_barrier(mem_flags::mem_threadgroup); }" +
		"if (P_tid == N_zero) P_out[P_gid] = P_scr[N_zero];")
	patFConst = must("float P_v = P_io[P_i] * P_gain; if (P_flag) P_v += N_one; P_io[P_i] = P_v;")
	patArgBuf = must("P_a.P_data[P_i] = P_a.P_tex.read(P_gid).x * P_a.P_scale;")
	patSample = must("return P_t.sample(P_s, P_in.P_uv);")
	patRetBuf = must("return P_c;")
	patRetConst = must("return float4(N_c);")
	patMesh = must("if (P_tid < N_cnt) { P_V P_v; P_v.P_pos = float4(float(P_tid) - N_off, float(P_tid & N_mask), N_z, N_w); P_m.set_vertex(P_tid, P_v); P_m.set_index(P_tid, P_tid); }" +
		"if (P_tid == N_zero) P_m.set_primitive_count(N_prim);")
	patObject = must("if (P_tid == N_zero) { P_pl.P_count = N_cnt; P_grid.set_threadgroups_per_grid(uint3(N_x, N_y, N_z)); }")
	patMeshPayload = must("if (P_tid < P_pl.P_count) { P_V P_v; P_v.P_pos = float4(float(P_tid) - N_off, float(P_tid & N_mask), N_z, N_w); P_m.set_vertex(P_tid, P_v); P_m.set_index(P_tid, P_tid); }" +
		"if (P_tid == N_zero) P_m.set_primitive_count(N_prim);")
	_ = err
}

func paramsByName(ps []paramInfo) map[string]paramInfo {
	m := make(map[string]paramInfo, len(ps))
	for _, r := range ps {
		m[r.name] = r
	}
	return m
}

func lowerReduce(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patReduce, fn.Body, b) || b["N_two"].Text != "2" || b["N_zero"].Text != "0" || b["N_one"].Text != "1" {
		return fmt.Errorf("not the tree-reduction shape")
	}
	by := paramsByName(ps)
	scr, ok1 := by[bindName(b, "P_scr")]
	inn, ok2 := by[bindName(b, "P_in")]
	out, ok3 := by[bindName(b, "P_out")]
	tid, ok4 := by[bindName(b, "P_tid")]
	gid, ok5 := by[bindName(b, "P_gid")]
	n, ok6 := by[bindName(b, "P_n")]
	if !ok1 || !ok2 || !ok3 || !ok4 || !ok5 || !ok6 {
		return fmt.Errorf("reduction parameter missing")
	}
	if inn.role != "dev_ptr" || out.role != "dev_ptr" || scr.role != "tg_ptr" ||
		tid.role != "thread_index_in_threadgroup" || gid.role != "threadgroup_position_in_grid" || n.role != "threads_per_threadgroup" ||
		!inn.isCst || out.isCst || inn.base != "float" || out.base != "float" || scr.base != "float" || len(ps) != 6 {
		return fmt.Errorf("reduction parameter roles differ from the oracle")
	}
	sc := newAliasScopes(ctx, fn.Name, []int{inn.i, out.i, scr.i})
	bar := declBarrier(ctx)
	I, O, S, T, G, N := inn.i, out.i, scr.i, tid.i, gid.i, n.i
	lines := []string{
		fmt.Sprintf("  %%7 = mul i32 %%%d, %%%d", N, G),
		fmt.Sprintf("  %%8 = add i32 %%7, %%%d", T),
		"  %9 = zext i32 %8 to i64",
		fmt.Sprintf("  %%10 = getelementptr inbounds float, float addrspace(1)* %%%d, i64 %%9", I),
		fmt.Sprintf("  %%11 = load float, float addrspace(1)* %%10%s", sc.tail(I, "float", 4, true)),
		fmt.Sprintf("  %%12 = zext i32 %%%d to i64", T),
		fmt.Sprintf("  %%13 = getelementptr inbounds float, float addrspace(3)* %%%d, i64 %%12", S),
		fmt.Sprintf("  store float %%11, float addrspace(3)* %%13%s", sc.tail(S, "float", 4, true)),
		"  " + bar,
		fmt.Sprintf("  %%14 = icmp ult i32 %%%d, 2", N),
		"  br i1 %14, label %15, label %17", "",
		"15:                                               ; preds = %28, %6",
		fmt.Sprintf("  %%16 = icmp eq i32 %%%d, 0", T),
		"  br i1 %16, label %30, label %34", "",
		"17:                                               ; preds = %28, %6",
		fmt.Sprintf("  %%18 = phi i32 [ %%19, %%28 ], [ %%%d, %%6 ]", N),
		"  %19 = lshr i32 %18, 1",
		fmt.Sprintf("  %%20 = icmp ugt i32 %%19, %%%d", T),
		"  br i1 %20, label %21, label %28", "",
		"21:                                               ; preds = %17",
		fmt.Sprintf("  %%22 = add i32 %%19, %%%d", T),
		"  %23 = zext i32 %22 to i64",
		fmt.Sprintf("  %%24 = getelementptr inbounds float, float addrspace(3)* %%%d, i64 %%23", S),
		fmt.Sprintf("  %%25 = load float, float addrspace(3)* %%24%s", sc.tail(S, "float", 4, true)),
		fmt.Sprintf("  %%26 = load float, float addrspace(3)* %%13%s", sc.tail(S, "float", 4, true)),
		"  %27 = fadd fast float %26, %25",
		fmt.Sprintf("  store float %%27, float addrspace(3)* %%13%s", sc.tail(S, "float", 4, true)),
		"  br label %28", "",
		"28:                                               ; preds = %21, %17",
		"  " + bar,
		"  %29 = icmp ult i32 %18, 4",
		"  br i1 %29, label %15, label %17, !llvm.loop #LOOP", "",
		"30:                                               ; preds = %15",
		fmt.Sprintf("  %%31 = zext i32 %%%d to i64", G),
		fmt.Sprintf("  %%32 = getelementptr inbounds float, float addrspace(1)* %%%d, i64 %%31", O),
		fmt.Sprintf("  %%33 = load float, float addrspace(3)* %%%d%s", S, sc.tail(S, "float", 4, true)),
		fmt.Sprintf("  store float %%33, float addrspace(1)* %%32%s", sc.tail(O, "float", 4, true)),
		"  br label %34", "",
		"34:                                               ; preds = %30, %15",
		"  ret void",
	}
	loop := ctx.md.node(`!{!"llvm.loop.mustprogress"}`)
	lp := ctx.md.distinct(fmt.Sprintf("!{§, !%d}", loop))
	params := make([]string, 6)
	params[I] = fmt.Sprintf(`float addrspace(1)* nocapture noundef readonly "air-buffer-no-alias" %%%d`, I)
	params[O] = fmt.Sprintf(`float addrspace(1)* nocapture noundef writeonly "air-buffer-no-alias" %%%d`, O)
	params[S] = fmt.Sprintf(`float addrspace(3)* nocapture noundef "air-buffer-no-alias" %%%d`, S)
	params[T] = fmt.Sprintf("i32 noundef %%%d", T)
	params[G] = fmt.Sprintf("i32 noundef %%%d", G)
	params[N] = fmt.Sprintf("i32 noundef %%%d", N)
	flags := "convergent mustprogress nounwind"
	body := strings.ReplaceAll(strings.Join(lines, "\n"), "#LOOP", fmt.Sprintf("!%d", lp))
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(%s) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, strings.Join(params, ", "), body), flags, 0)
	ptys := make([]string, len(ps))
	ins := make([]string, len(ps))
	for i, r := range ps {
		pt, err := paramTy(r)
		if err != nil {
			return err
		}
		ptys[i] = pt
		m, err := argMD(r)
		if err != nil {
			return err
		}
		ins[i] = m
	}
	ctx.addEntry("air.kernel", fn.Name, "void ("+strings.Join(ptys, ", ")+")*", nil, ins)
	return nil
}

func fcAttrIdx(c MSLConst) (int, error) {
	for _, a := range c.Attrs {
		if a.Name == "function_constant" {
			if len(a.Args) == 0 || a.Args[0] == "" {
				return 0, fmt.Errorf("metal: function constant %s missing index in [[function_constant(...)]]", c.Name)
			}
			v, err := parseNonNegInt(a.Args[0], "function_constant index")
			if err != nil {
				return 0, err
			}
			if v > 65535 {
				return 0, fmt.Errorf("metal: function_constant index %d out of range (0..65535)", v)
			}
			return v, nil
		}
	}
	return 0, fmt.Errorf("metal: function constant %s missing [[function_constant(n)]]", c.Name)
}

func lowerFConst(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, consts []MSLConst) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patFConst, fn.Body, b) {
		return fmt.Errorf("not the function-constant shape")
	}
	nOne, err := bindNum(b, "N_one")
	if err != nil {
		return err
	}
	if nOne != 1.0 {
		return fmt.Errorf("not the function-constant shape")
	}
	by := paramsByName(ps)
	ioP, ok1 := by[bindName(b, "P_io")]
	iP, ok2 := by[bindName(b, "P_i")]
	if !ok1 || !ok2 || len(ps) != 2 || ioP.role != "dev_ptr" || ioP.isCst || ioP.base != "float" || iP.role != "thread_position_in_grid" {
		return fmt.Errorf("function-constant kernel parameters differ from the oracle")
	}
	cs := make(map[string]MSLConst, len(consts))
	fcIdx := make(map[string]int, len(consts))
	for _, c := range consts {
		idx, err := fcAttrIdx(c)
		if err != nil {
			return err
		}
		cs[c.Name] = c
		fcIdx[c.Name] = idx
	}
	gain, ok1 := cs[bindName(b, "P_gain")]
	flag, ok2 := cs[bindName(b, "P_flag")]
	if !ok1 || !ok2 || gain.Type.Base != "float" || flag.Type.Base != "bool" {
		return fmt.Errorf("function constants must be float and bool")
	}
	base := filepath.Base(ctx.src)
	sc := newAliasScopes(ctx, fn.Name, []int{ioP.i})
	mangled := func(c MSLConst) string { return fmt.Sprintf("_ZL%d%s", len(c.Name), c.Name) }
	initName := func(c MSLConst) string {
		suf := "f"
		if c.Type.Base == "bool" {
			suf = "b"
		}
		return fmt.Sprintf("_Z%d%s.MTL_FC_INIT_%d_%s", len(c.Name), c.Name, fcIdx[c.Name], suf)
	}
	order := append([]MSLConst(nil), consts...)
	sort.Slice(order, func(i, j int) bool { return fcIdx[order[i].Name] < fcIdx[order[j].Name] })
	for _, c := range order {
		t, a := "float", 4
		if c.Type.Base == "bool" {
			t, a = "i8", 1
		}
		ctx.globals = append(ctx.globals, fmt.Sprintf("@%s = internal unnamed_addr addrspace(2) global %s undef, align %d", mangled(c), t, a))
		ctx.globals = append(ctx.globals, fmt.Sprintf(`@%s = linkonce_odr hidden local_unnamed_addr addrspace(2) externally_initialized constant %s undef, section "air.fc_initializer", align %d`, initName(c), t, a))
	}
	ctor := "_GLOBAL__sub_I_" + base
	ctx.globals = append(ctx.globals, fmt.Sprintf("@llvm.global_ctors = appending global [1 x { i32, void ()*, i8* }] [{ i32, void ()*, i8* } { i32 65535, void ()* @%s, i8* null }]", ctor))
	fcm := make([]int, 0, len(order))
	fcUsers := make([]FunctionConst, 0, len(order))
	for _, c := range order {
		t := "float"
		if c.Type.Base == "bool" {
			t = "i8"
		}
		fcm = append(fcm, ctx.md.node(fmt.Sprintf(`!{%s addrspace(2)* @%s, !"%s", !"%s", i32 %d}`, t, initName(c), c.Type.Base, c.Name, fcIdx[c.Name])))
		fcUsers = append(fcUsers, FunctionConst{Name: c.Name, Type: c.Type.Base, Index: uint16(fcIdx[c.Name]), Used: true})
	}
	ctx.fconsts = fcm
	ctx.fcUsers[fn.Name] = fcUsers
	rng := ctx.md.node("!{i8 0, i8 2}")
	tb, tf := ctx.tbaa("bool"), ctx.tbaa("float")
	lines := []string{
		fmt.Sprintf("  %%3 = zext i32 %%%d to i64", iP.i),
		fmt.Sprintf("  %%4 = getelementptr inbounds float, float addrspace(1)* %%%d, i64 %%3", ioP.i),
		fmt.Sprintf("  %%5 = load float, float addrspace(1)* %%4%s", sc.tail(ioP.i, "float", 4, true)),
		fmt.Sprintf("  %%6 = load float, float addrspace(2)* @%s, align 4, !tbaa !%d", mangled(gain), tf),
		"  %7 = fmul fast float %6, %5",
		fmt.Sprintf("  %%8 = load i8, i8 addrspace(2)* @%s, align 1, !tbaa !%d, !range !%d", mangled(flag), tb, rng),
		"  %9 = icmp eq i8 %8, 0",
		"  %10 = fadd fast float %7, 1.000000e+00",
		"  %11 = select i1 %9, float %7, float %10",
		fmt.Sprintf("  store float %%11, float addrspace(1)* %%4%s", sc.tail(ioP.i, "float", 4, true)),
		"  ret void",
	}
	flags := "mustprogress nofree norecurse nosync nounwind willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(float addrspace(1)* nocapture noundef \"air-buffer-no-alias\" %%0, i32 noundef %%1) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, strings.Join(lines, "\n")), flags, 0)
	var initL []string
	for k, c := range order {
		idx := k + 1
		t, a, tag := "float", 4, tf
		extra := ""
		if c.Type.Base == "bool" {
			t, a, tag = "i8", 1, tb
			extra = fmt.Sprintf(", !range !%d", rng)
		}
		initL = append(initL, fmt.Sprintf("  %%%d = load %s, %s addrspace(2)* @%s, align %d, !tbaa !%d%s", idx, t, t, initName(c), a, tag, extra))
		initL = append(initL, fmt.Sprintf("  store %s %%%d, %s addrspace(2)* @%s, align %d, !tbaa !%d", t, idx, t, mangled(c), a, tag))
	}
	flags2 := flags + " writeonly"
	ctx.addFunc(fmt.Sprintf("%s\ndefine internal void @%s() #FA section \"air.static_init\" {\n%s\n  ret void\n}\n", fnAttrsComment(flags2), ctor, strings.Join(initL, "\n")), flags2, 0)
	ioMD, err := argMD(ioP)
	if err != nil {
		return err
	}
	iMD, err := argMD(iP)
	if err != nil {
		return err
	}
	ctx.addEntry("air.kernel", fn.Name, "void (float addrspace(1)*, i32)*", nil, []string{ioMD, iMD})
	return nil
}

func fieldAttrID(f MSLField) (int, error) {
	for _, a := range f.Attrs {
		if a.Name == "id" {
			if len(a.Args) == 0 || a.Args[0] == "" {
				return 0, fmt.Errorf("metal: struct field %s missing index in [[id(...)]]", f.Name)
			}
			return parseNonNegInt(a.Args[0], fmt.Sprintf("field %s id", f.Name))
		}
	}
	return 0, fmt.Errorf("metal: struct field %s missing [[id(n)]]", f.Name)
}

func lowerArgBuf(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patArgBuf, fn.Body, b) {
		return fmt.Errorf("not the argument-buffer shape")
	}
	by := paramsByName(ps)
	a, ok1 := by[bindName(b, "P_a")]
	gid, ok2 := by[bindName(b, "P_gid")]
	ti, ok3 := by[bindName(b, "P_i")]
	fields, hasStruct := structs[a.base]
	if !ok1 || !ok2 || !ok3 || len(ps) != 3 || a.role != "dev_ref" || !hasStruct || gid.role != "thread_position_in_grid" || gid.base != "uint2" || ti.role != "thread_index_in_threadgroup" {
		return fmt.Errorf("argument-buffer kernel parameters differ from the oracle")
	}
	type memberKind struct {
		kind  string
		fid   int
		field MSLField
	}
	var kinds []memberKind
	kindOf := make(map[string]string, len(fields))
	counts := map[string]int{}
	for _, f := range fields {
		fid, err := fieldAttrID(f)
		if err != nil {
			return err
		}
		switch {
		case f.Type.Base == "float" && hasStr(f.Type.Quals, "device") && hasStr(f.Type.Quals, "*"):
			kinds = append(kinds, memberKind{"data", fid, f})
			kindOf[f.Name] = "data"
			counts["data"]++
		case f.Type.Base == "float" && hasStr(f.Type.Quals, "constant") && hasStr(f.Type.Quals, "&"):
			kinds = append(kinds, memberKind{"scale", fid, f})
			kindOf[f.Name] = "scale"
			counts["scale"]++
		case f.Type.Base == "texture2d" && len(f.Type.Targs) == 2 && f.Type.Targs[0] == "float" && f.Type.Targs[1] == "access::read":
			kinds = append(kinds, memberKind{"tex", fid, f})
			kindOf[f.Name] = "tex"
			counts["tex"]++
		default:
			return fmt.Errorf("struct member %s: only device float *, constant float & and texture2d<float, access::read>", f.Name)
		}
	}
	if counts["data"] != 1 || counts["scale"] != 1 || counts["tex"] != 1 {
		return fmt.Errorf("expected one data, scale and tex member")
	}
	if kindOf[bindName(b, "P_data")] != "data" || kindOf[bindName(b, "P_tex")] != "tex" || kindOf[bindName(b, "P_scale")] != "scale" {
		return fmt.Errorf("member roles differ from the oracle")
	}
	sn := a.base
	var sty []string
	pos := make(map[string]int, len(kinds))
	for j, mk := range kinds {
		pos[mk.kind] = j
		switch mk.kind {
		case "data":
			sty = append(sty, "float addrspace(1)*")
		case "scale":
			sty = append(sty, "float addrspace(2)*")
		case "tex":
			sty = append(sty, `%"struct.metal::texture2d"`)
		}
	}
	ctx.addType(fmt.Sprintf("%%struct.%s = type { %s }", sn, strings.Join(sty, ", ")))
	ctx.addType(`%"struct.metal::texture2d" = type { %struct._texture_2d_t addrspace(1)* }`)
	ctx.addType(texTypeName + " = type opaque")
	ctx.addType(sampTypeName + " = type opaque")
	size := 8 * len(kinds)
	sc := newAliasScopes(ctx, fn.Name, []int{0})
	own := ctx.md.node(fmt.Sprintf("!{!%d}", sc.sc[0]))
	root := ctx.md.node(`!{!"Simple C++ TBAA"}`)
	char := ctx.md.node(fmt.Sprintf(`!{!"omnipotent char", !%d, i64 0}`, root))
	anyp := ctx.md.node(fmt.Sprintf(`!{!"any pointer", !%d, i64 0}`, char))
	texInner := ctx.md.node(fmt.Sprintf(`!{!"__metal_texture_2d_t", !%d, i64 0}`, char))
	texn := ctx.md.node(fmt.Sprintf(`!{!"_ZTSN5metal9texture2dIfLNS_6accessE1ELNS_16memory_coherenceE0EvEE", !%d, i64 0}`, texInner))
	var members []string
	for k, mk := range kinds {
		if mk.kind == "tex" {
			members = append(members, fmt.Sprintf("!%d, i64 %d", texn, 8*k))
		} else {
			members = append(members, fmt.Sprintf("!%d, i64 %d", anyp, 8*k))
		}
	}
	snode := ctx.md.node(fmt.Sprintf(`!{!"_ZTS%d%s", %s}`, len(sn), sn, strings.Join(members, ", ")))
	tagTex := ctx.md.node(fmt.Sprintf("!{!%d, !%d, i64 0}", texn, texInner))
	tag := func(k int) int { return ctx.md.node(fmt.Sprintf("!{!%d, !%d, i64 %d}", snode, anyp, 8*k)) }
	ftag := ctx.tbaa("float")
	S := "%struct." + sn
	lines := []string{
		fmt.Sprintf("  %%4 = getelementptr inbounds %s, %s addrspace(1)* %%0, i64 0, i32 %d, i32 0", S, S, pos["tex"]),
		fmt.Sprintf("  %%5 = load %s addrspace(1)*, %s addrspace(1)* addrspace(1)* %%4, align 8, !tbaa !%d, !alias.scope !%d", texTypeName, texTypeName, tagTex, own),
		fmt.Sprintf("  %%6 = tail call %s addrspace(2)* @air.get_read_sampler() %s", sampTypeName, callAttrMarker("inaccessiblememonly nounwind readonly willreturn")),
		fmt.Sprintf("  %%7 = tail call { <4 x float>, i8 } @air.read_texture_2d.v4f32(%s addrspace(1)* nocapture readonly %%5, %s addrspace(2)* %%6, <2 x i32> %%1, <2 x i32> zeroinitializer, i32 0, i32 1) %s", texTypeName, sampTypeName, callAttrMarker("argmemonly nounwind readonly willreturn")),
		"  %8 = extractvalue { <4 x float>, i8 } %7, 0",
		"  %9 = extractelement <4 x float> %8, i64 0",
		fmt.Sprintf("  %%10 = getelementptr inbounds %s, %s addrspace(1)* %%0, i64 0, i32 %d", S, S, pos["scale"]),
		fmt.Sprintf("  %%11 = load float addrspace(2)*, float addrspace(2)* addrspace(1)* %%10, align 8, !tbaa !%d, !alias.scope !%d", tag(pos["scale"]), own),
		fmt.Sprintf("  %%12 = load float, float addrspace(2)* %%11, align 4, !tbaa !%d", ftag),
		"  %13 = fmul fast float %9, %12",
		fmt.Sprintf("  %%14 = getelementptr inbounds %s, %s addrspace(1)* %%0, i64 0, i32 %d", S, S, pos["data"]),
		fmt.Sprintf("  %%15 = load float addrspace(1)*, float addrspace(1)* addrspace(1)* %%14, align 8, !tbaa !%d, !alias.scope !%d", tag(pos["data"]), own),
		fmt.Sprintf("  %%16 = zext i32 %%%d to i64", ti.i),
		"  %17 = getelementptr inbounds float, float addrspace(1)* %15, i64 %16",
		fmt.Sprintf("  store float %%13, float addrspace(1)* %%17, align 4, !tbaa !%d", ftag),
		"  ret void",
	}
	ctx.addDecl("get_sampler", fmt.Sprintf("declare %s addrspace(2)* @air.get_read_sampler() local_unnamed_addr #FA", sampTypeName), "inaccessiblememonly mustprogress nofree nounwind readonly willreturn", false)
	flags := "mustprogress nofree nounwind willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(%s addrspace(1)* nocapture noundef readonly align 8 dereferenceable(%d) \"air-buffer-no-alias\" %%0, <2 x i32> noundef %%1, i32 noundef %%2) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, S, size, strings.Join(lines, "\n")), flags, 128)
	ctx.addDecl("read_texture", fmt.Sprintf("declare { <4 x float>, i8 } @air.read_texture_2d.v4f32(%s addrspace(1)* nocapture readonly, %s addrspace(2)*, <2 x i32>, <2 x i32>, i32, i32) local_unnamed_addr #FA", texTypeName, sampTypeName), "argmemonly mustprogress nofree nounwind readonly willreturn", false)
	const texfmt = "texture2d<float, read>"
	tname := map[string]string{"data": "float", "scale": "float", "tex": texfmt}
	var infoParts []string
	for j, mk := range kinds {
		var sub string
		switch mk.kind {
		case "data":
			sub = fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.location_index", i32 %d, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"%s"}`, mk.fid, mk.fid, mk.field.Name)
		case "scale":
			sub = fmt.Sprintf(`!{i32 %d, !"air.buffer", !"air.buffer_size", i32 4, !"air.location_index", i32 %d, i32 1, !"air.read", !"air.address_space", i32 2, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"float", !"air.arg_name", !"%s"}`, mk.fid, mk.fid, mk.field.Name)
		default:
			sub = fmt.Sprintf(`!{i32 %d, !"air.texture", !"air.location_index", i32 %d, i32 1, !"air.read", !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, mk.fid, mk.fid, texfmt, mk.field.Name)
		}
		snID := ctx.md.node(sub)
		infoParts = append(infoParts, fmt.Sprintf(`i32 %d, i32 8, i32 0, !"%s", !"%s", !"air.indirect_argument", !%d`, 8*j, tname[mk.kind], mk.field.Name, snID))
	}
	infon := ctx.md.node("!{" + strings.Join(infoParts, ", ") + "}")
	aMD := fmt.Sprintf(`!{i32 0, !"air.indirect_buffer", !"air.buffer_size", i32 %d, !"air.location_index", i32 %d, i32 1, !"air.read_write", !"air.address_space", i32 1, !"air.struct_type_info", !%d, !"air.arg_type_size", i32 %d, !"air.arg_type_align_size", i32 8, !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, size, a.loc, infon, size, sn, a.name)
	gidMD, _ := argMD(gid)
	tiMD, _ := argMD(ti)
	ctx.addEntry("air.kernel", fn.Name, fmt.Sprintf("void (%s addrspace(1)*, <2 x i32>, i32)*", S), nil, []string{aMD, gidMD, tiMD})
	return nil
}

func declLifetimes(ctx *lowerCtx) {
	f := "argmemonly nocallback nofree nosync nounwind willreturn"
	ctx.addDecl("ls", "declare void @llvm.lifetime.start.p0i8(i64 immarg, i8* nocapture) #FA", f, false)
	ctx.addDecl("le", "declare void @llvm.lifetime.end.p0i8(i64 immarg, i8* nocapture) #FA", f, false)
}

func hasFieldAttr(f MSLField, name string) bool {
	for _, a := range f.Attrs {
		if a.Name == name && len(a.Args) == 0 {
			return true
		}
	}
	return false
}

func lowerVertexArray(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField) error {
	if len(ps) != 1 || ps[0].role != "vertex_id" || ps[0].base != "uint" {
		return fmt.Errorf("array vertex shaders take exactly `uint vid [[vertex_id]]`")
	}
	if len(fn.Body) < 2 {
		return fmt.Errorf("expected `const float2 p[N] = {...};` first")
	}
	d := fn.Body[0]
	if d.Kind != "decl" || d.Type.Base != "float2" || d.ArrayLen == nil || d.Init == nil || d.Init.Kind != "brace" || !hasStr(d.Type.Quals, "const") {
		return fmt.Errorf("expected `const float2 p[N] = {...};` first")
	}
	pn, vname := d.Name, ps[0].name
	var elems [][2]float64
	for _, e := range d.Init.Args {
		if e.Kind != "call" || e.LHS == nil || e.LHS.Kind != "id" || e.LHS.Text != "float2" || len(e.Args) != 2 {
			return fmt.Errorf("array elements must be float2(a, b)")
		}
		a, err := constFloat(&e.Args[0])
		if err != nil {
			return err
		}
		b, err := constFloat(&e.Args[1])
		if err != nil {
			return err
		}
		elems = append(elems, [2]float64{a, b})
	}
	if d.ArrayLen.Kind != "num" || d.ArrayLen.Text != strconv.Itoa(len(elems)) {
		return fmt.Errorf("the array length must equal the initialiser count")
	}
	N := len(elems)
	AT := fmt.Sprintf("[%d x <2 x float>]", N)
	isPVid := func(e *MSLNode) bool {
		return e != nil && e.Kind == "idx" && e.LHS != nil && e.LHS.Kind == "id" && e.LHS.Text == pn && e.RHS != nil && e.RHS.Kind == "id" && e.RHS.Text == vname
	}
	posExpr := func(e *MSLNode) ([2]float64, error) {
		if e != nil && e.Kind == "call" && e.LHS != nil && e.LHS.Kind == "id" && e.LHS.Text == "float4" && len(e.Args) == 3 && isPVid(&e.Args[0]) {
			z, err := constFloat(&e.Args[1])
			if err != nil {
				return [2]float64{}, err
			}
			w, err := constFloat(&e.Args[2])
			if err != nil {
				return [2]float64{}, err
			}
			return [2]float64{z, w}, nil
		}
		return [2]float64{}, fmt.Errorf("expected float4(p[vid], z, w)")
	}
	rest := fn.Body[1:]
	var zw [2]float64
	var retT string
	var width int
	var outs []string
	hasExtra := false
	var extraK, extraB float64
	if len(rest) == 1 && rest[0].Kind == "return" {
		var err error
		zw, err = posExpr(rest[0].RHS)
		if err != nil {
			return err
		}
		retT, width = "<4 x float>", 128
		outs = []string{`!{!"air.position", !"air.arg_type_name", !"float4"}`}
	} else {
		if len(rest) != 4 || rest[0].Kind != "decl" || rest[0].Init != nil || rest[3].Kind != "return" || rest[3].RHS == nil || rest[3].RHS.Kind != "id" || rest[3].RHS.Text != rest[0].Name {
			return fmt.Errorf("expected `Out o; o.position = ...; o.uv = ...; return o;`")
		}
		fields, ok := structs[rest[0].Type.Base]
		if !ok || len(fields) != 2 || fields[0].Type.Base != "float4" || fields[1].Type.Base != "float2" || !hasFieldAttr(fields[0], "position") {
			return fmt.Errorf("the output struct must be {float4 position [[position]]; float2 member;}")
		}
		on := rest[0].Name
		a1, a2 := rest[1], rest[2]
		if a1.Kind != "assign" || a1.Text != "=" || a1.LHS == nil || a1.LHS.Kind != "mem" || a1.LHS.LHS == nil || a1.LHS.LHS.Kind != "id" || a1.LHS.LHS.Text != on || a1.LHS.Name != fields[0].Name {
			return fmt.Errorf("position must be assigned first")
		}
		var err error
		zw, err = posExpr(a1.RHS)
		if err != nil {
			return err
		}
		k := a2.RHS
		if a2.Kind != "assign" || a2.Text != "=" || a2.LHS == nil || a2.LHS.Kind != "mem" || a2.LHS.LHS == nil || a2.LHS.LHS.Kind != "id" || a2.LHS.LHS.Text != on || a2.LHS.Name != fields[1].Name ||
			k == nil || k.Kind != "bin" || k.Text != "+" || k.RHS == nil || k.RHS.Kind != "num" || k.LHS == nil || k.LHS.Kind != "bin" || k.LHS.Text != "*" || !isPVid(k.LHS.LHS) || k.LHS.RHS == nil || k.LHS.RHS.Kind != "num" {
			return fmt.Errorf("the second member must be `p[vid] * K + B`")
		}
		extraK, err = constFloat(k.LHS.RHS)
		if err != nil {
			return err
		}
		extraB, err = constFloat(k.RHS)
		if err != nil {
			return err
		}
		hasExtra = true
		retT, width = "<{ <4 x float>, <2 x float> }>", 0
		mem := fields[1].Name
		outs = []string{
			fmt.Sprintf(`!{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"%s"}`, fields[0].Name),
			fmt.Sprintf(`!{!"air.vertex_output", !"generated(%d%s%s)", !"air.arg_type_name", !"float2", !"air.arg_name", !"%s"}`, len(mem), mem, mslMangle["float2"], mem),
		}
	}
	declLifetimes(ctx)
	tb := ctx.tbaa("float2")
	f2 := func(a, b float64) (string, error) {
		sa, err := formatFloatVal(a)
		if err != nil {
			return "", err
		}
		sb, err := formatFloatVal(b)
		if err != nil {
			return "", err
		}
		return fmt.Sprintf("<float %s, float %s>", sa, sb), nil
	}
	lines := []string{
		fmt.Sprintf("  %%2 = alloca %s, align 8", AT),
		fmt.Sprintf("  %%3 = bitcast %s* %%2 to i8*", AT),
		fmt.Sprintf("  call void @llvm.lifetime.start.p0i8(i64 %d, i8* nonnull %%3) %s", 8*N, callAttrMarker("nounwind")),
	}
	v := 4
	for k, el := range elems {
		s, err := f2(el[0], el[1])
		if err != nil {
			return err
		}
		lines = append(lines, fmt.Sprintf("  %%%d = getelementptr inbounds %s, %s* %%2, i64 0, i64 %d", v, AT, AT, k))
		lines = append(lines, fmt.Sprintf("  store <2 x float> %s, <2 x float>* %%%d, align 8", s, v))
		v++
	}
	sz, err := formatFloatVal(zw[0])
	if err != nil {
		return err
	}
	sw, err := formatFloatVal(zw[1])
	if err != nil {
		return err
	}
	ld := v + 2
	lines = append(lines,
		fmt.Sprintf("  %%%d = zext i32 %%0 to i64", v),
		fmt.Sprintf("  %%%d = getelementptr inbounds %s, %s* %%2, i64 0, i64 %%%d", v+1, AT, AT, v),
		fmt.Sprintf("  %%%d = load <2 x float>, <2 x float>* %%%d, align 8, !tbaa !%d", ld, v+1, tb),
	)
	v += 3
	pos := v + 1
	lines = append(lines,
		fmt.Sprintf("  %%%d = shufflevector <2 x float> %%%d, <2 x float> poison, <4 x i32> <i32 0, i32 1, i32 undef, i32 undef>", v, ld),
		fmt.Sprintf("  %%%d = shufflevector <4 x float> %%%d, <4 x float> <float poison, float poison, float %s, float %s>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>", pos, v, sz, sw),
	)
	v += 2
	uv := 0
	if hasExtra {
		sk, err := f2(extraK, extraK)
		if err != nil {
			return err
		}
		sb, err := f2(extraB, extraB)
		if err != nil {
			return err
		}
		uv = v + 1
		lines = append(lines,
			fmt.Sprintf("  %%%d = fmul fast <2 x float> %%%d, %s", v, ld, sk),
			fmt.Sprintf("  %%%d = fadd fast <2 x float> %%%d, %s", uv, v, sb),
		)
		v += 2
	}
	lines = append(lines, fmt.Sprintf("  call void @llvm.lifetime.end.p0i8(i64 %d, i8* nonnull %%3) %s", 8*N, callAttrMarker("nounwind")))
	if hasExtra {
		lines = append(lines,
			fmt.Sprintf("  %%%d = insertvalue %s undef, <4 x float> %%%d, 0", v, retT, pos),
			fmt.Sprintf("  %%%d = insertvalue %s %%%d, <2 x float> %%%d, 1", v+1, retT, v, uv),
			fmt.Sprintf("  ret %s %%%d", retT, v+1),
		)
	} else {
		lines = append(lines, fmt.Sprintf("  ret <4 x float> %%%d", pos))
	}
	flags := "mustprogress nofree nosync nounwind readnone willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine %s @%s(i32 noundef %%0) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), retT, fn.Name, strings.Join(lines, "\n")), flags, width)
	vidMD, _ := argMD(ps[0])
	ctx.addEntry("air.vertex", fn.Name, retT+" (i32)*", outs, []string{vidMD})
	return nil
}

func lowerVertexBuffer(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField) error {
	if len(ps) != 2 || ps[0].role != "vertex_id" || ps[1].role != "const_ptr" || ps[1].base != "float4" {
		return fmt.Errorf("expected (uint vid [[vertex_id]], constant float4 *v [[buffer(n)]])")
	}
	vid, cp := ps[0], ps[1]
	body := fn.Body
	if len(body) != 4 || body[0].Kind != "decl" || body[0].Init != nil || body[3].Kind != "return" || body[3].RHS == nil || body[3].RHS.Kind != "id" || body[3].RHS.Text != body[0].Name {
		return fmt.Errorf("expected `Out o; ...; return o;`")
	}
	fields, ok := structs[body[0].Type.Base]
	if !ok || len(fields) != 2 || fields[0].Type.Base != "float4" || fields[1].Type.Base != "float2" {
		return fmt.Errorf("the output struct must be {float4 position; float2 member;}")
	}
	on := body[0].Name
	a1, a2 := body[1], body[2]
	isElem := func(e *MSLNode) bool {
		return e != nil && e.Kind == "idx" && e.LHS != nil && e.LHS.Kind == "id" && e.LHS.Text == cp.name && e.RHS != nil && e.RHS.Kind == "id" && e.RHS.Text == vid.name
	}
	if a1.Kind != "assign" || a1.Text != "=" || a1.LHS == nil || a1.LHS.Kind != "mem" || a1.LHS.LHS == nil || a1.LHS.LHS.Text != on || a1.LHS.Name != fields[0].Name ||
		a1.RHS == nil || a1.RHS.Kind != "call" || a1.RHS.LHS == nil || a1.RHS.LHS.Text != "float4" || len(a1.RHS.Args) != 3 ||
		a1.RHS.Args[0].Kind != "mem" || !isElem(a1.RHS.Args[0].LHS) || a1.RHS.Args[0].Name != "xy" {
		return fmt.Errorf("position must be float4(v[vid].xy, z, w)")
	}
	z, err := constFloat(&a1.RHS.Args[1])
	if err != nil {
		return err
	}
	w, err := constFloat(&a1.RHS.Args[2])
	if err != nil {
		return err
	}
	if a2.Kind != "assign" || a2.Text != "=" || a2.LHS == nil || a2.LHS.Kind != "mem" || a2.LHS.LHS == nil || a2.LHS.LHS.Text != on || a2.LHS.Name != fields[1].Name ||
		a2.RHS == nil || a2.RHS.Kind != "mem" || !isElem(a2.RHS.LHS) || a2.RHS.Name != "zw" {
		return fmt.Errorf("the second member must be v[vid].zw")
	}
	sz, err := formatFloatVal(z)
	if err != nil {
		return err
	}
	sw, err := formatFloatVal(w)
	if err != nil {
		return err
	}
	sc := newAliasScopes(ctx, fn.Name, []int{cp.i})
	own := ctx.md.node(fmt.Sprintf("!{!%d}", sc.sc[cp.i]))
	const R = "<{ <4 x float>, <2 x float> }>"
	lines := []string{
		"  %3 = zext i32 %0 to i64",
		fmt.Sprintf("  %%4 = getelementptr inbounds <4 x float>, <4 x float> addrspace(2)* %%%d, i64 %%3", cp.i),
		fmt.Sprintf("  %%5 = load <4 x float>, <4 x float> addrspace(2)* %%4, align 16, !alias.scope !%d", own),
		fmt.Sprintf("  %%6 = shufflevector <4 x float> %%5, <4 x float> <float poison, float poison, float %s, float %s>, <4 x i32> <i32 0, i32 1, i32 6, i32 7>", sz, sw),
		"  %7 = shufflevector <4 x float> %5, <4 x float> poison, <2 x i32> <i32 2, i32 3>",
		fmt.Sprintf("  %%8 = insertvalue %s undef, <4 x float> %%6, 0", R),
		fmt.Sprintf("  %%9 = insertvalue %s %%8, <2 x float> %%7, 1", R),
		fmt.Sprintf("  ret %s %%9", R),
	}
	flags := "mustprogress nofree norecurse nosync nounwind readnone willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine %s @%s(i32 noundef %%0, <4 x float> addrspace(2)* nocapture noundef readonly \"air-buffer-no-alias\" %%1) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), R, fn.Name, strings.Join(lines, "\n")), flags, 0)
	mem := fields[1].Name
	outs := []string{
		fmt.Sprintf(`!{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"%s"}`, fields[0].Name),
		fmt.Sprintf(`!{!"air.vertex_output", !"generated(%d%s%s)", !"air.arg_type_name", !"float2", !"air.arg_name", !"%s"}`, len(mem), mem, mslMangle["float2"], mem),
	}
	vidMD, _ := argMD(vid)
	cpMD, _ := argMD(cp)
	ctx.addEntry("air.vertex", fn.Name, R+" (i32, <4 x float> addrspace(2)*)*", outs, []string{vidMD, cpMD})
	return nil
}

func declSampleTexture(ctx *lowerCtx) string {
	ctx.addType(texTypeName + " = type opaque")
	ctx.addType(sampTypeName + " = type opaque")
	f := "argmemonly convergent mustprogress nofree nounwind readonly willreturn"
	ctx.addDecl("sample", fmt.Sprintf("declare { <4 x float>, i8 } @air.sample_texture_2d.v4f32(%s addrspace(1)* nocapture readonly, %s addrspace(2)* nocapture readonly, <2 x float>, i1, <2 x i32>, i1, float, float, i32) local_unnamed_addr #FA", texTypeName, sampTypeName), f, false)
	return "argmemonly convergent nounwind readonly willreturn"
}

func lowerFragment(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField) error {
	outMD := []string{`!{!"air.render_target", i32 0, i32 0, !"air.arg_type_name", !"float4"}`}
	b := make(map[string]MSLNode)
	if matchNodes(patSample, fn.Body, b) {
		by := paramsByName(ps)
		si, ok1 := by[bindName(b, "P_in")]
		t, ok2 := by[bindName(b, "P_t")]
		smp, ok3 := by[bindName(b, "P_s")]
		if !ok1 || !ok2 || !ok3 || len(ps) != 3 || ps[0].i != si.i || si.role != "stage_in" || t.role != "texture" || len(t.targs) != 1 || t.targs[0] != "float" || smp.role != "sampler" {
			return fmt.Errorf("fragment parameters differ from the oracle")
		}
		fields := structs[si.base]
		if len(fields) != 2 || fields[0].Type.Base != "float4" || fields[1].Type.Base != "float2" || fields[1].Name != bindName(b, "P_uv") {
			return fmt.Errorf("stage_in struct must be {float4 position; float2 uv;} sampled at the second member")
		}
		mem := fields[1].Name
		gen := fmt.Sprintf("generated(%d%s%s)", len(mem), mem, mslMangle["float2"])
		cattr := declSampleTexture(ctx)
		dom := ctx.md.distinct(fmt.Sprintf(`!{§, !"air-alias-scopes(%s)"}`, fn.Name))
		st := ctx.md.distinct(fmt.Sprintf(`!{§, !%d, !"air-alias-scope-textures"}`, dom))
		ss := ctx.md.distinct(fmt.Sprintf(`!{§, !%d, !"air-alias-scope-samplers"}`, dom))
		both := ctx.md.node(fmt.Sprintf("!{!%d, !%d}", st, ss))
		lines := []string{
			fmt.Sprintf("  %%5 = tail call { <4 x float>, i8 } @air.sample_texture_2d.v4f32(%s addrspace(1)* nocapture readonly %%2, %s addrspace(2)* nocapture readonly %%3, <2 x float> %%1, i1 true, <2 x i32> zeroinitializer, i1 false, float 0.000000e+00, float 0.000000e+00, i32 0) %s, !alias.scope !%d", texTypeName, sampTypeName, callAttrMarker(cattr), both),
			"  %6 = extractvalue { <4 x float>, i8 } %5, 0",
			"  ret <4 x float> %6",
		}
		flags := "argmemonly convergent mustprogress nofree nounwind readonly willreturn"
		ctx.addFunc(fmt.Sprintf("%s\ndefine <4 x float> @%s(<4 x float> %%0, <2 x float> %%1, %s addrspace(1)* nocapture readonly %%2, %s addrspace(2)* nocapture readonly %%3) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, texTypeName, sampTypeName, strings.Join(lines, "\n")), flags, 128)
		ins := []string{
			fmt.Sprintf(`!{i32 0, !"air.position", !"air.center", !"air.no_perspective", !"air.arg_type_name", !"float4", !"air.arg_name", !"%s", !"air.arg_unused"}`, fields[0].Name),
			fmt.Sprintf(`!{i32 1, !"air.fragment_input", !"%s", !"air.center", !"air.perspective", !"air.arg_type_name", !"float2", !"air.arg_name", !"%s"}`, gen, mem),
			fmt.Sprintf(`!{i32 2, !"air.texture", !"air.location_index", i32 %d, i32 1, !"air.sample", !"air.arg_type_name", !"texture2d<float, sample>", !"air.arg_name", !"%s"}`, t.loc, t.name),
			fmt.Sprintf(`!{i32 3, !"air.sampler", !"air.location_index", i32 %d, i32 1, !"air.arg_type_name", !"sampler", !"air.arg_name", !"%s"}`, smp.loc, smp.name),
		}
		ctx.addEntry("air.fragment", fn.Name, fmt.Sprintf("<4 x float> (<4 x float>, <2 x float>, %s addrspace(1)*, %s addrspace(2)*)*", texTypeName, sampTypeName), outMD, ins)
		return nil
	}
	b = make(map[string]MSLNode)
	if matchNodes(patRetBuf, fn.Body, b) && b["P_c"].Kind == "id" {
		c, ok := paramsByName(ps)[bindName(b, "P_c")]
		if len(ps) != 1 || !ok || c.role != "const_ref" || c.base != "float4" {
			return fmt.Errorf("expected `constant float4 &c [[buffer(n)]]`")
		}
		sc := newAliasScopes(ctx, fn.Name, []int{0})
		lines := []string{
			fmt.Sprintf("  %%2 = load <4 x float>, <4 x float> addrspace(2)* %%0%s", sc.tail(0, "float4", 16, true)),
			"  ret <4 x float> %2",
		}
		flags := "mustprogress nofree norecurse nosync nounwind readnone willreturn"
		ctx.addFunc(fmt.Sprintf("%s\ndefine <4 x float> @%s(<4 x float> addrspace(2)* nocapture noundef readonly align 16 dereferenceable(16) \"air-buffer-no-alias\" %%0) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, strings.Join(lines, "\n")), flags, 128)
		cMD, _ := argMD(c)
		ctx.addEntry("air.fragment", fn.Name, "<4 x float> (<4 x float> addrspace(2)*)*", outMD, []string{cMD})
		return nil
	}
	b = make(map[string]MSLNode)
	if matchNodes(patRetConst, fn.Body, b) && len(ps) == 0 {
		c, err := formatFloat(b["N_c"].Text)
		if err != nil {
			return err
		}
		flags := "mustprogress nofree norecurse nosync nounwind readnone willreturn"
		ctx.addFunc(fmt.Sprintf("%s\ndefine <4 x float> @%s() local_unnamed_addr #FA {\n  ret <4 x float> <float %s, float %s, float %s, float %s>\n}\n", fnAttrsComment(flags), fn.Name, c, c, c, c), flags, 128)
		ctx.addEntry("air.fragment", fn.Name, "<4 x float> ()*", outMD, nil)
		return nil
	}
	return fmt.Errorf("fragment body is none of: `return t.sample(s, in.uv);`, `return constant_float4_ref;`, `return float4(c);`")
}

func payloadTypes(ctx *lowerCtx, structs map[string][]MSLField, sname string) (string, error) {
	f, ok := structs[sname]
	if !ok || len(f) != 1 || f[0].Type.Base != "uint" || len(f[0].Attrs) > 0 || len(f[0].Type.Quals) > 0 {
		return "", fmt.Errorf("a payload must be a struct with one uint member")
	}
	ctx.addType(fmt.Sprintf("%%struct.%s = type { i32 }", sname))
	return f[0].Name, nil
}

func payloadTag(ctx *lowerCtx, sname string) int {
	root := ctx.md.node(`!{!"Simple C++ TBAA"}`)
	char := ctx.md.node(fmt.Sprintf(`!{!"omnipotent char", !%d, i64 0}`, root))
	i := ctx.md.node(fmt.Sprintf(`!{!"int", !%d, i64 0}`, char))
	st := ctx.md.node(fmt.Sprintf(`!{!"_ZTS%d%s", !%d, i64 0}`, len(sname), sname, i))
	return ctx.md.node(fmt.Sprintf("!{!%d, !%d, i64 0}", st, i))
}

func payloadEntryMD(ctx *lowerCtx, r paramInfo, sname, member string) string {
	sti := ctx.md.node(fmt.Sprintf(`!{i32 0, i32 4, i32 0, !"uint", !"%s"}`, member))
	return fmt.Sprintf(`!{i32 %d, !"air.payload", !"air.struct_type_info", !%d, !"air.arg_type_size", i32 4, !"air.arg_type_align_size", i32 4, !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, r.i, sti, sname, r.name)
}

func lowerObject(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patObject, fn.Body, b) {
		return fmt.Errorf("not the object shape")
	}
	nZero, err := bindNum(b, "N_zero")
	if err != nil {
		return err
	}
	if nZero != 0 {
		return fmt.Errorf("not the object shape")
	}
	by := paramsByName(ps)
	pl, ok1 := by[bindName(b, "P_pl")]
	grid, ok2 := by[bindName(b, "P_grid")]
	tid, ok3 := by[bindName(b, "P_tid")]
	if !ok1 || !ok2 || !ok3 || len(ps) != 3 || ps[0].i != pl.i || ps[1].i != grid.i || ps[2].i != tid.i ||
		pl.role != "payload" || pl.isCst || !hasStr(pl.quals, "&") || grid.role != "mesh_grid" || tid.role != "thread_index_in_threadgroup" {
		return fmt.Errorf("object parameters differ from the oracle")
	}
	sn := pl.base
	member, err := payloadTypes(ctx, structs, sn)
	if err != nil {
		return err
	}
	if member != bindName(b, "P_count") {
		return fmt.Errorf("the payload member must be the one written")
	}
	cnt, err := bindInt(b, "N_cnt")
	if err != nil {
		return err
	}
	dx, err := bindInt(b, "N_x")
	if err != nil {
		return err
	}
	dy, err := bindInt(b, "N_y")
	if err != nil {
		return err
	}
	dz, err := bindInt(b, "N_z")
	if err != nil {
		return err
	}
	ctx.addType(gridTypeName + " = type opaque")
	tag := payloadTag(ctx, sn)
	G := gridTypeName + " addrspace(3)*"
	lines := []string{
		fmt.Sprintf("  %%4 = icmp eq i32 %%%d, 0", tid.i),
		"  br i1 %4, label %5, label %7", "",
		"5:                                                ; preds = %3",
		fmt.Sprintf("  %%6 = getelementptr inbounds %%struct.%s, %%struct.%s addrspace(6)* %%0, i64 0, i32 0", sn, sn),
		fmt.Sprintf("  store i32 %d, i32 addrspace(6)* %%6, align 4, !tbaa !%d", cnt, tag),
		fmt.Sprintf("  tail call void @air.set_threadgroups_per_grid_mesh_properties(%s nocapture %%1, <3 x i32> <i32 %d, i32 %d, i32 %d>) %s", G, dx, dy, dz, callAttrMarker("argmemonly nounwind willreturn")),
		"  br label %7", "",
		"7:                                                ; preds = %5, %3",
		"  ret void",
	}
	flags := "mustprogress nounwind willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(%%struct.%s addrspace(6)* nocapture noundef writeonly align 4 dereferenceable(4) %%0, %s %%1, i32 noundef %%2) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, sn, G, strings.Join(lines, "\n")), flags, 96)
	ctx.addDecl("set_threadgroups", fmt.Sprintf("declare void @air.set_threadgroups_per_grid_mesh_properties(%s nocapture, <3 x i32>) local_unnamed_addr #FA", G), "argmemonly mustprogress nounwind willreturn", true)
	gmd := fmt.Sprintf(`!{i32 1, !"air.mesh_grid_properties", !"air.arg_type_name", !"mesh_grid_properties", !"air.arg_name", !"%s"}`, grid.name)
	tidMD, _ := argMD(tid)
	ctx.addEntry("air.object", fn.Name, fmt.Sprintf("void (%%struct.%s addrspace(6)*, %s, i32)*", sn, G), nil, []string{payloadEntryMD(ctx, pl, sn, member), gmd, tidMD})
	return nil
}

func lowerMesh(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField, usings map[string]MSLType) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patMesh, fn.Body, b) {
		return fmt.Errorf("not the mesh shape")
	}
	by := paramsByName(ps)
	m, ok1 := by[bindName(b, "P_m")]
	tid, ok2 := by[bindName(b, "P_tid")]
	if !ok1 || !ok2 || len(ps) != 2 || ps[0].i != m.i || m.role != "mesh" || tid.role != "thread_index_in_threadgroup" {
		return fmt.Errorf("mesh parameters differ from the oracle")
	}
	nZero, err := bindNum(b, "N_zero")
	if err != nil {
		return err
	}
	if nZero != 0 {
		return fmt.Errorf("mesh parameters differ from the oracle")
	}
	ta := usings[m.base].Targs
	if len(ta) < 5 || ta[0] != bindName(b, "P_V") || ta[1] != "void" || ta[4] != "topology::triangle" {
		return fmt.Errorf("expected mesh<V, void, nv, np, topology::triangle>")
	}
	fields := structs[ta[0]]
	if len(fields) != 1 || fields[0].Type.Base != "float4" || fields[0].Name != bindName(b, "P_pos") {
		return fmt.Errorf("the vertex type must be {float4 position [[position]];}")
	}
	nv, err := parseNonNegInt(ta[2], "mesh max vertex count")
	if err != nil {
		return err
	}
	np, err := parseNonNegInt(ta[3], "mesh max primitive count")
	if err != nil {
		return err
	}
	nOff, err := bindNum(b, "N_off")
	if err != nil {
		return err
	}
	nZ, err := bindNum(b, "N_z")
	if err != nil {
		return err
	}
	nW, err := bindNum(b, "N_w")
	if err != nil {
		return err
	}
	off, err := formatFloatVal(-nOff)
	if err != nil {
		return err
	}
	sz, err := formatFloatVal(nZ)
	if err != nil {
		return err
	}
	sw, err := formatFloatVal(nW)
	if err != nil {
		return err
	}
	cmp, err := bindInt(b, "N_cnt")
	if err != nil {
		return err
	}
	mask, err := bindInt(b, "N_mask")
	if err != nil {
		return err
	}
	prim, err := bindInt(b, "N_prim")
	if err != nil {
		return err
	}
	M := meshTypeName + " addrspace(7)*"
	ctx.addType(meshTypeName + " = type opaque")
	convAttr := callAttrMarker("nounwind readnone willreturn")
	argmemAttr := callAttrMarker("argmemonly nounwind willreturn")
	lines := []string{
		fmt.Sprintf("  %%3 = icmp ult i32 %%1, %d", cmp),
		"  br i1 %3, label %4, label %12", "",
		"4:                                                ; preds = %2",
		fmt.Sprintf("  %%5 = tail call fast float @air.convert.f.f32.u.i32(i32 %%1) %s", convAttr),
		fmt.Sprintf("  %%6 = fadd fast float %%5, %s", off),
		fmt.Sprintf("  %%7 = and i32 %%1, %d", mask),
		fmt.Sprintf("  %%8 = tail call fast float @air.convert.f.f32.u.i32(i32 %%7) %s", convAttr),
		fmt.Sprintf("  %%9 = insertelement <4 x float> <float poison, float poison, float %s, float %s>, float %%6, i64 0", sz, sw),
		"  %10 = insertelement <4 x float> %9, float %8, i64 1",
		fmt.Sprintf("  tail call void @air.set_position_mesh(%s nocapture %%0, i32 %%1, <4 x float> %%10) %s", M, argmemAttr),
		"  %11 = trunc i32 %1 to i8",
		fmt.Sprintf("  tail call void @air.set_index_mesh(%s nocapture %%0, i32 %%1, i8 %%11) %s", M, argmemAttr),
		"  br label %12", "",
		"12:                                               ; preds = %4, %2",
		"  %13 = icmp eq i32 %1, 0",
		"  br i1 %13, label %14, label %15", "",
		"14:                                               ; preds = %12",
		fmt.Sprintf("  tail call void @air.set_primitive_count_mesh(%s nocapture %%0, i32 %d) %s", M, prim, argmemAttr),
		"  br label %15", "",
		"15:                                               ; preds = %14, %12",
		"  ret void",
	}
	flags := "mustprogress nounwind willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(%s %%0, i32 noundef %%1) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, M, strings.Join(lines, "\n")), flags, 128)
	ctx.addDecl("convert", "declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #FA", "mustprogress nofree nosync nounwind readnone willreturn", false)
	fm := "argmemonly mustprogress nounwind willreturn"
	ctx.addDecl("set_position_mesh", fmt.Sprintf("declare void @air.set_position_mesh(%s nocapture, i32, <4 x float>) local_unnamed_addr #FA", M), fm, true)
	ctx.addDecl("set_index_mesh", fmt.Sprintf("declare void @air.set_index_mesh(%s nocapture, i32, i8) local_unnamed_addr #FA", M), fm, true)
	ctx.addDecl("set_primitive_count_mesh", fmt.Sprintf("declare void @air.set_primitive_count_mesh(%s nocapture, i32) local_unnamed_addr #FA", M), fm, true)
	cleanTA := make([]string, len(ta))
	for i, x := range ta {
		cleanTA[i] = strings.ReplaceAll(x, "topology::", "")
	}
	tname := "mesh<" + strings.Join(cleanTA, ", ") + ">"
	posMD := ctx.md.node(fmt.Sprintf(`!{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"%s"}`, fields[0].Name))
	empty := ctx.md.node("!{}")
	verts := ctx.md.node(fmt.Sprintf("!{!%d}", posMD))
	info := ctx.md.node(fmt.Sprintf(`!{!"air.mesh_type_info", !%d, !%d, i32 %d, i32 %d, !"air.triangle"}`, verts, empty, nv, np))
	tidMD, _ := argMD(tid)
	ctx.addEntry("air.mesh", fn.Name, fmt.Sprintf("void (%s, i32)*", M), nil, []string{
		fmt.Sprintf(`!{i32 0, !"air.mesh", !%d, !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, info, tname, m.name),
		tidMD,
	})
	return nil
}

func lowerMeshPayload(ctx *lowerCtx, fn *MSLFunc, ps []paramInfo, structs map[string][]MSLField, usings map[string]MSLType) error {
	b := make(map[string]MSLNode)
	if !matchNodes(patMeshPayload, fn.Body, b) {
		return fmt.Errorf("not the payload mesh shape")
	}
	nZero, err := bindNum(b, "N_zero")
	if err != nil {
		return err
	}
	if nZero != 0 {
		return fmt.Errorf("not the payload mesh shape")
	}
	by := paramsByName(ps)
	m, ok1 := by[bindName(b, "P_m")]
	pl, ok2 := by[bindName(b, "P_pl")]
	tid, ok3 := by[bindName(b, "P_tid")]
	if !ok1 || !ok2 || !ok3 || len(ps) != 3 || ps[0].i != m.i || ps[1].i != pl.i || m.role != "mesh" || pl.role != "payload" || !pl.isCst || tid.role != "thread_index_in_threadgroup" {
		return fmt.Errorf("mesh parameters differ from the oracle")
	}
	ta := usings[m.base].Targs
	if len(ta) < 5 || ta[0] != bindName(b, "P_V") || ta[1] != "void" || ta[4] != "topology::triangle" {
		return fmt.Errorf("expected the mesh of the oracle")
	}
	fields := structs[ta[0]]
	if len(fields) != 1 || fields[0].Type.Base != "float4" || fields[0].Name != bindName(b, "P_pos") {
		return fmt.Errorf("expected the mesh of the oracle")
	}
	sn := pl.base
	member, err := payloadTypes(ctx, structs, sn)
	if err != nil {
		return err
	}
	if member != bindName(b, "P_count") {
		return fmt.Errorf("the payload member must be the one read")
	}
	nv, err := parseNonNegInt(ta[2], "mesh max vertex count")
	if err != nil {
		return err
	}
	np, err := parseNonNegInt(ta[3], "mesh max primitive count")
	if err != nil {
		return err
	}
	nOff, err := bindNum(b, "N_off")
	if err != nil {
		return err
	}
	nZ, err := bindNum(b, "N_z")
	if err != nil {
		return err
	}
	nW, err := bindNum(b, "N_w")
	if err != nil {
		return err
	}
	off, err := formatFloatVal(-nOff)
	if err != nil {
		return err
	}
	sz, err := formatFloatVal(nZ)
	if err != nil {
		return err
	}
	sw, err := formatFloatVal(nW)
	if err != nil {
		return err
	}
	mask, err := bindInt(b, "N_mask")
	if err != nil {
		return err
	}
	prim, err := bindInt(b, "N_prim")
	if err != nil {
		return err
	}
	ctx.addType(meshTypeName + " = type opaque")
	tag := payloadTag(ctx, sn)
	M := meshTypeName + " addrspace(7)*"
	S := "%struct." + sn
	convAttr := callAttrMarker("nounwind readnone willreturn")
	argmemAttr := callAttrMarker("argmemonly nounwind willreturn")
	lines := []string{
		fmt.Sprintf("  %%4 = getelementptr inbounds %s, %s addrspace(6)* %%1, i64 0, i32 0", S, S),
		fmt.Sprintf("  %%5 = load i32, i32 addrspace(6)* %%4, align 4, !tbaa !%d", tag),
		fmt.Sprintf("  %%6 = icmp ugt i32 %%5, %%%d", tid.i),
		"  br i1 %6, label %7, label %15", "",
		"7:                                                ; preds = %3",
		fmt.Sprintf("  %%8 = tail call fast float @air.convert.f.f32.u.i32(i32 %%2) %s", convAttr),
		fmt.Sprintf("  %%9 = fadd fast float %%8, %s", off),
		fmt.Sprintf("  %%10 = and i32 %%%d, %d", tid.i, mask),
		fmt.Sprintf("  %%11 = tail call fast float @air.convert.f.f32.u.i32(i32 %%10) %s", convAttr),
		fmt.Sprintf("  %%12 = insertelement <4 x float> <float poison, float poison, float %s, float %s>, float %%9, i64 0", sz, sw),
		"  %13 = insertelement <4 x float> %12, float %11, i64 1",
		fmt.Sprintf("  tail call void @air.set_position_mesh(%s nocapture %%0, i32 %%%d, <4 x float> %%13) %s", M, tid.i, argmemAttr),
		fmt.Sprintf("  %%14 = trunc i32 %%%d to i8", tid.i),
		fmt.Sprintf("  tail call void @air.set_index_mesh(%s nocapture %%0, i32 %%%d, i8 %%14) %s", M, tid.i, argmemAttr),
		"  br label %15", "",
		"15:                                               ; preds = %7, %3",
		fmt.Sprintf("  %%16 = icmp eq i32 %%%d, 0", tid.i),
		"  br i1 %16, label %17, label %18", "",
		"17:                                               ; preds = %15",
		fmt.Sprintf("  tail call void @air.set_primitive_count_mesh(%s nocapture %%0, i32 %d) %s", M, prim, argmemAttr),
		"  br label %18", "",
		"18:                                               ; preds = %17, %15",
		"  ret void",
	}
	flags := "mustprogress nounwind willreturn"
	ctx.addFunc(fmt.Sprintf("%s\ndefine void @%s(%s %%0, %s addrspace(6)* nocapture noundef readonly align 4 dereferenceable(4) %%1, i32 noundef %%2) local_unnamed_addr #FA {\n%s\n}\n", fnAttrsComment(flags), fn.Name, M, S, strings.Join(lines, "\n")), flags, 128)
	ctx.addDecl("convert", "declare float @air.convert.f.f32.u.i32(i32) local_unnamed_addr #FA", "mustprogress nofree nosync nounwind readnone willreturn", false)
	fm := "argmemonly mustprogress nounwind willreturn"
	ctx.addDecl("set_position_mesh", fmt.Sprintf("declare void @air.set_position_mesh(%s nocapture, i32, <4 x float>) local_unnamed_addr #FA", M), fm, true)
	ctx.addDecl("set_index_mesh", fmt.Sprintf("declare void @air.set_index_mesh(%s nocapture, i32, i8) local_unnamed_addr #FA", M), fm, true)
	ctx.addDecl("set_primitive_count_mesh", fmt.Sprintf("declare void @air.set_primitive_count_mesh(%s nocapture, i32) local_unnamed_addr #FA", M), fm, true)
	cleanTA := make([]string, len(ta))
	for i, x := range ta {
		cleanTA[i] = strings.ReplaceAll(x, "topology::", "")
	}
	tname := "mesh<" + strings.Join(cleanTA, ", ") + ">"
	posMD := ctx.md.node(fmt.Sprintf(`!{!"air.position", !"air.arg_type_name", !"float4", !"air.arg_name", !"%s"}`, fields[0].Name))
	empty := ctx.md.node("!{}")
	verts := ctx.md.node(fmt.Sprintf("!{!%d}", posMD))
	info := ctx.md.node(fmt.Sprintf(`!{!"air.mesh_type_info", !%d, !%d, i32 %d, i32 %d, !"air.triangle"}`, verts, empty, nv, np))
	tidMD, _ := argMD(tid)
	ctx.addEntry("air.mesh", fn.Name, fmt.Sprintf("void (%s, %s addrspace(6)*, i32)*", M, S), nil, []string{
		fmt.Sprintf(`!{i32 0, !"air.mesh", !%d, !"air.arg_type_name", !"%s", !"air.arg_name", !"%s"}`, info, tname, m.name),
		payloadEntryMD(ctx, pl, sn, member),
		tidMD,
	})
	return nil
}

func lowerFunction(ctx *lowerCtx, fn *MSLFunc, mod *MSLModule) error {
	ctx.pending = nil
	if err := lowerFunctionInner(ctx, fn, mod); err != nil {
		return err
	}
	ctx.items = append(ctx.items, ctx.pending...)
	ctx.pending = nil
	return nil
}

func lowerFunctionInner(ctx *lowerCtx, fn *MSLFunc, mod *MSLModule) error {
	ps, err := classifyParams(fn, mod.Usings)
	if err != nil {
		return err
	}
	hasPayload := false
	for _, r := range ps {
		if r.role == "payload" {
			hasPayload = true
			break
		}
	}
	switch fn.Kind {
	case "kernel":
		if fn.Ret.Base != "void" {
			return fmt.Errorf("kernel functions return void")
		}
		type attempt struct {
			name string
			fn   func() error
		}
		attempts := []attempt{
			{"lower_scalar_kernel", func() error { return lowerScalarKernel(ctx, fn, ps) }},
			{"lower_reduce", func() error { return lowerReduce(ctx, fn, ps) }},
			{"lower_fconst", func() error { return lowerFConst(ctx, fn, ps, mod.Consts) }},
			{"lower_argbuf", func() error { return lowerArgBuf(ctx, fn, ps, mod.Structs) }},
		}
		var errs []string
		for _, a := range attempts {
			snap := ctx.snapshot()
			err := a.fn()
			if err == nil {
				return nil
			}
			errs = append(errs, a.name+": "+err.Error())
			ctx.restore(snap)
		}
		return fmt.Errorf("kernel %s: %s", fn.Name, strings.Join(errs, "; "))
	case "vertex":
		type attempt struct {
			name string
			fn   func() error
		}
		attempts := []attempt{
			{"lower_vertex_array", func() error { return lowerVertexArray(ctx, fn, ps, mod.Structs) }},
			{"lower_vertex_buffer", func() error { return lowerVertexBuffer(ctx, fn, ps, mod.Structs) }},
		}
		var errs []string
		for _, a := range attempts {
			snap := ctx.snapshot()
			err := a.fn()
			if err == nil {
				return nil
			}
			errs = append(errs, a.name+": "+err.Error())
			ctx.restore(snap)
		}
		return fmt.Errorf("vertex %s: %s", fn.Name, strings.Join(errs, "; "))
	case "fragment":
		if fn.Ret.Base != "float4" {
			return fmt.Errorf("fragment functions return float4")
		}
		return lowerFragment(ctx, fn, ps, mod.Structs)
	case "object":
		return lowerObject(ctx, fn, ps, mod.Structs)
	case "mesh":
		if hasPayload {
			return lowerMeshPayload(ctx, fn, ps, mod.Structs, mod.Usings)
		}
		return lowerMesh(ctx, fn, ps, mod.Structs, mod.Usings)
	default:
		return fmt.Errorf("function kind %s", fn.Kind)
	}
}

func assembleAIR(ctx *lowerCtx) string {
	pl := ctx.pl
	md := ctx.md
	ctx.items = append(ctx.items, ctx.deferred...)

	groups := make(map[string]int)
	var order []string
	grp := func(text string) int {
		if id, ok := groups[text]; ok {
			return id
		}
		id := len(order)
		groups[text] = id
		order = append(order, text)
		return id
	}
	outItems := make([]string, 0, len(ctx.items))
	for _, it := range ctx.items {
		key := sortWords(it.flags)
		if it.kind == "define" {
			key += " " + fmt.Sprintf(airAttrTail, it.width)
		}
		n := grp(key)
		txt := it.text
		if it.kind == "declare" {
			txt = fnAttrsComment(it.flags) + "\n" + txt
		}
		outItems = append(outItems, strings.ReplaceAll(txt, "#FA", fmt.Sprintf("#%d", n)))
	}
	body := make([]string, len(outItems))
	for i, t := range outItems {
		body[i] = callAttrRE.ReplaceAllStringFunc(t, func(m string) string {
			sub := callAttrRE.FindStringSubmatch(m)
			return fmt.Sprintf("#%d", grp(sub[1]))
		})
	}
	flagSpecs := []string{
		fmt.Sprintf(`!{i32 2, !"SDK Version", [2 x i32] [i32 %d, i32 %d]}`, pl.SDK, pl.SDKMinor),
		`!{i32 1, !"wchar_size", i32 4}`,
		`!{i32 7, !"frame-pointer", i32 2}`,
		`!{i32 7, !"air.max_device_buffers", i32 31}`,
		`!{i32 7, !"air.max_constant_buffers", i32 31}`,
		`!{i32 7, !"air.max_threadgroup_buffers", i32 31}`,
		`!{i32 7, !"air.max_textures", i32 128}`,
		`!{i32 7, !"air.max_read_write_textures", i32 8}`,
		`!{i32 7, !"air.max_samplers", i32 16}`,
	}
	flags9 := make([]string, len(flagSpecs))
	for i, fs := range flagSpecs {
		flags9[i] = fmt.Sprintf("!%d", md.node(fs))
	}
	copts := []string{
		fmt.Sprintf("!%d", md.node(`!{!"air.compile.denorms_disable"}`)),
		fmt.Sprintf("!%d", md.node(`!{!"air.compile.fast_math_enable"}`)),
		fmt.Sprintf("!%d", md.node(`!{!"air.compile.framebuffer_fetch_enable"}`)),
	}
	ident := md.node(fmt.Sprintf(`!{!"%s"}`, pl.Ident))
	av := md.node(fmt.Sprintf(`!{i32 2, i32 %d, i32 0}`, pl.AIRMinor))
	lv := md.node(fmt.Sprintf(`!{!"Metal", i32 %d, i32 %d, i32 0}`, pl.LangMajor, pl.LangMinor))
	srcn := md.node(fmt.Sprintf(`!{!"%s"}`, ctx.src))

	var named []string
	named = append(named, "!llvm.module.flags = !{"+strings.Join(flags9, ", ")+"}")
	for _, k := range ctx.entryOrder {
		ids := ctx.entries[k]
		if len(ids) > 0 {
			refs := make([]string, len(ids))
			for i, id := range ids {
				refs[i] = fmt.Sprintf("!%d", id)
			}
			named = append(named, fmt.Sprintf("!%s = !{%s}", k, strings.Join(refs, ", ")))
		}
	}
	named = append(named, "!air.compile_options = !{"+strings.Join(copts, ", ")+"}")
	if len(ctx.fconsts) > 0 {
		refs := make([]string, len(ctx.fconsts))
		for i, id := range ctx.fconsts {
			refs[i] = fmt.Sprintf("!%d", id)
		}
		named = append(named, "!air.function_constants = !{"+strings.Join(refs, ", ")+"}")
	}
	named = append(named,
		fmt.Sprintf("!llvm.ident = !{!%d}", ident),
		fmt.Sprintf("!air.version = !{!%d}", av),
		fmt.Sprintf("!air.language_version = !{!%d}", lv),
		fmt.Sprintf("!air.source_file_name = !{!%d}", srcn),
	)

	var head []string
	head = append(head,
		fmt.Sprintf("; ModuleID = '%s'", ctx.src),
		fmt.Sprintf(`source_filename = "%s"`, ctx.src),
		fmt.Sprintf(`target datalayout = "%s"`, airDataLayout),
		fmt.Sprintf(`target triple = "%s"`, pl.Triple),
		"",
	)
	if len(ctx.types) > 0 {
		head = append(head, ctx.types...)
		head = append(head, "")
	}
	if len(ctx.globals) > 0 {
		head = append(head, ctx.globals...)
		head = append(head, "")
	}
	attrs := make([]string, len(order))
	for i, t := range order {
		attrs[i] = fmt.Sprintf("attributes #%d = { %s }", i, t)
	}
	mdLines := make([]string, len(md.rows))
	for i, t := range md.rows {
		mdLines[i] = fmt.Sprintf("!%d = %s", i, t)
	}
	return strings.Join(head, "\n") +
		strings.Join(body, "\n") + "\n" +
		strings.Join(attrs, "\n") + "\n\n" +
		strings.Join(named, "\n") + "\n\n" +
		strings.Join(mdLines, "\n") + "\n"
}

// LowerModule parses MSL source and lowers it to Apple-dialect AIR LLVM IR text.
func LowerModule(source, platform, srcName, osver string) (string, *lowerCtx, error) {
	mod, err := ParseMSL(source)
	if err != nil {
		return "", nil, err
	}
	ctx, err := newLowerCtx(platform, srcName, osver)
	if err != nil {
		return "", nil, err
	}
	for i := range mod.Funcs {
		if err := lowerFunction(ctx, &mod.Funcs[i], mod); err != nil {
			return "", nil, err
		}
	}
	return assembleAIR(ctx), ctx, nil
}

// CompileOptions controls how metaltool compiles a .metal file into a .metallib container.
type CompileOptions struct {
	InputPath  string
	OutputPath string
	Target     string
	OSVersion  string
}

// CompileBytes compiles MSL source bytes to an MTLB metallib byte slice.
func CompileBytes(source, srcName, target, osver string) ([]byte, error) {
	if target == "" {
		target = "macosx"
	}
	text, ctx, err := LowerModule(source, target, srcName, osver)
	if err != nil {
		return nil, err
	}
	producer := ctx.pl.XVer
	mod, err := parseLLIR(text)
	if err != nil {
		return nil, err
	}
	entries, err := moduleEntries(mod)
	if err != nil {
		return nil, err
	}
	if len(entries) == 0 {
		return nil, fmt.Errorf("metal: no entry functions found in %s", srcName)
	}
	funcs := make([]LibraryFunc, 0, len(entries))
	seen := make(map[string]bool, len(entries))
	for _, ent := range entries {
		if seen[ent.name] {
			return nil, fmt.Errorf("metal: duplicate entry function %q", ent.name)
		}
		seen[ent.name] = true
		parsed, err := parseLLIR(text)
		if err != nil {
			return nil, err
		}
		bc, err := compileEntryBitcode(parsed, ent.name, producer)
		if err != nil {
			return nil, err
		}
		funcs = append(funcs, LibraryFunc{
			Name:    ent.name,
			Type:    ent.ftype,
			Bitcode: bc,
			Consts:  ctx.fcUsers[ent.name],
		})
	}
	ov := ctx.pl.OSVer
	return PackMulti(funcs, target, 2, 9, &ov)
}

// Compile reads a .metal file, compiles it to an MTLB .metallib container,
// and writes the output atomically via os.CreateTemp + os.Rename.
func Compile(opts CompileOptions) error {
	if opts.InputPath == "" {
		return fmt.Errorf("metal: missing input path")
	}
	if opts.OutputPath == "" {
		return fmt.Errorf("metal: missing output path")
	}
	raw, err := os.ReadFile(opts.InputPath)
	if err != nil {
		return fmt.Errorf("metal: read %s: %w", opts.InputPath, err)
	}
	data, err := CompileBytes(string(raw), filepath.Base(opts.InputPath), opts.Target, opts.OSVersion)
	if err != nil {
		return err
	}
	return writeFileAtomic(opts.OutputPath, data, 0o644)
}

func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return fmt.Errorf("metal: create output dir %s: %w", dir, err)
	}
	tmp, err := os.CreateTemp(dir, ".inix-metal-*.tmp")
	if err != nil {
		return fmt.Errorf("metal: create temp file in %s: %w", dir, err)
	}
	tmpName := tmp.Name()
	keepTmp := false
	defer func() {
		if !keepTmp {
			_ = os.Remove(tmpName)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("metal: write temp file %s: %w", tmpName, err)
	}
	if err := tmp.Chmod(perm); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("metal: chmod temp file %s: %w", tmpName, err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("metal: close temp file %s: %w", tmpName, err)
	}
	if err := os.Rename(tmpName, path); err != nil {
		return fmt.Errorf("metal: rename %s to %s: %w", tmpName, path, err)
	}
	keepTmp = true
	return nil
}
