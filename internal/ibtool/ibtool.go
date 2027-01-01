// Package ibtool implements a native Go compiler for macOS AppKit menu and
// window Interface Builder (.xib) documents into Apple NIBArchive v1.10 (.nib)
// archives.
//
// Supported scope: macOS Cocoa menu and window XIB documents
// (com.apple.InterfaceBuilder3.Cocoa.XIB), including MainMenu.xib, MenuBar.xib,
// and macos625 window position mask XIBs. Direct top-level <customView> XIBs
// and unsupported XML elements or attributes are rejected explicitly with a
// non-zero error rather than silently dropped.
package ibtool

import (
	"bytes"
	"encoding/xml"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

const (
	maxMenuDepth  = 256
	maxInt16Value = math.MaxInt16
)

var deploymentTargetRe = regexp.MustCompile(`^\d+(\.\d+){0,2}$`)

// CompileOptions controls how ibtool compiles a macOS .xib file into a .nib archive.
type CompileOptions struct {
	InputPath               string
	OutputPath              string
	MinimumDeploymentTarget string
}

// xmlNode is a lightweight DOM representation parsed with encoding/xml.
type xmlNode struct {
	Name     string
	Attrs    map[string]string
	AttrList []xml.Attr
	Children []*xmlNode
}

func (n *xmlNode) attr(name string) (string, bool) {
	v, ok := n.Attrs[name]
	return v, ok
}

func (n *xmlNode) get(name string) string {
	return n.Attrs[name]
}

func (n *xmlNode) findChild(tag, key string) *xmlNode {
	for _, c := range n.Children {
		if c.Name == tag && (key == "" || c.get("key") == key) {
			return c
		}
	}
	return nil
}

func (n *xmlNode) findChildren(tag string) []*xmlNode {
	var out []*xmlNode
	for _, c := range n.Children {
		if c.Name == tag {
			out = append(out, c)
		}
	}
	return out
}

func parseXML(data []byte) (*xmlNode, error) {
	if len(bytes.TrimSpace(data)) == 0 {
		return nil, fmt.Errorf("ibtool: empty XIB input")
	}
	dec := xml.NewDecoder(bytes.NewReader(data))
	var stack []*xmlNode
	var root *xmlNode

	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("ibtool: malformed XML: %w", err)
		}
		switch t := tok.(type) {
		case xml.StartElement:
			nodeName := t.Name.Local
			if t.Name.Space != "" {
				nodeName = t.Name.Space + ":" + t.Name.Local
			}
			attrs := make(map[string]string, len(t.Attr))
			for _, a := range t.Attr {
				key := a.Name.Local
				if a.Name.Space != "" {
					key = a.Name.Space + ":" + a.Name.Local
				}
				if _, dup := attrs[key]; dup {
					return nil, fmt.Errorf("ibtool: duplicate attribute %q on <%s>", key, nodeName)
				}
				attrs[key] = a.Value
			}
			node := &xmlNode{
				Name:     nodeName,
				Attrs:    attrs,
				AttrList: t.Attr,
			}
			if len(stack) == 0 {
				if root != nil {
					return nil, fmt.Errorf("ibtool: unexpected extra root element <%s>", nodeName)
				}
				root = node
			} else {
				parent := stack[len(stack)-1]
				parent.Children = append(parent.Children, node)
			}
			stack = append(stack, node)
		case xml.EndElement:
			if len(stack) == 0 {
				return nil, fmt.Errorf("ibtool: unexpected closing tag </%s>", t.Name.Local)
			}
			stack = stack[:len(stack)-1]
		case xml.CharData:
			if len(stack) == 0 && len(bytes.TrimSpace(t)) > 0 {
				return nil, fmt.Errorf("ibtool: unexpected text outside root element")
			}
		}
	}
	if len(stack) != 0 {
		return nil, fmt.Errorf("ibtool: unclosed element <%s>", stack[len(stack)-1].Name)
	}
	if root == nil {
		return nil, fmt.Errorf("ibtool: missing root <document> element")
	}
	return root, nil
}

// graphObj is a mutable object node used while constructing the NIBArchive graph.
type graphObj struct {
	cls    string
	fields []graphField
	idx    int // -1 until allocated
}

type graphField struct {
	key    string
	typ    string // "object", "weak", "true", "false", "nil", "int8", "int16", "int32", "int64", "float", "double", "data"
	intVal int64
	dblVal float64
	data   []byte
	ref    *graphObj
}

func newObj(cls string, fields ...graphField) *graphObj {
	return &graphObj{
		cls:    cls,
		fields: fields,
		idx:    -1,
	}
}

func fldObj(k string, o *graphObj) graphField  { return graphField{key: k, typ: "object", ref: o} }
func fldWeak(k string, o *graphObj) graphField { return graphField{key: k, typ: "weak", ref: o} }
func fldBool(k string, v bool) graphField {
	if v {
		return graphField{key: k, typ: "true"}
	}
	return graphField{key: k, typ: "false"}
}
func fldNil(k string) graphField            { return graphField{key: k, typ: "nil"} }
func fldInt8(k string, v int64) graphField  { return graphField{key: k, typ: "int8", intVal: v} }
func fldInt16(k string, v int64) graphField { return graphField{key: k, typ: "int16", intVal: v} }
func fldInt32(k string, v int64) graphField { return graphField{key: k, typ: "int32", intVal: v} }
func fldData(k string, v []byte) graphField { return graphField{key: k, typ: "data", data: v} }

type builder struct {
	objs    []*graphObj
	strings map[string]*graphObj
	empties map[string]*graphObj
	nums    map[int64]*graphObj
	images  map[string]*graphObj
}

func newBuilder() *builder {
	return &builder{
		strings: make(map[string]*graphObj),
		empties: make(map[string]*graphObj),
		nums:    make(map[int64]*graphObj),
		images:  make(map[string]*graphObj),
	}
}

func (b *builder) str(s string) *graphObj {
	if o, ok := b.strings[s]; ok {
		return o
	}
	o := newObj("NSString", fldData("NS.bytes", []byte(s)))
	b.strings[s] = o
	return o
}

