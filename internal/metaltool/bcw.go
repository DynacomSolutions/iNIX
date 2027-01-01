package metaltool

import (
	"encoding/binary"
	"fmt"
	"math"
	"math/bits"
	"sort"
	"strconv"
	"strings"
)

type bcwEntry struct {
	name  string
	ftype byte
}

var bcwFuncType = map[string]byte{
	"air.vertex":   0,
	"air.fragment": 1,
	"air.kernel":   2,
	"air.mesh":     7,
	"air.object":   8,
}

func bcwEntryRank(t byte) int {
	switch t {
	case 2:
		return 0
	case 0:
		return 1
	case 1:
		return 2
	case 7:
		return 3
	case 8:
		return 4
	default:
		return 9
	}
}

func moduleEntries(mod *llModule) ([]bcwEntry, error) {
	var out []bcwEntry
	for _, nm := range mod.named {
		ft, ok := bcwFuncType[nm.name]
		if !ok {
			continue
		}
		for _, id := range nm.ids {
			nd, ok := mod.md[id]
			if !ok || len(nd.ops) == 0 {
				return nil, fmt.Errorf("metal: entry node !%d does not start with a function", id)
			}
			op := nd.ops[0]
			if op.kind != "val" || op.c.Kind != "global" {
				return nil, fmt.Errorf("metal: entry node !%d does not start with a function", id)
			}
			out = append(out, bcwEntry{name: op.c.StrVal, ftype: ft})
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		return bcwEntryRank(out[i].ftype) < bcwEntryRank(out[j].ftype)
	})
	return out, nil
}

func log2ceil(n int) int {
	if n > 1 {
		return bits.Len(uint(n - 1))
	}
	return 0
}

func alignEnc(a int) uint64 {
	if a <= 0 {
		return 0
	}
	return uint64(bits.Len(uint(a)))
}

func zz(v int64) uint64 {
	if v >= 0 {
		return uint64(v << 1)
	}
	return uint64(((-v) << 1) | 1)
}

// float64ToHalf converts a float64 to IEEE 754 binary16 (round-to-nearest-even).
func float64ToHalf(f float64) uint16 {
	fb := math.Float64bits(f)
	sign := uint16((fb >> 63) & 1)
	exp := int((fb>>52)&0x7FF) - 1023
	mant := fb & ((1 << 52) - 1)
	if exp == 1024 {
		if mant != 0 {
			return (sign << 15) | 0x7E00
		}
		return (sign << 15) | 0x7C00
	}
	if exp > 15 {
		return (sign << 15) | 0x7C00
	}
	if exp >= -14 {
		hExp := uint16(exp + 15)
		// Round 52-bit mantissa down to 10 bits using round-to-nearest-even.
		hMant := mant >> 42
		rem := mant & ((1 << 42) - 1)
		half := uint64(1) << 41
		if rem > half || (rem == half && (hMant&1) == 1) {
			hMant++
			if hMant == 1024 {
				hMant = 0
				hExp++
				if hExp == 31 {
					return (sign << 15) | 0x7C00
				}
			}
		}
		return (sign << 15) | (hExp << 10) | uint16(hMant)
	}
	if exp >= -25 {
		// Subnormal
		full := mant | (1 << 52)
		shift := uint(42 + (-14 - exp))
		hMant := full >> shift
		mask := (uint64(1) << shift) - 1
		rem := full & mask
		half := uint64(1) << (shift - 1)
		if rem > half || (rem == half && (hMant&1) == 1) {
			hMant++
		}
		if hMant >= 1024 {
			return (sign << 15) | (1 << 10)
		}
		return (sign << 15) | uint16(hMant)
	}
	return sign << 15
}

func fbits(c LLConst) (uint64, error) {
	switch c.Ty.Key() {
	case "float":
		return uint64(math.Float32bits(float32(c.FPVal))), nil
	case "half":
		return uint64(float64ToHalf(c.FPVal)), nil
	default:
		return 0, fmt.Errorf("metal: unsupported floating-point constant of type %s", c.Ty.Key())
	}
}

var (
	bcwEnumAttr = map[string]uint64{
		"argmemonly":          45,
		"convergent":          43,
		"immarg":              60,
		"inaccessiblememonly": 49,
		"mustprogress":        70,
		"nocallback":          71,
		"nocapture":           11,
		"nofree":              62,
		"norecurse":           48,
		"nosync":              63,
		"noundef":             68,
		"nounwind":            18,
		"readnone":            20,
		"readonly":            21,
		"willreturn":          61,
		"writeonly":           52,
		"noalias":             9,
		"nonnull":             39,
	}
	bcwIntAttr = map[string]uint64{
		"align":           1,
		"dereferenceable": 41,
	}
	bcwLinkage = map[string]uint64{
		"external":             0,
		"appending":            2,
		"internal":             3,
		"linkonce_odr":         19,
		"private":              9,
		"weak_odr":             17,
		"weak":                 16,
		"linkonce":             18,
		"extern_weak":          7,
		"common":               8,
		"available_externally": 12,
	}
	bcwVisibility = map[string]uint64{
		"default":   0,
		"hidden":    1,
		"protected": 2,
	}
	bcwUnnamed = map[string]uint64{
		"":                   0,
		"unnamed_addr":       1,
		"local_unnamed_addr": 2,
	}
)

type bcwAttrItem struct {
	cat    int
	name   string
	fields []uint64
}

func parseAttrs(text string) ([]bcwAttrItem, error) {
	type tok struct {
		kind string
		k    string
		v    string
	}
	var toks []tok
	i := 0
	for i < len(text) {
		if text[i] == ' ' {
			i++
			continue
		}
		if text[i] == '"' {
			j := strings.IndexByte(text[i+1:], '"')
			if j < 0 {
				return nil, fmt.Errorf("metal: unterminated attribute string %q", text)
			}
			j += i + 1
			k := text[i+1 : j]
			i = j + 1
			if i < len(text) && text[i] == '=' {
				if i+1 >= len(text) || text[i+1] != '"' {
					return nil, fmt.Errorf("metal: malformed attribute value in %q", text)
				}
				j2 := strings.IndexByte(text[i+2:], '"')
				if j2 < 0 {
					return nil, fmt.Errorf("metal: unterminated attribute value in %q", text)
				}
				j2 += i + 2
				v := text[i+2 : j2]
				i = j2 + 1
				toks = append(toks, tok{kind: "kv", k: k, v: v})
			} else {
				toks = append(toks, tok{kind: "k", k: k})
			}
			continue
		}
		j := i
		depth := 0
		for j < len(text) && (text[j] != ' ' || depth > 0) {
			if text[j] == '(' {
				depth++
			}
			if text[j] == ')' {
				depth--
			}
			j++
		}
		toks = append(toks, tok{kind: "w", k: text[i:j]})
		i = j
	}
	var out []bcwAttrItem
	for k := 0; k < len(toks); {
		t := toks[k]
		k++
		switch t.kind {
		case "kv":
			fields := []uint64{4}
			fields = append(fields, stringToU64(t.k)...)
			fields = append(fields, 0)
			fields = append(fields, stringToU64(t.v)...)
			fields = append(fields, 0)
			out = append(out, bcwAttrItem{cat: 3, name: t.k, fields: fields})
		case "k":
			fields := []uint64{3}
			fields = append(fields, stringToU64(t.k)...)
			fields = append(fields, 0)
			out = append(out, bcwAttrItem{cat: 3, name: t.k, fields: fields})
		default:
			w := t.k
			if w == "align" {
				if k >= len(toks) {
					return nil, fmt.Errorf("metal: align attribute missing value")
				}
				v, err := strconv.ParseUint(toks[k].k, 10, 64)
				if err != nil {
					return nil, fmt.Errorf("metal: invalid align value %q", toks[k].k)
				}
				k++
				out = append(out, bcwAttrItem{cat: 1, name: "align", fields: []uint64{1, bcwIntAttr["align"], v}})
			} else if strings.HasPrefix(w, "dereferenceable(") && strings.HasSuffix(w, ")") {
				v, err := strconv.ParseUint(w[16:len(w)-1], 10, 64)
				if err != nil {
					return nil, fmt.Errorf("metal: invalid dereferenceable value %q", w)
				}
				out = append(out, bcwAttrItem{cat: 1, name: "dereferenceable", fields: []uint64{1, bcwIntAttr["dereferenceable"], v}})
			} else if strings.HasPrefix(w, "align ") {
				v, err := strconv.ParseUint(w[6:], 10, 64)
				if err != nil {
					return nil, fmt.Errorf("metal: invalid align value %q", w)
				}
				out = append(out, bcwAttrItem{cat: 1, name: "align", fields: []uint64{1, 1, v}})
			} else if code, ok := bcwEnumAttr[w]; ok {
				out = append(out, bcwAttrItem{cat: 0, name: w, fields: []uint64{0, code}})
			} else {
				return nil, fmt.Errorf("metal: unsupported attribute %q", w)
			}
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].cat != out[j].cat {
			return out[i].cat < out[j].cat
		}
		return out[i].name < out[j].name
	})
	return out, nil
}

// --- ValueEnumerator ---

type bcwObj struct {
	kind string // "g", "f", "c", "arg", "i"
	g    *llGlobal
	f    *llFunc
	c    LLConst
	argT LLType
	inst *llInst
}

type bcwVal struct {
	key   string
	count int
	obj   bcwObj
}

type bcwAttrGroup struct {
	idx  uint64
	text string
}

type bcwMDKey struct {
	kind  string // "s", "n", "v"
	str   string
	nid   int
	ckey  string // "g:<name>" or const key
	tyKey string
}

type bcwMDEnt struct {
	id   int
	fnID int
	ty   LLType
}

type bcwEnum struct {
	m          *llModule
	types      []LLType
	tid        map[string]int // 1-based, -1 sentinel during named recursion
	vals       []bcwVal
	vid        map[string]int // 1-based
	groups     []bcwAttrGroup
	groupIDs   map[bcwAttrGroup]int // 1-based
	lists      [][]uint64
	listIDs    map[string]int // 1-based
	mds        []bcwMDKey
	mdmap      map[bcwMDKey]*bcwMDEnt
	gobj       map[string]bcwObj
	fid        map[string]int
	firstConst int
	nModule    int
	savedVID   map[string]int
	savedCount []int
	firstFCst  int
	cstEnd     int
	moduleMDs  []bcwMDKey
	fnMDs      map[int][]bcwMDKey
	mdid       map[bcwMDKey]int
	fnMDID     map[int]map[bcwMDKey]int
	err        error
}

