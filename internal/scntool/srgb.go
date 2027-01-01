package scntool

import (
	"encoding/binary"
	"math"
)

// srgbLinear converts an sRGB encoded value in [0, 1] to linear light.
func srgbLinear(v float64) float64 {
	if v <= 0.04045 {
		return v / 12.92
	}
	return math.Pow((v+0.055)/1.055, 2.4)
}

// sRGBProfile builds the standard 3144-byte "sRGB IEC61966-2.1" ICC profile
// from its published values (HP sRGB Profile Licensing Agreement: free to copy
// and distribute unchanged, with its copyright tag). Matches
// scripts/assets/pdfdraw.py:srgb_profile() byte-for-byte.
func sRGBProfile() []byte {
	s15 := func(vals ...int32) []byte {
		b := make([]byte, 4*len(vals))
		for i, v := range vals {
			binary.BigEndian.PutUint32(b[4*i:], uint32(v))
		}
		return b
	}
	desc := func(text string) []byte {
		n := len(text) + 1
		b := make([]byte, 0, 12+n+11+1+67)
		b = append(b, "desc"...)
		b = binary.BigEndian.AppendUint32(b, 0)
		b = binary.BigEndian.AppendUint32(b, uint32(n))
		b = append(b, text...)
		b = append(b, make([]byte, 11)...)
		b = append(b, byte(n))
		padded := make([]byte, 67)
		copy(padded, text)
		b = append(b, padded...)
		return b
	}
	xyz := func(x, y, z int32) []byte {
		b := make([]byte, 0, 20)
		b = append(b, "XYZ "...)
		b = append(b, 0, 0, 0, 0)
		b = append(b, s15(x, y, z)...)
		return b
	}

	curve := make([]byte, 0, 12+1024*2)
	curve = append(curve, "curv"...)
	curve = binary.BigEndian.AppendUint32(curve, 0)
	curve = binary.BigEndian.AppendUint32(curve, 1024)
	for i := 0; i < 1024; i++ {
		val := uint16(math.Floor(srgbLinear(float64(i)/1023.0)*65535.0 + 0.5))
		curve = binary.BigEndian.AppendUint16(curve, val)
	}

	type tag struct {
		sig  string
		data []byte
	}
	cprt := append([]byte("text\x00\x00\x00\x00Copyright (c) 1998 Hewlett-Packard Company\x00"), []byte{}...)
	view := append([]byte("view\x00\x00\x00\x00"), s15(1287422, 1335086, 1101588, 257484, 267019, 220318, 1)...)
	meas := append([]byte("meas\x00\x00\x00\x00"), func() []byte {
		b := make([]byte, 28)
		binary.BigEndian.PutUint32(b[0:], 1)
		binary.BigEndian.PutUint32(b[20:], 655)
		binary.BigEndian.PutUint32(b[24:], 2)
		return b
	}()...)

	tags := []tag{
		{"cprt", cprt},
		{"desc", desc("sRGB IEC61966-2.1")},
		{"wtpt", xyz(62289, 65536, 71372)},
		{"bkpt", xyz(0, 0, 0)},
		{"rXYZ", xyz(28578, 14581, 912)},
		{"gXYZ", xyz(25241, 46981, 6362)},
		{"bXYZ", xyz(9376, 3972, 46799)},
		{"dmnd", desc("IEC http://www.iec.ch")},
		{"dmdd", desc("IEC 61966-2.1 Default RGB colour space - sRGB")},
		{"vued", desc("Reference Viewing Condition in IEC61966-2.1")},
		{"view", view},
		{"lumi", xyz(4983126, 5242880, 5709799)},
		{"meas", meas},
		{"tech", []byte("sig \x00\x00\x00\x00CRT ")},
		{"rTRC", curve},
		{"gTRC", curve},
		{"bTRC", curve},
	}

	offsets := make(map[string]uint32, len(tags))
	base := uint32(132 + 12*len(tags))
	var table, body []byte
	for _, t := range tags {
		key := string(t.data)
		off, ok := offsets[key]
		if !ok {
			off = base + uint32(len(body))
			offsets[key] = off
			body = append(body, t.data...)
			if rem := len(t.data) % 4; rem != 0 {
				body = append(body, make([]byte, 4-rem)...)
			}
		}
		table = append(table, t.sig...)
		table = binary.BigEndian.AppendUint32(table, off)
		table = binary.BigEndian.AppendUint32(table, uint32(len(t.data)))
	}

	totalSize := uint32(132 + len(table) + len(body))
	head := make([]byte, 0, 128)
	head = binary.BigEndian.AppendUint32(head, totalSize)
	head = append(head, "Lino"...)
	head = binary.BigEndian.AppendUint32(head, 0x02100000)
	head = append(head, "mntrRGB XYZ "...)
	for _, v := range []uint16{1998, 2, 9, 6, 49, 0} {
		head = binary.BigEndian.AppendUint16(head, v)
	}
	head = append(head, "acspMSFT"...)
	head = binary.BigEndian.AppendUint32(head, 0)
	head = append(head, "IEC sRGB"...)
	head = binary.BigEndian.AppendUint64(head, 0)
	head = binary.BigEndian.AppendUint32(head, 0)
	head = append(head, s15(63190, 65536, 54061)...)
	head = append(head, "HP  "...)
	head = append(head, make([]byte, 44)...)

	out := make([]byte, 0, totalSize)
	out = append(out, head...)
	out = binary.BigEndian.AppendUint32(out, uint32(len(tags)))
	out = append(out, table...)
	out = append(out, body...)
	return out
}