func (b *builder) arr(items []*graphObj, cls string) *graphObj {
	fields := make([]graphField, 0, len(items)+1)
	fields = append(fields, fldBool("NSInlinedValue", false))
	for _, it := range items {
		fields = append(fields, fldObj("UINibEncoderEmptyKey", it))
	}
	return newObj(cls, fields...)
}

func (b *builder) empty(cls string) *graphObj {
	if o, ok := b.empties[cls]; ok {
		return o
	}
	o := b.arr(nil, cls)
	b.empties[cls] = o
	return o
}

func (b *builder) num(v int64) (*graphObj, error) {
	if v < 0 || v > maxInt16Value {
		return nil, fmt.Errorf("ibtool: object id %d exceeds supported int16 range (0..%d)", v, maxInt16Value)
	}
	if o, ok := b.nums[v]; ok {
		return o, nil
	}
	typ := "int8"
	if v >= 128 {
		typ = "int16"
	}
	o := newObj("NSNumber", graphField{key: "NS.intval", typ: typ, intVal: v})
	b.nums[v] = o
	return o, nil
}

func (b *builder) img(name, sz string) *graphObj {
	if o, ok := b.images[name]; ok {
		return o
	}
	o := newObj("NSCustomResource",
		fldObj("NSClassName", b.str("NSImage")),
		fldObj("NSResourceName", b.str(name)),
		fldNil("IBNamespaceID"),
		fldObj("IBDesignSize", newObj("NSValue",
			fldInt8("NS.special", 2),
			fldObj("NS.sizeval", b.str(sz)),
		)),
		fldNil("IBDesignImageConfiguration"),
	)
	b.images[name] = o
	return o
}

func (b *builder) alloc(o *graphObj) error {
	if o == nil {
		return fmt.Errorf("ibtool: cannot allocate nil object")
	}
	if o.idx >= 0 {
		return nil
	}
	o.idx = len(b.objs)
	b.objs = append(b.objs, o)
	for _, fld := range o.fields {
		if fld.typ == "object" {
			if err := b.alloc(fld.ref); err != nil {
				return err
			}
		}
	}
	return nil
}

func (b *builder) finalize() ([]Object, error) {
	res := make([]Object, len(b.objs))
	for i, o := range b.objs {
		vals := make([]Value, 0, len(o.fields))
		for _, fld := range o.fields {
			switch fld.typ {
			case "object", "weak":
				if fld.ref == nil || fld.ref.idx < 0 {
					return nil, fmt.Errorf("ibtool: conditional reference to %s was never encoded", fld.refClass())
				}
				vals = append(vals, Value{Key: fld.key, Type: ValObj, Obj: uint32(fld.ref.idx)})
			case "true":
				vals = append(vals, Value{Key: fld.key, Type: ValTrue})
			case "false":
				vals = append(vals, Value{Key: fld.key, Type: ValFalse})
			case "nil":
				vals = append(vals, Value{Key: fld.key, Type: ValNil})
			case "int8":
				vals = append(vals, Value{Key: fld.key, Type: ValInt8, Int: fld.intVal})
			case "int16":
				vals = append(vals, Value{Key: fld.key, Type: ValInt16, Int: fld.intVal})
			case "int32":
				vals = append(vals, Value{Key: fld.key, Type: ValInt32, Int: fld.intVal})
			case "int64":
				vals = append(vals, Value{Key: fld.key, Type: ValInt64, Int: fld.intVal})
			case "float":
				vals = append(vals, Value{Key: fld.key, Type: ValFloat, Float: float32(fld.dblVal)})
			case "double":
				vals = append(vals, Value{Key: fld.key, Type: ValDouble, Double: fld.dblVal})
			case "data":
				vals = append(vals, Value{Key: fld.key, Type: ValData, Data: fld.data})
			default:
				return nil, fmt.Errorf("ibtool: unsupported field type %q for key %q", fld.typ, fld.key)
			}
		}
		res[i] = Object{Class: o.cls, Values: vals}
	}
	return res, nil
}

func (f graphField) refClass() string {
	if f.ref == nil {
		return "<nil>"
	}
	return f.ref.cls
}

var sysMenus = map[string]string{
	"main":            "_NSMainMenu",
	"apple":           "_NSAppleMenu",
	"services":        "_NSServicesMenu",
	"font":            "_NSFontMenu",
	"window":          "_NSWindowsMenu",
	"help":            "_NSHelpMenu",
	"recentDocuments": "_NSRecentDocumentsMenu",
}

var animationBehavior = map[string]int64{
	"default":        0,
	"none":           2,
	"documentWindow": 3,
	"utilityWindow":  4,
	"alertPanel":     5,
}

const wtFlagsBase int64 = 1610612736

func formatNum(x float64) string {
	if x == math.Trunc(x) && !math.IsInf(x, 0) && !math.IsNaN(x) && math.Abs(x) <= 1e15 {
		return strconv.FormatInt(int64(x), 10)
	}
	return strconv.FormatFloat(x, 'f', -1, 64)
}

func formatSize(w, h float64) string {
	return "{" + formatNum(w) + ", " + formatNum(h) + "}"
}

func formatFrame(x, y, w, h float64) string {
	return "{{" + formatNum(x) + ", " + formatNum(y) + "}, {" + formatNum(w) + ", " + formatNum(h) + "}}"
}

func onlyAttrs(el *xmlNode, allowed map[string]struct{}, what string) error {
	var extra []string
	for k := range el.Attrs {
		if _, ok := allowed[k]; !ok {
			extra = append(extra, k)
		}
	}
	if len(extra) > 0 {
		sort.Strings(extra)
		if what == "" {
			what = el.Name
		}
		return fmt.Errorf("ibtool: unsupported attribute %v on <%s>", extra, what)
	}
	return nil
}

func onlyChildren(el *xmlNode, allowed map[string]struct{}) error {
	for _, c := range el.Children {
		if _, ok := allowed[c.Name]; !ok {
			return fmt.Errorf("ibtool: unsupported element <%s> inside <%s>", c.Name, el.Name)
		}
	}
	return nil
}