func newBCWEnum(m *llModule) *bcwEnum {
	e := &bcwEnum{
		m:        m,
		tid:      make(map[string]int),
		vid:      make(map[string]int),
		groupIDs: make(map[bcwAttrGroup]int),
		listIDs:  make(map[string]int),
		mdmap:    make(map[bcwMDKey]*bcwMDEnt),
		gobj:     make(map[string]bcwObj),
		fid:      make(map[string]int),
		fnMDs:    make(map[int][]bcwMDKey),
		mdid:     make(map[bcwMDKey]int),
		fnMDID:   make(map[int]map[bcwMDKey]int),
	}
	e.run()
	return e
}

func (e *bcwEnum) enumType(t LLType) {
	k := t.Key()
	if _, ok := e.tid[k]; ok {
		return
	}
	switch t.Kind {
	case "named":
		e.tid[k] = -1
		if body, ok := e.m.namedTypes[t.Name]; ok && body != nil {
			for _, s := range body.Params {
				e.enumType(s)
			}
		}
	case "ptr":
		e.enumType(*t.Elem)
	case "fn":
		e.enumType(*t.Elem)
		for _, p := range t.Params {
			e.enumType(p)
		}
	case "vec", "array":
		e.enumType(*t.Elem)
	case "struct":
		for _, s := range t.Params {
			e.enumType(s)
		}
	}
	if id, ok := e.tid[k]; ok && id != -1 {
		return
	}
	e.types = append(e.types, t)
	e.tid[k] = len(e.types)
}

func (e *bcwEnum) T(t LLType) uint64 {
	id, ok := e.tid[t.Key()]
	if !ok || id <= 0 {
		if e.err == nil {
			e.err = fmt.Errorf("metal: missing enumerated type %q", t.Key())
		}
		return 0
	}
	return uint64(id - 1)
}

func (e *bcwEnum) objTy(o bcwObj) LLType {
	switch o.kind {
	case "g":
		return llPtr(o.g.vty, o.g.addrspace)
	case "f":
		return llPtr(o.f.fty, 0)
	case "c":
		return o.c.Ty
	case "arg":
		return o.argT
	case "i":
		return o.inst.ty
	default:
		return llVoid
	}
}

func (e *bcwEnum) enumValue(key string, obj bcwObj, ty LLType) {
	if ty.Kind == "void" || ty.Kind == "meta" {
		return
	}
	if id, ok := e.vid[key]; ok {
		e.vals[id-1].count++
		return
	}
	e.enumType(ty)
	if strings.HasPrefix(key, "c:") {
		c := obj.c
		if (c.Kind == "vec" || c.Kind == "array" || c.Kind == "struct") && !isConstData(c) {
			for _, el := range c.Elems {
				e.enumConst(el)
			}
		}
	}
	e.vals = append(e.vals, bcwVal{key: key, count: 1, obj: obj})
	e.vid[key] = len(e.vals)
}

func isConstData(c LLConst) bool {
	if c.Kind != "vec" && c.Kind != "array" {
		return false
	}
	for _, el := range c.Elems {
		if el.Kind != "int" && el.Kind != "fp" {
			return false
		}
	}
	return true
}

func (e *bcwEnum) enumConst(c LLConst) {
	switch c.Kind {
	case "bitcast":
		g := e.gobj[c.StrVal]
		e.enumValue("g:"+c.StrVal, g, e.objTy(g))
		e.enumValue("c:"+c.Key(), bcwObj{kind: "c", c: c}, c.Ty)
	case "global":
		g := e.gobj[c.StrVal]
		e.enumValue("g:"+c.StrVal, g, e.objTy(g))
	default:
		e.enumValue("c:"+c.Key(), bcwObj{kind: "c", c: c}, c.Ty)
	}
}

func (e *bcwEnum) operandType(c LLConst) {
	e.enumType(c.Ty)
	if c.Kind == "bitcast" {
		e.enumType(c.SrcTy)
	}
	if (c.Kind == "vec" || c.Kind == "array" || c.Kind == "struct") && !isConstData(c) {
		for _, el := range c.Elems {
			e.operandType(el)
		}
	}
}

func (e *bcwEnum) attrList(fattrText string, pattrs [][]string) uint64 {
	type entry struct {
		idx  uint64
		text string
	}
	var entries []entry
	if fattrText != "" {
		entries = append(entries, entry{idx: 0xFFFFFFFF, text: fattrText})
	}
	for i, at := range pattrs {
		if len(at) > 0 {
			entries = append(entries, entry{idx: uint64(i + 1), text: strings.Join(at, " ")})
		}
	}
	if len(entries) == 0 {
		return 0
	}
	ids := make([]uint64, 0, len(entries))
	var keyParts []string
	for _, ent := range entries {
		g := bcwAttrGroup{idx: ent.idx, text: ent.text}
		gid, ok := e.groupIDs[g]
		if !ok {
			e.groups = append(e.groups, g)
			gid = len(e.groups)
			e.groupIDs[g] = gid
		}
		ids = append(ids, uint64(gid))
		keyParts = append(keyParts, strconv.Itoa(gid))
	}
	lk := strings.Join(keyParts, ",")
	if lid, ok := e.listIDs[lk]; ok {
		return uint64(lid)
	}
	e.lists = append(e.lists, ids)
	lid := len(e.lists)
	e.listIDs[lk] = lid
	return uint64(lid)
}

func (e *bcwEnum) mdKey(op llMDOp) bcwMDKey {
	switch op.kind {
	case "str":
		return bcwMDKey{kind: "s", str: op.str}
	case "md":
		return bcwMDKey{kind: "n", nid: op.id}
	default: // "val"
		ck := "c:" + op.c.Key()
		if op.c.Kind == "global" {
			ck = "g:" + op.c.StrVal
		}
		return bcwMDKey{kind: "v", ckey: ck, tyKey: op.ty.Key()}
	}
}

func (e *bcwEnum) mdEnum(fnID int, op llMDOp) (int, bool) {
	key := e.mdKey(op)
	if ent, ok := e.mdmap[key]; ok {
		if ent.fnID != fnID {
			e.dropFunction(key)
		}
		return 0, false
	}
	ent := &bcwMDEnt{id: 0, fnID: fnID, ty: op.ty}
	e.mdmap[key] = ent
	if key.kind == "n" {
		return op.id, true
	}
	e.mds = append(e.mds, key)
	ent.id = len(e.mds)
	if key.kind == "v" {
		if op.c.Kind == "global" {
			g := e.gobj[op.c.StrVal]
			e.enumValue("g:"+op.c.StrVal, g, e.objTy(g))
		} else {
			e.enumConst(op.c)
		}
	}
	return 0, false
}

func (e *bcwEnum) dropFunction(key bcwMDKey) {
	ent, ok := e.mdmap[key]
	if !ok || ent.fnID == 0 {
		return
	}
	ent.fnID = 0
	if key.kind == "n" {
		for _, op := range e.m.md[key.nid].ops {
			k2 := e.mdKey(op)
			if _, ok := e.mdmap[k2]; ok {
				e.dropFunction(k2)
			}
		}
	}
}

func (e *bcwEnum) mdEnumerate(fnID int, nid int) {
	type frame struct {
		n int
		i int
	}
	var work []frame
	var delayed []int
	if newN, ok := e.mdEnum(fnID, llMDOp{kind: "md", id: nid}); ok {
		work = append(work, frame{n: newN, i: 0})
	}
	for len(work) > 0 {
		top := &work[len(work)-1]
		nd := e.m.md[top.n]
		ops := nd.ops
		found := -1
		for top.i < len(ops) {
			op := ops[top.i]
			top.i++
			if r, ok := e.mdEnum(fnID, op); ok {
				found = r
				break
			}
		}
		if found >= 0 {
			if e.m.md[found].distinct && !nd.distinct {
				delayed = append(delayed, found)
			} else {
				work = append(work, frame{n: found, i: 0})
			}
			continue
		}
		popped := top.n
		work = work[:len(work)-1]
		k := bcwMDKey{kind: "n", nid: popped}
		e.mds = append(e.mds, k)
		e.mdmap[k].id = len(e.mds)
		if len(work) == 0 || e.m.md[work[len(work)-1].n].distinct {
			for _, d := range delayed {
				work = append(work, frame{n: d, i: 0})
			}
			delayed = delayed[:0]
		}
	}
}

func (e *bcwEnum) run() {
	m := e.m
	for _, g := range m.globals {
		e.gobj[g.name] = bcwObj{kind: "g", g: g}
	}
	for _, f := range m.funcs {
		f.fty = llFn(f.ret, f.params, false)
		e.gobj[f.name] = bcwObj{kind: "f", f: f}
	}
	for _, g := range m.globals {
		o := e.gobj[g.name]
		e.enumValue("g:"+g.name, o, e.objTy(o))
		e.enumType(g.vty)
	}
	for _, f := range m.funcs {
		o := e.gobj[f.name]
		e.enumValue("g:"+f.name, o, e.objTy(o))
		e.enumType(f.fty)
		ftext := ""
		if f.hasAttr {
			ftext = m.attrGroups[f.attrID]
		}
		f.alid = int(e.attrList(ftext, f.pattrs))
	}
	e.firstConst = len(e.vals)
	for _, g := range m.globals {
		if g.hasInit {
			e.enumConst(g.init)
		}
	}
	e.enumType(llMeta)
	for _, nm := range m.named {
		for _, id := range nm.ids {
			e.mdEnumerate(0, id)
		}
	}
	for _, f := range m.funcs {
		e.fid[f.name] = e.vid["g:"+f.name] + 1
	}
	for _, f := range m.funcs {
		F := e.fid[f.name]
		for _, t := range f.params {
			e.enumType(t)
		}
		for _, blk := range f.blocks {
			for _, ins := range blk {
				e.instTypes(F, ins)
			}
		}
	}
	e.optimize(e.firstConst, len(e.vals))
	e.organize()
}

