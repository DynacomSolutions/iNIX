package metaltool

import (
	"encoding/binary"
	"strings"
)

const (
	bcEnter    = 1
	bcDefine   = 2
	bcUnabbrev = 3

	encLiteral = 0
	encFixed   = 1
	encVBR     = 2
	encArray   = 3
	encChar6   = 4
	encBlob    = 5

	char6Alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._"

	blockInfoID    = 0
	blockModuleID  = 8
	blockFuncID    = 12
	blockIdentID   = 13
	blockVSTID     = 14
	blockMetaID    = 15
	blockMetaAttID = 16
	blockTypeID    = 17
	blockStrtabID  = 23
	blockSymtabID  = 25
)

// AbbrevOp represents a single operand in an LLVM bitstream abbreviation definition.
type AbbrevOp struct {
	Enc int
	Val int
}

// BCItem is a Block, Define, or Rec inside an LLVM bitstream block.
type BCItem interface {
	isBCItem()
}

// BCBlock represents an LLVM bitstream block.
type BCBlock struct {
	ID    int
	Width int
	Items []BCItem
}

func (*BCBlock) isBCItem() {}

// BCDefine represents an abbreviation definition inside a block.
type BCDefine struct {
	Ops []AbbrevOp
}

func (*BCDefine) isBCItem() {}

// BCRec represents a record (unabbreviated or abbreviated) inside a block.
type BCRec struct {
	Abbrev int
	Vals   []uint64
	Blob   []byte
}

func (*BCRec) isBCItem() {}

func makeRec(abbrev int, vals ...uint64) *BCRec {
	return &BCRec{Abbrev: abbrev, Vals: vals}
}

func makeDef(ops ...AbbrevOp) *BCDefine {
	return &BCDefine{Ops: ops}
}

// BitWriter writes bits LSB-first matching bitcode.Writer.
type BitWriter struct {
	buf []byte
	pos int
}

func (w *BitWriter) write(v uint64, n int) {
	for i := range n {
		if (w.pos & 7) == 0 {
			w.buf = append(w.buf, 0)
		}
		w.buf[len(w.buf)-1] |= byte((v>>uint(i))&1) << uint(w.pos&7)
		w.pos++
	}
}

func (w *BitWriter) vbr(v uint64, n int) {
	hi := uint64(1) << uint(n-1)
	for v >= hi {
		w.write((v&(hi-1))|hi, n)
		v >>= uint(n - 1)
	}
	w.write(v, n)
}

func (w *BitWriter) align32() {
	for (w.pos & 31) != 0 {
		w.write(0, 1)
	}
}

func (w *BitWriter) bytes() []byte {
	return w.buf
}

func writeAbbrev(w *BitWriter, ops []AbbrevOp) {
	w.vbr(uint64(len(ops)), 5)
	for _, op := range ops {
		if op.Enc == encLiteral {
			w.write(1, 1)
			w.vbr(uint64(op.Val), 8)
		} else {
			w.write(0, 1)
			w.write(uint64(op.Enc), 3)
			if op.Enc == encFixed || op.Enc == encVBR {
				w.vbr(uint64(op.Val), 5)
			}
		}
	}
}

func putScalar(w *BitWriter, op AbbrevOp, v uint64) {
	switch op.Enc {
	case encFixed:
		w.write(v, op.Val)
	case encVBR:
		if op.Val != 0 {
			w.vbr(v, op.Val)
		}
	case encChar6:
		idx := strings.IndexByte(char6Alphabet, byte(v))
		if idx < 0 {
			panic("metaltool: invalid char6 character")
		}
		w.write(uint64(idx), 6)
	default:
		panic("metaltool: unsupported bitstream scalar encoding")
	}
}