func checkYesNoAttrs(el *xmlNode, skipKey bool) error {
	for k, v := range el.Attrs {
		if skipKey && k == "key" {
			continue
		}
		if v != "YES" && v != "NO" {
			return fmt.Errorf("ibtool: <%s> attribute %s=%q must be YES or NO", el.Name, k, v)
		}
	}
	return nil
}

func attrSet(names ...string) map[string]struct{} {
	m := make(map[string]struct{}, len(names))
	for _, n := range names {
		m[n] = struct{}{}
	}
	return m
}

func validateRectNode(r *xmlNode, key string) ([4]float64, error) {
	if err := onlyAttrs(r, attrSet("key", "x", "y", "width", "height"), "rect"); err != nil {
		return [4]float64{}, err
	}
	if len(r.Children) > 0 {
		return [4]float64{}, fmt.Errorf("ibtool: <rect key=%q> must not have child elements", key)
	}
	var out [4]float64
	names := [4]string{"x", "y", "width", "height"}
	for i, name := range names {
		v, ok := r.attr(name)
		if !ok {
			return [4]float64{}, fmt.Errorf("ibtool: rect %q missing attribute %q", key, name)
		}
		f, err := strconv.ParseFloat(v, 64)
		if err != nil {
			return [4]float64{}, fmt.Errorf("ibtool: rect %q invalid %s=%q: %w", key, name, v, err)
		}
		if math.IsNaN(f) || math.IsInf(f, 0) {
			return [4]float64{}, fmt.Errorf("ibtool: rect %q non-finite %s=%q", key, name, v)
		}
		if math.Abs(f) > 1e15 {
			return [4]float64{}, fmt.Errorf("ibtool: rect %q out-of-range %s=%q", key, name, v)
		}
		out[i] = f
	}
	return out, nil
}

func parsePointNode(p *xmlNode) error {
	if err := onlyAttrs(p, attrSet("key", "x", "y"), "point"); err != nil {
		return err
	}
	if len(p.Children) > 0 {
		return fmt.Errorf("ibtool: <point> must not have child elements")
	}
	return nil
}

func windowPosition(mask *xmlNode, cr, sr [4]float64) (int64, [4]float64, error) {
	var left, right, top, bottom bool
	if mask != nil {
		allowed := attrSet("key", "leftStrut", "rightStrut", "topStrut", "bottomStrut", "widthSizable", "heightSizable")
		if err := onlyAttrs(mask, allowed, "windowPositionMask"); err != nil {
			return 0, [4]float64{}, err
		}
		if err := checkYesNoAttrs(mask, true); err != nil {
			return 0, [4]float64{}, err
		}
		if len(mask.Children) > 0 {
			return 0, [4]float64{}, fmt.Errorf("ibtool: windowPositionMask must not have child elements")
		}
		left = mask.get("leftStrut") == "YES"
		right = mask.get("rightStrut") == "YES"
		top = mask.get("topStrut") == "YES"
		bottom = mask.get("bottomStrut") == "YES"
	}

	var h int64 = 3
	if left && !right {
		h = 1
	} else if right && !left {
		h = 2
	}
	var v int64 = 12
	if bottom && !top {
		v = 8
	} else if top && !bottom {
		v = 4
	}
	m := h | v
	if h == 1 && v == 8 {
		m = 0
	}
	x := cr[0]
	if !left && !right {
		x = (sr[2] - cr[2]) / 2
	}
	y := cr[1]
	if !top && !bottom {
		y = (sr[3] - cr[3]) / 2
	}
	return wtFlagsBase | (m << 19), [4]float64{x, y, cr[2], cr[3]}, nil
}

func mangledName(cls, mod string) string {
	if mod == "" {
		return cls
	}
	return fmt.Sprintf("_TtC%d%s%d%s", len(mod), mod, len(cls), cls)
}

func outletConn(b *builder, src, dst *graphObj, label string) (*graphObj, error) {
	if src == nil {
		return nil, fmt.Errorf("ibtool: outlet %q has nil source", label)
	}
	if dst == nil {
		return nil, fmt.Errorf("ibtool: outlet %q cannot target nil destination (e.g., First Responder)", label)
	}
	return newObj("NSNibOutletConnector",
		fldObj("NSSource", src),
		fldObj("NSDestination", dst),
		fldObj("NSLabel", b.str(label)),
		fldNil("NSChildControllerCreationSelectorName"),
	), nil
}

func controlConn(b *builder, src, dst *graphObj, label string) *graphObj {
	fields := []graphField{fldObj("NSSource", src)}
	if dst != nil {
		fields = append(fields, fldObj("NSDestination", dst))
	}
	fields = append(fields, fldObj("NSLabel", b.str(label)))
	return newObj("NSNibControlConnector", fields...)
}

func validateConnections(el *xmlNode) error {
	seen := false
	for _, c := range el.Children {
		if c.Name != "connections" {
			continue
		}
		if seen {
			return fmt.Errorf("ibtool: duplicate <connections> element inside <%s>", el.Name)
		}
		seen = true
		if err := onlyAttrs(c, attrSet(), "connections"); err != nil {
			return err
		}
		for _, child := range c.Children {
			switch child.Name {
			case "outlet":
				if err := onlyAttrs(child, attrSet("property", "destination", "id"), "outlet"); err != nil {
					return err
				}
				if len(child.Children) > 0 {
					return fmt.Errorf("ibtool: <outlet> must not have child elements")
				}
				if child.get("property") == "" {
					return fmt.Errorf("ibtool: <outlet> missing property attribute")
				}
				if child.get("destination") == "" {
					return fmt.Errorf("ibtool: <outlet> missing destination attribute")
				}
			case "action":
				if err := onlyAttrs(child, attrSet("selector", "target", "id"), "action"); err != nil {
					return err
				}
				if len(child.Children) > 0 {
					return fmt.Errorf("ibtool: <action> must not have child elements")
				}
				if child.get("selector") == "" {
					return fmt.Errorf("ibtool: <action> missing selector attribute")
				}
				if child.get("target") == "" {
					return fmt.Errorf("ibtool: <action> missing target attribute")
				}
			default:
				return fmt.Errorf("ibtool: unsupported element <%s> inside <connections>", child.Name)
			}
		}
	}
	return nil
}

