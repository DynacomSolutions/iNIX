package ibtool

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"unicode/utf16"
)

// NIBArchive value type tags matching Apple's NIBArchive v1.10 format.
const (
	ValInt8   byte = 0
	ValInt16  byte = 1
	ValInt32  byte = 2
	ValInt64  byte = 3
	ValTrue   byte = 4
	ValFalse  byte = 5
	ValFloat  byte = 6
	ValDouble byte = 7
	ValData   byte = 8
	ValNil    byte = 9
	ValObj    byte = 10
)

var nibMagic = []byte("NIBArchive")

// Hash table sizes and resize capacities matching ibtool's open-addressing CFStringHash table.
var hashSizes = []int{3, 7, 13, 23, 41, 71, 127, 191, 251, 383, 631, 1087, 1723, 2803, 4523, 7307, 11819, 19121, 30941, 50063}
var hashCaps = []int{3, 6, 11, 19, 32, 52, 85, 118, 155, 237, 390, 672, 1064, 1735, 2801, 4529, 7327, 11856, 19182, 31038}

var classParents = map[string]string{
	"UIColor":                    "NSColor",
	"UIFont":                     "NSFont",
	"_UILayoutGuide":             "UIView",
	"_UILayoutSupportConstraint": "NSLayoutConstraint",
	"UITableViewCellContentView": "UIView",
}

// Value represents one typed key-value entry on a NIBArchive object.
type Value struct {
	Key    string
	Type   byte
	Int    int64
	Obj    uint32
	Float  float32
	Double float64
	Data   []byte
}

// Object represents one serialized object in a NIBArchive.
type Object struct {
	Class  string
	Values []Value
}

func appendVarint(dst []byte, v uint64) []byte {
	if v < 0x80 {
		return append(dst, byte(v|0x80))
	}
	for v >= 0x80 {
		dst = append(dst, byte(v&0x7F))
		v >>= 7
	}
	return append(dst, byte(v|0x80))
}

// cfHash computes Apple's CFStringHash over the UTF-16LE code units of s.
func cfHash(s string) uint64 {
	u := utf16.Encode([]rune(s))
	n := len(u)
	r := uint64(n)
	if n <= 96 {
		i := 0
		for i+4 <= n {
			r = r*67503105 + uint64(u[i])*16974593 + uint64(u[i+1])*66049 + uint64(u[i+2])*257 + uint64(u[i+3])
			i += 4
		}
		for _, c := range u[i:] {
			r = r*257 + uint64(c)
		}
	} else {
		starts := [3]int{0, n/2 - 16, n - 32}
		for _, a := range starts {
			for i := a; i < a+32; i += 4 {
				r = r*67503105 + uint64(u[i])*16974593 + uint64(u[i+1])*66049 + uint64(u[i+2])*257 + uint64(u[i+3])
			}
		}
	}
	return r + (r << (uint(n) & 31))
}

func hashInsert(table []string, present []bool, key string) {
	i := int(cfHash(key) % uint64(len(table)))
	for present[i] {
		i = (i + 1) % len(table)
	}
	table[i] = key
	present[i] = true
}

// keyOrder computes ibtool's exact open-addressing hash-table key order for objs.
func keyOrder(objs []Object) []string {
	seenKey := make(map[string]struct{})
	var order []string
	seenObj := make([]bool, len(objs))
	next := 1

	var visit func(i int)
	visit = func(i int) {
		seenObj[i] = true
		for _, val := range objs[i].Values {
			if _, ok := seenKey[val.Key]; !ok {
				seenKey[val.Key] = struct{}{}
				order = append(order, val.Key)
			}
			if val.Type == ValObj {
				target := int(val.Obj)
				if target == next && target >= 0 && target < len(objs) && !seenObj[target] {
					next++
					visit(target)
				}
			}
		}
	}
	for i := range objs {
		if !seenObj[i] {
			if i+1 > next {
				next = i + 1
			}
			visit(i)
		}
	}

	sizeIdx := 0
	table := make([]string, hashSizes[sizeIdx])
	present := make([]bool, hashSizes[sizeIdx])
	for idx, k := range order {
		n := idx + 1
		limit := hashCaps[sizeIdx] + 1
		if hashSizes[sizeIdx] < limit {
			limit = hashSizes[sizeIdx]
		}
		late := n > limit
		fits := false
		if late {
			for _, p := range present {
				if !p {
					fits = true
					break
				}
			}
			if fits {
				hashInsert(table, present, k)
			}
			old := make([]string, 0, len(table))
			for i, p := range present {
				if p {
					old = append(old, table[i])
				}
			}
			sizeIdx++
			table = make([]string, hashSizes[sizeIdx])
			present = make([]bool, hashSizes[sizeIdx])
			for _, x := range old {
				hashInsert(table, present, x)
			}
		}
		if !late || !fits {
			hashInsert(table, present, k)
		}
	}

	out := make([]string, 0, len(order))
	for i, p := range present {
		if p {
			out = append(out, table[i])
		}
	}
	return out
}

