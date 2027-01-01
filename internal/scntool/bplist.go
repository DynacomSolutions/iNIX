package scntool

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"math"
	"sort"
	"strings"
	"time"
	"unicode/utf16"
	"unicode/utf8"
)

// UID represents a CFKeyedArchiverUID reference inside an NSKeyedArchiver plist.
type UID uint64

// EncodeBPlist encodes a property list value in Apple's binary plist v00 format.
// It is deterministic: dictionary keys are sorted by UTF-8 byte order and objects
// are written in deterministic traversal order matching Apple's NSKeyedArchiver output.
func EncodeBPlist(root any) ([]byte, error) {
	e := &bplistEncoder{
		objIndex: make(map[string]int),
	}
	if _, err := e.addObject(root); err != nil {
		return nil, err
	}

	numObjs := len(e.objs)
	refSize := minByteSize(uint64(numObjs))

	var body bytes.Buffer
	body.WriteString("bplist00")
	offsets := make([]uint64, numObjs)
	for i, obj := range e.objs {
		offsets[i] = uint64(body.Len())
		if err := e.writeObject(&body, obj, refSize); err != nil {
			return nil, err
		}
	}

	offsetTableOffset := uint64(body.Len())
	offsetSize := minByteSize(offsetTableOffset)
	for _, off := range offsets {
		writeUintBE(&body, off, offsetSize)
	}

	// 32-byte trailer: 6 unused bytes, offsetSize, refSize, numObjs, topObject(0), offsetTableOffset.
	var trailer [32]byte
	trailer[6] = byte(offsetSize)
	trailer[7] = byte(refSize)
	binary.BigEndian.PutUint64(trailer[8:16], uint64(numObjs))
	binary.BigEndian.PutUint64(trailer[16:24], 0)
	binary.BigEndian.PutUint64(trailer[24:32], offsetTableOffset)
	body.Write(trailer[:])
	return body.Bytes(), nil
}

type bplistEncoder struct {
	objs     []any
	objIndex map[string]int
}

