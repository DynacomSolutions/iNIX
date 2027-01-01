#!/usr/bin/env python3
"""Linux prototype for `coremlc compile` (4.INIX-021, widened in 4.INIX-127):
  python3 -I scripts/appletools/coreml.py <in.mlmodel | in.mlpackage> <outdir>

Writes <outdir>/<Name>.mlmodelc. Covered, each compared byte for byte with coremlc output from the Xcode 26.0 runner
(docs/research/artifacts/inix-021/oracle and docs/research/artifacts/inix-127/oracle/wide/coreml):
 * neural networks (specification version 1) made of innerProduct layers, with or without bias, of any size, each optionally followed by a
   ReLU activation (coremlc fuses it into the layer). One 1-D double multi-array input `x`, one output `y`; the fused intermediate is `r0`.
 * ML Program packages (specification version 7) whose function is `linear` and `relu` over float32 tensors, with the weights file copied as is.
Everything else raises Unsupported: the oracle holds no output for it. Apple writes JSON dictionaries in NSDictionary hash order, which depends on
the key set; the orders below are the ones seen, and a key set not seen is rejected instead of guessed.
Needs no coremltools: the protobuf wire format is decoded here.
"""
import binascii, hashlib, os, struct, sys


class Unsupported(Exception):
    pass


def fields(b):
    """Decode a protobuf message into [(field, wiretype, value)]."""
    out, i = [], 0
    while i < len(b):
        k, i = varint(b, i); f, w = k >> 3, k & 7
        if w == 0: v, i = varint(b, i)
        elif w == 2: n, i = varint(b, i); v = b[i:i + n]; i += n
        elif w == 5: v = b[i:i + 4]; i += 4
        elif w == 1: v = b[i:i + 8]; i += 8
        else: raise Unsupported(f"protobuf wire type {w}")
        out.append((f, w, v))
    return out


def varint(b, i):
    r = s = 0
    while True:
        c = b[i]; i += 1; r |= (c & 0x7F) << s; s += 7
        if not c & 0x80: return r, i


def one(fs, f):
    v = [x for g, _, x in fs if g == f]
    if len(v) != 1: raise Unsupported(f"field {f} occurs {len(v)} times")
    return v[0]


def many(fs, f): return [x for g, _, x in fs if g == f]
def only(fs, allowed, what):
    extra = sorted({g for g, _, _ in fs} - set(allowed))
    if extra: raise Unsupported(f"{what}: fields {extra} are not covered")


def packed(b):
    out, i = [], 0
    while i < len(b): v, i = varint(b, i); out.append(v)
    return out


# ---- JSON in Apple's layout, with the dictionary orders seen in the oracle ----
_JSON_ESC = {'\\': '\\\\', '"': '\\"', '\b': '\\b', '\f': '\\f', '\n': '\\n', '\r': '\\r', '\t': '\\t'}


def _jstr(s):
    out = []
    for ch in s:
        e = _JSON_ESC.get(ch)
        if e is not None:
            out.append(e)
        elif ord(ch) < 0x20:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _jval(v):
    if isinstance(v, str):
        return _jstr(v)
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v != v or v == float("inf") or v == float("-inf"):
            raise Unsupported(f"non-finite float in JSON output: {v!r}")
        return repr(v)
    if isinstance(v, int):
        return repr(v)
    raise Unsupported(f"unsupported JSON value type {type(v).__name__}")


def aj(v, ind=0):
    """2-space indent, ' : ' separators, empty containers hold a blank line."""
    p, q = "  " * ind, "  " * (ind + 1)
    if isinstance(v, dict):
        if not v: return "{\n\n" + p + "}"
        return "{\n" + ",\n".join(f"{q}{_jstr(k)} : {aj(x, ind + 1)}" for k, x in v.items()) + "\n" + p + "}"
    if isinstance(v, list):
        if not v: return "[\n\n" + p + "]"
        return "[\n" + ",\n".join(q + aj(x, ind + 1) for x in v) + "\n" + p + "]"
    return _jval(v)


# innerProduct layer keys by (has bias, is the network output): the order of Apple's dictionary
LAYER_ORDER = {
    (True, True): "has_prelu top has_biases weights nC blob_weights type has_relu attributes bottom debug_info has_tanh blob_biases name nB",
    (False, True): "has_prelu top has_biases weights nC blob_weights type has_relu attributes bottom debug_info has_tanh name nB",
    (True, False): "nB top has_biases weights nC blob_weights type has_relu bottom blob_biases has_tanh debug_info name has_prelu",
    (False, False): "nB top has_biases weights nC blob_weights type has_relu bottom debug_info has_tanh name has_prelu",
}
# layer_shapes keys: the blob names present
SHAPE_ORDER = {frozenset("xy"): ["y", "x"], frozenset(["x", "r0", "y"]): ["x", "r0", "y"]}