func (e *bcwEnum) operands(ins *llInst) []llOp {
	switch ins.op {
	case "br":
		if len(ins.ops) == 3 {
			return []llOp{ins.ops[0]}
		}
		return nil
	case "phi":
		out := make([]llOp, len(ins.phiOps))
		for i, po := range ins.phiOps {
			out[i] = po.val
		}
		return out
	case "alloca":
		return []llOp{{kind: "const", c: LLConst{Kind: "int", Ty: llInt(32), IntVal: 1}, ty: llInt(32)}}
	case "shufflevector":
		return []llOp{ins.ops[0], ins.ops[1]}
	case "call":
		out := make([]llOp, 0, len(ins.ops)+1)
		out = append(out, ins.ops...)
		callee := e.gobj[ins.callee]
		out = append(out, llOp{kind: "global", str: ins.callee, ty: llPtr(callee.f.fty, 0)})
		return out
	default:
		return ins.ops
	}
}

func (e *bcwEnum) instTypes(fnID int, ins *llInst) {
	for _, o := range e.operands(ins) {
		if o.kind == "const" {
			e.operandType(o.c)
		} else {
			e.enumType(o.ty)
		}
	}
	switch ins.op {
	case "br":
		e.enumType(llLabel)
	case "shufflevector":
		e.enumType(llVec(ins.ty.Width, llInt(32)))
	case "getelementptr":
		e.enumType(ins.srcel)
	case "alloca":
		e.enumType(ins.allocty)
	}
	if ins.hasTy {
		e.enumType(ins.ty)
	} else {
		e.enumType(llVoid)
	}
	if ins.op == "call" {
		g := e.gobj[ins.callee]
		ftext := ""
		if ins.hasAttr {
			ftext = e.m.attrGroups[ins.attrID]
		}
		ins.alid = int(e.attrList(ftext, ins.paramAttrs))
		e.enumType(g.f.fty)
	}
	for _, ma := range ins.md {
		e.mdEnumerate(fnID, ma.nid)
	}
}

func (e *bcwEnum) lkey(f *llFunc, o llOp) string {
	switch o.kind {
	case "global":
		return "g:" + o.str
	case "const":
		if o.c.Kind == "global" {
			return "g:" + o.c.StrVal
		}
		return "c:" + o.c.Key()
	default: // "local"
		n, _ := strconv.Atoi(o.str[1:])
		if n < len(f.params) {
			return fmt.Sprintf("a:%s:%d", f.name, n)
		}
		return fmt.Sprintf("i:%s:%d", f.name, n)
	}
}

func (e *bcwEnum) incorporate(f *llFunc) {
	e.nModule = len(e.vals)
	e.savedVID = make(map[string]int, len(e.vid))
	for k, v := range e.vid {
		e.savedVID[k] = v
	}
	e.savedCount = make([]int, len(e.vals))
	for i, v := range e.vals {
		e.savedCount[i] = v.count
	}
	for i, t := range f.params {
		e.enumValue(fmt.Sprintf("a:%s:%d", f.name, i), bcwObj{kind: "arg", argT: t}, t)
	}
	e.firstFCst = len(e.vals)
	for _, blk := range f.blocks {
		for _, ins := range blk {
			for _, o := range e.operands(ins) {
				if o.kind == "const" && o.c.Kind != "global" {
					e.enumConst(o.c)
				}
			}
			if ins.op == "shufflevector" {
				e.enumConst(ins.ops[2].c)
			}
		}
	}
	e.optimize(e.firstFCst, len(e.vals))
	e.cstEnd = len(e.vals)
	for _, blk := range f.blocks {
		for _, ins := range blk {
			if ins.hasTy {
				e.enumValue(fmt.Sprintf("i:%s:%d", f.name, ins.num), bcwObj{kind: "i", inst: ins}, ins.ty)
			}
		}
	}
}

func (e *bcwEnum) purge() {
	e.vals = e.vals[:e.nModule]
	e.vid = e.savedVID
	for i, c := range e.savedCount {
		e.vals[i].count = c
	}
}

func (e *bcwEnum) optimize(start, end int) {
	if end-start < 2 {
		return
	}
	items := make([]bcwVal, end-start)
	copy(items, e.vals[start:end])
	sort.SliceStable(items, func(i, j int) bool {
		ti := e.tid[e.objTy(items[i].obj).Key()]
		tj := e.tid[e.objTy(items[j].obj).Key()]
		if ti != tj {
			return ti < tj
		}
		return items[i].count > items[j].count
	})
	var ints, rest []bcwVal
	for _, v := range items {
		if isIntVal(v) {
			ints = append(ints, v)
		} else {
			rest = append(rest, v)
		}
	}
	items = append(ints, rest...)
	copy(e.vals[start:end], items)
	for k := start; k < end; k++ {
		e.vid[e.vals[k].key] = k + 1
	}
}

func isIntVal(v bcwVal) bool {
	if !strings.HasPrefix(v.key, "c:") {
		return false
	}
	t := v.obj.c.Ty
	return t.Kind == "int" || (t.Kind == "vec" && t.Elem.Kind == "int")
}

func (e *bcwEnum) mdorder(k bcwMDKey) int {
	switch k.kind {
	case "s":
		return 0
	case "v":
		return 1
	default:
		if e.m.md[k.nid].distinct {
			return 2
		}
		return 3
	}
}

func (e *bcwEnum) organize() {
	type item struct {
		fnID int
		ord  int
		orig int
		key  bcwMDKey
	}
	order := make([]item, 0, len(e.mds))
	for _, k := range e.mds {
		ent := e.mdmap[k]
		order = append(order, item{fnID: ent.fnID, ord: e.mdorder(k), orig: ent.id, key: k})
	}
	sort.Slice(order, func(i, j int) bool {
		a, b := order[i], order[j]
		if a.fnID != b.fnID {
			return a.fnID < b.fnID
		}
		if a.ord != b.ord {
			return a.ord < b.ord
		}
		return a.orig < b.orig
	})
	e.moduleMDs = nil
	e.fnMDs = make(map[int][]bcwMDKey)
	for _, o := range order {
		if o.fnID == 0 {
			e.moduleMDs = append(e.moduleMDs, o.key)
		} else {
			e.fnMDs[o.fnID] = append(e.fnMDs[o.fnID], o.key)
		}
	}
	e.mdid = make(map[bcwMDKey]int, len(e.moduleMDs))
	for i, k := range e.moduleMDs {
		e.mdid[k] = i + 1
	}
	e.fnMDID = make(map[int]map[bcwMDKey]int, len(e.fnMDs))
	base := len(e.moduleMDs)
	for F, lst := range e.fnMDs {
		ids := make(map[bcwMDKey]int, len(lst))
		for i, k := range lst {
			ids[k] = base + i + 1
		}
		e.fnMDID[F] = ids
	}
}

// --- splitting & link normalisation ---

func bcwSplit(mod *llModule, entry string) *llModule {
	keepF := map[string]bool{entry: true}
	keepG := map[string]bool{}
	work := []string{entry}
	fmap := make(map[string]*llFunc, len(mod.funcs))
	for _, f := range mod.funcs {
		fmap[f.name] = f
	}
	gmap := make(map[string]*llGlobal, len(mod.globals))
	for _, g := range mod.globals {
		gmap[g.name] = g
	}
	var walkConst func(c LLConst)
	walkConst = func(c LLConst) {
		switch c.Kind {
		case "bitcast":
			n := c.StrVal
			if g, ok := gmap[n]; ok && !keepG[n] {
				keepG[n] = true
				if g.hasInit {
					walkConst(g.init)
				}
			}
		case "global":
			n := c.StrVal
			if g, ok := gmap[n]; ok && !keepG[n] {
				keepG[n] = true
				if g.hasInit {
					walkConst(g.init)
				}
			}
			if _, ok := fmap[n]; ok && !keepF[n] {
				keepF[n] = true
				work = append(work, n)
			}
		case "vec", "array", "struct":
			for _, el := range c.Elems {
				walkConst(el)
			}
		}
	}
	for len(work) > 0 {
		fn := work[len(work)-1]
		work = work[:len(work)-1]
		f := fmap[fn]
		if f == nil {
			continue
		}
		for _, blk := range f.blocks {
			for _, ins := range blk {
				if ins.op == "call" && !keepF[ins.callee] {
					keepF[ins.callee] = true
					work = append(work, ins.callee)
				}
				for _, o := range ins.ops {
					if o.kind == "global" {
						if g, ok := gmap[o.str]; ok {
							keepG[o.str] = true
							if g.hasInit {
								walkConst(g.init)
							}
						}
						if _, ok := fmap[o.str]; ok && !keepF[o.str] {
							keepF[o.str] = true
							work = append(work, o.str)
						}
					} else if o.kind == "const" {
						walkConst(o.c)
					}
				}
			}
		}
	}
	hasFC := false
	for n := range keepG {
		g := gmap[n]
		if g.section == "air.fc_initializer" || strings.HasPrefix(n, "_ZL") {
			hasFC = true
			break
		}
	}
	if hasFC {
		for _, g := range mod.globals {
			keepG[g.name] = true
			if g.name == "llvm.global_ctors" && g.hasInit {
				walkConst(g.init)
			}
		}
	}
	for _, nm := range mod.named {
		if nm.name == "air.sampler_states" {
			for _, id := range nm.ids {
				for _, op := range mod.md[id].ops {
					if op.kind == "val" && op.c.Kind == "global" {
						if g, ok := gmap[op.c.StrVal]; ok {
							keepG[op.c.StrVal] = true
							if g.hasInit {
								walkConst(g.init)
							}
						}
					}
				}
			}
		}
	}
	m2 := &llModule{
		triple:         mod.triple,
		datalayout:     mod.datalayout,
		sourceFilename: entry,
		namedTypes:     mod.namedTypes,
		attrGroups:     mod.attrGroups,
		md:             make(map[int]llMDNode, len(mod.md)),
	}
	for k, v := range mod.md {
		ops := make([]llMDOp, len(v.ops))
		copy(ops, v.ops)
		m2.md[k] = llMDNode{distinct: v.distinct, ops: ops}
	}
	for _, f := range mod.funcs {
		if keepF[f.name] {
			m2.funcs = append(m2.funcs, f)
		}
	}
	for _, g := range mod.globals {
		if keepG[g.name] {
			m2.globals = append(m2.globals, g)
		}
	}
	entryKinds := map[string]bool{
		"air.kernel": true, "air.vertex": true, "air.fragment": true, "air.mesh": true, "air.object": true,
	}
	hasFCInit := false
	for n := range keepG {
		if strings.HasPrefix(n, "_Z") && strings.Contains(n, "MTL_FC_INIT") {
			hasFCInit = true
			break
		}
	}
	for _, nm := range mod.named {
		if nm.name == "air.source_file_name" {
			continue
		}
		ids := nm.ids
		if entryKinds[nm.name] {
			var filtered []int
			for _, id := range ids {
				nd := mod.md[id]
				if len(nd.ops) > 0 && nd.ops[0].kind == "val" && nd.ops[0].c.Kind == "global" && nd.ops[0].c.StrVal == entry {
					filtered = append(filtered, id)
				}
			}
			if len(filtered) == 0 {
				continue
			}
			ids = filtered
		}
		if nm.name == "air.function_constants" && !hasFCInit {
			continue
		}
		m2.named = append(m2.named, llNamedMD{name: nm.name, ids: ids})
	}
	return m2
}