// WriteNIBArchive encodes objects into a byte-exact Apple NIBArchive v1.10 binary.
func WriteNIBArchive(objs []Object) ([]byte, error) {
	if objs == nil {
		return nil, errors.New("ibtool: nil object list")
	}
	keys := keyOrder(objs)
	keyIdx := make(map[string]uint64, len(keys))
	hasLNE := false
	for i, k := range keys {
		keyIdx[k] = uint64(i)
		if k == "IBUINibLNEVersionKey" {
			hasLNE = true
		}
	}

	var classes []string
	var classExtras [][]uint32
	classIdx := make(map[string]uint64)

	var objBuf []byte
	var valBuf []byte
	valCount := uint64(0)

	for _, ob := range objs {
		ci, ok := classIdx[ob.Class]
		if !ok {
			ci = uint64(len(classes))
			classIdx[ob.Class] = ci
			classes = append(classes, ob.Class)
			classExtras = append(classExtras, nil)
		}
		firstVal := uint64(0)
		if len(ob.Values) > 0 {
			firstVal = valCount
		}
		objBuf = appendVarint(objBuf, ci)
		objBuf = appendVarint(objBuf, firstVal)
		objBuf = appendVarint(objBuf, uint64(len(ob.Values)))

		for _, v := range ob.Values {
			ki, ok := keyIdx[v.Key]
			if !ok {
				ki = uint64(len(keys))
				keyIdx[v.Key] = ki
				keys = append(keys, v.Key)
			}
			valBuf = appendVarint(valBuf, ki)
			valBuf = append(valBuf, v.Type)
			switch v.Type {
			case ValInt8:
				valBuf = append(valBuf, byte(int8(v.Int)))
			case ValInt16:
				var b [2]byte
				binary.LittleEndian.PutUint16(b[:], uint16(int16(v.Int)))
				valBuf = append(valBuf, b[:]...)
			case ValInt32:
				var b [4]byte
				binary.LittleEndian.PutUint32(b[:], uint32(int32(v.Int)))
				valBuf = append(valBuf, b[:]...)
			case ValInt64:
				var b [8]byte
				binary.LittleEndian.PutUint64(b[:], uint64(v.Int))
				valBuf = append(valBuf, b[:]...)
			case ValFloat:
				var b [4]byte
				binary.LittleEndian.PutUint32(b[:], math.Float32bits(v.Float))
				valBuf = append(valBuf, b[:]...)
			case ValDouble:
				var b [8]byte
				binary.LittleEndian.PutUint64(b[:], math.Float64bits(v.Double))
				valBuf = append(valBuf, b[:]...)
			case ValObj:
				var b [4]byte
				binary.LittleEndian.PutUint32(b[:], v.Obj)
				valBuf = append(valBuf, b[:]...)
			case ValData:
				valBuf = appendVarint(valBuf, uint64(len(v.Data)))
				valBuf = append(valBuf, v.Data...)
			case ValTrue, ValFalse, ValNil:
				// No payload bytes.
			default:
				return nil, fmt.Errorf("ibtool: unknown value type %d for key %q", v.Type, v.Key)
			}
			valCount++
		}
	}

	for _, c := range classes {
		parent, ok := classParents[c]
		if !ok {
			continue
		}
		pi, ok := classIdx[parent]
		if !ok {
			pi = uint64(len(classes))
			classIdx[parent] = pi
			classes = append(classes, parent)
			classExtras = append(classExtras, nil)
		}
		classExtras[classIdx[c]] = []uint32{uint32(pi)}
	}

	var keyBuf []byte
	for _, k := range keys {
		keyBuf = appendVarint(keyBuf, uint64(len(k)))
		keyBuf = append(keyBuf, k...)
	}

	var clsBuf []byte
	for i, c := range classes {
		extras := classExtras[i]
		clsBuf = appendVarint(clsBuf, uint64(len(c)+1))
		clsBuf = appendVarint(clsBuf, uint64(len(extras)))
		for _, e := range extras {
			var b [4]byte
			binary.LittleEndian.PutUint32(b[:], e)
			clsBuf = append(clsBuf, b[:]...)
		}
		clsBuf = append(clsBuf, c...)
		clsBuf = append(clsBuf, 0)
	}

	var tail []byte
	if hasLNE {
		tail = []byte("LNE\x00")
	}

	const headerSize = 50
	var out bytes.Buffer
	out.Grow(headerSize + len(objBuf) + len(keyBuf) + len(valBuf) + len(clsBuf) + len(tail))
	out.Write(nibMagic)
	var hdr [40]byte
	binary.LittleEndian.PutUint32(hdr[0:4], 1)
	binary.LittleEndian.PutUint32(hdr[4:8], 10)
	binary.LittleEndian.PutUint32(hdr[8:12], uint32(len(objs)))
	binary.LittleEndian.PutUint32(hdr[12:16], headerSize)
	binary.LittleEndian.PutUint32(hdr[16:20], uint32(len(keys)))
	binary.LittleEndian.PutUint32(hdr[20:24], uint32(headerSize+len(objBuf)))
	binary.LittleEndian.PutUint32(hdr[24:28], uint32(valCount))
	binary.LittleEndian.PutUint32(hdr[28:32], uint32(headerSize+len(objBuf)+len(keyBuf)))
	binary.LittleEndian.PutUint32(hdr[32:36], uint32(len(classes)))
	binary.LittleEndian.PutUint32(hdr[36:40], uint32(headerSize+len(objBuf)+len(keyBuf)+len(valBuf)))
	out.Write(hdr[:])
	out.Write(objBuf)
	out.Write(keyBuf)
	out.Write(valBuf)
	out.Write(clsBuf)
	out.Write(tail)
	return out.Bytes(), nil
}