func writeBlock(w *BitWriter, blk *BCBlock, outer int, info map[int][][]AbbrevOp, abbrevs [][]AbbrevOp, recPos map[any]int) {
	if recPos != nil {
		recPos[blk] = w.pos
	}
	w.write(bcEnter, outer)
	w.vbr(uint64(blk.ID), 8)
	w.vbr(uint64(blk.Width), 4)
	w.align32()
	at := w.pos
	w.write(0, 32)
	cur := 0
	for _, it := range blk.Items {
		if recPos != nil {
			recPos[it] = w.pos
		}
		switch x := it.(type) {
		case *BCBlock:
			var subAbbrevs [][]AbbrevOp
			if base, ok := info[x.ID]; ok {
				subAbbrevs = make([][]AbbrevOp, len(base))
				copy(subAbbrevs, base)
			}
			writeBlock(w, x, blk.Width, info, subAbbrevs, recPos)
		case *BCDefine:
			w.write(bcDefine, blk.Width)
			writeAbbrev(w, x.Ops)
			if blk.ID == blockInfoID {
				info[cur] = append(info[cur], x.Ops)
			} else {
				abbrevs = append(abbrevs, x.Ops)
			}
		case *BCRec:
			if x.Abbrev == bcUnabbrev {
				w.write(bcUnabbrev, blk.Width)
				w.vbr(x.Vals[0], 6)
				w.vbr(uint64(len(x.Vals)-1), 6)
				for _, v := range x.Vals[1:] {
					w.vbr(v, 6)
				}
				if blk.ID == blockInfoID && x.Vals[0] == 1 {
					cur = int(x.Vals[1])
				}
			} else {
				w.write(uint64(x.Abbrev), blk.Width)
				ops := abbrevs[x.Abbrev-4]
				vals := x.Vals
				k := 0
				for i := 0; i < len(ops); i++ {
					op := ops[i]
					switch op.Enc {
					case encLiteral:
						k++
					case encArray:
						el := ops[i+1]
						i++
						rest := vals[k:]
						w.vbr(uint64(len(rest)), 6)
						for _, v := range rest {
							putScalar(w, el, v)
						}
						k = len(vals)
					case encBlob:
						w.vbr(uint64(len(x.Blob)), 6)
						w.align32()
						w.buf = append(w.buf, x.Blob...)
						w.pos += 8 * len(x.Blob)
						w.align32()
					default:
						putScalar(w, op, vals[k])
						k++
					}
				}
			}
		}
	}
	w.write(0, blk.Width)
	w.align32()
	nWords := uint32((w.pos - at - 32) / 32)
	binary.LittleEndian.PutUint32(w.buf[at>>3:(at>>3)+4], nWords)
}

// WriteBitstream encodes a list of top-level LLVM bitstream blocks.
func WriteBitstream(top []*BCBlock, recPos map[any]int) []byte {
	w := &BitWriter{buf: make([]byte, 0, 4096)}
	w.buf = append(w.buf, 'B', 'C', 0xc0, 0xde)
	w.pos = 32
	info := make(map[int][][]AbbrevOp)
	for _, blk := range top {
		if recPos != nil {
			recPos[blk] = w.pos
		}
		var subAbbrevs [][]AbbrevOp
		if base, ok := info[blk.ID]; ok {
			subAbbrevs = make([][]AbbrevOp, len(base))
			copy(subAbbrevs, base)
		}
		writeBlock(w, blk, 2, info, subAbbrevs, recPos)
	}
	return w.bytes()
}

// fixMetadataIndex implements airv29.fix_index for METADATA_INDEX_OFFSET and METADATA_INDEX.
func fixMetadataIndex(top []*BCBlock, mdb *BCBlock) {
	items := mdb.Items
	ioIdx, ixIdx := -1, -1
	for i, it := range items {
		r, ok := it.(*BCRec)
		if !ok {
			continue
		}
		if r.Vals[0] == 38 && ioIdx < 0 {
			ioIdx = i
		}
		if r.Vals[0] == 39 && ixIdx < 0 {
			ixIdx = i
		}
	}
	if ioIdx < 0 || ixIdx < 0 {
		return
	}
	pos := make(map[any]int)
	WriteBitstream(top, pos)
	if ioIdx+1 >= len(items) {
		return
	}
	after := pos[items[ioIdx+1]]
	deltas := make([]uint64, 0, ixIdx-ioIdx-1)
	prev := after
	for _, it := range items[ioIdx+1 : ixIdx] {
		s := pos[it]
		deltas = append(deltas, uint64(s-prev))
		prev = s
	}
	ixRec := items[ixIdx].(*BCRec)
	ixRec.Vals = append([]uint64{39}, deltas...)
	off := uint64(pos[items[ixIdx]] - after)
	ioRec := items[ioIdx].(*BCRec)
	ioRec.Vals = []uint64{38, off & 0xFFFFFFFF, off >> 32}
}

func isChar6String(s string) bool {
	for i := range len(s) {
		c := s[i]
		if !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_') {
			return false
		}
	}
	return true
}

func isASCII7(s string) bool {
	for i := range len(s) {
		if s[i] >= 128 {
			return false
		}
	}
	return true
}

func stringToU64(s string) []uint64 {
	out := make([]uint64, len(s))
	for i := range len(s) {
		out[i] = uint64(s[i])
	}
	return out
}