var bcwNamedRank = map[string]int{
	"llvm.module.flags":      0,
	"llvm.ident":             1,
	"air.version":            2,
	"air.language_version":   3,
	"air.compile_options":    4,
	"air.kernel":             5,
	"air.vertex":             6,
	"air.fragment":           7,
	"air.mesh":               8,
	"air.object":             9,
	"air.function_constants": 10,
	"air.sampler_states":     11,
}

func linkNormalise(mod *llModule, entry string) {
	for _, g := range mod.globals {
		if g.linkage == "linkonce_odr" {
			g.linkage = "internal"
			g.vis = "default"
			g.unnamed = "unnamed_addr"
		}
	}
	fmap := make(map[string]*llFunc, len(mod.funcs))
	for _, f := range mod.funcs {
		fmap[f.name] = f
	}
	gmap := make(map[string]*llGlobal, len(mod.globals))
	for _, g := range mod.globals {
		gmap[g.name] = g
	}
	var metF, metG []string
	seenF := map[string]bool{entry: true}
	seenG := map[string]bool{}
	queue := []string{entry}
	metF = append(metF, entry)

	var seeConst func(c LLConst)
	seeConst = func(c LLConst) {
		switch c.Kind {
		case "global", "bitcast":
			n := c.StrVal
			if g, ok := gmap[n]; ok && !seenG[n] {
				seenG[n] = true
				metG = append(metG, n)
				if g.hasInit {
					seeConst(g.init)
				}
			}
			if _, ok := fmap[n]; ok && !seenF[n] {
				seenF[n] = true
				metF = append(metF, n)
				queue = append(queue, n)
			}
		case "vec", "array", "struct":
			for _, el := range c.Elems {
				seeConst(el)
			}
		}
	}
	for len(queue) > 0 {
		fn := queue[0]
		queue = queue[1:]
		f := fmap[fn]
		if f == nil {
			continue
		}
		last := make(map[string]int)
		idx := 0
		for _, blk := range f.blocks {
			for _, ins := range blk {
				if ins.op == "call" {
					last[ins.callee] = idx
				}
				idx++
			}
		}
		callees := make([]string, 0, len(last))
		for c := range last {
			callees = append(callees, c)
		}
		sort.Slice(callees, func(i, j int) bool {
			return last[callees[i]] < last[callees[j]]
		})
		for _, c := range callees {
			if !seenF[c] {
				seenF[c] = true
				metF = append(metF, c)
				queue = append(queue, c)
			}
		}
		for _, blk := range f.blocks {
			for _, ins := range blk {
				for _, o := range ins.ops {
					if o.kind == "global" {
						if g, ok := gmap[o.str]; ok && !seenG[o.str] {
							seenG[o.str] = true
							metG = append(metG, o.str)
							if g.hasInit {
								seeConst(g.init)
							}
						}
					} else if o.kind == "const" {
						seeConst(o.c)
					}
				}
			}
		}
	}
	for _, g := range mod.globals {
		if g.name == "llvm.global_ctors" && g.hasInit {
			seeConst(g.init)
		}
	}
	var ctors []*llGlobal
	for _, g := range mod.globals {
		if g.name == "llvm.global_ctors" {
			ctors = append(ctors, g)
		} else if !seenG[g.name] {
			seenG[g.name] = true
			metG = append(metG, g.name)
		}
	}
	for _, f := range mod.funcs {
		if !seenF[f.name] {
			seenF[f.name] = true
			metF = append(metF, f.name)
		}
	}
	var defs, decls []*llFunc
	for i := len(metF) - 1; i >= 0; i-- {
		f := fmap[metF[i]]
		if !f.decl {
			defs = append(defs, f)
		} else {
			decls = append(decls, f)
		}
	}
	mod.funcs = append(defs, decls...)
	hasFCInit := false
	for _, g := range mod.globals {
		if g.section == "air.fc_initializer" {
			hasFCInit = true
			break
		}
	}
	if hasFCInit {
		var rest []*llGlobal
		for _, g := range mod.globals {
			if g.name != "llvm.global_ctors" {
				rest = append(rest, g)
			}
		}
		var newG []*llGlobal
		newG = append(newG, ctors...)
		for i := len(rest) - 2; i >= 0; i -= 2 {
			newG = append(newG, rest[i], rest[i+1])
		}
		if len(rest)%2 == 1 {
			newG = append(newG, rest[0])
		}
		mod.globals = newG
	} else {
		var newG []*llGlobal
		newG = append(newG, ctors...)
		for i := len(metG) - 1; i >= 0; i-- {
			n := metG[i]
			if g, ok := gmap[n]; ok && n != "llvm.global_ctors" {
				newG = append(newG, g)
			}
		}
		mod.globals = newG
	}
	for _, nm := range mod.named {
		if nm.name == "air.function_constants" {
			for _, id := range nm.ids {
				nd := mod.md[id]
				ops := make([]llMDOp, len(nd.ops)+1)
				copy(ops, nd.ops)
				ops[len(nd.ops)] = llMDOp{kind: "val", ty: llInt(1), c: LLConst{Kind: "int", Ty: llInt(1), IntVal: 1}}
				mod.md[id] = llMDNode{distinct: nd.distinct, ops: ops}
			}
		}
	}
	sort.Slice(mod.named, func(i, j int) bool {
		return bcwNamedRank[mod.named[i].name] < bcwNamedRank[mod.named[j].name]
	})
}

// --- Writer ---

var (
	bcwKinds = []string{
		"dbg", "tbaa", "prof", "fpmath", "range", "tbaa.struct", "invariant.load", "alias.scope",
		"noalias", "nontemporal", "llvm.mem.parallel_loop_access", "nonnull", "dereferenceable",
		"dereferenceable_or_null", "make.implicit", "unpredictable", "invariant.group", "align",
		"llvm.loop", "type", "section_prefix", "absolute_symbol", "associated", "callees",
		"irr_loop", "llvm.access.group", "callback", "llvm.preserve.access.index", "vcall_visibility",
		"noundef", "annotation", "heapallocsite", "air.function_groups",
	}
	bcwBundleTags = []string{
		"deopt", "funclet", "gc-transition", "cfguardtarget", "preallocated", "gc-live", "clang.arc.attachedcall", "ptrauth",
	}
	bcwCastOp = map[string]uint64{
		"trunc": 0, "zext": 1, "sext": 2, "fptoui": 3, "fptosi": 4, "uitofp": 5,
		"sitofp": 6, "fptrunc": 7, "fpext": 8, "ptrtoint": 9, "inttoptr": 10, "bitcast": 11, "addrspacecast": 12,
	}
	bcwBinOp = map[string]uint64{
		"add": 0, "fadd": 0, "sub": 1, "fsub": 1, "mul": 2, "fmul": 2, "udiv": 3, "sdiv": 4,
		"fdiv": 4, "urem": 5, "srem": 6, "frem": 6, "shl": 7, "lshr": 8, "ashr": 9, "and": 10, "or": 11, "xor": 12,
	}
	bcwICMP = map[string]uint64{
		"eq": 32, "ne": 33, "ugt": 34, "uge": 35, "ult": 36, "ule": 37, "sgt": 38, "sge": 39, "slt": 40, "sle": 41,
	}
	bcwFCMP = map[string]uint64{
		"false": 0, "oeq": 1, "ogt": 2, "oge": 3, "olt": 4, "ole": 5, "one": 6, "ord": 7,
		"uno": 8, "ueq": 9, "ugt": 10, "uge": 11, "ult": 12, "ule": 13, "une": 14, "true": 15,
	}
	bcwFMF = map[string]uint64{
		"reassoc": 128, "nnan": 2, "ninf": 4, "nsz": 8, "arcp": 16, "contract": 32, "afn": 64,
	}
)

const (
	fDeclareBlocks = 1
	fBinOp         = 2
	fCast          = 3
	fExtractElt    = 6
	fInsertElt     = 7
	fShuffleVec    = 8
	fRet           = 10
	fBr            = 11
	fPhi           = 16
	fAlloca        = 19
	fLoad          = 20
	fExtractVal    = 26
	fInsertVal     = 27
	fCmp2          = 28
	fVSelect       = 29
	fCall          = 34
	fGEP           = 43
	fStore         = 44
)

type bcwFnBlock struct {
	f   *llFunc
	blk *BCBlock
}

type bcwWriter struct {
	m        *llModule
	e        *bcwEnum
	producer string
	nb       int
	strtab   []byte
	stroff   map[string]uint64
	strAbb   int
	vstoff   *BCRec
	fnBlocks []bcwFnBlock
	instID   int
	bbidx    map[int]uint64
	fvals    []bcwVal
	err      error
}

func newBCWWriter(m *llModule, e *bcwEnum, producer string) *bcwWriter {
	return &bcwWriter{
		m:        m,
		e:        e,
		producer: producer,
		nb:       log2ceil(len(e.types) + 1),
		stroff:   make(map[string]uint64),
	}
}

