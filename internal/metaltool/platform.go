package metaltool

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"regexp"
	"strconv"
	"strings"
)

const WrapHeaderSize = 20

// Platform holds the target metadata written into MTLB headers and AIR bitcode.
type Platform struct {
	Word       uint16
	OS         byte
	Triple     string
	AIRMajor   uint16
	AIRMinor   uint16
	LangMajor  uint16
	LangMinor  uint16
	OSVer      uint32
	ScalarTBAA bool
	Ident      string
	XVer       string
	SDK        int
	SDKMinor   int
}

// Platforms maps platform names accepted by metal.py / msl.py to their metadata.
var Platforms = buildPlatforms()

func buildPlatforms() map[string]Platform {
	type xver struct {
		ident    string
		xver     string
		sdk      int
		sdkMinor int
	}
	x26 := xver{"Apple metal version 32023.830 (metalfe-32023.830.2)", "32023.830.2", 26, 0}
	x27 := xver{"Apple metal version 32023.921 (metalfe-32023.921.6)", "32023.921.6", 27, 0}
	x273 := xver{"Apple metal version 32023.928 (metalfe-32023.928.1)", "32023.928.1", 27, 3}

	m := map[string]Platform{
		"macosx": {
			Word: 0x8001, OS: 0x81, Triple: "air64_v28-apple-macosx26.0.0",
			AIRMajor: 2, AIRMinor: 8, LangMajor: 4, LangMinor: 0,
			OSVer: 26, ScalarTBAA: false,
			Ident: x26.ident, XVer: x26.xver, SDK: x26.sdk, SDKMinor: x26.sdkMinor,
		},
		"iphoneos": {
			Word: 0x0001, OS: 0x82, Triple: "air64_v28-apple-ios26.0.0",
			AIRMajor: 2, AIRMinor: 8, LangMajor: 4, LangMinor: 0,
			OSVer: 26, ScalarTBAA: false,
			Ident: x26.ident, XVer: x26.xver, SDK: x26.sdk, SDKMinor: x26.sdkMinor,
		},
		"macosx27": {
			Word: 0x8001, OS: 0x81, Triple: "air64_v28-apple-macosx26.0.0",
			AIRMajor: 2, AIRMinor: 8, LangMajor: 4, LangMinor: 0,
			OSVer: 26, ScalarTBAA: false,
			Ident: x27.ident, XVer: x27.xver, SDK: x27.sdk, SDKMinor: x27.sdkMinor,
		},
		"macosx27.3": {
			Word: 0x8001, OS: 0x81, Triple: "air64_v29-apple-macosx27.3.0",
			AIRMajor: 2, AIRMinor: 9, LangMajor: 4, LangMinor: 1,
			OSVer: 27 | (3 << 16), ScalarTBAA: true,
			Ident: x273.ident, XVer: x273.xver, SDK: x273.sdk, SDKMinor: x273.sdkMinor,
		},
		"iphoneos27": {
			Word: 0x0001, OS: 0x82, Triple: "air64_v29-apple-ios27.0.0",
			AIRMajor: 2, AIRMinor: 9, LangMajor: 4, LangMinor: 1,
			OSVer: 27, ScalarTBAA: true,
			Ident: x27.ident, XVer: x27.xver, SDK: x27.sdk, SDKMinor: x27.sdkMinor,
		},
	}

	for _, suffix := range []string{"", "27"} {
		base := m["iphoneos"+suffix]
		for _, spec := range []struct {
			name string
			tri  string
			osb  byte
		}{
			{"appletvos", "tvos", 0x83},
			{"xros", "xros", 0x8b},
		} {
			p := base
			p.OS = spec.osb
			p.Triple = strings.Replace(base.Triple, "ios", spec.tri, 1)
			m[spec.name+suffix] = p
		}
	}

	m["maccatalyst"] = Platform{
		Word: 0x8001, OS: 0x86, Triple: "air64_v28-apple-ios26.0.0-macabi",
		AIRMajor: 2, AIRMinor: 8, LangMajor: 4, LangMinor: 0,
		OSVer: 26, ScalarTBAA: false,
		Ident: x26.ident, XVer: x26.xver, SDK: x26.sdk, SDKMinor: x26.sdkMinor,
	}
	mc27 := m["maccatalyst"]
	mc27.Ident, mc27.XVer, mc27.SDK, mc27.SDKMinor = x27.ident, x27.xver, x27.sdk, x27.sdkMinor
	m["maccatalyst27"] = mc27

	mc27d27 := m["iphoneos27"]
	mc27d27.Word = 0x8001
	mc27d27.OS = 0x86
	mc27d27.Triple = "air64_v29-apple-ios27.0.0-macabi"
	m["maccatalyst27d27"] = mc27d27

	for _, suffix := range []string{"", "27"} {
		base := m["iphoneos"+suffix]
		for _, spec := range []struct {
			name string
			tri  string
			osb  byte
		}{
			{"iphonesimulator", "ios", 0x87},
			{"appletvsimulator", "tvos", 0x88},
			{"xrsimulator", "xros", 0x8c},
		} {
			p := base
			p.OS = spec.osb
			p.Triple = strings.Replace(base.Triple, "ios", spec.tri, 1) + "-simulator"
			m[spec.name+suffix] = p
		}
	}

	return m
}