def ordered(d, order):
    if set(d) != set(order): raise Unsupported(f"dictionary key set {sorted(d)} differs from the one seen in the oracle")
    return {k: d[k] for k in order}


def b64(b): return binascii.b2a_base64(hashlib.sha256(b).digest(), newline=False).decode()
def kv(pairs): return b"".join(struct.pack("<Q", len(k)) + k + struct.pack("<Q", len(v)) + v for k, v in pairs)
def section(name, pairs): return struct.pack("<Q", len(name)) + name + struct.pack("<Q", len(pairs)) + kv(pairs)
def analytics(details, name, model_bytes):
    return section(b"NeuralNetworkModelDetails", details) + section(b"SpecificationDetails", [(b"modelHash", b64(model_bytes).encode()), (b"modelName", name.encode())])


# ---- common: the feature description ----
NN_PRE = bytes.fromhex("f4010000010000000000000002000000000000000100000000000000070000000000000067656e657269630100000000000000000000000000000000000000000000000000000000000000")
ML_PRE = bytes.fromhex("f6010000050000000000000000000000000000000000000000000000070000000000000067656e657269630700000000000000000000000000000000000000000000000000000000000000")
DOUBLE, FLOAT32_ARRAY = 0x10040, 0x10020


def feature(raw):
    """(name, shape, data type) of a multi-array FeatureDescription."""
    fd = fields(raw); name = one(fd, 1).decode()
    only(fd, (1, 3), f"feature {name}")
    ft = fields(one(fd, 3))
    only(ft, (5,), f"feature type {name}")
    ma = fields(one(ft, 5)); shape = packed(one(ma, 1)); dtype = one(ma, 2)
    only(ma, (1, 2), f"feature {name}")
    return name, shape, dtype


def read_description(top):
    desc = one(top, 2); d = fields(desc)
    if set(g for g, _, _ in d) - {1, 10}: raise Unsupported("description beyond one input and one output")
    return desc, feature(one(d, 1)), feature(one(d, 10))


def coremldata(pre, desc, tail): d = desc + b"\xa2\x06\x00"; return pre + struct.pack("<Q", len(d)) + d + tail


def availability(ios, mac, tv, watch):
    return {"macOS": mac, "tvOS": tv, "visionOS": "1.0", "watchOS": watch, "iOS": ios, "macCatalyst": ios}


# ---- neural network ----
def read_network(data):
    top = fields(data)
    only(top, (1, 2, 500), "model")
    if one(top, 1) != 1: raise Unsupported("only specification version 1 is covered for a neural network")
    desc, (x, xs, xt), (y, ys, yt) = read_description(top)
    if len(xs) != 1 or len(ys) != 1 or xt != DOUBLE or yt != DOUBLE: raise Unsupported("only 1-D double multi-array features are covered")
    nn = fields(one(top, 500)); only(nn, (1,), "neuralNetwork")
    ips, cur = [], x
    for lraw in many(nn, 1):
        lf = fields(lraw); name = one(lf, 1).decode(); only(lf, (1, 2, 3, 130, 140), f"layer {name}")
        ins, outs = [v.decode() for v in many(lf, 2)], [v.decode() for v in many(lf, 3)]
        if ins != [cur] or len(outs) != 1: raise Unsupported(f"layer {name}: only a single chain from the input is covered")
        has_ip = any(g == 140 for g, _, _ in lf)
        has_act = any(g == 130 for g, _, _ in lf)
        if has_ip and has_act: raise Unsupported(f"layer {name}: cannot contain both innerProduct and activation")
        if has_ip:
            ip = fields(one(lf, 140)); only(ip, (1, 2, 10, 20, 21), f"layer {name}")
            n_in, n_out, bias = one(ip, 1), one(ip, 2), bool(dict((g, v) for g, _, v in ip).get(10, 0))
            w = one(fields(one(ip, 20)), 1)
            if len(w) != 4 * n_in * n_out or len(fields(one(ip, 20))) != 1: raise Unsupported(f"layer {name}: weights must be a float32 list")
            if bias:
                bmsg = fields(one(ip, 21)); only(bmsg, (1,), f"bias {name}")
                b = one(bmsg, 1)
            else:
                b = b""
            if bias and len(b) != 4 * n_out: raise Unsupported(f"layer {name}: bias size")
            ips.append({"name": name, "in": n_in, "out": n_out, "bias": bias, "w": w, "b": b, "top": outs[0], "bottom": cur, "relu": False})
        else:
            act = fields(one(lf, 130)); relu = fields(one(act, 10)) if any(g == 10 for g, _, _ in act) else None
            if relu is None or len(act) != 1 or relu or not ips or ips[-1]["relu"] or ips[-1]["top"] != cur: raise Unsupported(f"layer {name}: only a ReLU right after an innerProduct is covered")
            ips[-1]["relu"] = True; ips[-1]["top"] = outs[0]
        cur = outs[0]
    if not ips or cur != y: raise Unsupported("layer wiring differs from the model description")
    for a, b2 in zip(ips, ips[1:]):
        if a["out"] != b2["in"]: raise Unsupported("layer sizes do not chain")
    if ips[0]["in"] != xs[0] or ips[-1]["out"] != ys[0]: raise Unsupported("layer sizes differ from the model description")
    if ips[-1]["relu"]: raise Unsupported("a ReLU on the output layer is not in the oracle")
    return desc, x, y, xs[0], ys[0], ips, len(many(nn, 1))