// ValidateDeploymentTarget checks that a deployment target string matches major[.minor[.patch]].
func ValidateDeploymentTarget(target string) error {
	if target == "" {
		return nil
	}
	if !deploymentTargetRe.MatchString(target) {
		return fmt.Errorf("ibtool: invalid --minimum-deployment-target %q (expected major[.minor[.patch]])", target)
	}
	return nil
}

// CompileXIB parses a macOS AppKit .xib XML document and returns the encoded NIBArchive bytes.
func CompileXIB(xmlData []byte) ([]byte, error) {
	root, err := parseXML(xmlData)
	if err != nil {
		return nil, err
	}
	if root.Name != "document" {
		return nil, fmt.Errorf("ibtool: expected <document> root element, got <%s>", root.Name)
	}
	docAllowed := attrSet(
		"type", "version", "toolsVersion", "systemVersion", "targetRuntime",
		"propertyAccessControl", "useAutolayout", "useTraitCollections",
		"useSafeAreas", "colorMatched", "customObjectInstantitationMethod",
	)
	if err := onlyAttrs(root, docAllowed, "document"); err != nil {
		return nil, err
	}
	if err := onlyChildren(root, attrSet("dependencies", "objects")); err != nil {
		return nil, err
	}
	if root.get("type") != "com.apple.InterfaceBuilder3.Cocoa.XIB" {
		return nil, fmt.Errorf("ibtool: only macOS XIB documents (com.apple.InterfaceBuilder3.Cocoa.XIB) are supported, got %q", root.get("type"))
	}
	instMethod, hasInst := root.attr("customObjectInstantitationMethod")
	if hasInst && instMethod != "direct" {
		return nil, fmt.Errorf("ibtool: unsupported customObjectInstantitationMethod=%q", instMethod)
	}
	direct := instMethod == "direct"

	if deps := root.findChild("dependencies", ""); deps != nil {
		if len(root.findChildren("dependencies")) > 1 {
			return nil, fmt.Errorf("ibtool: duplicate <dependencies> element")
		}
		if err := onlyAttrs(deps, attrSet(), "dependencies"); err != nil {
			return nil, err
		}
		if err := onlyChildren(deps, attrSet("deployment", "plugIn", "capability")); err != nil {
			return nil, err
		}
	}

	objNodes := root.findChildren("objects")
	if len(objNodes) == 0 {
		return nil, fmt.Errorf("ibtool: missing <objects> element")
	}
	if len(objNodes) > 1 {
		return nil, fmt.Errorf("ibtool: duplicate <objects> element")
	}
	objectsNode := objNodes[0]
	if err := onlyAttrs(objectsNode, attrSet(), "objects"); err != nil {
		return nil, err
	}

	b := newBuilder()
	ids := make(map[string]*graphObj)
	registerID := func(id string, obj *graphObj) error {
		if id != "" {
			if _, exists := ids[id]; exists {
				return fmt.Errorf("ibtool: duplicate object id %q", id)
			}
		}
		ids[id] = obj
		return nil
	}
	var keys []*graphObj
	var parents []*graphObj
	var conns []*graphObj
	var windows []*graphObj

	type todoItem struct {
		el  *xmlNode
		obj *graphObj
	}
	var todo []todoItem
	grp := make(map[string]int)

	cref := func(name, mod, prov string) *graphObj {
		modFld := fldNil("IBModuleName")
		if mod != "" {
			modFld = fldObj("IBModuleName", b.str(mod))
		}
		provFld := fldNil("IBModuleProvider")
		if prov != "" {
			provFld = fldObj("IBModuleProvider", b.str(prov))
		}
		return newObj("IBClassReference",
			fldObj("IBClassName", b.str(name)),
			modFld,
			provFld,
		)
	}

	menuAllowed := attrSet("id", "title", "systemMenu", "key")
	menuItemAllowed := attrSet("id", "title", "keyEquivalent", "isSeparatorItem")
	modifierAllowed := attrSet("key", "shift", "control", "option", "command")
	customObjAllowed := attrSet("id", "userLabel", "customClass", "customModule", "customModuleProvider")
	windowAllowed := attrSet("title", "allowsToolTipsWhenApplicationIsInactive", "autorecalculatesKeyViewLoop", "releasedWhenClosed", "animationBehavior", "id")
	styleMaskAllowed := attrSet("key", "titled", "closable", "miniaturizable", "resizable")
	viewAllowed := attrSet("key", "id")
	autoMaskAllowed := attrSet("key", "flexibleMaxX", "flexibleMinX", "flexibleMaxY", "flexibleMinY", "widthSizable", "heightSizable")

	var buildMenu func(el *xmlNode, parent *graphObj, g int, hasGroup bool, depth int) (*graphObj, error)
	var buildMenuItem func(el *xmlNode, parentMenu *graphObj, g int, hasGroup bool, depth int) (*graphObj, error)

	buildMenuItem = func(el *xmlNode, parentMenu *graphObj, g int, hasGroup bool, depth int) (*graphObj, error) {
		if depth > maxMenuDepth {
			return nil, fmt.Errorf("ibtool: menu nesting exceeds maximum depth (%d)", maxMenuDepth)
		}
		if err := onlyAttrs(el, menuItemAllowed, "menuItem"); err != nil {
			return nil, err
		}
		if err := validateConnections(el); err != nil {
			return nil, err
		}
		var mm *xmlNode
		var sub *xmlNode
		for _, c := range el.Children {
			switch c.Name {
			case "modifierMask":
				if c.get("key") != "keyEquivalentModifierMask" {
					return nil, fmt.Errorf("ibtool: unsupported <modifierMask key=%q> on <menuItem>", c.get("key"))
				}
				if mm != nil {
					return nil, fmt.Errorf("ibtool: duplicate <modifierMask> on <menuItem>")
				}
				if err := onlyAttrs(c, modifierAllowed, "modifierMask"); err != nil {
					return nil, err
				}
				if err := checkYesNoAttrs(c, true); err != nil {
					return nil, err
				}
				if len(c.Children) > 0 {
					return nil, fmt.Errorf("ibtool: <modifierMask> must not have child elements")
				}
				mm = c
			case "menu":
				if c.get("key") != "submenu" {
					return nil, fmt.Errorf("ibtool: unsupported <menu key=%q> on <menuItem>", c.get("key"))
				}
				if sub != nil {
					return nil, fmt.Errorf("ibtool: duplicate submenu on <menuItem>")
				}
				sub = c
			case "connections":
				// Validated above.
			default:
				return nil, fmt.Errorf("ibtool: unsupported element <%s> inside <menuItem>", c.Name)
			}
		}

		id := el.get("id")
		if hasGroup {
			grp[id] = g
		}
		it := newObj("NSMenuItem")
		if err := registerID(id, it); err != nil {
			return nil, err
		}
		keys = append(keys, it)
		parents = append(parents, parentMenu)
		todo = append(todo, todoItem{el: el, obj: it})

		var sep bool
		if v, ok := el.attr("isSeparatorItem"); ok {
			if v != "YES" && v != "NO" {
				return nil, fmt.Errorf("ibtool: <menuItem> attribute isSeparatorItem=%q must be YES or NO", v)
			}
			sep = v == "YES"
		}
		ke := el.get("keyEquivalent")
		var mods int64
		if mm != nil {
			if mm.get("shift") == "YES" {
				mods += 131072
			}
			if mm.get("control") == "YES" {
				mods += 262144
			}
			if mm.get("option") == "YES" {
				mods += 524288
			}
			if mm.get("command") == "YES" {
				mods += 1048576
			}
		} else if !sep {
			mods = 1048576
		}

		var sm *graphObj
		if sub != nil {
			var err error
			sm, err = buildMenu(sub, it, g, hasGroup, depth+1)
			if err != nil {
				return nil, err
			}
		}

		fields := []graphField{fldWeak("NSMenu", parentMenu)}
		if sep {
			fields = append(fields, fldBool("NSIsDisabled", false), fldBool("NSIsSeparator", false))
		}
		fields = append(fields,
			fldBool("NSAllowsKeyEquivalentLocalization", false),
			fldBool("NSAllowsKeyEquivalentMirroring", false),
			fldObj("NSTitle", b.str(el.get("title"))),
			fldObj("NSKeyEquiv", b.str(ke)),
		)
		if mods != 0 {
			fields = append(fields, fldInt32("NSKeyEquivModMask", mods))
		}
		fields = append(fields,
			fldInt32("NSMnemonicLoc", 2147483647),
			fldObj("NSOnImage", b.img("NSMenuCheckmark", "{18, 16}")),
			fldObj("NSMixedImage", b.img("NSMenuMixedState", "{18, 4}")),
		)
		if sm != nil {
			fields = append(fields,
				fldObj("NSAction", b.str("submenuAction:")),
				fldObj("NSTarget", sm),
				fldObj("NSSubmenu", sm),
			)
		}
		fields = append(fields, fldBool("NSHiddenInRepresentation", true))
		it.fields = fields
		return it, nil
	}

	buildMenu = func(el *xmlNode, parent *graphObj, g int, hasGroup bool, depth int) (*graphObj, error) {
		if depth > maxMenuDepth {
			return nil, fmt.Errorf("ibtool: menu nesting exceeds maximum depth (%d)", maxMenuDepth)
		}
		if err := onlyAttrs(el, menuAllowed, "menu"); err != nil {
			return nil, err
		}
		title, hasTitle := el.attr("title")
		if !hasTitle {
			return nil, fmt.Errorf("ibtool: <menu id=%q> missing required title attribute", el.get("id"))
		}
		smAttr, hasSM := el.attr("systemMenu")
		var sysName string
		if hasSM {
			var ok bool
			sysName, ok = sysMenus[smAttr]
			if !ok {
				return nil, fmt.Errorf("ibtool: unsupported system menu %q", smAttr)
			}
		}
		var itemsContainer *xmlNode
		for _, c := range el.Children {
			switch c.Name {
			case "items":
				if itemsContainer != nil {
					return nil, fmt.Errorf("ibtool: duplicate <items> inside <menu>")
				}
				if err := onlyAttrs(c, attrSet(), "items"); err != nil {
					return nil, err
				}
				if err := onlyChildren(c, attrSet("menuItem")); err != nil {
					return nil, err
				}
				itemsContainer = c
			case "point":
				if err := parsePointNode(c); err != nil {
					return nil, err
				}
			default:
				return nil, fmt.Errorf("ibtool: unsupported element <%s> inside <menu>", c.Name)
			}
		}

		m := newObj("NSMenu")
		if err := registerID(el.get("id"), m); err != nil {
			return nil, err
		}
		keys = append(keys, m)
		parents = append(parents, parent)

		var items []*graphObj
		if itemsContainer != nil {
			isMain := smAttr == "main"
			for n, child := range itemsContainer.findChildren("menuItem") {
				cg, cHas := g, hasGroup
				if isMain {
					cg, cHas = n, true
				}
				it, err := buildMenuItem(child, m, cg, cHas, depth+1)
				if err != nil {
					return nil, err
				}
				items = append(items, it)
			}
		}

		fields := []graphField{
			fldObj("NSTitle", b.str(title)),
			fldObj("NSMenuItems", b.arr(items, "NSMutableArray")),
		}
		if sysName != "" {
			fields = append(fields, fldObj("NSName", b.str(sysName)))
		}
		m.fields = fields
		return m, nil
	}

	var rootObj *graphObj
	// Sentinel object representing "root" parent before File's Owner (-2) is resolved.
	rootSentinel := &graphObj{cls: "<root>", idx: -1}

	for _, el := range objectsNode.Children {
		switch el.Name {
		case "customObject":
			if err := onlyAttrs(el, customObjAllowed, "customObject"); err != nil {
				return nil, err
			}
			cid := el.get("id")
			cls, hasCls := el.attr("customClass")
			switch cid {
			case "-2":
				if _, hasMod := el.attr("customModule"); hasMod {
					return nil, fmt.Errorf("ibtool: customModule is not supported on File's Owner (-2)")
				}
				if _, hasProv := el.attr("customModuleProvider"); hasProv {
					return nil, fmt.Errorf("ibtool: customModuleProvider is not supported on File's Owner (-2)")
				}
				if len(el.Children) > 0 {
					return nil, fmt.Errorf("ibtool: unsupported child element <%s> on File's Owner (-2)", el.Children[0].Name)
				}
				if !hasCls || cls == "" {
					if !direct {
						return nil, fmt.Errorf("ibtool: File's Owner (-2) without customClass requires customObjectInstantitationMethod=\"direct\"")
					}
					rootObj = newObj("NSCustomObject", fldObj("NSClassName", b.str("NSObject")))
				} else {
					rootObj = newObj("NSCustomObject",
						fldObj("IBClassReference", cref(cls, "", "")),
						fldObj("NSClassName", b.str(cls)),
					)
				}
				if err := registerID(cid, rootObj); err != nil {
					return nil, err
				}
			case "-1":
				if _, hasMod := el.attr("customModule"); hasMod {
					return nil, fmt.Errorf("ibtool: customModule is not supported on First Responder (-1)")
				}
				if _, hasProv := el.attr("customModuleProvider"); hasProv {
					return nil, fmt.Errorf("ibtool: customModuleProvider is not supported on First Responder (-1)")
				}
				if len(el.Children) > 0 {
					return nil, fmt.Errorf("ibtool: unsupported child element <%s> on First Responder (-1)", el.Children[0].Name)
				}
				if err := registerID(cid, nil); err != nil {
					return nil, err
				}
			case "-3":
				if _, hasMod := el.attr("customModule"); hasMod {
					return nil, fmt.Errorf("ibtool: customModule is not supported on Application (-3)")
				}
				if _, hasProv := el.attr("customModuleProvider"); hasProv {
					return nil, fmt.Errorf("ibtool: customModuleProvider is not supported on Application (-3)")
				}
				if len(el.Children) > 0 {
					return nil, fmt.Errorf("ibtool: unsupported child element <%s> on Application (-3)", el.Children[0].Name)
				}
				if !hasCls || cls == "" {
					return nil, fmt.Errorf("ibtool: Application (-3) missing required customClass attribute")
				}
				o := newObj("NSCustomObject",
					fldObj("IBClassReference", cref(cls, "", "")),
					fldObj("NSClassName", b.str("NSApplication")),
				)
				if err := registerID(cid, o); err != nil {
					return nil, err
				}
				keys = append(keys, o)
				parents = append(parents, rootSentinel)
			default:
				if !hasCls || cls == "" {
					return nil, fmt.Errorf("ibtool: <customObject id=%q> missing required customClass attribute", cid)
				}
				if err := onlyChildren(el, attrSet("connections")); err != nil {
					return nil, err
				}
				if err := validateConnections(el); err != nil {
					return nil, err
				}
				if direct {
					if el.get("customModule") != "" || el.get("customModuleProvider") != "" {
						return nil, fmt.Errorf("ibtool: only an AppKit class without a module is supported for direct XIB customObject %q", cid)
					}
					if err := onlyAttrs(el, attrSet("id", "customClass"), "customObject"); err != nil {
						return nil, err
					}
					o := newObj("NSClassSwapper",
						fldObj("NSClassName", b.str(cls)),
						fldObj("NSOriginalClassName", b.str("NSObject")),
						fldBool("NSInitializeWithInit", false),
					)
					if err := registerID(cid, o); err != nil {
						return nil, err
					}
					keys = append(keys, o)
					parents = append(parents, rootSentinel)
					todo = append(todo, todoItem{el: el, obj: o})
				} else {
					mod := el.get("customModule")
					prov := el.get("customModuleProvider")
					o := newObj("NSCustomObject",
						fldObj("IBClassReference", cref(cls, mod, prov)),
						fldObj("NSClassName", b.str(mangledName(cls, mod))),
					)
					if err := registerID(cid, o); err != nil {
						return nil, err
					}
					keys = append(keys, o)
					parents = append(parents, rootSentinel)
					todo = append(todo, todoItem{el: el, obj: o})
				}
			}

		case "menu":
			if el.get("systemMenu") != "main" {
				return nil, fmt.Errorf("ibtool: top-level <menu id=%q> without systemMenu=\"main\" is not supported", el.get("id"))
			}
			if _, err := buildMenu(el, rootSentinel, 0, false, 0); err != nil {
				return nil, err
			}

		case "window":
			if err := onlyAttrs(el, windowAllowed, "window"); err != nil {
				return nil, err
			}
			if _, hasTitle := el.attr("title"); !hasTitle {
				return nil, fmt.Errorf("ibtool: <window id=%q> missing required title attribute", el.get("id"))
			}
			for k, want := range map[string]string{
				"allowsToolTipsWhenApplicationIsInactive": "NO",
				"autorecalculatesKeyViewLoop":             "NO",
				"releasedWhenClosed":                      "NO",
			} {
				if v, ok := el.attr(k); ok && v != want {
					return nil, fmt.Errorf("ibtool: unsupported %s=%q on <window>", k, v)
				}
			}
			ab, hasAB := el.attr("animationBehavior")
			if hasAB && ab == "" {
				return nil, fmt.Errorf("ibtool: empty animationBehavior attribute on <window>")
			}
			if !hasAB {
				ab = "default"
			}
			an, ok := animationBehavior[ab]
			if !ok {
				return nil, fmt.Errorf("ibtool: unsupported animationBehavior=%q on <window>", ab)
			}

			var sm, posMask, crNode, srNode, cv *xmlNode
			for _, c := range el.Children {
				switch c.Name {
				case "windowStyleMask":
					if c.get("key") != "styleMask" {
						return nil, fmt.Errorf("ibtool: unsupported <windowStyleMask key=%q> on <window>", c.get("key"))
					}
					if sm != nil {
						return nil, fmt.Errorf("ibtool: duplicate <windowStyleMask> on <window>")
					}
					if err := onlyAttrs(c, styleMaskAllowed, "windowStyleMask"); err != nil {
						return nil, err
					}
					if err := checkYesNoAttrs(c, true); err != nil {
						return nil, err
					}
					if len(c.Children) > 0 {
						return nil, fmt.Errorf("ibtool: <windowStyleMask> must not have child elements")
					}
					sm = c
				case "windowPositionMask":
					if c.get("key") != "initialPositionMask" {
						return nil, fmt.Errorf("ibtool: unsupported <windowPositionMask key=%q> on <window>", c.get("key"))
					}
					if posMask != nil {
						return nil, fmt.Errorf("ibtool: duplicate <windowPositionMask> on <window>")
					}
					posMask = c
				case "rect":
					switch c.get("key") {
					case "contentRect":
						if crNode != nil {
							return nil, fmt.Errorf("ibtool: duplicate <rect key=\"contentRect\"> on <window>")
						}
						crNode = c
					case "screenRect":
						if srNode != nil {
							return nil, fmt.Errorf("ibtool: duplicate <rect key=\"screenRect\"> on <window>")
						}
						srNode = c
					default:
						return nil, fmt.Errorf("ibtool: unsupported <rect key=%q> on <window>", c.get("key"))
					}
				case "view":
					if c.get("key") != "contentView" {
						return nil, fmt.Errorf("ibtool: unsupported <view key=%q> on <window>", c.get("key"))
					}
					if cv != nil {
						return nil, fmt.Errorf("ibtool: duplicate <view key=\"contentView\"> on <window>")
					}
					cv = c
				case "point":
					if err := parsePointNode(c); err != nil {
						return nil, err
					}
				default:
					return nil, fmt.Errorf("ibtool: unsupported element <%s> inside <window>", c.Name)
				}
			}

			if sm == nil {
				return nil, fmt.Errorf("ibtool: <window> missing <windowStyleMask key=\"styleMask\">")
			}
			var style int64
			if sm.get("titled") == "YES" {
				style += 1
			}
			if sm.get("closable") == "YES" {
				style += 2
			}
			if sm.get("miniaturizable") == "YES" {
				style += 4
			}
			if sm.get("resizable") == "YES" {
				style += 8
			}
			cr := [4]float64{0, 0, 1000, 1000}
			if crNode != nil {
				var err error
				cr, err = validateRectNode(crNode, "contentRect")
				if err != nil {
					return nil, err
				}
			}
			sr := [4]float64{0, 0, 1000, 1000}
			if srNode != nil {
				var err error
				sr, err = validateRectNode(srNode, "screenRect")
				if err != nil {
					return nil, err
				}
			}
			wtf, adjCR, err := windowPosition(posMask, cr, sr)
			if err != nil {
				return nil, err
			}
			if cv == nil {
				return nil, fmt.Errorf("ibtool: <window> missing <view key=\"contentView\">")
			}
			if err := onlyAttrs(cv, viewAllowed, "view"); err != nil {
				return nil, err
			}
			var cvFrameNode *xmlNode
			for _, c := range cv.Children {
				switch c.Name {
				case "rect":
					if c.get("key") != "frame" {
						return nil, fmt.Errorf("ibtool: unsupported <rect key=%q> on <view>", c.get("key"))
					}
					if cvFrameNode != nil {
						return nil, fmt.Errorf("ibtool: duplicate <rect key=\"frame\"> on <view>")
					}
					cvFrameNode = c
				case "autoresizingMask":
					if c.get("key") != "autoresizingMask" {
						return nil, fmt.Errorf("ibtool: unsupported <autoresizingMask key=%q> on <view>", c.get("key"))
					}
					if err := onlyAttrs(c, autoMaskAllowed, "autoresizingMask"); err != nil {
						return nil, err
					}
					if err := checkYesNoAttrs(c, true); err != nil {
						return nil, err
					}
					if len(c.Children) > 0 {
						return nil, fmt.Errorf("ibtool: <autoresizingMask> must not have child elements")
					}
					for k, val := range c.Attrs {
						if k != "key" && val == "YES" {
							return nil, fmt.Errorf("ibtool: unsupported autoresizingMask flag %s=\"YES\" on window contentView", k)
						}
					}
				default:
					return nil, fmt.Errorf("ibtool: unsupported element <%s> inside <view>", c.Name)
				}
			}
			cvRect := [4]float64{0, 0, 1000, 1000}
			if cvFrameNode != nil {
				var err error
				cvRect, err = validateRectNode(cvFrameNode, "frame")
				if err != nil {
					return nil, err
				}
			}

			v := newObj("NSView",
				fldNil("NSNextResponder"),
				fldNil("NSNibTouchBar"),
				fldInt16("NSvFlags", 256),
				fldObj("NSFrameSize", b.str(formatSize(cvRect[2], cvRect[3]))),
				fldBool("NSViewWantsBestResolutionOpenGLSurface", false),
				fldNil("IBNSSafeAreaLayoutGuide"),
				fldNil("IBNSLayoutMarginsGuide"),
				fldInt8("IBNSClipsToBounds", 0),
			)
			wFields := []graphField{
				fldInt8("NSWindowStyleMask", style),
				fldInt8("NSWindowBacking", 2),
				fldObj("NSWindowRect", b.str(formatFrame(adjCR[0], adjCR[1], adjCR[2], adjCR[3]))),
				fldInt32("NSWTFlags", wtf),
				fldObj("NSWindowTitle", b.str(el.get("title"))),
				fldObj("NSWindowSubtitle", b.str("")),
				fldObj("NSWindowClass", b.str("NSWindow")),
				fldNil("NSViewClass"),
				fldNil("NSUserInterfaceItemIdentifier"),
				fldObj("NSWindowView", v),
				fldObj("NSScreenRect", b.str(formatFrame(sr[0], sr[1], sr[2], sr[3]))),
				fldObj("NSMaxSize", b.str("{10000000000000, 10000000000000}")),
			}
			if an != 0 {
				wFields = append(wFields, fldInt8("NSWindowAnimationBehavior", an))
			}
			wFields = append(wFields,
				fldBool("NSWindowIsRestorable", false),
				fldObj("NSMinFullScreenContentSize", b.str("{0, 0}")),
				fldObj("NSMaxFullScreenContentSize", b.str("{0, 0}")),
			)
			w := newObj("NSWindowTemplate", wFields...)
			if err := registerID(el.get("id"), w); err != nil {
				return nil, err
			}
			windows = append(windows, w)
			keys = append(keys, w, v)
			parents = append(parents, rootSentinel, w)

		case "customView":
			return nil, fmt.Errorf("ibtool: top-level <customView> direct XIBs are not yet supported by native Go ibtool (supported scope: macOS menu/window XIBs)")

		default:
			return nil, fmt.Errorf("ibtool: unsupported element <%s>", el.Name)
		}
	}

	if rootObj == nil {
		return nil, fmt.Errorf("ibtool: missing File's Owner (-2)")
	}
	for i, p := range parents {
		if p == rootSentinel {
			parents[i] = rootObj
		}
	}

	// Sort connections matching ibtool: custom objects first, then main menu top-level groups last-to-first.
	sort.SliceStable(todo, func(i, j int) bool {
		gi, oki := grp[todo[i].el.get("id")]
		gj, okj := grp[todo[j].el.get("id")]
		ki0, ki1 := 0, 0
		if oki {
			ki0, ki1 = 1, -gi
		}
		kj0, kj1 := 0, 0
		if okj {
			kj0, kj1 = 1, -gj
		}
		if ki0 != kj0 {
			return ki0 < kj0
		}
		return ki1 < kj1
	})

	for _, item := range todo {
		connNode := item.el.findChild("connections", "")
		if connNode == nil {
			continue
		}
		for _, oc := range connNode.findChildren("outlet") {
			dstID := oc.get("destination")
			dst, ok := ids[dstID]
			if !ok {
				return nil, fmt.Errorf("ibtool: outlet %q references unknown destination %q", oc.get("property"), dstID)
			}
			conn, err := outletConn(b, item.obj, dst, oc.get("property"))
			if err != nil {
				return nil, err
			}
			conns = append(conns, conn)
		}
		for _, ac := range connNode.findChildren("action") {
			tgtID := ac.get("target")
			tgt, ok := ids[tgtID]
			if !ok {
				return nil, fmt.Errorf("ibtool: action %q references unknown target %q", ac.get("selector"), tgtID)
			}
			conns = append(conns, controlConn(b, item.obj, tgt, ac.get("selector")))
		}
	}

	// finish() matching macnib.py
	emptyArr := b.empty("NSArray")
	oid := make([]*graphObj, 0, 1+len(keys)+len(conns))
	oid = append(oid, rootObj)
	oid = append(oid, keys...)
	oid = append(oid, conns...)

	oidVals := make([]*graphObj, len(oid))
	for i := range oid {
		numObj, err := b.num(int64(i + 1))
		if err != nil {
			return nil, err
		}
		oidVals[i] = numObj
	}

	dataObj := newObj("NSIBObjectData",
		fldObj("NSRoot", rootObj),
		fldObj("NSVisibleWindows", b.arr(windows, "NSMutableSet")),
		fldObj("NSConnections", b.arr(conns, "NSMutableArray")),
		fldObj("NSObjectsKeys", b.arr(keys, "NSArray")),
		fldObj("NSObjectsValues", b.arr(parents, "NSArray")),
		fldObj("NSOidsKeys", b.arr(oid, "NSArray")),
		fldObj("NSOidsValues", b.arr(oidVals, "NSArray")),
		fldObj("NSAccessibilityConnectors", b.empty("NSMutableArray")),
		fldObj("NSAccessibilityOidsKeys", emptyArr),
		fldObj("NSAccessibilityOidsValues", emptyArr),
	)
	top := newObj("NSObject",
		fldObj("IB.objectdata", dataObj),
		fldInt8("IB.systemFontUpdateVersion", 1),
	)
	if err := b.alloc(top); err != nil {
		return nil, err
	}

	objs, err := b.finalize()
	if err != nil {
		return nil, err
	}
	return WriteNIBArchive(objs)
}