func (e *bplistEncoder) addObject(v any) (int, error) {
	switch val := v.(type) {
	case nil:
		return 0, fmt.Errorf("bplist: nil value not supported")
	case bool:
		key := "b:0"
		if val {
			key = "b:1"
		}
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		e.objs = append(e.objs, val)
		e.objIndex[key] = idx
		return idx, nil
	case int:
		return e.addObject(int64(val))
	case int64:
		key := fmt.Sprintf("i:%d", val)
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		e.objs = append(e.objs, val)
		e.objIndex[key] = idx
		return idx, nil
	case float64:
		bits := math.Float64bits(val)
		key := fmt.Sprintf("r:%016x", bits)
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		e.objs = append(e.objs, val)
		e.objIndex[key] = idx
		return idx, nil
	case UID:
		key := fmt.Sprintf("u:%d", uint64(val))
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		e.objs = append(e.objs, val)
		e.objIndex[key] = idx
		return idx, nil
	case string:
		key := "s:" + val
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		e.objs = append(e.objs, val)
		e.objIndex[key] = idx
		return idx, nil
	case []byte:
		key := "d:" + string(val)
		if idx, ok := e.objIndex[key]; ok {
			return idx, nil
		}
		idx := len(e.objs)
		cp := make([]byte, len(val))
		copy(cp, val)
		e.objs = append(e.objs, cp)
		e.objIndex[key] = idx
		return idx, nil
	case []any:
		idx := len(e.objs)
		refs := make([]int, len(val))
		e.objs = append(e.objs, bplistArray{refs: refs})
		for i, elem := range val {
			r, err := e.addObject(elem)
			if err != nil {
				return 0, err
			}
			refs[i] = r
		}
		e.objs[idx] = bplistArray{refs: refs}
		return idx, nil
	case map[string]any:
		idx := len(e.objs)
		keys := make([]string, 0, len(val))
		for k := range val {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		keyRefs := make([]int, len(keys))
		valRefs := make([]int, len(keys))
		e.objs = append(e.objs, bplistDict{keys: keyRefs, vals: valRefs})
		for i, k := range keys {
			kr, err := e.addObject(k)
			if err != nil {
				return 0, err
			}
			vr, err := e.addObject(val[k])
			if err != nil {
				return 0, err
			}
			keyRefs[i] = kr
			valRefs[i] = vr
		}
		e.objs[idx] = bplistDict{keys: keyRefs, vals: valRefs}
		return idx, nil
	default:
		return 0, fmt.Errorf("bplist: unsupported Go type %T", v)
	}
}

type bplistArray struct {
	refs []int
}

type bplistDict struct {
	keys []int
	vals []int
}

func (e *bplistEncoder) writeObject(w *bytes.Buffer, obj any, refSize int) error {
	switch v := obj.(type) {
	case bool:
		if v {
			w.WriteByte(0x09)
		} else {
			w.WriteByte(0x08)
		}
	case int64:
		if v >= 0 && v <= 0xff {
			w.WriteByte(0x10)
			w.WriteByte(byte(v))
		} else if v >= 0 && v <= 0xffff {
			w.WriteByte(0x11)
			var b [2]byte
			binary.BigEndian.PutUint16(b[:], uint16(v))
			w.Write(b[:])
		} else if v >= 0 && v <= 0xffffffff {
			w.WriteByte(0x12)
			var b [4]byte
			binary.BigEndian.PutUint32(b[:], uint32(v))
			w.Write(b[:])
		} else {
			w.WriteByte(0x13)
			var b [8]byte
			binary.BigEndian.PutUint64(b[:], uint64(v))
			w.Write(b[:])
		}
	case float64:
		w.WriteByte(0x23)
		var b [8]byte
		binary.BigEndian.PutUint64(b[:], math.Float64bits(v))
		w.Write(b[:])
	case UID:
		u := uint64(v)
		sz := minByteSize(u)
		w.WriteByte(0x80 | byte(sz-1))
		writeUintBE(w, u, sz)
	case string:
		if isASCII(v) {
			writeMarkerAndCount(w, 0x50, len(v))
			w.WriteString(v)
		} else {
			u16 := utf16.Encode([]rune(v))
			writeMarkerAndCount(w, 0x60, len(u16))
			var b [2]byte
			for _, c := range u16 {
				binary.BigEndian.PutUint16(b[:], c)
				w.Write(b[:])
			}
		}
	case []byte:
		writeMarkerAndCount(w, 0x40, len(v))
		w.Write(v)
	case bplistArray:
		writeMarkerAndCount(w, 0xA0, len(v.refs))
		for _, r := range v.refs {
			writeUintBE(w, uint64(r), refSize)
		}
	case bplistDict:
		writeMarkerAndCount(w, 0xD0, len(v.keys))
		for _, kr := range v.keys {
			writeUintBE(w, uint64(kr), refSize)
		}
		for _, vr := range v.vals {
			writeUintBE(w, uint64(vr), refSize)
		}
	default:
		return fmt.Errorf("bplist: cannot write type %T", obj)
	}
	return nil
}

func isASCII(s string) bool {
	for i := 0; i < len(s); i++ {
		if s[i] >= 0x80 {
			return false
		}
	}
	return true
}

func writeMarkerAndCount(w *bytes.Buffer, base byte, count int) {
	if count < 15 {
		w.WriteByte(base | byte(count))
		return
	}
	w.WriteByte(base | 0x0F)
	c := int64(count)
	if c <= 0xff {
		w.WriteByte(0x10)
		w.WriteByte(byte(c))
	} else if c <= 0xffff {
		w.WriteByte(0x11)
		var b [2]byte
		binary.BigEndian.PutUint16(b[:], uint16(c))
		w.Write(b[:])
	} else {
		w.WriteByte(0x12)
		var b [4]byte
		binary.BigEndian.PutUint32(b[:], uint32(c))
		w.Write(b[:])
	}
}

func minByteSize(n uint64) int {
	switch {
	case n <= 0xff:
		return 1
	case n <= 0xffff:
		return 2
	case n <= 0xffffffff:
		return 4
	default:
		return 8
	}
}

func writeUintBE(w *bytes.Buffer, n uint64, size int) {
	var b [8]byte
	binary.BigEndian.PutUint64(b[:], n)
	w.Write(b[8-size:])
}

// DecodeBPlist decodes an Apple binary plist (bplist00) into standard Go values:
// bool, int64, float64, string, []byte, []any, map[string]any, time.Time.
// CF$UID objects are preserved as map[string]any{"CF$UID": int64(uid)}.
func DecodeBPlist(data []byte) (any, error) {
	if len(data) < 40 || string(data[:8]) != "bplist00" {
		return nil, fmt.Errorf("bplist: invalid header or truncated data")
	}
	trailer := data[len(data)-32:]
	offsetIntSize := int(trailer[6])
	objectRefSize := int(trailer[7])
	numObjects := binary.BigEndian.Uint64(trailer[8:16])
	topObject := binary.BigEndian.Uint64(trailer[16:24])
	offsetTableOffset := binary.BigEndian.Uint64(trailer[24:32])

	if offsetIntSize != 1 && offsetIntSize != 2 && offsetIntSize != 4 && offsetIntSize != 8 {
		return nil, fmt.Errorf("bplist: invalid offset int size %d", offsetIntSize)
	}
	if objectRefSize != 1 && objectRefSize != 2 && objectRefSize != 4 && objectRefSize != 8 {
		return nil, fmt.Errorf("bplist: invalid object ref size %d", objectRefSize)
	}
	if numObjects == 0 || topObject >= numObjects {
		return nil, fmt.Errorf("bplist: invalid object table bounds")
	}
	if offsetTableOffset+numObjects*uint64(offsetIntSize) > uint64(len(data)-32) {
		return nil, fmt.Errorf("bplist: offset table out of range")
	}

	d := &bplistDecoder{
		data:          data,
		offsetIntSize: offsetIntSize,
		objectRefSize: objectRefSize,
		offsets:       make([]uint64, numObjects),
	}
	for i := uint64(0); i < numObjects; i++ {
		pos := offsetTableOffset + i*uint64(offsetIntSize)
		d.offsets[i] = readUintBE(data[pos : pos+uint64(offsetIntSize)])
	}
	return d.readObject(topObject, 0)
}

type bplistDecoder struct {
	data          []byte
	offsetIntSize int
	objectRefSize int
	offsets       []uint64
}

func (d *bplistDecoder) readObject(idx uint64, depth int) (any, error) {
	if depth > 64 {
		return nil, fmt.Errorf("bplist: maximum nesting depth exceeded")
	}
	if idx >= uint64(len(d.offsets)) {
		return nil, fmt.Errorf("bplist: object index %d out of range", idx)
	}
	off := d.offsets[idx]
	if off >= uint64(len(d.data)-32) {
		return nil, fmt.Errorf("bplist: object offset %d out of range", off)
	}
	marker := d.data[off]
	objType := marker >> 4
	objInfo := marker & 0x0F
	pos := off + 1

	readCount := func() (uint64, error) {
		if objInfo != 0x0F {
			return uint64(objInfo), nil
		}
		if pos >= uint64(len(d.data)-32) {
			return 0, fmt.Errorf("bplist: truncated length")
		}
		lm := d.data[pos]
		if lm>>4 != 0x01 {
			return 0, fmt.Errorf("bplist: expected int length marker, got 0x%02x", lm)
		}
		sz := uint64(1) << (lm & 0x0F)
		pos++
		if pos+sz > uint64(len(d.data)-32) {
			return 0, fmt.Errorf("bplist: truncated length value")
		}
		c := readUintBE(d.data[pos : pos+sz])
		pos += sz
		return c, nil
	}

	switch objType {
	case 0x0:
		switch objInfo {
		case 0x08:
			return false, nil
		case 0x09:
			return true, nil
		default:
			return nil, fmt.Errorf("bplist: unsupported singleton 0x%02x", marker)
		}
	case 0x1:
		sz := uint64(1) << objInfo
		if sz > 8 || pos+sz > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: invalid int size %d", sz)
		}
		raw := readUintBE(d.data[pos : pos+sz])
		if sz == 8 {
			return int64(raw), nil
		}
		return int64(raw), nil
	case 0x2:
		sz := uint64(1) << objInfo
		if pos+sz > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated real")
		}
		if sz == 4 {
			return float64(math.Float32frombits(uint32(readUintBE(d.data[pos : pos+4])))), nil
		}
		if sz == 8 {
			return math.Float64frombits(readUintBE(d.data[pos : pos+8])), nil
		}
		return nil, fmt.Errorf("bplist: unsupported real size %d", sz)
	case 0x3:
		if objInfo != 3 || pos+8 > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: invalid date marker 0x%02x", marker)
		}
		secs := math.Float64frombits(readUintBE(d.data[pos : pos+8]))
		appleEpoch := time.Date(2001, 1, 1, 0, 0, 0, 0, time.UTC)
		return appleEpoch.Add(time.Duration(secs * float64(time.Second))), nil
	case 0x4:
		n, err := readCount()
		if err != nil {
			return nil, err
		}
		if pos+n > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated data object")
		}
		out := make([]byte, n)
		copy(out, d.data[pos:pos+n])
		return out, nil
	case 0x5:
		n, err := readCount()
		if err != nil {
			return nil, err
		}
		if pos+n > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated ascii string")
		}
		return string(d.data[pos : pos+n]), nil
	case 0x6:
		n, err := readCount()
		if err != nil {
			return nil, err
		}
		byteLen := n * 2
		if pos+byteLen > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated utf16 string")
		}
		u16 := make([]uint16, n)
		for i := uint64(0); i < n; i++ {
			u16[i] = binary.BigEndian.Uint16(d.data[pos+2*i : pos+2*i+2])
		}
		runes := utf16.Decode(u16)
		var sb strings.Builder
		for _, r := range runes {
			if utf8.ValidRune(r) {
				sb.WriteRune(r)
			}
		}
		return sb.String(), nil
	case 0x8:
		sz := uint64(objInfo) + 1
		if sz > 8 || pos+sz > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: invalid uid size %d", sz)
		}
		uid := readUintBE(d.data[pos : pos+sz])
		return map[string]any{"CF$UID": int64(uid)}, nil
	case 0xA:
		n, err := readCount()
		if err != nil {
			return nil, err
		}
		rs := uint64(d.objectRefSize)
		if pos+n*rs > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated array")
		}
		out := make([]any, n)
		for i := uint64(0); i < n; i++ {
			ref := readUintBE(d.data[pos+i*rs : pos+(i+1)*rs])
			v, err := d.readObject(ref, depth+1)
			if err != nil {
				return nil, err
			}
			out[i] = v
		}
		return out, nil
	case 0xD:
		n, err := readCount()
		if err != nil {
			return nil, err
		}
		rs := uint64(d.objectRefSize)
		if pos+2*n*rs > uint64(len(d.data)-32) {
			return nil, fmt.Errorf("bplist: truncated dict")
		}
		out := make(map[string]any, n)
		for i := uint64(0); i < n; i++ {
			kRef := readUintBE(d.data[pos+i*rs : pos+(i+1)*rs])
			vRef := readUintBE(d.data[pos+(n+i)*rs : pos+(n+i+1)*rs])
			kObj, err := d.readObject(kRef, depth+1)
			if err != nil {
				return nil, err
			}
			kStr, ok := kObj.(string)
			if !ok {
				return nil, fmt.Errorf("bplist: non-string dict key %T", kObj)
			}
			vObj, err := d.readObject(vRef, depth+1)
			if err != nil {
				return nil, err
			}
			out[kStr] = vObj
		}
		return out, nil
	default:
		return nil, fmt.Errorf("bplist: unsupported marker 0x%02x", marker)
	}
}

func readUintBE(b []byte) uint64 {
	var v uint64
	for _, x := range b {
		v = (v << 8) | uint64(x)
	}
	return v
}