var mtlType = map[string]byte{
	"float":  3,
	"float4": 6,
	"half":   16,
	"int":    29,
	"uint":   33,
	"short":  37,
	"bool":   53,
}

var scalarBase = map[string]byte{
	"float":  3,
	"half":   16,
	"int":    29,
	"uint":   33,
	"short":  37,
	"ushort": 41,
	"uchar":  49,
}

var stageInTypeRE = regexp.MustCompile(`^([a-z]+)([234])?$`)

// StageInType returns the MTLDataType byte for a stage-in or layer attribute type name.
func StageInType(name string) (byte, error) {
	m := stageInTypeRE.FindStringSubmatch(name)
	if m == nil {
		return 0, fmt.Errorf("metal: stage-in attribute type %s", name)
	}
	base, ok := scalarBase[m[1]]
	if !ok {
		return 0, fmt.Errorf("metal: stage-in attribute type %s", name)
	}
	if m[2] != "" {
		n, _ := strconv.Atoi(m[2])
		return base + byte(n-1), nil
	}
	return base, nil
}

// FunctionConst represents a function constant entry in public metadata.
type FunctionConst struct {
	Name  string
	Type  string
	Index uint16
	Used  bool
}

// StageInAttr represents a stage-in attribute entry in public metadata.
type StageInAttr struct {
	Name  string
	Index byte
	Used  bool
	Type  string
}

// LibraryFunc holds a single compiled function to pack into an MTLB container.
type LibraryFunc struct {
	Name    string
	Type    byte
	Bitcode []byte
	HasAIR  bool
	AIR     [2]uint16
	HasLang bool
	Lang    [2]uint16
	Consts  []FunctionConst
	StageIn []StageInAttr
	Layer   string
}

// Wrap wraps raw LLVM bitcode in the Darwin/AIR 20-byte bitcode wrapper header if not already wrapped.
func Wrap(bc []byte) []byte {
	if len(bc) >= 4 && bc[0] == 0xde && bc[1] == 0xc0 && bc[2] == 0x17 && bc[3] == 0x0b {
		return bc
	}
	out := make([]byte, WrapHeaderSize+len(bc))
	binary.LittleEndian.PutUint32(out[0:4], 0x0B17C0DE)
	binary.LittleEndian.PutUint32(out[4:8], 0)
	binary.LittleEndian.PutUint32(out[8:12], WrapHeaderSize)
	binary.LittleEndian.PutUint32(out[12:16], uint32(len(bc)))
	binary.LittleEndian.PutUint32(out[16:20], 0xFFFFFFFF)
	copy(out[WrapHeaderSize:], bc)
	return out
}