func (w *bcwWriter) addStr(s string) uint64 {
	if off, ok := w.stroff[s]; ok {
		return off
	}
	off := uint64(len(w.strtab))
	w.stroff[s] = off
	w.strtab = append(w.strtab, s...)
	return off
}

func (w *bcwWriter) build() ([]*BCBlock, error) {
	ident := &BCBlock{
		ID:    blockIdentID,
		Width: 5,
		Items: []BCItem{
			makeDef(AbbrevOp{0, 1}, AbbrevOp{3, 0}, AbbrevOp{4, 0}),
			makeRec(4, 1),
			makeDef(AbbrevOp{0, 2}, AbbrevOp{2, 6}),
			makeRec(5, 2, 0),
		},
	}
	mod, err := w.module()
	if err != nil {
		return nil, err
	}
	sym := w.symtabBlob()
	symBlk := &BCBlock{
		ID:    blockSymtabID,
		Width: 3,
		Items: []BCItem{
			makeDef(AbbrevOp{0, 1}, AbbrevOp{5, 0}),
			&BCRec{Abbrev: 4, Vals: []uint64{1}, Blob: sym},
		},
	}
	strBlk := &BCBlock{
		ID:    blockStrtabID,
		Width: 3,
		Items: []BCItem{
			makeDef(AbbrevOp{0, 1}, AbbrevOp{5, 0}),
			&BCRec{Abbrev: 4, Vals: []uint64{1}, Blob: append([]byte(nil), w.strtab...)},
		},
	}
	if w.e.err != nil {
		return nil, w.e.err
	}
	if w.err != nil {
		return nil, w.err
	}
	return []*BCBlock{ident, mod, symBlk, strBlk}, nil
}

func (w *bcwWriter) module() (*BCBlock, error) {
	items := []BCItem{makeRec(3, 1, 2), w.blockinfo()}
	tb, err := w.typeBlock()
	if err != nil {
		return nil, err
	}
	items = append(items, tb)
	agb, err := w.attrGroupBlock()
	if err != nil {
		return nil, err
	}
	items = append(items, agb, w.attrBlock())
	items = append(items, w.moduleInfo()...)
	cb, err := w.constants(0, len(w.e.vals), true)
	if err != nil {
		return nil, err
	}
	items = append(items, cb)
	kindItems := make([]BCItem, len(bcwKinds))
	for i, k := range bcwKinds {
		vals := []uint64{6, uint64(i)}
		vals = append(vals, stringToU64(k)...)
		kindItems[i] = &BCRec{Abbrev: 3, Vals: vals}
	}
	items = append(items, &BCBlock{ID: 22, Width: 3, Items: kindItems})
	if md := w.moduleMetadata(); md != nil {
		items = append(items, md)
	}
	tagItems := make([]BCItem, len(bcwBundleTags))
	for i, t := range bcwBundleTags {
		vals := []uint64{1}
		vals = append(vals, stringToU64(t)...)
		tagItems[i] = &BCRec{Abbrev: 3, Vals: vals}
	}
	items = append(items, &BCBlock{ID: 21, Width: 3, Items: tagItems})
	stVals := append([]uint64{1}, stringToU64("singlethread")...)
	items = append(items, &BCBlock{ID: 26, Width: 2, Items: []BCItem{
		&BCRec{Abbrev: 3, Vals: stVals},
		makeRec(3, 1),
	}})
	w.fnBlocks = nil
	for _, f := range w.m.funcs {
		if !f.decl {
			fb, err := w.function(f)
			if err != nil {
				return nil, err
			}
			w.fnBlocks = append(w.fnBlocks, bcwFnBlock{f: f, blk: fb})
			items = append(items, fb)
		}
	}
	vstItems := []BCItem{makeDef(AbbrevOp{0, 3}, AbbrevOp{2, 8}, AbbrevOp{2, 8})}
	for _, fb := range w.fnBlocks {
		vstItems = append(vstItems, makeRec(8, 3, uint64(w.e.vid["g:"+fb.f.name]-1), 0))
	}
	items = append(items, &BCBlock{ID: blockVSTID, Width: 4, Items: vstItems})
	return &BCBlock{ID: blockModuleID, Width: 3, Items: items}, nil
}

func (w *bcwWriter) blockinfo() *BCBlock {
	T := w.nb
	it := []BCItem{
		makeRec(3, 1, 14),
		makeDef(AbbrevOp{1, 3}, AbbrevOp{2, 8}, AbbrevOp{3, 0}, AbbrevOp{1, 8}),
		makeDef(AbbrevOp{0, 1}, AbbrevOp{2, 8}, AbbrevOp{3, 0}, AbbrevOp{1, 7}),
		makeDef(AbbrevOp{0, 1}, AbbrevOp{2, 8}, AbbrevOp{3, 0}, AbbrevOp{4, 0}),
		makeDef(AbbrevOp{0, 2}, AbbrevOp{2, 8}, AbbrevOp{3, 0}, AbbrevOp{4, 0}),
		makeRec(3, 1, 11),
		makeDef(AbbrevOp{0, 1}, AbbrevOp{1, T}),
		makeDef(AbbrevOp{0, 4}, AbbrevOp{2, 8}),
		makeDef(AbbrevOp{0, 11}, AbbrevOp{1, 4}, AbbrevOp{1, T}, AbbrevOp{2, 8}),
		makeDef(AbbrevOp{0, 2}),
		makeRec(3, 1, 12),
		makeDef(AbbrevOp{0, 20}, AbbrevOp{2, 6}, AbbrevOp{1, T}, AbbrevOp{2, 4}, AbbrevOp{1, 1}),
		makeDef(AbbrevOp{0, 56}, AbbrevOp{2, 6}, AbbrevOp{1, 4}),
		makeDef(AbbrevOp{0, 56}, AbbrevOp{2, 6}, AbbrevOp{1, 4}, AbbrevOp{1, 8}),
		makeDef(AbbrevOp{0, 2}, AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{1, 4}),
		makeDef(AbbrevOp{0, 2}, AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{1, 4}, AbbrevOp{1, 8}),
		makeDef(AbbrevOp{0, 3}, AbbrevOp{2, 6}, AbbrevOp{1, T}, AbbrevOp{1, 4}),
		makeDef(AbbrevOp{0, 10}),
		makeDef(AbbrevOp{0, 10}, AbbrevOp{2, 6}),
		makeDef(AbbrevOp{0, 15}),
		makeDef(AbbrevOp{0, 43}, AbbrevOp{1, 1}, AbbrevOp{1, T}, AbbrevOp{3, 0}, AbbrevOp{2, 6}),
	}
	return &BCBlock{ID: blockInfoID, Width: 2, Items: it}
}

func (w *bcwWriter) typeBlock() (*BCBlock, error) {
	e, nb := w.e, w.nb
	it := []BCItem{
		makeDef(AbbrevOp{0, 8}, AbbrevOp{1, nb}, AbbrevOp{0, 0}),
		makeDef(AbbrevOp{0, 25}, AbbrevOp{0, 0}),
		makeDef(AbbrevOp{0, 21}, AbbrevOp{1, 1}, AbbrevOp{3, 0}, AbbrevOp{1, nb}),
		makeDef(AbbrevOp{0, 18}, AbbrevOp{1, 1}, AbbrevOp{3, 0}, AbbrevOp{1, nb}),
		makeDef(AbbrevOp{0, 19}, AbbrevOp{3, 0}, AbbrevOp{4, 0}),
		makeDef(AbbrevOp{0, 20}, AbbrevOp{1, 1}, AbbrevOp{3, 0}, AbbrevOp{1, nb}),
		makeDef(AbbrevOp{0, 11}, AbbrevOp{2, 8}, AbbrevOp{1, nb}),
		makeRec(3, 1, uint64(len(e.types))),
	}
	for _, t := range e.types {
		switch t.Kind {
		case "void":
			it = append(it, makeRec(3, 2))
		case "float":
			it = append(it, makeRec(3, 3))
		case "half":
			it = append(it, makeRec(3, 10))
		case "int":
			it = append(it, makeRec(3, 7, uint64(t.Width)))
		case "meta":
			it = append(it, makeRec(3, 16))
		case "label":
			it = append(it, makeRec(3, 5))
		case "ptr":
			if t.Width == 0 {
				it = append(it, makeRec(4, 8, e.T(*t.Elem), 0))
			} else {
				it = append(it, makeRec(3, 8, e.T(*t.Elem), uint64(t.Width)))
			}
		case "fn":
			va := uint64(0)
			if t.VarArg {
				va = 1
			}
			vals := []uint64{21, va, e.T(*t.Elem)}
			for _, p := range t.Params {
				vals = append(vals, e.T(p))
			}
			it = append(it, &BCRec{Abbrev: 6, Vals: vals})
		case "vec":
			it = append(it, makeRec(3, 12, uint64(t.Width), e.T(*t.Elem)))
		case "array":
			it = append(it, makeRec(10, 11, uint64(t.Width), e.T(*t.Elem)))
		case "struct":
			pk := uint64(0)
			if t.Packed {
				pk = 1
			}
			vals := []uint64{18, pk}
			for _, s := range t.Params {
				vals = append(vals, e.T(s))
			}
			it = append(it, &BCRec{Abbrev: 7, Vals: vals})
		case "named":
			name := t.Name
			abb := 3
			if isChar6String(name) {
				abb = 8
			}
			vals := append([]uint64{19}, stringToU64(name)...)
			it = append(it, &BCRec{Abbrev: abb, Vals: vals})
			body, ok := w.m.namedTypes[name]
			if !ok || body == nil {
				it = append(it, makeRec(3, 6, 0))
			} else {
				pk := uint64(0)
				if body.Packed {
					pk = 1
				}
				bvals := []uint64{20, pk}
				for _, s := range body.Params {
					bvals = append(bvals, e.T(s))
				}
				it = append(it, &BCRec{Abbrev: 9, Vals: bvals})
			}
		default:
			return nil, fmt.Errorf("metal: unsupported type %s", t.Key())
		}
	}
	return &BCBlock{ID: blockTypeID, Width: 4, Items: it}, nil
}

