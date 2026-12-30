#!/usr/bin/env python3
"""Deterministic Linux SceneKit compiler (`scntool`) for iNIX (mo-ehi8ag).

Standard library only (runs under ``python3 -I``).

Usage:
  python3 -I scripts/scenekit/scntool.py --convert <in> --format c3d --output <out> [options]
  python3 -I scripts/scenekit/scntool.py <dir.scnassets> --output <out.scnassets> [options]
  python3 -I scripts/scenekit/scntool.py <dir.scnassets> --resources-folder-path <resdir> [options]

Options:
  --convert <path>               Input .dae or .scn file to convert
  --format <fmt>                 Output format: c3d (default) or scn
  --output <path>, -o <path>     Output .scn file or .scnassets directory
  --sdk <name>                   Target SDK identifier (e.g. iphoneos, macosx)
  --target-version <ver>         Deployment target version (e.g. 17.0, 26.0)
  --resources-folder-path <dir>  Output bundle Resources folder (writes <name>.scnassets inside)
  --compress                     Zlib-compress large geometry buffers when compiling .dae inputs

Reuses iNIX's NSKeyedArchiver binary plist conventions from scripts/appletools/coredata.py.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import os
import plistlib
import stat
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

UID = plistlib.UID
TOOL_NAME = "inix-scntool"
TOOL_VERSION = "1.0.0"

MAX_FILE_BYTES = 128 * 1024 * 1024  # 128 MiB safety cap
MAX_NODE_DEPTH = 256

SUPPORTED_FORMATS = ("c3d", "scn")
TEXTURE_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".exr", ".hdr", ".ktx", ".astc", ".heic", ".tif", ".tiff")
USD_EXTS = (".usdz", ".usd", ".usda", ".usdc")
METAL_EXTS = (".metal", ".metallib", ".air")

CLASS_CHAINS: dict[str, list[str]] = {
    "SCNScene": ["SCNScene", "NSObject"],
    "SCNNode": ["SCNNode", "NSObject"],
    "SCNGeometry": ["SCNGeometry", "NSObject"],
    "SCNBox": ["SCNBox", "SCNGeometry", "NSObject"],
    "SCNSphere": ["SCNSphere", "SCNGeometry", "NSObject"],
    "SCNPlane": ["SCNPlane", "SCNGeometry", "NSObject"],
    "SCNGeometrySource": ["SCNGeometrySource", "NSObject"],
    "SCNGeometryElement": ["SCNGeometryElement", "NSObject"],
    "SCNMaterial": ["SCNMaterial", "NSObject"],
    "SCNMaterialProperty": ["SCNMaterialProperty", "NSObject"],
    "SCNCamera": ["SCNCamera", "NSObject"],
    "SCNLight": ["SCNLight", "NSObject"],
    "NSDictionary": ["NSDictionary", "NSObject"],
    "NSMutableDictionary": ["NSMutableDictionary", "NSDictionary", "NSObject"],
    "NSArray": ["NSArray", "NSObject"],
    "NSMutableArray": ["NSMutableArray", "NSArray", "NSObject"],
    "NSString": ["NSString", "NSObject"],
    "NSMutableString": ["NSMutableString", "NSString", "NSObject"],
    "NSValue": ["NSValue", "NSObject"],
}

DEFAULT_IDENTITY_MATRIX = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)


class ScnError(Exception):
    """Raised on malformed input, unsupported options, or validation failures."""


class Obj:
    """NSKeyedArchiver object placeholder matching coredata.py conventions."""

    def __init__(self, cls: str, fields: Any = None, kind: str = "obj") -> None:
        self.cls = cls
        self.fields = fields if fields is not None else ({} if kind == "obj" else [])
        self.kind = kind


def D(cls: str, items: list[tuple[str, Any]] | tuple[tuple[str, Any], ...] = ()) -> Obj:
    return Obj(cls, list(items), "dict")


def L(cls: str, items: list[Any] | tuple[Any, ...] = ()) -> Obj:
    return Obj(cls, list(items), "list")


def _read_regular_file(path: Path, max_bytes: int = MAX_FILE_BYTES) -> bytes:
    """Read a regular file safely, rejecting symlinks, FIFOs, devices, and oversized files."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise ScnError(f"cannot stat input {path}: {exc}") from exc
    if stat.S_ISLNK(st.st_mode):
        raise ScnError(f"refusing symlink input: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise ScnError(f"input is not a regular file: {path}")
    if st.st_size > max_bytes:
        raise ScnError(f"input exceeds {max_bytes} byte limit: {path} ({st.st_size} bytes)")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        raise ScnError(f"cannot open input {path}: {exc}") from exc
    try:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            raise ScnError(f"input is not a regular file: {path}")
        if fst.st_size > max_bytes:
            raise ScnError(f"input exceeds {max_bytes} byte limit: {path} ({fst.st_size} bytes)")
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, min(65536, max_bytes - total + 1))
            if not buf:
                break
            total += len(buf)
            if total > max_bytes:
                raise ScnError(f"input exceeds {max_bytes} byte limit: {path}")
            chunks.append(buf)
        return b"".join(chunks)
    except OSError as exc:
        raise ScnError(f"error reading input {path}: {exc}") from exc
    finally:
        os.close(fd)


def _check_no_symlink_components(path: Path, base_dir: Path | None = None) -> None:
    """Reject symlinks at *path* or any parent component under *base_dir*."""
    if base_dir is not None:
        try:
            rel = path.relative_to(base_dir)
        except ValueError as exc:
            raise ScnError(f"output path escapes base directory: {path}") from exc
        cur = base_dir
        try:
            bst = os.lstat(cur)
            if stat.S_ISLNK(bst.st_mode):
                raise ScnError(f"refusing symlink output directory: {cur}")
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ScnError(f"cannot stat output directory {cur}: {exc}") from exc
        for part in rel.parts:
            cur = cur / part
            try:
                st = os.lstat(cur)
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise ScnError(f"cannot stat output path {cur}: {exc}") from exc
            if stat.S_ISLNK(st.st_mode):
                raise ScnError(f"refusing symlink in output path: {cur}")
    else:
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise ScnError(f"cannot stat output path {path}: {exc}") from exc
        if stat.S_ISLNK(st.st_mode):
            raise ScnError(f"refusing symlink output path: {path}")


