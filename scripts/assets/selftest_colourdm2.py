#!/usr/bin/env python3
"""mo-v3vqcw: the fast paths of colourdm2.py and cgbi.py give the same bytes as the plain ones. Offline; the numpy half is skipped without numpy."""
import os, random, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import colourdm2 as C


def images(k):
    r = random.Random(5)
    for w, h in ((1, 1), (2, 3), (17, 9), (64, 33)):
        yield w, [bytes(r.randrange(256) for _ in range(w * k)) for _ in range(h)]                      # noise
        yield w, [bytes((x * 3 + y * 7 + c) & 255 for x in range(w) for c in range(k)) for y in range(h)]  # gradient: the predictors compete
        yield w, [bytes([40, 90][k == 2:] + [200, 255][:k - (1 if k == 2 else 2)]) * w] * h                # flat: every cost ties


class Fast(unittest.TestCase):
    def test_numpy_band_equals_plain_band(self):
        np = C._numpy()
        if np is None: self.skipTest("no numpy")
        for grey, k in ((False, 4), (True, 2)):
            for w, rows in images(k):
                self.assertEqual(len(rows[0]), w * k)
                self.assertEqual(C.band_stream_np(np, rows, w, grey), C.band_stream_py(rows, w, grey), (grey, w, len(rows)))

    def test_parallel_bands_equal_serial_bands(self):
        r = random.Random(6); bands = [bytes(r.choice(b"abcd") for _ in range(1 << 18)) for _ in range(3)]
        self.assertEqual(C.compress_bands(bands), [C.lzvn_or_lzfse(b) for b in bands])


if __name__ == "__main__": unittest.main()
