#!/usr/bin/env python3
"""Author the Core ML fixtures of examples/appletools-wide-fixtures/coreml (4.INIX-127). Not part of the self-test: it needs coremltools 9.0 and numpy
(`pip install coremltools`), and the output is committed, so the fixtures never depend on it.

  python3 scripts/appletools/author_coreml.py <outdir>

coremltools imports on Linux but its native libraries are not built for it, so two small stand-ins replace them: a writer for the MIL weight blob
file (32-byte header, 64-byte aligned records tagged 0xDEADBEEF) and a writer for the `.mlpackage` layout (Manifest.json with fixed identifiers). The
macOS VM's `coremlc` compiled and `MLModel` ran both, which is the test that the formats are the real ones (docs/research/inix-127-metal-coredata-coreml-wide.md).
The `.mlmodel` networks come out byte for byte as committed. The two `.mlpackage` specifications can differ between runs in the order of protobuf map entries
(same content), so the committed packages are one run."""
import json, os, shutil, struct, sys
import numpy as np
import coremltools as ct
import coremltools.converters.mil.backend.mil.load as mil_load
import coremltools.models.utils as ct_utils
from coremltools.converters.mil import Builder as mb
from coremltools.converters.mil.mil import types
from coremltools.models import datatypes
from coremltools.models.neural_network import NeuralNetworkBuilder


class BlobWriter:
    def __init__(self, path):
        self.f = open(path, "wb"); self.n = 0
        self.f.write(struct.pack("<II", 0, 2).ljust(64, b"\0"))

    def _w(self, arr, dtype):
        raw = arr.tobytes(); pos = self.f.tell()
        self.f.write(struct.pack("<IIQQQ", 0xDEADBEEF, dtype, len(raw), pos + 64, 0).ljust(64, b"\0"))
        self.f.write(raw); self.f.write(bytes(-len(raw) % 64)); self.n += 1
        end = self.f.tell(); self.f.seek(0); self.f.write(struct.pack("<I", self.n)); self.f.seek(end)
        return pos

    def write_float_data(self, a): return self._w(a, 2)
    def write_fp16_data(self, a): return self._w(a, 1)
    def write_uint8_data(self, a): return self._w(a, 3)
    def write_int8_data(self, a): return self._w(a, 4)
    def __del__(self): self.f.close()


class ModelPackage:
    IDS = ["00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"]

    def __init__(self, path): self.path, self.items, self.root, self.n = path, {}, None, 0; os.makedirs(os.path.join(path, "Data", "com.apple.CoreML"))

    def _add(self, src, name, desc, root=False):
        shutil.copytree(src, os.path.join(self.path, "Data", "com.apple.CoreML", name)) if os.path.isdir(src) else shutil.copyfile(src, os.path.join(self.path, "Data", "com.apple.CoreML", name))
        i = self.IDS[self.n]; self.n += 1
        self.items[i] = {"author": "com.apple.CoreML", "description": desc, "name": name, "path": "com.apple.CoreML/" + name}
        if root: self.root = i
        with open(os.path.join(self.path, "Manifest.json"), "w") as f: json.dump({"fileFormatVersion": "1.0.0", "itemInfoEntries": self.items, "rootModelIdentifier": self.root}, f, indent=2, sort_keys=True)

    def setRootModel(self, src, name, author, desc): self._add(src, name, desc, True)
    def addItem(self, src, name, author, desc): self._add(src, name, desc)


mil_load.BlobWriter = BlobWriter
ct_utils._ModelPackage = ModelPackage


def network(path, n_in, n_out, bias, hidden=()):
    """Inner product layers n_in -> hidden... -> n_out, a ReLU after each hidden one. bias: True, False or one flag per layer."""
    rng = np.random.RandomState(n_in * 100 + n_out)
    b = NeuralNetworkBuilder([("x", datatypes.Array(n_in))], [("y", datatypes.Array(n_out))])
    dims, cur = [n_in, *hidden, n_out], "x"
    for i, (a, o) in enumerate(zip(dims, dims[1:])):
        last = i == len(dims) - 2
        has_bias = bias[i] if isinstance(bias, (list, tuple)) else bias
        w = (rng.randint(-8, 9, size=(o, a)) / 4).astype(np.float32)
        bb = (rng.randint(-8, 9, size=o) / 4).astype(np.float32) if has_bias else None
        out = "y" if last else f"t{i}"
        b.add_inner_product(f"fc{i}", w, bb, a, o, has_bias=has_bias, input_name=cur, output_name=out)
        cur = out
        if not last: b.add_activation(f"relu{i}", "RELU", cur, f"r{i}"); cur = f"r{i}"
    with open(path, "wb") as f: f.write(b.spec.SerializeToString())


def program(out, rows):
    w = np.arange(rows * 4, dtype=np.float32).reshape(rows, 4) / 10 - 0.5
    bias = np.linspace(-1, 1, rows).astype(np.float32)

    @mb.program(input_specs=[mb.TensorSpec(shape=(1, 4), dtype=types.fp32)], opset_version=ct.target.iOS16)
    def prog(x):
        return mb.relu(x=mb.linear(x=x, weight=w, bias=bias, name="fc"), name="out")
    try:
        ct.convert(prog, convert_to="mlprogram", minimum_deployment_target=ct.target.iOS16, compute_precision=ct.precision.FLOAT32, skip_model_load=True, package_dir=out)
    except FileExistsError:
        pass  # coremltools then reopens the finished package through its native class, which the stand-in does not provide


def main(out):
    os.makedirs(out, exist_ok=True)
    network(f"{out}/Bias.mlmodel", 2, 2, True); network(f"{out}/NoBias.mlmodel", 2, 2, False); network(f"{out}/Wide.mlmodel", 8, 4, True)
    network(f"{out}/Deep.mlmodel", 8, 4, True, (16,)); network(f"{out}/DeepNoBias.mlmodel", 8, 4, False, (16,)); network(f"{out}/DeepMixed.mlmodel", 8, 4, (True, False), (16,))
    network(f"{out}/Tall.mlmodel", 3, 5, True); network(f"{out}/Odd.mlmodel", 3, 2, True, (5,))
    program(f"{out}/MLProg.mlpackage", 3); program(f"{out}/MLProgBig.mlpackage", 32)


if __name__ == "__main__":
    main(sys.argv[1])