func pad16(b []byte) []byte {
	rem := len(b) % 16
	if rem == 0 {
		return b
	}
	pad := 16 - rem
	out := make([]byte, len(b)+pad)
	copy(out, b)
	return out
}

func appendU16(buf *bytes.Buffer, v uint16) {
	var b [2]byte
	binary.LittleEndian.PutUint16(b[:], v)
	buf.Write(b[:])
}

func appendU32(buf *bytes.Buffer, v uint32) {
	var b [4]byte
	binary.LittleEndian.PutUint32(b[:], v)
	buf.Write(b[:])
}

func appendU64(buf *bytes.Buffer, v uint64) {
	var b [8]byte
	binary.LittleEndian.PutUint64(b[:], v)
	buf.Write(b[:])
}

// PublicMD builds the public metadata block of a function.
func PublicMD(consts []FunctionConst, stageIn []StageInAttr) ([]byte, error) {
	if len(consts) > 0 && len(stageIn) > 0 {
		return nil, fmt.Errorf("metal: function constants together with stage-in attributes (tag order not observed)")
	}
	if len(stageIn) > 0 {
		var att, ty bytes.Buffer
		appendU16(&att, uint16(len(stageIn)))
		appendU16(&ty, uint16(len(stageIn)))
		for _, s := range stageIn {
			att.WriteString(s.Name)
			att.WriteByte(0)
			var flag byte
			if s.Used {
				flag = 0x80
			}
			att.WriteByte(s.Index)
			att.WriteByte(flag)
			code, err := StageInType(s.Type)
			if err != nil {
				return nil, err
			}
			ty.WriteByte(code)
		}
		var tags bytes.Buffer
		tags.WriteString("VATT")
		appendU16(&tags, uint16(att.Len()))
		tags.Write(att.Bytes())
		tags.WriteString("VATY")
		appendU16(&tags, uint16(ty.Len()))
		tags.Write(ty.Bytes())
		tags.WriteString("ENDT")
		var out bytes.Buffer
		appendU32(&out, uint32(tags.Len()))
		out.Write(tags.Bytes())
		return out.Bytes(), nil
	}
	if len(consts) == 0 {
		var out bytes.Buffer
		appendU32(&out, 4)
		out.WriteString("ENDT")
		return out.Bytes(), nil
	}
	var payload bytes.Buffer
	appendU16(&payload, uint16(len(consts)))
	for _, c := range consts {
		code, ok := mtlType[c.Type]
		if !ok {
			return nil, fmt.Errorf("metal: unknown function constant type %q", c.Type)
		}
		payload.WriteString(c.Name)
		payload.WriteByte(0)
		payload.WriteByte(code)
		appendU16(&payload, c.Index)
		if c.Used {
			payload.WriteByte(1)
		} else {
			payload.WriteByte(0)
		}
	}
	var tags bytes.Buffer
	tags.WriteString("CNST")
	appendU16(&tags, uint16(payload.Len()))
	tags.Write(payload.Bytes())
	tags.WriteString("ENDT")
	var out bytes.Buffer
	appendU32(&out, uint32(tags.Len()))
	out.Write(tags.Bytes())
	return out.Bytes(), nil
}