func (w *bcwWriter) attrGroupBlock() (*BCBlock, error) {
	it := make([]BCItem, 0, len(w.e.groups))
	for i, g := range w.e.groups {
		gid := uint64(i + 1)
		parsed, err := parseAttrs(g.text)
		if err != nil {
			return nil, err
		}
		vals := []uint64{3, gid, g.idx}
		for _, p := range parsed {
			vals = append(vals, p.fields...)
		}
		it = append(it, &BCRec{Abbrev: 3, Vals: vals})
	}
	return &BCBlock{ID: 10, Width: 3, Items: it}, nil
}

func (w *bcwWriter) attrBlock() *BCBlock {
	it := make([]BCItem, 0, len(w.e.lists))
	for _, lst := range w.e.lists {
		vals := append([]uint64{2}, lst...)
		it = append(it, &BCRec{Abbrev: 3, Vals: vals})
	}
	return &BCBlock{ID: 9, Width: 3, Items: it}
}

func (w *bcwWriter) moduleInfo() []BCItem {
	e, m := w.e, w.m
	out := []BCItem{
		&BCRec{Abbrev: 3, Vals: append([]uint64{2}, stringToU64(m.triple)...)},
		&BCRec{Abbrev: 3, Vals: append([]uint64{3}, stringToU64(m.datalayout)...)},
	}
	sections := make(map[string]uint64)
	maxAlign := 0
	var maxGT uint64
	for _, g := range m.globals {
		if g.align > maxAlign {
			maxAlign = g.align
		}
		if t := e.T(g.vty); t > maxGT {
			maxGT = t
		}
		if g.section != "" {
			if _, ok := sections[g.section]; !ok {
				out = append(out, &BCRec{Abbrev: 3, Vals: append([]uint64{5}, stringToU64(g.section)...)})
				sections[g.section] = uint64(len(sections) + 1)
			}
		}
	}
	for _, f := range m.funcs {
		if f.align > maxAlign {
			maxAlign = f.align
		}
		if f.section != "" {
			if _, ok := sections[f.section]; !ok {
				out = append(out, &BCRec{Abbrev: 3, Vals: append([]uint64{5}, stringToU64(f.section)...)})
				sections[f.section] = uint64(len(sections) + 1)
			}
		}
	}
	gabb := 0
	if len(m.globals) > 0 {
		enca := alignEnc(maxAlign)
		alignOp := AbbrevOp{0, 0}
		if maxAlign != 0 {
			alignOp = AbbrevOp{1, log2ceil(int(enca) + 1)}
		}
		secOp := AbbrevOp{0, 0}
		if len(sections) > 0 {
			secOp = AbbrevOp{1, log2ceil(len(sections) + 1)}
		}
		out = append(out, makeDef(
			AbbrevOp{0, 7}, AbbrevOp{2, 8}, AbbrevOp{2, 8}, AbbrevOp{1, log2ceil(int(maxGT) + 1)},
			AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{1, 5}, alignOp, secOp,
		))
		gabb = 4
	}
	name := m.sourceFilename
	sfOp := AbbrevOp{1, 8}
	if isChar6String(name) {
		sfOp = AbbrevOp{4, 0}
	} else if isASCII7(name) {
		sfOp = AbbrevOp{1, 7}
	}
	out = append(out, makeDef(AbbrevOp{0, 16}, AbbrevOp{3, 0}, sfOp))
	sfa := 4
	if gabb != 0 {
		sfa = 5
	}
	out = append(out, &BCRec{Abbrev: sfa, Vals: append([]uint64{16}, stringToU64(name)...)})
	for _, g := range m.globals {
		isConst := uint64(0)
		if g.isConst {
			isConst = 1
		}
		initID := uint64(0)
		if g.hasInit {
			initID = w.constID(g.init) + 1
		}
		vals := []uint64{
			w.addStr(g.name),
			uint64(len(g.name)),
			e.T(g.vty),
			uint64((g.addrspace<<2)|2) | isConst,
			initID,
			bcwLinkage[g.linkage],
			alignEnc(g.align),
			sections[g.section],
		}
		simple := g.vis == "default" && g.unnamed == "" && !g.extInit && g.linkage != "internal" && g.linkage != "private"
		if simple {
			out = append(out, &BCRec{Abbrev: gabb, Vals: append([]uint64{7}, vals...)})
		} else {
			ext := uint64(0)
			if g.extInit {
				ext = 1
			}
			vals = append(vals, bcwVisibility[g.vis], 0, bcwUnnamed[g.unnamed], ext, 0, 0, 0, 1, w.addStr(""), 0)
			out = append(out, &BCRec{Abbrev: 3, Vals: append([]uint64{7}, vals...)})
		}
	}
	for _, f := range m.funcs {
		decl := uint64(0)
		if f.decl {
			decl = 1
		}
		dso := uint64(0)
		if f.linkage != "external" {
			dso = 1
		}
		vals := []uint64{
			8, w.addStr(f.name), uint64(len(f.name)), e.T(f.fty), 0, decl, bcwLinkage[f.linkage],
			uint64(f.alid), alignEnc(f.align), sections[f.section], bcwVisibility[f.vis], 0,
			bcwUnnamed[f.unnamed], 0, 0, 0, 0, 0, dso, 0, w.addStr(""), 0,
		}
		out = append(out, &BCRec{Abbrev: 3, Vals: vals})
	}
	out = append(out, makeDef(AbbrevOp{0, 13}, AbbrevOp{1, 32}))
	w.vstoff = makeRec(sfa+1, 13, 0)
	out = append(out, w.vstoff)
	return out
}

func (w *bcwWriter) constID(c LLConst) uint64 {
	var key string
	if c.Kind == "global" {
		key = "g:" + c.StrVal
	} else {
		key = "c:" + c.Key()
	}
	id, ok := w.e.vid[key]
	if !ok || id <= 0 {
		if w.err == nil {
			w.err = fmt.Errorf("metal: missing constant value %q", key)
		}
		return 0
	}
	return uint64(id - 1)
}

func (w *bcwWriter) constants(start, end int, isGlobal bool) (*BCBlock, error) {
	e := w.e
	var it []BCItem
	if isGlobal {
		it = append(it,
			makeDef(AbbrevOp{0, 7}, AbbrevOp{3, 0}, AbbrevOp{1, log2ceil(len(e.vals) + 1)}),
			makeDef(AbbrevOp{0, 8}, AbbrevOp{3, 0}, AbbrevOp{1, 8}),
			makeDef(AbbrevOp{0, 9}, AbbrevOp{3, 0}, AbbrevOp{1, 7}),
			makeDef(AbbrevOp{0, 9}, AbbrevOp{3, 0}, AbbrevOp{4, 0}),
		)
	}
	curKey := ""
	for i := start; i < end; i++ {
		v := e.vals[i]
		if !isGlobal {
			v = w.fvals[i]
		}
		if strings.HasPrefix(v.key, "g:") {
			continue
		}
		c := v.obj.c
		if tk := c.Ty.Key(); tk != curKey {
			it = append(it, makeRec(4, 1, e.T(c.Ty)))
			curKey = tk
		}
		rec, err := w.constRec(c, isGlobal)
		if err != nil {
			return nil, err
		}
		it = append(it, rec)
	}
	return &BCBlock{ID: 11, Width: 4, Items: it}, nil
}

func (w *bcwWriter) constRec(c LLConst, isGlobal bool) (*BCRec, error) {
	switch c.Kind {
	case "int":
		width := 32
		if c.Ty.Kind == "int" {
			width = c.Ty.Width
		}
		val := c.IntVal
		if width == 1 && val == 1 {
			val = -1
		} else if width > 1 && width < 64 {
			half := int64(1) << uint(width-1)
			if val >= half {
				val -= int64(1) << uint(width)
			}
		}
		if c.IntVal == 0 {
			return makeRec(3, 2), nil
		}
		return makeRec(5, 4, zz(val)), nil
	case "fp":
		if c.isZeroPositiveFP() {
			return makeRec(3, 2), nil
		}
		fb, err := fbits(c)
		if err != nil {
			return nil, err
		}
		return makeRec(3, 6, fb), nil
	case "bitcast":
		return makeRec(6, 11, 11, w.e.T(c.SrcTy), uint64(w.e.vid["g:"+c.StrVal]-1)), nil
	case "null", "zero":
		return makeRec(3, 2), nil
	case "undef":
		return makeRec(3, 3), nil
	case "poison":
		return makeRec(3, 26), nil
	case "vec", "array":
		if isConstData(c) {
			vals := make([]uint64, 0, len(c.Elems)+1)
			vals = append(vals, 22)
			for _, el := range c.Elems {
				if c.Ty.Elem.Kind == "int" {
					mask := uint64(1)<<uint(c.Ty.Elem.Width) - 1
					if c.Ty.Elem.Width >= 64 {
						mask = math.MaxUint64
					}
					vals = append(vals, uint64(el.IntVal)&mask)
				} else if el.Kind == "fp" {
					fb, err := fbits(el)
					if err != nil {
						return nil, err
					}
					vals = append(vals, fb)
				} else {
					vals = append(vals, 0)
				}
			}
			return &BCRec{Abbrev: 3, Vals: vals}, nil
		}
		fallthrough
	case "struct":
		abb := 3
		if isGlobal {
			abb = 8
		}
		vals := make([]uint64, 0, len(c.Elems)+1)
		vals = append(vals, 7)
		for _, el := range c.Elems {
			vals = append(vals, w.constID(el))
		}
		return &BCRec{Abbrev: abb, Vals: vals}, nil
	default:
		return nil, fmt.Errorf("metal: unsupported constant %s", c.Kind)
	}
}

func (w *bcwWriter) mdref(op llMDOp) uint64 {
	e := w.e
	k := e.mdKey(op)
	ent := e.mdmap[k]
	if ent.fnID == 0 {
		return uint64(e.mdid[k])
	}
	return uint64(e.fnMDID[ent.fnID][k])
}

func stringsBlob(strs []string) ([]byte, int) {
	bw := &BitWriter{}
	for _, s := range strs {
		bw.vbr(uint64(len(s)), 6)
	}
	bw.align32()
	lens := bw.bytes()
	out := make([]byte, len(lens))
	copy(out, lens)
	for _, s := range strs {
		out = append(out, s...)
	}
	return out, len(lens)
}

