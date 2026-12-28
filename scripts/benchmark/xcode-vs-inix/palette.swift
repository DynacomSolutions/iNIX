// Quantise each RGB pixel to a grey level, with a rolling error term.
// The C driver passes the previous frame's checksum as the next seed.
@_cdecl("render")
public func render(_ seed: UInt32, _ pixels: UInt32) -> UInt32 {
    var state = seed
    var error: UInt32 = 0
    var checksum: UInt32 = 0
    for _ in 0..<pixels {
        state = state &* 1664525 &+ 1013904223
        let red = (state >> 16) & 255
        let green = (state >> 8) & 255
        let blue = state & 255
        let grey = 77 &* red &+ 150 &* green &+ 29 &* blue &+ error
        error = grey & 255
        checksum = (checksum &* 33) ^ (grey >> 8)
    }
    return checksum
}