// PackMulti packs one or more compiled functions into an MTLB container matching metal.pack_multi.
func PackMulti(funcs []LibraryFunc, platform string, libMaj, libMin uint16, osverOverride *uint32) ([]byte, error) {
	p, ok := Platforms[platform]
	if !ok {
		return nil, fmt.Errorf("metal: unknown platform %q", platform)
	}
	if libMaj == 0 && libMin == 0 {
		libMaj, libMin = 2, 9
	}
	type entryParts struct {
		head, offt, vers, mdsz []byte
	}
	ents := make([]entryParts, 0, len(funcs))
	var parts [][]byte
	var pubs [][]byte
	var off, poff uint64

	for k, f := range funcs {
		part := pad16(Wrap(f.Bitcode))
		pub, err := PublicMD(f.Consts, f.StageIn)
		if err != nil {
			return nil, err
		}
		nm := append([]byte(f.Name), 0)
		sum := sha256.Sum256(part)

		var head bytes.Buffer
		head.WriteString("NAME")
		appendU16(&head, uint16(len(nm)))
		head.Write(nm)
		head.WriteString("TYPE")
		appendU16(&head, 1)
		head.WriteByte(f.Type)
		head.WriteString("HASH")
		appendU16(&head, 32)
		head.Write(sum[:])

		var offt bytes.Buffer
		offt.WriteString("OFFT")
		appendU16(&offt, 24)
		appendU64(&offt, poff)
		appendU64(&offt, uint64(8*k))
		appendU64(&offt, off)

		air := [2]uint16{p.AIRMajor, p.AIRMinor}
		if f.HasAIR {
			air = f.AIR
		}
		lang := [2]uint16{p.LangMajor, p.LangMinor}
		if f.HasLang {
			lang = f.Lang
		}
		var vers bytes.Buffer
		vers.WriteString("VERS")
		appendU16(&vers, 8)
		appendU16(&vers, air[0])
		appendU16(&vers, air[1])
		appendU16(&vers, lang[0])
		appendU16(&vers, lang[1])
		if f.Layer != "" {
			code, err := StageInType(f.Layer)
			if err != nil {
				return nil, err
			}
			vers.WriteString("LAYR")
			appendU16(&vers, 1)
			vers.WriteByte(code)
		}

		var mdsz bytes.Buffer
		mdsz.WriteString("MDSZ")
		appendU16(&mdsz, 8)
		appendU64(&mdsz, uint64(len(part)))

		ents = append(ents, entryParts{head.Bytes(), offt.Bytes(), vers.Bytes(), mdsz.Bytes()})
		parts = append(parts, part)
		pubs = append(pubs, pub)
		off += uint64(len(part))
		poff += uint64(len(pub))
	}

	n := len(funcs)
	var section bytes.Buffer
	for _, pt := range parts {
		section.Write(pt)
	}
	var pubb, privb bytes.Buffer
	for _, pb := range pubs {
		pubb.Write(pb)
	}
	var emptyPriv [8]byte
	binary.LittleEndian.PutUint32(emptyPriv[0:4], 4)
	copy(emptyPriv[4:8], "ENDT")
	for range n {
		privb.Write(emptyPriv[:])
	}

	var es [][]byte
	var esLen uint64
	for _, ep := range ents {
		var tags bytes.Buffer
		tags.Write(ep.head)
		tags.Write(ep.mdsz)
		tags.Write(ep.offt)
		tags.Write(ep.vers)
		tags.WriteString("ENDT")
		var e bytes.Buffer
		appendU32(&e, uint32(4+tags.Len()))
		e.Write(tags.Bytes())
		es = append(es, e.Bytes())
		esLen += uint64(e.Len())
	}

	fo := uint64(0x58)
	funcsLen := 4 + esLen + 4
	po := fo + funcsLen
	vo := po + uint64(pubb.Len())
	bo := vo + uint64(privb.Len())
	total := bo + uint64(section.Len())

	ov := p.OSVer
	if osverOverride != nil {
		ov = *osverOverride
	}

	var out bytes.Buffer
	out.WriteString("MTLB")
	appendU16(&out, p.Word)
	appendU16(&out, libMaj)
	appendU16(&out, libMin)
	out.WriteByte(0)
	out.WriteByte(p.OS)
	appendU32(&out, ov)
	appendU64(&out, total)
	appendU64(&out, fo)
	appendU64(&out, esLen)
	appendU64(&out, po)
	appendU64(&out, uint64(pubb.Len()))
	appendU64(&out, vo)
	appendU64(&out, uint64(privb.Len()))
	appendU64(&out, bo)
	appendU64(&out, uint64(section.Len()))

	appendU32(&out, uint32(n))
	for _, e := range es {
		out.Write(e)
	}
	out.WriteString("ENDT")
	out.Write(pubb.Bytes())
	out.Write(privb.Bytes())
	out.Write(section.Bytes())
	return out.Bytes(), nil
}