func (w *bcwWriter) mdBlock(keys []bcwMDKey, defs []BCItem) []BCItem {
	var strs []string
	for _, k := range keys {
		if k.kind == "s" {
			strs = append(strs, k.str)
		}
	}
	it := make([]BCItem, len(defs))
	copy(it, defs)
	if len(strs) > 0 {
		blob, off := stringsBlob(strs)
		it = append(it, &BCRec{Abbrev: w.strAbb, Vals: []uint64{35, uint64(len(strs)), uint64(off)}, Blob: blob})
	}
	return it
}

func (w *bcwWriter) recordFor(k bcwMDKey) *BCRec {
	e, m := w.e, w.m
	if k.kind == "v" {
		vid := uint64(e.vid[k.ckey] - 1)
		return makeRec(3, 2, e.T(e.mdmap[k].ty), vid)
	}
	nd := m.md[k.nid]
	code := uint64(3)
	if nd.distinct {
		code = 5
	}
	vals := make([]uint64, 0, len(nd.ops)+1)
	vals = append(vals, code)
	for _, op := range nd.ops {
		vals = append(vals, w.mdref(op))
	}
	return &BCRec{Abbrev: 3, Vals: vals}
}

func (w *bcwWriter) moduleMetadata() *BCBlock {
	e, m := w.e, w.m
	if len(e.moduleMDs) == 0 && len(m.named) == 0 {
		return nil
	}
	w.strAbb = 8
	defs := []BCItem{
		makeDef(AbbrevOp{0, 7}, AbbrevOp{1, 1}, AbbrevOp{2, 6}, AbbrevOp{2, 8}, AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{1, 1}),
		makeDef(AbbrevOp{0, 12}, AbbrevOp{1, 1}, AbbrevOp{2, 6}, AbbrevOp{1, 1}, AbbrevOp{2, 6}, AbbrevOp{3, 0}, AbbrevOp{2, 6}),
		makeDef(AbbrevOp{0, 38}, AbbrevOp{1, 32}, AbbrevOp{1, 32}),
		makeDef(AbbrevOp{0, 39}, AbbrevOp{3, 0}, AbbrevOp{2, 6}),
		makeDef(AbbrevOp{0, 35}, AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{5, 0}),
	}
	it := w.mdBlock(e.moduleMDs, defs)
	it = append(it, makeRec(6, 38, 0, 0))
	for _, k := range e.moduleMDs {
		if k.kind != "s" {
			it = append(it, w.recordFor(k))
		}
	}
	it = append(it, makeRec(7, 39))
	it = append(it, makeDef(AbbrevOp{0, 4}, AbbrevOp{3, 0}, AbbrevOp{1, 8}))
	for _, nm := range m.named {
		it = append(it, &BCRec{Abbrev: 9, Vals: append([]uint64{4}, stringToU64(nm.name)...)})
		vals := make([]uint64, 0, len(nm.ids)+1)
		vals = append(vals, 10)
		for _, id := range nm.ids {
			vals = append(vals, uint64(e.mdid[bcwMDKey{kind: "n", nid: id}]-1))
		}
		it = append(it, &BCRec{Abbrev: 3, Vals: vals})
	}
	return &BCBlock{ID: blockMetaID, Width: 4, Items: it}
}

func (w *bcwWriter) functionMetadata(fnID int) *BCBlock {
	keys := w.e.fnMDs[fnID]
	if len(keys) == 0 {
		return nil
	}
	w.strAbb = 4
	it := w.mdBlock(keys, []BCItem{makeDef(AbbrevOp{0, 35}, AbbrevOp{2, 6}, AbbrevOp{2, 6}, AbbrevOp{5, 0})})
	for _, k := range keys {
		if k.kind != "s" {
			it = append(it, w.recordFor(k))
		}
	}
	return &BCBlock{ID: blockMetaID, Width: 3, Items: it}
}

func (w *bcwWriter) function(f *llFunc) (*BCBlock, error) {
	e := w.e
	F := e.fid[f.name]
	e.incorporate(f)
	defer e.purge()
	w.fvals = e.vals
	items := []BCItem{makeRec(3, 1, uint64(len(f.blocks)))}
	cst, err := w.constants(e.firstFCst, e.cstEnd, false)
	if err != nil {
		return nil, err
	}
	if len(cst.Items) > 0 {
		items = append(items, cst)
	}
	if fm := w.functionMetadata(F); fm != nil {
		items = append(items, fm)
	}
	numInstVals := 0
	for _, blk := range f.blocks {
		for _, ins := range blk {
			if ins.hasTy {
				numInstVals++
			}
		}
	}
	w.instID = len(e.vals) - numInstVals
	w.bbidx = make(map[int]uint64, len(f.blocks))
	k := len(f.params)
	for bi, blk := range f.blocks {
		w.bbidx[k] = uint64(bi)
		k++
		for _, ins := range blk {
			if ins.hasNum {
				k++
			}
		}
	}
	type attItem struct {
		idx int
		md  []llMDAttach
	}
	var attach []attItem
	idx := 0
	for _, blk := range f.blocks {
		for _, ins := range blk {
			recs, err := w.inst(f, ins)
			if err != nil {
				return nil, err
			}
			for _, r := range recs {
				items = append(items, r)
			}
			if ins.hasTy {
				w.instID++
			}
			if len(ins.md) > 0 {
				attach = append(attach, attItem{idx: idx, md: ins.md})
			}
			idx++
		}
	}
	if len(attach) > 0 {
		fIDs := e.fnMDID[F]
		var recs []BCItem
		for _, a := range attach {
			vals := []uint64{uint64(a.idx)}
			for _, ma := range a.md {
				kid, err := bcwKindID(ma.kind)
				if err != nil {
					return nil, err
				}
				key := bcwMDKey{kind: "n", nid: ma.nid}
				ent := e.mdmap[key]
				var id int
				if ent.fnID == 0 {
					id = e.mdid[key]
				} else {
					id = fIDs[key]
				}
				vals = append(vals, kid, uint64(id-1))
			}
			recs = append(recs, &BCRec{Abbrev: 3, Vals: append([]uint64{11}, vals...)})
		}
		items = append(items, &BCBlock{ID: blockMetaAttID, Width: 3, Items: recs})
	}
	return &BCBlock{ID: blockFuncID, Width: 4, Items: items}, nil
}

func bcwKindID(kind string) (uint64, error) {
	for i, k := range bcwKinds {
		if k == kind {
			return uint64(i), nil
		}
	}
	return 0, fmt.Errorf("metal: unsupported metadata kind !%s", kind)
}

func (w *bcwWriter) vref(f *llFunc, o llOp) ([]uint64, bool) {
	e := w.e
	key := e.lkey(f, o)
	vid, ok := e.vid[key]
	if !ok || vid <= 0 {
		if w.err == nil {
			w.err = fmt.Errorf("metal: missing value %q in function %s", key, f.name)
		}
		return []uint64{0}, false
	}
	rel := w.instID - (vid - 1)
	if vid-1 >= w.instID {
		ty := o.ty
		if o.kind == "const" {
			ty = o.c.Ty
		}
		return []uint64{uint64(uint32(rel)), e.T(ty)}, true
	}
	return []uint64{uint64(rel)}, false
}

func (w *bcwWriter) vrel(f *llFunc, o llOp) uint64 {
	e := w.e
	key := e.lkey(f, o)
	vid, ok := e.vid[key]
	if !ok || vid <= 0 {
		if w.err == nil {
			w.err = fmt.Errorf("metal: missing value %q in function %s", key, f.name)
		}
		return 0
	}
	return uint64(uint32(w.instID - (vid - 1)))
}