def align(n, a=64): return -(-n // a) * a


def build_weights(ips):
    """Blob table (count, then id and size per blob), then per layer the blobs [gap, bias, gap, weights] for a bias layer or [gap, weights]. Bias and
    weights start on a 64-byte boundary, the bias region is 16 bytes per output, and each `gap` entry is the alignment padding before the next blob
    (for the first layer: from the end of the table to the first blob). Returns the file and the blob ids {(kind, layer): id}."""
    plan = []
    for i, l in enumerate(ips): plan += [("hdr", i)] + ([("bias", i), ("pad", i)] if l["bias"] else []) + [("w", i)]
    start = align(8 + 16 * len(plan)); body, pos, sizes = bytearray(), start, []
    for kind, i in plan:
        l = ips[i]
        if kind == "hdr": sizes.append(start - (8 + 16 * len(plan)) if i == 0 else align(pos) - pos)  # alignment gap before the layer's first blob
        elif kind == "pad": gap = align(pos) - pos; sizes.append(gap); pos += gap
        else:
            pos = align(pos); body += bytes(pos - start - len(body))
            blob = l["b"].ljust(16 * l["out"], b"\0") if kind == "bias" else l["w"]
            body += blob; pos += len(blob); sizes.append(len(blob))
    table = struct.pack("<Q", len(plan)) + b"".join(struct.pack("<QQ", n, sz) for n, sz in enumerate(sizes))
    return table.ljust(start, b"\0") + bytes(body), {k: n for n, k in enumerate(plan)}


def compile_network(data, name):
    desc, x, y, nx, ny, ips, nlayers = read_network(data)
    weights, ids = build_weights(ips)
    layers = []
    for i, l in enumerate(ips):
        is_out = i == len(ips) - 1
        d = {"has_prelu": 0, "top": l["top"], "has_biases": int(l["bias"]), "weights": {}, "nC": l["out"], "blob_weights": ids[("w", i)], "type": "inner_product",
             "has_relu": int(l["relu"]), "bottom": l["bottom"], "debug_info": l["name"], "has_tanh": 0, "name": l["name"], "nB": l["in"]}
        if l["bias"]: d["blob_biases"] = ids[("bias", i)]
        if is_out: d["attributes"] = {"is_output": 1}
        order = LAYER_ORDER.get((l["bias"], is_out))
        if order is None: raise Unsupported("this layer key set (no bias, not the output) is not in the oracle")
        layers.append(ordered(d, order.split()))
    net = aj({"storage": "model.espresso.weights", "analyses": {}, "properties": {}, "format_version": 200, "metadata_in_weights": [], "layers": layers}).encode()
    names = {x, y} | {l["top"] for l in ips}
    shp = lambda n: {"k": n, "w": 1, "n": 1, "h": 1}
    sizes = {x: nx, y: ny, **{l["top"]: l["out"] for l in ips}}
    order = SHAPE_ORDER.get(frozenset(names))
    if order is None: raise Unsupported(f"blob names {sorted(names)}: the order of Apple's layer_shapes dictionary is only known for x/y and x/r0/y")
    shape = aj({"layer_shapes": {n: shp(sizes[n]) for n in order}}).encode()
    sch = lambda n, v: {"hasShapeFlexibility": "0", "isOptional": "0", "dataType": "Double", "formattedType": f"MultiArray (Double {v})", "shortDescription": "", "shape": f"[{v}]", "name": n, "type": "MultiArray"}
    hist = {"InnerProduct": len(ips)}
    if any(l["relu"] for l in ips): hist["ActivationReLU"] = sum(l["relu"] for l in ips)
    meta = aj([{"metadataOutputVersion": "3.0", "storagePrecision": "Float32", "outputSchema": [sch(y, ny)], "modelParameters": [], "specificationVersion": 1,
                "computePrecision": "Float16", "isUpdatable": "0", "stateSchema": [], "availability": availability("11.0", "10.13", "11.0", "4.0"),
                "modelType": {"name": "MLModelType_neuralNetwork"}, "userDefinedMetadata": {}, "inputSchema": [sch(x, nx)], "generatedClassName": name,
                "neuralNetworkLayerTypeHistogram": hist, "method": "predict"}]).encode()
    cd = coremldata(NN_PRE, desc, struct.pack("<QQQ", 500, 1, len(y)) + y.encode())
    # modelDimension is the number of layers in the specification, activations included
    an = analytics([(b"containsCustomLayer", b"0"), (b"modelDimension", str(nlayers).encode()), (b"nnModelNetHash", b64(net).encode()), (b"nnModelShapeHash", b64(shape).encode()),
                    (b"nnModelWeightsHash", b64(weights).encode())], name, data)
    return {"model.espresso.net": net, "model.espresso.shape": shape, "model.espresso.weights": weights, "metadata.json": meta, "coremldata.bin": cd,
            "analytics/coremldata.bin": an, "model/coremldata.bin": bytes(64), "neural_network_optionals/coremldata.bin": bytes(40)}


# ---- ML Program ----
FP32 = 11
BUILD_INFO = '[buildInfo = dict<tensor<string, []>, tensor<string, []>>({{"coremlc-component-MIL", "3500.14.1"}, {"coremlc-version", "3500.32.1"}})]'
if os.environ.get("INIX_COREML_XCODE") == "27":  # Xcode 27.0 coremlc (4.INIX-519): only the two build numbers of the ML Program text differ in the 76 compared files
    BUILD_INFO = BUILD_INFO.replace("3500.14.1", "3600.16.1").replace("3500.32.1", "3600.25.1")
elif os.environ.get("INIX_COREML_XCODE") not in (None, "", "26"):
    raise SystemExit("INIX_COREML_XCODE must be 26 or 27: no other Xcode release has been compared")


def hexfloat(v):
    h = float(v).hex()  # '0x1.8000000000000p+1' -> C's '%a' form without trailing zeros
    m, e = h.split("p"); m = m.rstrip("0").rstrip(".") if "." in m else m
    return f"{m}p{e}"


def tensor_type(vt):
    t = fields(one(fields(vt), 1)); only(t, (1, 2, 3), "tensor type")
    if one(t, 1) != FP32: raise Unsupported("only float32 tensors are covered")
    dims = [one(fields(one(fields(d), 1)), 1) for d in many(t, 3)]
    return dims


def ttext(dims): return "tensor<fp32, [" + ", ".join(map(str, dims)) + "]>"
def sval(s): return f'tensor<string, []>("{s}")'


def entries(raw_list):
    return {one(fields(e), 1).decode(): one(fields(e), 2) for e in raw_list}


def mil_text(prog):
    p = fields(prog); only(p, (1, 2), "program")
    funcs = entries(many(p, 2))
    if list(funcs) != ["main"]: raise Unsupported("only a single function `main` is covered")
    f = fields(funcs["main"]); only(f, (1, 2, 3), "function")
    if one(f, 2) != b"CoreML6": raise Unsupported("only opset CoreML6 (iOS 16) is covered")
    ins = [fields(i) for i in many(f, 1)]
    if len(ins) != 1: raise Unsupported("exactly one function input is covered")
    xn, xd = one(ins[0], 1).decode(), tensor_type(one(ins[0], 2))
    blk = fields(entries(many(f, 3))["CoreML6"]); only(blk, (2, 3), "block")
    outs = [v.decode() for v in many(blk, 2)]
    lines, kinds = [], []
    for raw in many(blk, 3):
        op = fields(raw); only(op, (1, 2, 3, 5), "operation"); kind = one(op, 1).decode()
        o = fields(one(op, 3)); oname, odims = one(o, 1).decode(), tensor_type(one(o, 2))
        attrs = entries(many(op, 5)); argmap = {k: fields(v) for k, v in entries(many(op, 2)).items()}
        name = fields(one(fields(one(fields(attrs["name"]), 3)), 1)); name = one(fields(one(name, 4)), 1).decode()
        if kind == "const":
            val = fields(attrs["val"]); only(val, (2, 3, 5), "const value")
            if len(attrs) != 2 or name != oname: raise Unsupported("const attributes beyond name and val")
            blob = [v for g, _, v in val if g == 5]
            if blob:
                bf = fields(blob[0]); body = f'BLOBFILE(path = {sval(one(bf, 1).decode())}, offset = tensor<uint64, []>({one(bf, 2)}))'
            else:
                tv = fields(one(fields(one(val, 3)), 1)); fl = fields(one(tv, 1)); body = "[" + ", ".join(hexfloat(struct.unpack("<f", v)[0]) for v in iter_floats(one(fl, 1))) + "]"
            lines.append(f'{ttext(odims)} {oname} = const()[name = {sval(name)}, val = {ttext(odims)}({body})];')
        elif kind in ("linear", "relu"):
            args = {k: one(fields(v[0][2] if False else one(v, 1)), 1).decode() for k, v in argmap.items()}
            if len(attrs) != 1: raise Unsupported(f"{kind}: attributes beyond name")
            lines.append(f'{ttext(odims)} {oname} = {kind}({", ".join(f"{k} = {a}" for k, a in sorted(args.items()))})[name = {sval(name)}];')
        else:
            raise Unsupported(f"operation {kind!r} is not covered")
        kinds.append(kind)
    text = f'program(1.0)\n{BUILD_INFO}\n{{\n    func main<ios16>({ttext(xd)} {xn}) {{\n' + "".join(f"            {l}\n" for l in lines) + f"        }} -> ({', '.join(outs)});\n}}"
    return text, xn, xd, outs, kinds


def iter_floats(raw):
    return [raw[i:i + 4] for i in range(0, len(raw), 4)]


def compile_package(pkg, name):
    with open(os.path.join(pkg, "Data/com.apple.CoreML/model.mlmodel"), "rb") as f: data = f.read()
    top = fields(data); only(top, (1, 2, 502), "model")
    if one(top, 1) != 7: raise Unsupported("only specification version 7 (iOS 16) is covered for an ML Program")
    desc, (x, xs, xt), (y, ys, yt) = read_description(top)
    if xt != FLOAT32_ARRAY or yt != FLOAT32_ARRAY: raise Unsupported("only float32 multi-array features are covered")
    text, xn, xd, outs, kinds = mil_text(one(top, 502))
    if xn != x or outs != [y] or xd != xs or kinds.count("linear") != 1 or kinds.count("relu") != 1: raise Unsupported("the program must be linear then relu over the described input and output")
    files = {"model.mil": text.encode()}
    wdir = os.path.join(pkg, "Data/com.apple.CoreML/weights")
    for fn in sorted(os.listdir(wdir)):
        with open(os.path.join(wdir, fn), "rb") as f: files["weights/" + fn] = f.read()
    sch = lambda n, dims: {"hasShapeFlexibility": "0", "isOptional": "0", "dataType": "Float32", "formattedType": "MultiArray (Float32 " + " × ".join(map(str, dims)) + ")",
                           "shortDescription": "", "shape": "[" + ", ".join(map(str, dims)) + "]", "name": n, "type": "MultiArray"}
    files["metadata.json"] = aj([{"metadataOutputVersion": "3.0", "storagePrecision": "Float32", "outputSchema": [sch(y, ys)], "modelParameters": [], "specificationVersion": 7,
                                  "mlProgramOperationTypeHistogram": {"Ios16.linear": 1, "Ios16.relu": 1}, "computePrecision": "Float32", "isUpdatable": "0", "stateSchema": [],
                                  "availability": availability("16.0", "13.0", "16.0", "9.0"), "modelType": {"name": "MLModelType_mlProgram"}, "userDefinedMetadata": {},
                                  "inputSchema": [sch(x, xs)], "generatedClassName": name, "method": "predict"}]).encode()
    files["coremldata.bin"] = coremldata(ML_PRE, desc, struct.pack("<QQ", 502, 0))
    files["analytics/coremldata.bin"] = analytics([(b"containsCustomLayer", b"0"), (b"modelDimension", b"0")], "model", data)
    return files


def compile_model(data, name):
    return compile_network(data, name)


def main(argv):
    try:
        src = argv[1].rstrip("/")
        name = os.path.splitext(os.path.basename(src))[0]
        if src.endswith(".mlpackage"): files = compile_package(src, name)
        else:
            with open(src, "rb") as f: files = compile_network(f.read(), name)
    except (Unsupported, IndexError, KeyError, struct.error) as e:
        print(f"coreml: {e or __doc__}", file=sys.stderr); return 2
    root = os.path.join(argv[2], name + ".mlmodelc")
    for rel, b in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        with open(os.path.join(root, rel), "wb") as f: f.write(b)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