// Compile reads a macOS .xib file, compiles it into a NIBArchive, and writes OutputPath atomically.
func Compile(opts CompileOptions) error {
	if strings.TrimSpace(opts.InputPath) == "" {
		return fmt.Errorf("ibtool: missing input XIB path")
	}
	if strings.TrimSpace(opts.OutputPath) == "" {
		return fmt.Errorf("ibtool: missing --compile output path")
	}
	if err := ValidateDeploymentTarget(opts.MinimumDeploymentTarget); err != nil {
		return err
	}
	data, err := os.ReadFile(opts.InputPath)
	if err != nil {
		return fmt.Errorf("ibtool: read %q: %w", opts.InputPath, err)
	}
	outBytes, err := CompileXIB(data)
	if err != nil {
		return err
	}
	return writeFileAtomic(opts.OutputPath, outBytes, 0o644)
}

func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return fmt.Errorf("ibtool: create output directory %q: %w", dir, err)
	}
	tmp, err := os.CreateTemp(dir, ".inix-ibtool-*")
	if err != nil {
		return fmt.Errorf("ibtool: create temp file in %q: %w", dir, err)
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("ibtool: write temp file: %w", err)
	}
	if err := tmp.Chmod(perm); err != nil {
		_ = tmp.Close()
		return fmt.Errorf("ibtool: chmod temp file: %w", err)
	}
	if err := tmp.Close(); err != nil {
		return fmt.Errorf("ibtool: close temp file: %w", err)
	}
	if err := os.Rename(tmpName, path); err != nil {
		return fmt.Errorf("ibtool: rename temp file to %q: %w", path, err)
	}
	cleanup = false
	return nil
}