def _safe_mkdir(directory: Path, base_dir: Path | None = None) -> None:
    _check_no_symlink_components(directory, base_dir=base_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ScnError(f"cannot create output directory {directory}: {exc}") from exc
    _check_no_symlink_components(directory, base_dir=base_dir)


def _safe_write_bytes(path: Path, data: bytes, base_dir: Path | None = None) -> None:
    """Atomically write *data* to *path* without following symlinks."""
    _check_no_symlink_components(path, base_dir=base_dir)
    _safe_mkdir(path.parent, base_dir=base_dir)
    _check_no_symlink_components(path, base_dir=base_dir)

    fd, tmp_name = tempfile.mkstemp(prefix=".inix-scn-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
        os.chmod(tmp_path, 0o644)
        _check_no_symlink_components(path, base_dir=base_dir)
        os.replace(tmp_path, path)
    except OSError as exc:
        raise ScnError(f"cannot write output file {path}: {exc}") from exc
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def archive_nskeyed(root: Obj) -> bytes:
    """Encode *root* into a deterministic Apple NSKeyedArchiver binary plist."""
    objs: list[Any] = ["$null"]
    interned: dict[tuple[type, Any], UID] = {}
    ids: dict[int, UID] = {}
    classes: dict[str, UID] = {}

    def cls_uid(name: str) -> UID:
        if name not in classes:
            objs.append({
                "$classname": name,
                "$classes": CLASS_CHAINS.get(name, [name, "NSObject"]),
            })
            classes[name] = UID(len(objs) - 1)
        return classes[name]

    def enc(v: Any) -> Any:
        if v is None:
            return UID(0)
        if isinstance(v, (bool, int, float)):
            return v
        if isinstance(v, (str, bytes)):
            key = (type(v), v)
            if key not in interned:
                objs.append(v)
                interned[key] = UID(len(objs) - 1)
            return interned[key]
        if isinstance(v, UID):
            return v
        if isinstance(v, Obj):
            if id(v) in ids:
                return ids[id(v)]
            objs.append(None)
            u = UID(len(objs) - 1)
            ids[id(v)] = u
            if v.kind == "obj":
                d = {k: enc(v.fields[k]) for k in sorted(v.fields)}
            elif v.kind == "dict":
                d = {
                    "NS.keys": [enc(k) for k, _ in v.fields],
                    "NS.objects": [enc(x) for _, x in v.fields],
                }
            else:
                d = {"NS.objects": [enc(x) for x in v.fields]}
            d["$class"] = cls_uid(v.cls)
            objs[u.data] = d
            return u
        raise ScnError(f"unsupported archive value type: {type(v).__name__}")

    top = enc(root)
    payload = {
        "$version": 100000,
        "$archiver": "NSKeyedArchiver",
        "$top": {"root": top},
        "$objects": objs,
    }
    return plistlib.dumps(payload, fmt=plistlib.FMT_BINARY, sort_keys=True)


def _collect_uids(val: Any, source: str = "<input>") -> list[UID]:
    """Iteratively collect UIDs from a plist value, visiting each container once by id().

    Also rejects non-string dictionary keys so downstream plist/JSON handling stays safe.
    """
    out: list[UID] = []
    seen_containers: set[int] = set()
    stack: list[Any] = [val]
    while stack:
        cur = stack.pop()
        if isinstance(cur, UID):
            out.append(cur)
        elif isinstance(cur, dict):
            cid = id(cur)
            if cid in seen_containers:
                continue
            seen_containers.add(cid)
            for k, v in cur.items():
                if not isinstance(k, str):
                    raise ScnError(f"{source}: dictionary key must be a string, got {type(k).__name__}")
                stack.append(v)
        elif isinstance(cur, list):
            cid = id(cur)
            if cid in seen_containers:
                continue
            seen_containers.add(cid)
            stack.extend(cur)
    return out


def _check_dict_keys_str(val: Any, source: str) -> None:
    """Reject non-string dictionary keys iteratively, visiting each container once."""
    seen_containers: set[int] = set()
    stack: list[Any] = [val]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            cid = id(cur)
            if cid in seen_containers:
                continue
            seen_containers.add(cid)
            for k, v in cur.items():
                if not isinstance(k, str):
                    raise ScnError(f"{source}: dictionary key must be a string, got {type(k).__name__}")
                stack.append(v)
        elif isinstance(cur, list):
            cid = id(cur)
            if cid in seen_containers:
                continue
            seen_containers.add(cid)
            stack.extend(cur)


def _describe_value(val: Any) -> str:
    """Format an untrusted plist value safely without recursing into containers."""
    if val is None or isinstance(val, (bool, int, float)):
        return f"{type(val).__name__}({val})"
    if isinstance(val, str):
        if len(val) > 64:
            return f"str(len={len(val)}, {val[:64]!r}...)"
        return repr(val)
    return f"<{type(val).__name__}>"


def validate_nskeyed_archive(data: bytes, source: str = "<input>") -> dict[str, Any]:
    """Validate that *data* is a well-formed, acyclic NSKeyedArchiver SCNScene plist."""
    if not data:
        raise ScnError(f"{source}: empty archive")
    try:
        doc = plistlib.loads(data)
    except Exception as exc:
        raise ScnError(f"{source}: invalid plist: {exc}") from exc
    if not isinstance(doc, dict):
        raise ScnError(f"{source}: plist root must be a dict")
    for k in doc:
        if not isinstance(k, str):
            raise ScnError(f"{source}: dictionary key must be a string, got {type(k).__name__}")
    if doc.get("$archiver") != "NSKeyedArchiver":
        raise ScnError(
            f"{source}: expected $archiver 'NSKeyedArchiver', got {_describe_value(doc.get('$archiver'))}"
        )
    if doc.get("$version") != 100000:
        raise ScnError(
            f"{source}: expected $version 100000, got {_describe_value(doc.get('$version'))}"
        )
    objs = doc.get("$objects")
    if not isinstance(objs, list) or not objs:
        raise ScnError(f"{source}: missing or empty $objects array")
    top = doc.get("$top")
    if not isinstance(top, dict) or "root" not in top:
        raise ScnError(f"{source}: missing $top.root")

    root_uid = top["root"]
    if not isinstance(root_uid, UID):
        raise ScnError(f"{source}: $top.root must be a plistlib.UID")
    n_objs = len(objs)

    # Build a single global graph over both $objects indices (0..n_objs-1) and
    # unique dict/list containers (n_objs..). Every container in the archive is
    # visited at most once, guaranteeing O(V + E) time even with heavy sharing.
    adj: list[list[int]] = [[] for _ in range(n_objs)]
    container_ids: dict[int, int] = {}
    worklist: list[tuple[int, dict[Any, Any] | list[Any]]] = []

    def _register_container(cur: dict[Any, Any] | list[Any]) -> int:
        cid = id(cur)
        node_id = container_ids.get(cid)
        if node_id is None:
            node_id = n_objs + len(container_ids)
            container_ids[cid] = node_id
            adj.append([])
            worklist.append((node_id, cur))
        return node_id

    def _check_uid(uid: UID, location: str) -> int:
        u = uid.data
        if not (0 <= u < n_objs):
            raise ScnError(f"{source}: out-of-range UID {u} in {location} (len=$objects={n_objs})")
        return u

    def _drain_worklist() -> None:
        while worklist:
            node_id, cur = worklist.pop()
            seen_edge: set[int] = set()
            edges = adj[node_id]
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if not isinstance(k, str):
                        raise ScnError(f"{source}: dictionary key must be a string, got {type(k).__name__}")
                    if isinstance(v, UID):
                        u = _check_uid(v, "container")
                        if u != 0 and u not in seen_edge:
                            seen_edge.add(u)
                            edges.append(u)
                    elif isinstance(v, (dict, list)):
                        nxt = _register_container(v)
                        if nxt not in seen_edge:
                            seen_edge.add(nxt)
                            edges.append(nxt)
            else:
                for v in cur:
                    if isinstance(v, UID):
                        u = _check_uid(v, "container")
                        if u != 0 and u not in seen_edge:
                            seen_edge.add(u)
                            edges.append(u)
                    elif isinstance(v, (dict, list)):
                        nxt = _register_container(v)
                        if nxt not in seen_edge:
                            seen_edge.add(nxt)
                            edges.append(nxt)

    # Seed from $top and any other top-level dict/list values so all keys and UIDs are checked.
    _register_container(top)
    for k, v in doc.items():
        if k in ("$top", "$objects"):
            continue
        if isinstance(v, (dict, list)):
            _register_container(v)
    _drain_worklist()

    # Seed from each $objects[i].
    for i, obj in enumerate(objs):
        if isinstance(obj, UID):
            u = _check_uid(obj, f"$objects[{i}]")
            if u != 0:
                adj[i].append(u)
        elif isinstance(obj, (dict, list)):
            adj[i].append(_register_container(obj))
    _drain_worklist()

    # Check for reference cycles across both $objects and shared containers using
    # iterative 3-color DFS (0 = unvisited, 1 = visiting, 2 = visited).
    total_nodes = len(adj)
    state = [0] * total_nodes
    for start in range(total_nodes):
        if state[start] != 0:
            continue
        state[start] = 1
        stack: list[tuple[int, int]] = [(start, 0)]
        while stack:
            idx, child_pos = stack[-1]
            children = adj[idx]
            if child_pos < len(children):
                stack[-1] = (idx, child_pos + 1)
                nxt = children[child_pos]
                st_nxt = state[nxt]
                if st_nxt == 1:
                    if nxt < n_objs:
                        raise ScnError(f"{source}: reference cycle detected at $objects[{nxt}]")
                    raise ScnError(f"{source}: reference cycle detected in container")
                if st_nxt == 0:
                    state[nxt] = 1
                    stack.append((nxt, 0))
            else:
                state[idx] = 2
                stack.pop()

    # Verify root resolves to an SCNScene object
    root_obj = objs[root_uid.data]
    if not isinstance(root_obj, dict):
        raise ScnError(f"{source}: root object $objects[{root_uid.data}] must be a dict")
    cls_ref = root_obj.get("$class")
    if not isinstance(cls_ref, UID) or not (0 <= cls_ref.data < n_objs):
        raise ScnError(f"{source}: root object missing valid $class UID")
    cls_obj = objs[cls_ref.data]
    if not isinstance(cls_obj, dict):
        raise ScnError(f"{source}: root $class entry must be a dict")
    classname = cls_obj.get("$classname")
    raw_classes = cls_obj.get("$classes")
    if raw_classes is None:
        classes: list[str] = []
    elif isinstance(raw_classes, list) and all(isinstance(c, str) for c in raw_classes):
        classes = raw_classes
    else:
        raise ScnError(f"{source}: root $class $classes must be a list of strings")
    if classname != "SCNScene" and "SCNScene" not in classes:
        raise ScnError(f"{source}: root object must be an SCNScene, got {_describe_value(classname)}")

    return doc


def _transpose_mat4(m: list[float] | tuple[float, ...]) -> list[float]:
    return [
        m[0], m[4], m[8],  m[12],
        m[1], m[5], m[9],  m[13],
        m[2], m[6], m[10], m[14],
        m[3], m[7], m[11], m[15],
    ]


def _pack_matrix4(values: list[float] | tuple[float, ...]) -> bytes:
    """Pack a row-major 4x4 matrix into SCNMatrix4 column-major float32 bytes.

    Translation (x, y, z) lands at m41/m42/m43 (indices 12, 13, 14).
    """
    if len(values) != 16:
        raise ScnError(f"expected 16 floats for 4x4 matrix, got {len(values)}")
    col_major = _transpose_mat4(values)
    try:
        return struct.pack("<16f", *[float(x) for x in col_major])
    except (ValueError, OverflowError, struct.error) as exc:
        raise ScnError(f"invalid matrix float values: {exc}") from exc


def _mat4_mul(a: list[float], b: list[float]) -> list[float]:
    out = [0.0] * 16
    for r in range(4):
        for c in range(4):
            s = 0.0
            for k in range(4):
                s += a[r * 4 + k] * b[k * 4 + c]
            out[r * 4 + c] = s
    return out


def _mat4_translate(x: float, y: float, z: float) -> list[float]:
    m = list(DEFAULT_IDENTITY_MATRIX)
    m[3] = x
    m[7] = y
    m[11] = z
    return m


def _mat4_scale(x: float, y: float, z: float) -> list[float]:
    m = list(DEFAULT_IDENTITY_MATRIX)
    m[0] = x
    m[5] = y
    m[10] = z
    return m


def _mat4_rotate(x: float, y: float, z: float, angle_deg: float) -> list[float]:
    length = math.sqrt(x * x + y * y + z * z)
    if length == 0.0:
        return list(DEFAULT_IDENTITY_MATRIX)
    x, y, z = x / length, y / length, z / length
    rad = math.radians(angle_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    t = 1.0 - c
    return [
        t * x * x + c,     t * x * y - s * z, t * x * z + s * y, 0.0,
        t * x * y + s * z, t * y * y + c,     t * y * z - s * x, 0.0,
        t * x * z - s * y, t * y * z + s * x, t * z * z + c,     0.0,
        0.0,               0.0,               0.0,               1.0,
    ]


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_floats(text: str | None, label: str) -> list[float]:
    if not text or not text.strip():
        return []
    out: list[float] = []
    for tok in text.split():
        try:
            val = float(tok)
        except ValueError as exc:
            raise ScnError(f"invalid float {tok!r} in {label}") from exc
        if not math.isfinite(val):
            raise ScnError(f"non-finite float {tok!r} in {label}")
        out.append(val)
    return out


def _parse_ints(text: str | None, label: str) -> list[int]:
    if not text or not text.strip():
        return []
    out: list[int] = []
    for tok in text.split():
        try:
            out.append(int(tok))
        except ValueError as exc:
            raise ScnError(f"invalid integer {tok!r} in {label}") from exc
    return out


def _maybe_compress(raw: bytes, compress: bool) -> tuple[bytes, bool]:
    if compress and len(raw) > 64:
        return zlib.compress(raw, level=9), True
    return raw, False


def _color_dict(rgba: list[float]) -> Obj:
    r, g, b, a = (rgba + [1.0, 1.0, 1.0, 1.0])[:4]
    return D("NSDictionary", [
        ("a", float(a)),
        ("b", float(b)),
        ("g", float(g)),
        ("r", float(r)),
    ])


def make_material_property(
    name: str,
    contents: Any,
    intensity: float = 1.0,
) -> Obj:
    return Obj("SCNMaterialProperty", {
        "name": name,
        "contents": contents,
        "intensity": float(intensity),
    })


def make_material(
    name: str,
    diffuse: list[float] | str | None = None,
    specular: list[float] | str | None = None,
    emission: list[float] | str | None = None,
    ambient: list[float] | str | None = None,
    metalness: float | None = None,
    roughness: float | None = None,
) -> Obj:
    def _prop(pname: str, val: list[float] | str | float | None, default: list[float]) -> Obj:
        if isinstance(val, str):
            return make_material_property(pname, val)
        if isinstance(val, (int, float)):
            return make_material_property(pname, float(val))
        return make_material_property(pname, _color_dict(val if val is not None else default))

    fields: dict[str, Any] = {
        "name": name,
        "diffuse": _prop("diffuse", diffuse, [0.8, 0.8, 0.8, 1.0]),
        "specular": _prop("specular", specular, [0.2, 0.2, 0.2, 1.0]),
        "emission": _prop("emission", emission, [0.0, 0.0, 0.0, 1.0]),
        "ambient": _prop("ambient", ambient, [0.1, 0.1, 0.1, 1.0]),
        "lightingModelName": "SCNLightingModelPhysicallyBased",
        "isDoubleSided": False,
    }
    if metalness is not None:
        fields["metalness"] = _prop("metalness", float(metalness), [0.0])
    if roughness is not None:
        fields["roughness"] = _prop("roughness", float(roughness), [0.5])
    return Obj("SCNMaterial", fields)


def make_camera(
    name: str,
    uses_orthographic: bool = False,
    fov_deg: float = 60.0,
    orthographic_scale: float = 1.0,
    z_near: float = 0.1,
    z_far: float = 100.0,
) -> Obj:
    return Obj("SCNCamera", {
        "name": name,
        "usesOrthographicProjection": bool(uses_orthographic),
        "fieldOfView": float(fov_deg),
        "orthographicScale": float(orthographic_scale),
        "zNear": float(z_near),
        "zFar": float(z_far),
    })


def make_light(
    name: str,
    light_type: str = "omni",
    color: list[float] | None = None,
    intensity: float = 1000.0,
    spot_inner_angle: float = 0.0,
    spot_outer_angle: float = 45.0,
) -> Obj:
    type_map = {
        "ambient": "ambient",
        "directional": "directional",
        "omni": "omni",
        "point": "omni",
        "spot": "spot",
    }
    scn_type = type_map.get(light_type.lower(), "omni")
    return Obj("SCNLight", {
        "name": name,
        "type": scn_type,
        "color": _color_dict(color if color is not None else [1.0, 1.0, 1.0, 1.0]),
        "intensity": float(intensity),
        "spotInnerAngle": float(spot_inner_angle),
        "spotOuterAngle": float(spot_outer_angle),
    })


def make_box(
    width: float = 1.0,
    height: float = 1.0,
    length: float = 1.0,
    chamfer_radius: float = 0.0,
    name: str = "",
    materials: list[Obj] | None = None,
) -> Obj:
    return Obj("SCNBox", {
        "name": name,
        "width": float(width),
        "height": float(height),
        "length": float(length),
        "chamferRadius": float(chamfer_radius),
        "materials": L("NSArray", materials or []),
    })


def make_sphere(
    radius: float = 0.5,
    segment_count: int = 48,
    name: str = "",
    materials: list[Obj] | None = None,
) -> Obj:
    return Obj("SCNSphere", {
        "name": name,
        "radius": float(radius),
        "segmentCount": int(segment_count),
        "materials": L("NSArray", materials or []),
    })


def make_geometry_source(
    semantic: str,
    values: list[float],
    components_per_vector: int,
    compress: bool = False,
) -> Obj:
    if components_per_vector <= 0 or len(values) % components_per_vector != 0:
        raise ScnError(
            f"geometry source {semantic}: value count {len(values)} not divisible by {components_per_vector}"
        )
    try:
        raw = struct.pack(f"<{len(values)}f", *values) if values else b""
    except (ValueError, OverflowError, struct.error) as exc:
        raise ScnError(f"geometry source {semantic}: invalid float data: {exc}") from exc
    payload, compressed = _maybe_compress(raw, compress)
    return Obj("SCNGeometrySource", {
        "semantic": semantic,
        "vectorCount": len(values) // components_per_vector,
        "componentsPerVector": components_per_vector,
        "bytesPerComponent": 4,
        "usesFloatComponents": True,
        "dataOffset": 0,
        "dataStride": components_per_vector * 4,
        "data": payload,
        "scnCompressed": compressed,
    })


def make_geometry_element(indices: list[int], compress: bool = False) -> Obj:
    if len(indices) % 3 != 0:
        raise ScnError(f"triangle element index count {len(indices)} is not divisible by 3")
    try:
        raw = struct.pack(f"<{len(indices)}I", *indices) if indices else b""
    except (ValueError, OverflowError, struct.error) as exc:
        raise ScnError(f"geometry element: invalid index data: {exc}") from exc
    payload, compressed = _maybe_compress(raw, compress)
    return Obj("SCNGeometryElement", {
        "primitiveType": 0,  # SCNGeometryPrimitiveTypeTriangles
        "primitiveCount": len(indices) // 3,
        "bytesPerIndex": 4,
        "data": payload,
        "scnCompressed": compressed,
    })


def make_node(
    name: str = "",
    transform: list[float] | tuple[float, ...] = DEFAULT_IDENTITY_MATRIX,
    geometry: Obj | None = None,
    camera: Obj | None = None,
    light: Obj | None = None,
    children: list[Obj] | None = None,
) -> Obj:
    fields: dict[str, Any] = {
        "name": name,
        "transform": _pack_matrix4(transform),
        "hidden": False,
        "children": L("NSArray", children or []),
    }
    if geometry is not None:
        fields["geometry"] = geometry
    if camera is not None:
        fields["camera"] = camera
    if light is not None:
        fields["light"] = light
    return Obj("SCNNode", fields)


def make_scene(
    root_node: Obj,
    *,
    sdk: str = "",
    target_version: str = "",
    source_format: str = "dae",
    compressed: bool = False,
) -> Obj:
    meta_items: list[tuple[str, Any]] = [
        ("compiler", TOOL_NAME),
        ("compilerVersion", TOOL_VERSION),
        ("compressed", bool(compressed)),
        ("sourceFormat", source_format),
    ]
    if sdk:
        meta_items.append(("sdk", sdk))
    if target_version:
        meta_items.append(("targetVersion", target_version))
    return Obj("SCNScene", {
        "rootNode": root_node,
        "background": make_material_property("background", _color_dict([0.0, 0.0, 0.0, 1.0])),
        "lightingEnvironment": make_material_property("lightingEnvironment", _color_dict([1.0, 1.0, 1.0, 1.0])),
        "isPaused": False,
        "userInfo": D("NSDictionary", meta_items),
    })


def _find_child(el: ET.Element, name: str) -> ET.Element | None:
    for child in el:
        if _strip_ns(child.tag) == name:
            return child
    return None


def _find_children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _strip_ns(c.tag) == name]


def _parse_color_or_texture(
    parent: ET.Element | None,
    images: dict[str, str],
    samplers: dict[str, str],
    surfaces: dict[str, str],
) -> list[float] | str | None:
    if parent is None:
        return None
    col = _find_child(parent, "color")
    if col is not None:
        vals = _parse_floats(col.text, "effect color")
        if len(vals) >= 3:
            return (vals + [1.0])[:4]
    tex = _find_child(parent, "texture")
    if tex is not None:
        ref = tex.attrib.get("texture", "")
        if ref in samplers:
            surf = samplers[ref]
            if surf in surfaces:
                img_id = surfaces[surf]
                return images.get(img_id, img_id)
        return images.get(ref, ref)
    return None


def _parse_dae_images(root: ET.Element) -> dict[str, str]:
    images: dict[str, str] = {}
    lib = _find_child(root, "library_images")
    if lib is None:
        return images
    for img in _find_children(lib, "image"):
        img_id = img.attrib.get("id", "")
        init_from = _find_child(img, "init_from")
        if img_id and init_from is not None and init_from.text:
            images[img_id] = init_from.text.strip()
    return images


def _parse_dae_effects(root: ET.Element, images: dict[str, str]) -> dict[str, dict[str, Any]]:
    effects: dict[str, dict[str, Any]] = {}
    lib = _find_child(root, "library_effects")
    if lib is None:
        return effects
    for eff in _find_children(lib, "effect"):
        eff_id = eff.attrib.get("id", "")
        if not eff_id:
            continue
        profile = _find_child(eff, "profile_COMMON")
        if profile is None:
            continue
        surfaces: dict[str, str] = {}
        samplers: dict[str, str] = {}
        for np in _find_children(profile, "newparam"):
            sid = np.attrib.get("sid", "")
            surf = _find_child(np, "surface")
            if surf is not None:
                init_from = _find_child(surf, "init_from")
                if init_from is not None and init_from.text:
                    surfaces[sid] = init_from.text.strip()
            samp = _find_child(np, "sampler2D")
            if samp is not None:
                src = _find_child(samp, "source")
                if src is not None and src.text:
                    samplers[sid] = src.text.strip()
        tech = _find_child(profile, "technique")
        if tech is None:
            continue
        shader = None
        for candidate in ("phong", "blinn", "lambert", "constant"):
            shader = _find_child(tech, candidate)
            if shader is not None:
                break
        if shader is None:
            continue
        effects[eff_id] = {
            "diffuse": _parse_color_or_texture(_find_child(shader, "diffuse"), images, samplers, surfaces),
            "specular": _parse_color_or_texture(_find_child(shader, "specular"), images, samplers, surfaces),
            "emission": _parse_color_or_texture(_find_child(shader, "emission"), images, samplers, surfaces),
            "ambient": _parse_color_or_texture(_find_child(shader, "ambient"), images, samplers, surfaces),
        }
    return effects


def _parse_dae_materials(root: ET.Element, effects: dict[str, dict[str, Any]]) -> dict[str, Obj]:
    materials: dict[str, Obj] = {}
    lib = _find_child(root, "library_materials")
    if lib is None:
        return materials
    for mat in _find_children(lib, "material"):
        mat_id = mat.attrib.get("id", "")
        name = mat.attrib.get("name") or mat_id
        inst = _find_child(mat, "instance_effect")
        eff_id = inst.attrib.get("url", "").lstrip("#") if inst is not None else ""
        props = effects.get(eff_id, {})
        materials[mat_id] = make_material(
            name=name,
            diffuse=props.get("diffuse"),
            specular=props.get("specular"),
            emission=props.get("emission"),
            ambient=props.get("ambient"),
        )
    return materials


def _parse_dae_cameras(root: ET.Element) -> dict[str, Obj]:
    cameras: dict[str, Obj] = {}
    lib = _find_child(root, "library_cameras")
    if lib is None:
        return cameras
    for cam in _find_children(lib, "camera"):
        cam_id = cam.attrib.get("id", "")
        name = cam.attrib.get("name") or cam_id
        optics = _find_child(cam, "optics")
        tech = _find_child(optics, "technique_common") if optics is not None else None
        if tech is None:
            cameras[cam_id] = make_camera(name=name)
            continue
        persp = _find_child(tech, "perspective")
        ortho = _find_child(tech, "orthographic")
        if persp is not None:
            fov_el = _find_child(persp, "yfov")
            if fov_el is None:
                fov_el = _find_child(persp, "xfov")
            znear_el = _find_child(persp, "znear")
            zfar_el = _find_child(persp, "zfar")
            fov_vals = _parse_floats(fov_el.text, "camera fov") if fov_el is not None else []
            zn_vals = _parse_floats(znear_el.text, "camera znear") if znear_el is not None else []
            zf_vals = _parse_floats(zfar_el.text, "camera zfar") if zfar_el is not None else []
            fov = fov_vals[0] if fov_vals else 60.0
            znear = zn_vals[0] if zn_vals else 0.1
            zfar = zf_vals[0] if zf_vals else 100.0
            cameras[cam_id] = make_camera(name=name, uses_orthographic=False, fov_deg=fov, z_near=znear, z_far=zfar)
        elif ortho is not None:
            mag_el = _find_child(ortho, "ymag")
            if mag_el is None:
                mag_el = _find_child(ortho, "xmag")
            znear_el = _find_child(ortho, "znear")
            zfar_el = _find_child(ortho, "zfar")
            mag_vals = _parse_floats(mag_el.text, "camera ymag") if mag_el is not None else []
            zn_vals = _parse_floats(znear_el.text, "camera znear") if znear_el is not None else []
            zf_vals = _parse_floats(zfar_el.text, "camera zfar") if zfar_el is not None else []
            scale = mag_vals[0] if mag_vals else 1.0
            znear = zn_vals[0] if zn_vals else 0.1
            zfar = zf_vals[0] if zf_vals else 100.0
            cameras[cam_id] = make_camera(name=name, uses_orthographic=True, orthographic_scale=scale, z_near=znear, z_far=zfar)
        else:
            cameras[cam_id] = make_camera(name=name)
    return cameras


def _parse_dae_lights(root: ET.Element) -> dict[str, Obj]:
    lights: dict[str, Obj] = {}
    lib = _find_child(root, "library_lights")
    if lib is None:
        return lights
    for lt in _find_children(lib, "light"):
        lt_id = lt.attrib.get("id", "")
        name = lt.attrib.get("name") or lt_id
        tech = _find_child(lt, "technique_common")
        if tech is None:
            lights[lt_id] = make_light(name=name)
            continue
        found_type = "omni"
        color = [1.0, 1.0, 1.0, 1.0]
        outer_angle = 45.0
        for candidate in ("ambient", "directional", "point", "spot"):
            el = _find_child(tech, candidate)
            if el is not None:
                found_type = candidate
                col_el = _find_child(el, "color")
                if col_el is not None:
                    vals = _parse_floats(col_el.text, f"light {lt_id} color")
                    if len(vals) >= 3:
                        color = (vals + [1.0])[:4]
                if candidate == "spot":
                    falloff = _find_child(el, "falloff_angle")
                    if falloff is not None and falloff.text:
                        fvals = _parse_floats(falloff.text, f"light {lt_id} falloff_angle")
                        if fvals:
                            outer_angle = fvals[0]
                break
        lights[lt_id] = make_light(name=name, light_type=found_type, color=color, spot_outer_angle=outer_angle)
    return lights


def _parse_int_attr(el: ET.Element, attr: str, label: str, default: int | None = None) -> int:
    raw = el.attrib.get(attr)
    if raw is None:
        if default is not None:
            return default
        raise ScnError(f"{label}: missing required attribute {attr!r}")
    try:
        return int(raw)
    except ValueError as exc:
        raise ScnError(f"{label}: invalid integer attribute {attr}={raw!r}") from exc


def _parse_dae_mesh(geom_id: str, name: str, mesh: ET.Element, compress: bool) -> tuple[list[Obj], list[Obj], list[str]]:
    sources: dict[str, tuple[list[float], int]] = {}
    for src in _find_children(mesh, "source"):
        src_id = src.attrib.get("id", "")
        fa = _find_child(src, "float_array")
        if fa is None:
            continue
        vals = _parse_floats(fa.text, f"source {src_id}")
        declared_count = fa.attrib.get("count")
        if declared_count is not None:
            expected = _parse_int_attr(fa, "count", f"source {src_id} float_array")
            if expected != len(vals):
                raise ScnError(
                    f"geometry {geom_id} source {src_id}: declared count {expected} != parsed {len(vals)}"
                )
        stride = 3
        tech = _find_child(src, "technique_common")
        acc = _find_child(tech, "accessor") if tech is not None else None
        if acc is not None and "stride" in acc.attrib:
            stride = _parse_int_attr(acc, "stride", f"source {src_id} accessor")
        if stride <= 0 or len(vals) % stride != 0:
            raise ScnError(f"geometry {geom_id} source {src_id}: invalid stride {stride}")
        sources[src_id] = (vals, stride)

    vertices_inputs: dict[str, dict[str, str]] = {}
    verts = _find_child(mesh, "vertices")
    if verts is not None:
        v_id = verts.attrib.get("id", "")
        v_map: dict[str, str] = {}
        for inp in _find_children(verts, "input"):
            sem = inp.attrib.get("semantic", "")
            src_ref = inp.attrib.get("source", "").lstrip("#")
            if sem in ("POSITION", "NORMAL", "TEXCOORD") and src_ref:
                v_map.setdefault(sem, src_ref)
        if v_id and "POSITION" in v_map:
            vertices_inputs[v_id] = v_map

    # Reject unsupported primitive types explicitly instead of emitting empty geometry
    unsupported_prims = {"trifans", "lines", "linestrips"}
    for child in mesh:
        child_tag = _strip_ns(child.tag)
        if child_tag in unsupported_prims:
            raise ScnError(f"geometry {geom_id}: unsupported primitive type <{child_tag}>")

    scn_sources: list[Obj] = []
    scn_elements: list[Obj] = []
    material_refs: list[str] = []

    prim_tags = ("triangles", "polylist", "polygons", "tristrips")
    prim_nodes = [c for c in mesh if _strip_ns(c.tag) in prim_tags]
    pos_vals: list[float] = []
    norm_vals: list[float] = []
    uv_vals: list[float] = []
    has_normals_any = False
    has_uvs_any = False

    for prim in prim_nodes:
        tag = _strip_ns(prim.tag)
        if tag == "polygons" and _find_children(prim, "ph"):
            raise ScnError(f"geometry {geom_id}: unsupported <polygons> with holes (<ph>)")
        mat_sym = prim.attrib.get("material", "")
        inputs = _find_children(prim, "input")
        if not inputs:
            continue
        stride = max(_parse_int_attr(i, "offset", f"geometry {geom_id} {tag} input", default=0) for i in inputs) + 1
        by_sem: dict[str, tuple[int, str]] = {}
        vert_fallbacks: dict[str, tuple[int, str]] = {}
        for inp in inputs:
            sem = inp.attrib.get("semantic", "")
            off = _parse_int_attr(inp, "offset", f"geometry {geom_id} {tag} input", default=0)
            if off < 0:
                raise ScnError(f"geometry {geom_id} {tag}: negative input offset {off}")
            src = inp.attrib.get("source", "").lstrip("#")
            if sem == "VERTEX" and src in vertices_inputs:
                v_map = vertices_inputs[src]
                by_sem["VERTEX"] = (off, v_map["POSITION"])
                if "NORMAL" in v_map:
                    vert_fallbacks.setdefault("NORMAL", (off, v_map["NORMAL"]))
                if "TEXCOORD" in v_map:
                    vert_fallbacks.setdefault("TEXCOORD", (off, v_map["TEXCOORD"]))
            elif sem in ("NORMAL", "TEXCOORD"):
                by_sem.setdefault(sem, (off, src))
        for sem, info in vert_fallbacks.items():
            by_sem.setdefault(sem, info)

        p_elements = _find_children(prim, "p")
        if not p_elements:
            continue

        pos_info = by_sem.get("VERTEX")
        norm_info = by_sem.get("NORMAL")
        uv_info = by_sem.get("TEXCOORD")
        if pos_info is None or pos_info[1] not in sources:
            raise ScnError(f"geometry {geom_id}: missing POSITION source")

        pos_arr, pos_stride = sources[pos_info[1]]
        if pos_stride < 3:
            raise ScnError(f"geometry {geom_id}: POSITION stride must be >= 3, got {pos_stride}")
        norm_arr, norm_stride = ([], 3)
        if norm_info is not None:
            if norm_info[1] not in sources:
                raise ScnError(f"geometry {geom_id}: missing NORMAL source {norm_info[1]!r}")
            norm_arr, norm_stride = sources[norm_info[1]]
            if norm_stride < 3:
                raise ScnError(f"geometry {geom_id}: NORMAL stride must be >= 3, got {norm_stride}")
            has_normals_any = True
        uv_arr, uv_stride = ([], 2)
        if uv_info is not None:
            if uv_info[1] not in sources:
                raise ScnError(f"geometry {geom_id}: missing TEXCOORD source {uv_info[1]!r}")
            uv_arr, uv_stride = sources[uv_info[1]]
            if uv_stride < 2:
                raise ScnError(f"geometry {geom_id}: TEXCOORD stride must be >= 2, got {uv_stride}")
            has_uvs_any = True

        # Ensure uniform attributes across multiple primitives in the same mesh
        if pos_vals and ((norm_info is not None) != (len(norm_vals) > 0)):
            raise ScnError(f"geometry {geom_id}: inconsistent NORMAL presence across primitives")
        if pos_vals and ((uv_info is not None) != (len(uv_vals) > 0)):
            raise ScnError(f"geometry {geom_id}: inconsistent TEXCOORD presence across primitives")

        def _append_tuples(raw_p: list[int], local_tris: list[int]) -> list[int]:
            if len(raw_p) % stride != 0:
                raise ScnError(f"geometry {geom_id} {tag}: index count {len(raw_p)} not divisible by stride {stride}")
            tcount = len(raw_p) // stride
            base_v = len(pos_vals) // 3
            for idx_i in range(tcount):
                pi = raw_p[idx_i * stride + pos_info[0]]
                if pi < 0 or (pi + 1) * pos_stride > len(pos_arr):
                    raise ScnError(f"geometry {geom_id}: position index {pi} out of range")
                pos_vals.extend(pos_arr[pi * pos_stride : pi * pos_stride + 3])
                if norm_info is not None:
                    ni = raw_p[idx_i * stride + norm_info[0]]
                    if ni < 0 or (ni + 1) * norm_stride > len(norm_arr):
                        raise ScnError(f"geometry {geom_id}: normal index {ni} out of range")
                    norm_vals.extend(norm_arr[ni * norm_stride : ni * norm_stride + 3])
                if uv_info is not None:
                    ti = raw_p[idx_i * stride + uv_info[0]]
                    if ti < 0 or (ti + 1) * uv_stride > len(uv_arr):
                        raise ScnError(f"geometry {geom_id}: texcoord index {ti} out of range")
                    uv_vals.extend(uv_arr[ti * uv_stride : ti * uv_stride + 2])
            return [base_v + ti for ti in local_tris]

        elem_indices: list[int] = []
        if tag == "polylist":
            raw_p = _parse_ints(p_elements[0].text, f"geometry {geom_id} polylist <p>")
            if len(raw_p) % stride != 0:
                raise ScnError(f"geometry {geom_id} polylist: index count {len(raw_p)} not divisible by stride {stride}")
            tuple_count = len(raw_p) // stride
            vc_el = _find_child(prim, "vcount")
            if vc_el is None:
                raise ScnError(f"geometry {geom_id}: polylist missing <vcount>")
            vcounts = _parse_ints(vc_el.text, f"geometry {geom_id} <vcount>")
            if sum(vcounts) != tuple_count:
                raise ScnError(f"geometry {geom_id}: sum(vcount)={sum(vcounts)} != tuple count {tuple_count}")
            tri_indices: list[int] = []
            cursor = 0
            for vc in vcounts:
                if vc < 3:
                    raise ScnError(f"geometry {geom_id}: polygon with {vc} vertices (< 3)")
                for k in range(1, vc - 1):
                    tri_indices.extend([cursor, cursor + k, cursor + k + 1])
                cursor += vc
            elem_indices.extend(_append_tuples(raw_p, tri_indices))
        elif tag == "polygons":
            for p_el in p_elements:
                raw_p = _parse_ints(p_el.text, f"geometry {geom_id} polygons <p>")
                if len(raw_p) % stride != 0:
                    raise ScnError(f"geometry {geom_id} polygons: index count {len(raw_p)} not divisible by stride {stride}")
                vc = len(raw_p) // stride
                if vc < 3:
                    raise ScnError(f"geometry {geom_id}: polygon with {vc} vertices (< 3)")
                tri_indices = []
                for k in range(1, vc - 1):
                    tri_indices.extend([0, k, k + 1])
                elem_indices.extend(_append_tuples(raw_p, tri_indices))
        elif tag == "tristrips":
            for p_el in p_elements:
                raw_p = _parse_ints(p_el.text, f"geometry {geom_id} tristrips <p>")
                if len(raw_p) % stride != 0:
                    raise ScnError(f"geometry {geom_id} tristrips: index count {len(raw_p)} not divisible by stride {stride}")
                vc = len(raw_p) // stride
                if vc < 3:
                    raise ScnError(f"geometry {geom_id}: tristrip with {vc} vertices (< 3)")
                tri_indices = []
                for k in range(vc - 2):
                    if k % 2 == 0:
                        tri_indices.extend([k, k + 1, k + 2])
                    else:
                        tri_indices.extend([k + 1, k, k + 2])
                elem_indices.extend(_append_tuples(raw_p, tri_indices))
        else:  # triangles
            for p_el in p_elements:
                raw_p = _parse_ints(p_el.text, f"geometry {geom_id} triangles <p>")
                if len(raw_p) % stride != 0:
                    raise ScnError(f"geometry {geom_id} triangles: index count {len(raw_p)} not divisible by stride {stride}")
                vc = len(raw_p) // stride
                if vc % 3 != 0:
                    raise ScnError(f"geometry {geom_id}: triangles vertex count {vc} not divisible by 3")
                elem_indices.extend(_append_tuples(raw_p, list(range(vc))))

        if elem_indices:
            scn_elements.append(make_geometry_element(elem_indices, compress=compress))
            material_refs.append(mat_sym)

    vertex_count = len(pos_vals) // 3
    if has_normals_any and len(norm_vals) // 3 != vertex_count:
        raise ScnError(
            f"geometry {geom_id}: normal count {len(norm_vals) // 3} != vertex count {vertex_count}"
        )
    if has_uvs_any and len(uv_vals) // 2 != vertex_count:
        raise ScnError(
            f"geometry {geom_id}: texcoord count {len(uv_vals) // 2} != vertex count {vertex_count}"
        )

    if pos_vals:
        scn_sources.append(make_geometry_source("SCNGeometrySourceSemanticVertex", pos_vals, 3, compress=compress))
    if norm_vals:
        scn_sources.append(make_geometry_source("SCNGeometrySourceSemanticNormal", norm_vals, 3, compress=compress))
    if uv_vals:
        scn_sources.append(make_geometry_source("SCNGeometrySourceSemanticTexcoord", uv_vals, 2, compress=compress))

    return scn_sources, scn_elements, material_refs


def _parse_dae_geometries(root: ET.Element, compress: bool) -> dict[str, tuple[str, list[Obj], list[Obj], list[str]]]:
    geoms: dict[str, tuple[str, list[Obj], list[Obj], list[str]]] = {}
    lib = _find_child(root, "library_geometries")
    if lib is None:
        return geoms
    for geom in _find_children(lib, "geometry"):
        geom_id = geom.attrib.get("id", "")
        name = geom.attrib.get("name") or geom_id
        mesh = _find_child(geom, "mesh")
        if mesh is None:
            continue
        sources, elements, mat_refs = _parse_dae_mesh(geom_id, name, mesh, compress=compress)
        geoms[geom_id] = (name, sources, elements, mat_refs)
    return geoms


def _parse_node_transform(node_el: ET.Element) -> list[float]:
    m = list(DEFAULT_IDENTITY_MATRIX)
    for child in node_el:
        tag = _strip_ns(child.tag)
        if tag == "matrix":
            vals = _parse_floats(child.text, "node matrix")
            if len(vals) != 16:
                raise ScnError(f"node {node_el.attrib.get('id', '')}: <matrix> must have 16 floats")
            m = _mat4_mul(m, vals)
        elif tag == "translate":
            vals = _parse_floats(child.text, "node translate")
            if len(vals) != 3:
                raise ScnError(f"node {node_el.attrib.get('id', '')}: <translate> must have 3 floats")
            m = _mat4_mul(m, _mat4_translate(*vals))
        elif tag == "rotate":
            vals = _parse_floats(child.text, "node rotate")
            if len(vals) != 4:
                raise ScnError(f"node {node_el.attrib.get('id', '')}: <rotate> must have 4 floats")
            m = _mat4_mul(m, _mat4_rotate(*vals))
        elif tag == "scale":
            vals = _parse_floats(child.text, "node scale")
            if len(vals) != 3:
                raise ScnError(f"node {node_el.attrib.get('id', '')}: <scale> must have 3 floats")
            m = _mat4_mul(m, _mat4_scale(*vals))
    return m


def _instantiate_geometry(
    inst_g: ET.Element,
    geoms: dict[str, tuple[str, list[Obj], list[Obj], list[str]]],
    materials: dict[str, Obj],
    node_name: str,
    default_material: list[Obj] | None = None,
) -> Obj:
    g_id = inst_g.attrib.get("url", "").lstrip("#")
    if g_id not in geoms:
        raise ScnError(f"node {node_name!r}: unresolved geometry reference #{g_id}")
    g_name, sources, elements, mat_refs = geoms[g_id]
    bindings: dict[str, Obj] = {}
    bm = _find_child(inst_g, "bind_material")
    tc = _find_child(bm, "technique_common") if bm is not None else None
    if tc is not None:
        for im in _find_children(tc, "instance_material"):
            sym = im.attrib.get("symbol", "")
            tgt = im.attrib.get("target", "").lstrip("#")
            if sym and tgt in materials:
                bindings[sym] = materials[tgt]
    if bindings:
        if default_material is None:
            default_material = []
        bound_mats: list[Obj] = []
        for idx, r in enumerate(mat_refs):
            if r and r in bindings:
                bound_mats.append(bindings[r])
            elif r:
                raise ScnError(f"node {node_name!r}: unresolved material symbol {r!r} for element {idx}")
            else:
                if not default_material:
                    default_material.append(make_material(name="default"))
                bound_mats.append(default_material[0])
    else:
        bound_mats = []
    return Obj("SCNGeometry", {
        "name": g_name,
        "sources": L("NSArray", sources),
        "elements": L("NSArray", elements),
        "materials": L("NSArray", bound_mats),
    })


def _build_node(
    node_el: ET.Element,
    geoms: dict[str, tuple[str, list[Obj], list[Obj], list[str]]],
    materials: dict[str, Obj],
    cameras: dict[str, Obj],
    lights: dict[str, Obj],
    depth: int = 0,
    default_material: list[Obj] | None = None,
) -> Obj:
    if depth > MAX_NODE_DEPTH:
        raise ScnError(f"node nesting exceeds maximum depth ({MAX_NODE_DEPTH})")
    if default_material is None:
        default_material = []
    name = node_el.attrib.get("name") or node_el.attrib.get("id", "")
    transform = _parse_node_transform(node_el)

    inst_geoms = _find_children(node_el, "instance_geometry")
    geom_obj: Obj | None = None
    extra_children: list[Obj] = []
    if len(inst_geoms) == 1:
        geom_obj = _instantiate_geometry(inst_geoms[0], geoms, materials, name, default_material=default_material)
    elif len(inst_geoms) > 1:
        geom_obj = _instantiate_geometry(inst_geoms[0], geoms, materials, name, default_material=default_material)
        for idx, ig in enumerate(inst_geoms[1:], start=1):
            g = _instantiate_geometry(ig, geoms, materials, name, default_material=default_material)
            extra_children.append(make_node(name=f"{name}_geom{idx}", geometry=g))

    cam_obj: Obj | None = None
    inst_c = _find_child(node_el, "instance_camera")
    if inst_c is not None:
        c_id = inst_c.attrib.get("url", "").lstrip("#")
        cam_obj = cameras.get(c_id)

    light_obj: Obj | None = None
    inst_l = _find_child(node_el, "instance_light")
    if inst_l is not None:
        l_id = inst_l.attrib.get("url", "").lstrip("#")
        light_obj = lights.get(l_id)

    children = extra_children + [
        _build_node(c, geoms, materials, cameras, lights, depth=depth + 1, default_material=default_material)
        for c in _find_children(node_el, "node")
    ]
    return make_node(
        name=name,
        transform=transform,
        geometry=geom_obj,
        camera=cam_obj,
        light=light_obj,
        children=children,
    )


def compile_dae(
    data: bytes,
    source_name: str = "<input.dae>",
    *,
    sdk: str = "",
    target_version: str = "",
    compress: bool = False,
) -> bytes:
    """Compile a COLLADA .dae XML document into an NSKeyedArchiver binary plist .scn."""
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError, UnicodeError, RecursionError) as exc:
        raise ScnError(f"{source_name}: malformed COLLADA XML: {exc}") from exc
    if _strip_ns(root.tag) != "COLLADA":
        raise ScnError(f"{source_name}: expected <COLLADA> root element, got <{_strip_ns(root.tag)}>")

    try:
        images = _parse_dae_images(root)
        effects = _parse_dae_effects(root, images)
        materials = _parse_dae_materials(root, effects)
        cameras = _parse_dae_cameras(root)
        lights = _parse_dae_lights(root)
        geoms = _parse_dae_geometries(root, compress=compress)

        scene_nodes: list[Obj] = []
        lib_vs = _find_child(root, "library_visual_scenes")
        vs_map: dict[str, ET.Element] = {}
        if lib_vs is not None:
            for vs in _find_children(lib_vs, "visual_scene"):
                vs_map[vs.attrib.get("id", "")] = vs

        scene_el = _find_child(root, "scene")
        active_vs: ET.Element | None = None
        if scene_el is not None:
            ivs = _find_child(scene_el, "instance_visual_scene")
            if ivs is not None:
                active_vs = vs_map.get(ivs.attrib.get("url", "").lstrip("#"))
        if active_vs is None and vs_map:
            active_vs = vs_map[sorted(vs_map)[0]]

        if active_vs is not None:
            default_material: list[Obj] = []
            for n in _find_children(active_vs, "node"):
                scene_nodes.append(
                    _build_node(
                        n, geoms, materials, cameras, lights, depth=0, default_material=default_material
                    )
                )

        root_node = make_node(name="rootNode", children=scene_nodes)
        scene = make_scene(
            root_node,
            sdk=sdk,
            target_version=target_version,
            source_format="dae",
            compressed=compress,
        )
        return archive_nskeyed(scene)
    except ScnError:
        raise
    except (ValueError, ZeroDivisionError, OverflowError, IndexError, RecursionError, UnicodeError, struct.error) as exc:
        raise ScnError(f"{source_name}: malformed COLLADA content: {exc}") from exc


def compile_scn_file(
    data: bytes,
    source_name: str = "<input.scn>",
    *,
    compress: bool = False,
) -> bytes:
    """Validate and deterministically re-serialise an existing .scn NSKeyedArchiver plist.

    Does not blindly mutate raw bytes blobs (e.g. embedded PNGs) when ``--compress``
    is passed; only geometry buffers with explicit ``scnCompressed`` metadata are
    compressed during ``.dae`` compilation.
    """
    _ = compress
    doc = validate_nskeyed_archive(data, source=source_name)
    try:
        return plistlib.dumps(doc, fmt=plistlib.FMT_BINARY, sort_keys=True)
    except (TypeError, ValueError, OverflowError, plistlib.InvalidFileException) as exc:
        raise ScnError(f"{source_name}: cannot serialise archive: {exc}") from exc


def convert_file(
    in_path: Path,
    out_path: Path,
    *,
    fmt: str = "c3d",
    sdk: str = "",
    target_version: str = "",
    compress: bool = False,
) -> dict[str, Any]:
    """Convert a single .dae or .scn file into a compiled .scn archive."""
    if fmt not in SUPPORTED_FORMATS:
        raise ScnError(f"unsupported output format {fmt!r} (expected one of {SUPPORTED_FORMATS})")
    data = _read_regular_file(in_path)
    ext = in_path.suffix.lower()
    if ext == ".dae":
        compiled = compile_dae(
            data,
            source_name=str(in_path),
            sdk=sdk,
            target_version=target_version,
            compress=compress,
        )
        kind = "dae"
    elif ext == ".scn":
        compiled = compile_scn_file(data, source_name=str(in_path), compress=compress)
        kind = "scn"
    else:
        raise ScnError(f"unsupported input extension {ext!r} for {in_path}")
    _safe_write_bytes(out_path, compiled)
    return {
        "source": in_path.name,
        "output": out_path.name,
        "kind": kind,
        "format": fmt,
        "size": len(compiled),
        "sha256": hashlib.sha256(compiled).hexdigest(),
    }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compile_scnassets(
    in_dir: Path,
    out_dir: Path,
    *,
    sdk: str = "",
    target_version: str = "",
    compress: bool = False,
) -> dict[str, Any]:
    """Compile a .scnassets directory deterministically, emitting SCNIndex.plist."""
    try:
        in_st = os.lstat(in_dir)
    except OSError as exc:
        raise ScnError(f"scnassets directory does not exist: {in_dir}") from exc
    if stat.S_ISLNK(in_st.st_mode):
        raise ScnError(f"refusing symlink scnassets directory: {in_dir}")
    if not stat.S_ISDIR(in_st.st_mode):
        raise ScnError(f"scnassets path is not a directory: {in_dir}")

    in_real = os.path.realpath(in_dir)
    out_real = os.path.realpath(out_dir)
    if in_real == out_real or out_real.startswith(in_real + os.sep):
        raise ScnError(f"output directory must not be or lie inside input directory: {out_dir}")

    _safe_mkdir(out_dir)

    def _on_walk_error(exc: OSError) -> None:
        raise ScnError(f"cannot read scnassets directory: {exc}") from exc

    rel_files: list[Path] = []
    for root, dirs, files in os.walk(in_dir, followlinks=False, onerror=_on_walk_error):
        root_p = Path(root)
        # Reject symlinked subdirectories outright
        kept_dirs: list[str] = []
        for d in sorted(dirs):
            if d.startswith("."):
                continue
            dp = root_p / d
            if os.path.islink(dp):
                raise ScnError(f"refusing symlink directory inside scnassets: {dp}")
            if not os.path.realpath(dp).startswith(in_real + os.sep):
                raise ScnError(f"directory escapes scnassets root: {dp}")
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for fname in sorted(files):
            if fname.startswith("."):
                continue
            fp = root_p / fname
            st = os.lstat(fp)
            if stat.S_ISLNK(st.st_mode):
                raise ScnError(f"refusing symlink file inside scnassets: {fp}")
            if not stat.S_ISREG(st.st_mode):
                raise ScnError(f"refusing non-regular file inside scnassets: {fp}")
            if not os.path.realpath(fp).startswith(in_real + os.sep):
                raise ScnError(f"file escapes scnassets root: {fp}")
            rel_files.append(fp.relative_to(in_dir))

    # Reject collisions (e.g. hero.dae and hero.scn) and reserved SCNIndex.plist
    claimed_outputs: dict[str, str] = {}
    for rel in sorted(rel_files, key=lambda p: p.as_posix()):
        rel_posix = rel.as_posix()
        if rel_posix == "SCNIndex.plist":
            raise ScnError("source .scnassets cannot contain reserved filename SCNIndex.plist")
        dest_rel = rel.with_suffix(".scn") if rel.suffix.lower() == ".dae" else rel
        dest_posix = dest_rel.as_posix()
        if dest_posix in claimed_outputs:
            raise ScnError(
                f"output filename collision for {dest_posix!r}: "
                f"{claimed_outputs[dest_posix]!r} and {rel_posix!r}"
            )
        claimed_outputs[dest_posix] = rel_posix

    scenes: list[dict[str, Any]] = []
    textures: list[dict[str, Any]] = []
    usd_sidecars: list[dict[str, Any]] = []
    metal_sidecars: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []

    for rel in sorted(rel_files, key=lambda p: p.as_posix()):
        src = in_dir / rel
        ext = rel.suffix.lower()
        raw = _read_regular_file(src)
        if ext == ".dae":
            dest_rel = rel.with_suffix(".scn")
            compiled = compile_dae(
                raw,
                source_name=str(src),
                sdk=sdk,
                target_version=target_version,
                compress=compress,
            )
            _safe_write_bytes(out_dir / dest_rel, compiled, base_dir=out_dir)
            scenes.append({
                "path": dest_rel.as_posix(),
                "source": rel.as_posix(),
                "kind": "dae->scn",
                "sha256": _sha256_bytes(compiled),
                "size": len(compiled),
            })
        elif ext == ".scn":
            compiled = compile_scn_file(raw, source_name=str(src), compress=compress)
            _safe_write_bytes(out_dir / rel, compiled, base_dir=out_dir)
            scenes.append({
                "path": rel.as_posix(),
                "source": rel.as_posix(),
                "kind": "scn",
                "sha256": _sha256_bytes(compiled),
                "size": len(compiled),
            })
        else:
            _safe_write_bytes(out_dir / rel, raw, base_dir=out_dir)
            entry = {
                "path": rel.as_posix(),
                "sha256": _sha256_bytes(raw),
                "size": len(raw),
            }
            if ext in TEXTURE_EXTS:
                textures.append(entry)
            elif ext in USD_EXTS:
                usd_sidecars.append(entry)
            elif ext in METAL_EXTS:
                metal_sidecars.append(entry)
            else:
                resources.append(entry)

    index: dict[str, Any] = {
        "compiler": TOOL_NAME,
        "compilerVersion": TOOL_VERSION,
        "compressed": bool(compress),
        "metalSidecars": metal_sidecars,
        "resources": resources,
        "scenes": scenes,
        "sdk": sdk,
        "targetVersion": target_version,
        "textures": textures,
        "usdSidecars": usd_sidecars,
    }
    index_bytes = plistlib.dumps(index, fmt=plistlib.FMT_BINARY, sort_keys=True)
    _safe_write_bytes(out_dir / "SCNIndex.plist", index_bytes, base_dir=out_dir)
    return index


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scntool",
        description="Deterministic Linux SceneKit compiler for iNIX.",
    )
    p.add_argument("input", nargs="?", help="Input .scnassets directory (when not using --convert)")
    p.add_argument("--convert", dest="convert", help="Input .dae or .scn file to convert")
    p.add_argument("--format", dest="fmt", default="c3d", help="Output format (c3d or scn)")
    p.add_argument("--output", "-o", dest="output", help="Output .scn file or .scnassets directory")
    p.add_argument("--sdk", default="", help="Target SDK identifier")
    p.add_argument("--target-version", dest="target_version", default="", help="Deployment target version")
    p.add_argument(
        "--resources-folder-path",
        dest="resources_folder_path",
        help="Bundle Resources folder path (places compiled .scnassets inside)",
    )
    p.add_argument("--compress", action="store_true", help="Compress large geometry buffers with zlib")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.convert:
            if not args.output:
                raise ScnError("--convert requires --output <path>")
            convert_file(
                Path(args.convert),
                Path(args.output),
                fmt=args.fmt,
                sdk=args.sdk,
                target_version=args.target_version,
                compress=args.compress,
            )
            return 0
        if args.input:
            in_dir = Path(args.input)
            if args.output:
                out_dir = Path(args.output)
            elif args.resources_folder_path:
                res_dir = Path(args.resources_folder_path)
                base_name = in_dir.resolve().name
                if not base_name or base_name in (".", "..") or "/" in base_name or "\\" in base_name:
                    raise ScnError(f"invalid scnassets input directory name: {args.input!r}")
                out_dir = res_dir / base_name
                try:
                    out_dir.resolve().relative_to(res_dir.resolve())
                except ValueError as exc:
                    raise ScnError(f"output path escapes --resources-folder-path: {out_dir}") from exc
            else:
                raise ScnError("directory compilation requires --output or --resources-folder-path")
            compile_scnassets(
                in_dir,
                out_dir,
                sdk=args.sdk,
                target_version=args.target_version,
                compress=args.compress,
            )
            return 0
        parser.error("provide either --convert <file> or a .scnassets directory path")
    except (ScnError, OSError, TypeError, ValueError, RecursionError, UnicodeError, struct.error) as exc:
        print(f"scntool: error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