func (w *bcwWriter) inst(f *llFunc, ins *llInst) ([]*BCRec, error) {
	e := w.e
	op := ins.op
	var fm uint64
	for _, fl := range ins.flags {
		if fl == "fast" {
			fm = 254
		} else if bit, ok := bcwFMF[fl]; ok {
			fm |= bit
		}
	}
	switch op {
	case "fadd", "fsub", "fmul", "fdiv", "frem", "add", "sub", "mul", "sdiv", "udiv", "and", "or", "xor", "shl", "lshr", "ashr", "urem", "srem":
		a, fwd := w.vref(f, ins.ops[0])
		vals := append([]uint64{fBinOp}, a...)
		vals = append(vals, w.vrel(f, ins.ops[1]), bcwBinOp[op])
		var flags uint64
		if op[0] == 'f' {
			flags = fm
		} else {
			if hasStr(ins.flags, "nsw") {
				flags |= 2
			}
			if hasStr(ins.flags, "nuw") {
				flags |= 1
			}
		}
		if (op == "sdiv" || op == "udiv" || op == "lshr" || op == "ashr") && hasStr(ins.flags, "exact") {
			flags |= 1
		}
		if flags != 0 {
			vals = append(vals, flags)
		}
		ab := 7
		if flags != 0 {
			ab = 8
		}
		if fwd {
			ab = 3
		}
		return []*BCRec{{Abbrev: ab, Vals: vals}}, nil

	case "trunc", "zext", "sext", "fptoui", "fptosi", "uitofp", "sitofp", "fptrunc", "fpext", "ptrtoint", "inttoptr", "bitcast", "addrspacecast":
		a, fwd := w.vref(f, ins.ops[0])
		ab := 9
		if fwd {
			ab = 3
		}
		vals := append([]uint64{fCast}, a...)
		vals = append(vals, e.T(ins.ty), bcwCastOp[op])
		return []*BCRec{{Abbrev: ab, Vals: vals}}, nil

	case "icmp", "fcmp":
		a, _ := w.vref(f, ins.ops[0])
		var pred uint64
		if op == "fcmp" {
			pred = bcwFCMP[ins.pred]
		} else {
			pred = bcwICMP[ins.pred]
		}
		vals := append([]uint64{fCmp2}, a...)
		vals = append(vals, w.vrel(f, ins.ops[1]), pred)
		if op == "fcmp" && fm != 0 {
			vals = append(vals, fm)
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "select":
		a, _ := w.vref(f, ins.ops[1])
		b := w.vrel(f, ins.ops[2])
		c, _ := w.vref(f, ins.ops[0])
		vals := append([]uint64{fVSelect}, a...)
		vals = append(vals, b)
		vals = append(vals, c...)
		if fm != 0 {
			vals = append(vals, fm)
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "getelementptr":
		inb := uint64(0)
		if ins.inbounds {
			inb = 1
		}
		vals := []uint64{fGEP, inb, e.T(ins.srcel)}
		fwdAny := false
		for _, o := range ins.ops {
			v, fwd := w.vref(f, o)
			vals = append(vals, v...)
			if fwd {
				fwdAny = true
			}
		}
		ab := 13
		if fwdAny {
			ab = 3
		}
		return []*BCRec{{Abbrev: ab, Vals: vals}}, nil

	case "load":
		a, fwd := w.vref(f, ins.ops[0])
		ab := 4
		if fwd {
			ab = 3
		}
		vals := append([]uint64{fLoad}, a...)
		vals = append(vals, e.T(ins.ty), alignEnc(ins.align), 0)
		return []*BCRec{{Abbrev: ab, Vals: vals}}, nil

	case "store":
		p, _ := w.vref(f, ins.ops[1])
		v, _ := w.vref(f, ins.ops[0])
		vals := append([]uint64{fStore}, p...)
		vals = append(vals, v...)
		vals = append(vals, alignEnc(ins.align), 0)
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "alloca":
		size := LLConst{Kind: "int", Ty: llInt(32), IntVal: 1}
		return []*BCRec{makeRec(3, fAlloca, e.T(ins.allocty), e.T(llInt(32)), uint64(e.vid["c:"+size.Key()]-1), alignEnc(ins.align)|(1<<6))}, nil

	case "ret":
		if len(ins.ops) == 0 {
			return []*BCRec{makeRec(10, fRet)}, nil
		}
		a, fwd := w.vref(f, ins.ops[0])
		ab := 11
		if fwd {
			ab = 3
		}
		return []*BCRec{{Abbrev: ab, Vals: append([]uint64{fRet}, a...)}}, nil

	case "br":
		if len(ins.ops) == 1 {
			return []*BCRec{makeRec(3, fBr, w.bbidx[ins.ops[0].bbNum])}, nil
		}
		return []*BCRec{makeRec(3, fBr, w.bbidx[ins.ops[1].bbNum], w.bbidx[ins.ops[2].bbNum], w.vrel(f, ins.ops[0]))}, nil

	case "phi":
		vals := []uint64{fPhi, e.T(ins.ty)}
		for _, po := range ins.phiOps {
			rel := int64(w.instID - (e.vid[e.lkey(f, po.val)] - 1))
			vals = append(vals, zz(rel), w.bbidx[po.bbNum])
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "shufflevector":
		a, _ := w.vref(f, ins.ops[0])
		vals := append([]uint64{fShuffleVec}, a...)
		vals = append(vals, w.vrel(f, ins.ops[1]), w.vrel(f, ins.ops[2]))
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "insertelement":
		a, _ := w.vref(f, ins.ops[0])
		c, _ := w.vref(f, ins.ops[2])
		vals := append([]uint64{fInsertElt}, a...)
		vals = append(vals, w.vrel(f, ins.ops[1]))
		vals = append(vals, c...)
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "extractelement":
		a, _ := w.vref(f, ins.ops[0])
		c, _ := w.vref(f, ins.ops[1])
		vals := append([]uint64{fExtractElt}, a...)
		vals = append(vals, c...)
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "extractvalue":
		a, _ := w.vref(f, ins.ops[0])
		vals := append([]uint64{fExtractVal}, a...)
		for _, idx := range ins.idx {
			vals = append(vals, uint64(idx))
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "insertvalue":
		a, _ := w.vref(f, ins.ops[0])
		b, _ := w.vref(f, ins.ops[1])
		vals := append([]uint64{fInsertVal}, a...)
		vals = append(vals, b...)
		for _, idx := range ins.idx {
			vals = append(vals, uint64(idx))
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	case "call":
		g := e.gobj[ins.callee]
		var cc uint64 = 1 << 15
		if ins.tail {
			cc |= 1
		}
		if fm != 0 {
			cc |= 1 << 17
		}
		vals := []uint64{fCall, uint64(ins.alid), cc}
		if fm != 0 {
			vals = append(vals, fm)
		}
		vals = append(vals, e.T(g.f.fty))
		callee, _ := w.vref(f, llOp{kind: "global", str: ins.callee, ty: llPtr(g.f.fty, 0)})
		vals = append(vals, callee...)
		for _, o := range ins.ops {
			vals = append(vals, w.vrel(f, o))
		}
		return []*BCRec{{Abbrev: 3, Vals: vals}}, nil

	default:
		return nil, fmt.Errorf("metal: unsupported instruction %s", op)
	}
}

func (w *bcwWriter) symtabBlob() []byte {
	m := w.m
	type symEntry struct {
		nameOff, nameLen uint32
		unmOff, unmLen   uint32
		comdat           uint32
		flags            uint32
	}
	type uncEntry struct {
		a, b, c, d, secOff, secLen uint32
	}
	var syms []symEntry
	var unc []uncEntry

	prod := uint32(w.addStr(w.producer))
	psz := uint32(len(w.producer))
	tri := uint32(w.addStr(m.triple))
	tsz := uint32(len(m.triple))
	src := uint32(w.addStr(m.sourceFilename))
	ssz := uint32(len(m.sourceFilename))
	cof := uint32(w.addStr(""))

	for _, f := range m.funcs {
		nm := uint32(w.addStr(f.name))
		n := uint32(len(f.name))
		var fl uint32
		local := f.linkage == "internal" || f.linkage == "private"
		if f.decl {
			fl |= 1 << 3
		}
		if f.linkage == "linkonce_odr" || f.linkage == "linkonce" || f.linkage == "weak" || f.linkage == "weak_odr" {
			fl |= 1 << 4
		}
		if !local {
			fl |= 1 << 10
		}
		if strings.HasPrefix(f.name, "llvm.") || f.linkage == "private" {
			fl |= 1 << 11
		}
		fl |= 1 << 13
		if f.vis == "hidden" {
			fl |= 1
		}
		if f.section != "" {
			fl |= 1 << 2
			unc = append(unc, uncEntry{c: uint32(w.addStr("")), secOff: uint32(w.addStr(f.section)), secLen: uint32(len(f.section))})
		}
		syms = append(syms, symEntry{nameOff: nm, nameLen: n, unmOff: nm, unmLen: n, comdat: 0xFFFFFFFF, flags: fl})
	}
	for _, g := range m.globals {
		nm := uint32(w.addStr(g.name))
		n := uint32(len(g.name))
		var fl uint32
		local := g.linkage == "internal" || g.linkage == "private"
		if g.linkage == "linkonce_odr" || g.linkage == "linkonce" || g.linkage == "weak" || g.linkage == "weak_odr" {
			fl |= 1 << 4
		}
		if !local {
			fl |= 1 << 10
		}
		if strings.HasPrefix(g.name, "llvm.") || g.linkage == "private" {
			fl |= 1 << 11
		}
		if g.unnamed == "unnamed_addr" {
			fl |= 1 << 12
		}
		if g.vis == "hidden" {
			fl |= 1
		}
		if g.section != "" {
			fl |= 1 << 2
			unc = append(unc, uncEntry{c: uint32(w.addStr("")), secOff: uint32(w.addStr(g.section)), secLen: uint32(len(g.section))})
		}
		syms = append(syms, symEntry{nameOff: nm, nameLen: n, unmOff: nm, unmLen: n, comdat: 0xFFFFFFFF, flags: fl})
	}

	nsym := uint32(len(syms))
	nunc := uint32(len(unc))
	offMod := uint32(76)
	offSym := uint32(88)
	offUnc := offSym + 24*nsym
	end := offUnc + 24*nunc

	out := make([]byte, 0, end)
	put32 := func(v uint32) {
		var b [4]byte
		binary.LittleEndian.PutUint32(b[:], v)
		out = append(out, b[:]...)
	}
	put32(3)
	put32(prod)
	put32(psz)
	put32(offMod)
	put32(1)
	put32(offSym)
	put32(0)
	put32(offSym)
	put32(nsym)
	put32(offUnc)
	put32(nunc)
	put32(tri)
	put32(tsz)
	put32(src)
	put32(ssz)
	put32(cof)
	put32(0)
	put32(end)
	put32(0)
	put32(0)
	put32(nsym)
	put32(0)
	for _, s := range syms {
		put32(s.nameOff)
		put32(s.nameLen)
		put32(s.unmOff)
		put32(s.unmLen)
		put32(s.comdat)
		put32(s.flags)
	}
	for _, u := range unc {
		put32(u.a)
		put32(u.b)
		put32(u.c)
		put32(u.d)
		put32(u.secOff)
		put32(u.secLen)
	}
	return out
}

func compileEntryBitcode(mod *llModule, entry, producer string) ([]byte, error) {
	m := bcwSplit(mod, entry)
	linkNormalise(m, entry)
	e := newBCWEnum(m)
	w := newBCWWriter(m, e, producer)
	top, err := w.build()
	if err != nil {
		return nil, err
	}
	return fixAndWrite(top, w), nil
}

func fixAndWrite(top []*BCBlock, w *bcwWriter) []byte {
	var modBlk *BCBlock
	for _, b := range top {
		if b.ID == blockModuleID {
			modBlk = b
			break
		}
	}
	var mdb *BCBlock
	for _, it := range modBlk.Items {
		if b, ok := it.(*BCBlock); ok && b.ID == blockMetaID {
			mdb = b
			break
		}
	}
	if mdb != nil {
		fixMetadataIndex(top, mdb)
	}
	pos := make(map[any]int)
	WriteBitstream(top, pos)
	var vst *BCBlock
	var fbs []*BCBlock
	for _, it := range modBlk.Items {
		if b, ok := it.(*BCBlock); ok {
			if b.ID == blockVSTID {
				vst = b
			} else if b.ID == blockFuncID {
				fbs = append(fbs, b)
			}
		}
	}
	w.vstoff.Vals = []uint64{13, uint64(pos[vst] / 32)}
	var recs []*BCRec
	for _, it := range vst.Items {
		if r, ok := it.(*BCRec); ok {
			recs = append(recs, r)
		}
	}
	for i := 0; i < len(recs) && i < len(fbs); i++ {
		recs[i].Vals[2] = uint64(pos[fbs[i]] / 32)
	}
	return WriteBitstream(top, nil)
}
