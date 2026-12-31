#!/usr/bin/env python3
"""SwiftUI preview discovery and snapshot rendering.

The helper deliberately keeps the discovery step independent from Xcode.  On a
macOS host ``--renderer`` can point at the project's Xcode/simulator renderer.
When that renderer is not available, the built-in fallback writes a placeholder
PNG so CI and Linux development can exercise discovery and manifest generation
without claiming to render real SwiftUI pixels.
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence


PLATFORMS = {"ios", "tvos", "watchos", "visionos", "macos", "maccatalyst"}
PREVIEW_RE = re.compile(r"#Preview\b")
PREVIEW_TITLE_RE = re.compile(r"\s*\(\s*([\"'])(.*?)\1")
PROVIDER_RE = re.compile(
    r"\b(?:struct|class|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?:[^\s{,][^\n{,]*,(?:[^\n{,]*,)*\s*)?PreviewProvider\b",
)
SWIFT_EXTENSIONS = {".swift", ".m", ".mm"}
SCHEME_RE = re.compile(r"^[A-Za-z0-9._+\- /()]+$")
MAX_PNG_DIMENSION = 16384
MAX_PNG_RAW_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True)
class PreviewTarget:
    file: str
    line: int
    kind: str
    symbol: str
    title: str


def validate_scheme(value: str) -> str:
    if value and not SCHEME_RE.fullmatch(value):
        raise ValueError("scheme contains invalid characters")
    return value


def _reject_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        raise ValueError(f"{label} must not be a symlink: {path}")


def _atomic_write_bytes(path: Path, data: bytes, label: str = "output") -> None:
    _reject_symlink(path, label)
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd, tmp_name = tempfile.mkstemp(prefix=".inix-tmp-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        os.close(fd)
        tmp_path.unlink()
        out_fd = os.open(tmp_name, flags, 0o644)
        try:
            with os.fdopen(out_fd, "wb") as fh:
                fh.write(data)
        except Exception:
            raise
        _reject_symlink(path, label)
        os.replace(tmp_name, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


_REGEX_PREFIX_CHARS = set("([{,;:=&|^~+-*%<>")
_REGEX_PREFIX_KEYWORDS = frozenset({
    "return", "throw", "case", "where", "in", "try", "await",
    "let", "var", "if", "while", "guard", "for", "switch", "else", "do",
})


def _is_word_before(text: str, idx: int, word: str) -> bool:
    """Return True if ``word`` ends immediately before ``idx`` as a standalone identifier."""
    start = idx - len(word)
    if start < 0 or text[start:idx] != word:
        return False
    return start == 0 or not (text[start - 1].isalnum() or text[start - 1] == "_")


def _can_start_regex(text: str, slash_idx: int) -> bool:
    """Return True if a bare '/' at slash_idx can start a Swift SE-0354 regex literal.

    Allows bare regex after:
    - start of file or prefix/operator/delimiter chars in ``_REGEX_PREFIX_CHARS``
    - ``try?`` and ``try!``
    - ternary ``?`` (preceded by whitespace) and nil-coalescing ``??``
    - prefix ``!`` (not preceded by a value-ending character)
    - prefix keywords in ``_REGEX_PREFIX_KEYWORDS``

    Keeps postfix ``w! / 2`` and ``x? / 2`` as division.
    """
    j = slash_idx - 1
    while j >= 0 and text[j] in (" ", "\t", "\r", "\n"):
        j -= 1
    if j < 0:
        return True
    ch = text[j]
    if ch in _REGEX_PREFIX_CHARS:
        return True
    if ch == "?":
        if j == 0:
            return False
        prev = text[j - 1]
        if prev in (" ", "\t", "\r", "\n", "?"):
            return True
        return _is_word_before(text, j, "try")
    if ch == "!":
        if j == 0:
            return True
        prev = text[j - 1]
        if _is_word_before(text, j, "try"):
            return True
        return prev in (" ", "\t", "\r", "\n", "?", "!", "/") or prev in _REGEX_PREFIX_CHARS
    if ch.isalnum() or ch == "_":
        k = j
        while k >= 0 and (text[k].isalnum() or text[k] == "_"):
            k -= 1
        return text[k + 1:j + 1] in _REGEX_PREFIX_KEYWORDS
    return False


def _scan_bare_regex_end(text: str, start: int) -> tuple[int | None, int]:
    """Return ``(end_index, fail_eol)`` for a bare Swift SE-0354 regex literal.

    If a closing ``/`` is found on the same line, returns ``(i + 1, -1)``.
    If rejected immediately in O(1) (comment, whitespace after opening ``/``, or newline),
    returns ``(None, -1)``.
    If scanning forward fails without a valid closing ``/``, returns ``(None, i)`` so the
    caller can suppress further bare-regex lookaheads through ``i`` and stay O(N).
    """
    n = len(text)
    i = start + 1
    if i >= n or text[i] in ("/", "*", "\n", "\r", " ", "\t"):
        return None, -1
    in_class = False
    while i < n:
        ch = text[i]
        if ch in ("\n", "\r"):
            return None, i
        if ch == "\\" and i + 1 < n and text[i + 1] not in ("\n", "\r"):
            i += 2
            continue
        if ch == "[":
            in_class = True
            i += 1
            continue
        if ch == "]" and in_class:
            in_class = False
            i += 1
            continue
        if ch == "/" and not in_class:
            # SE-0354: bare regex literals cannot end with space or tab before closing '/'
            if i == start + 1 or text[i - 1] in (" ", "\t"):
                return None, i
            return i + 1, -1
        i += 1
    return None, i


def _strip_swift_comments_and_strings(text: str) -> str:
    """Replace Swift comments, string literals, and regex literals with spaces in O(N) time.

    Preserves newlines so byte/char offsets map 1:1 to line numbers in the original source.
    Handles:
    - ``//`` line comments and nested ``/* ... */`` block comments
    - normal ``"..."`` and multiline ``\"\"\"...\"\"\"`` string literals
    - raw/extended string literals ``#*"..."#*`` and ``#*\"\"\"...\"\"\"#*``
    - nested ``\\(...)`` string interpolations (including matching ``#`` count)
    - extended regex literals ``#/.../#`` and simple bare regex literals ``/.../``
    """

    out: list[str] = []
    # Stack frames: ("string", hashes, multiline) or ("paren", depth)
    stack: list[tuple[str, int, bool] | tuple[str, int]] = []
    i = 0
    n = len(text)
    no_bare_regex_before = 0

    while i < n:
        ch = text[i]
        if stack and stack[-1][0] == "string":
            _, hashes, multiline = stack[-1]  # type: ignore[misc]
            # Escape sequence or string interpolation: \ followed by `hashes` '#' chars
            if ch == "\\":
                if i + 1 + hashes < n and text[i + 1:i + 1 + hashes] == "#" * hashes:
                    after = text[i + 1 + hashes]
                    if after == "(":
                        out.extend(" " * (2 + hashes))
                        stack.append(("paren", 0))
                        i += 2 + hashes
                        continue
                    out.extend(" " * (1 + hashes))
                    if after == "\n":
                        out.append("\n")
                    else:
                        out.append(" ")
                    i += 2 + hashes
                    continue
                out.append(" ")
                i += 1
                continue
            # Closing delimiter
            if multiline:
                if (
                    ch == '"'
                    and text[i:i + 3] == '"""'
                    and text[i + 3:i + 3 + hashes] == "#" * hashes
                ):
                    out.extend(" " * (3 + hashes))
                    stack.pop()
                    i += 3 + hashes
                    continue
            else:
                if ch == '"' and text[i + 1:i + 1 + hashes] == "#" * hashes:
                    out.extend(" " * (1 + hashes))
                    stack.pop()
                    i += 1 + hashes
                    continue
            if ch == "\n":
                out.append("\n")
                if not multiline:
                    # Recover from unterminated single-line string so later code stays visible.
                    stack.pop()
                i += 1
                continue
            out.append(" ")
            i += 1
            continue

        # Code mode (top-level or inside string interpolation parens)
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            out.append(" ")
            out.append(" ")
            i += 2
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            block_depth = 1
            out.append(" ")
            out.append(" ")
            i += 2
            while i < n and block_depth > 0:
                c = text[i]
                c2 = text[i + 1] if i + 1 < n else ""
                if c == "/" and c2 == "*":
                    block_depth += 1
                    out.append(" ")
                    out.append(" ")
                    i += 2
                elif c == "*" and c2 == "/":
                    block_depth -= 1
                    out.append(" ")
                    out.append(" ")
                    i += 2
                elif c == "\n":
                    out.append("\n")
                    i += 1
                else:
                    out.append(" ")
                    i += 1
            continue
        if ch == "#":
            h = 0
            while i + h < n and text[i + h] == "#":
                h += 1
            if i + h < n and text[i + h] == '"':
                if text[i + h:i + h + 3] == '"""':
                    out.extend(" " * (h + 3))
                    stack.append(("string", h, True))
                    i += h + 3
                    continue
                out.extend(" " * (h + 1))
                stack.append(("string", h, False))
                i += h + 1
                continue
            if i + h < n and text[i + h] == "/":
                # Extended Swift regex literal: #/.../# (may span lines)
                closer = "/" + ("#" * h)
                j = i + h + 1
                while j < n:
                    if text[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if text[j:j + len(closer)] == closer:
                        j += len(closer)
                        break
                    j += 1
                for k in range(i, j):
                    out.append("\n" if text[k] == "\n" else " ")
                i = j
                continue
            out.extend("#" * h)
            i += h
            continue
        if ch == '"':
            if text[i:i + 3] == '"""':
                out.extend((" ", " ", " "))
                stack.append(("string", 0, True))
                i += 3
                continue
            out.append(" ")
            stack.append(("string", 0, False))
            i += 1
            continue
        if ch == "/" and i >= no_bare_regex_before and _can_start_regex(text, i):
            regex_end, fail_eol = _scan_bare_regex_end(text, i)
            if regex_end is not None:
                out.extend(" " * (regex_end - i))
                i = regex_end
                continue
            if fail_eol > no_bare_regex_before:
                no_bare_regex_before = fail_eol
        if stack and stack[-1][0] == "paren":
            if ch == "(":
                stack[-1] = ("paren", stack[-1][1] + 1)
            elif ch == ")":
                depth = stack[-1][1]
                if depth > 0:
                    stack[-1] = ("paren", depth - 1)
                else:
                    stack.pop()
                    out.append(" ")
                    i += 1
                    continue
        out.append(ch)
        i += 1

    return "".join(out)


def _strip_swift_comments(text: str) -> str:
    """Backward-compatible wrapper for stripping Swift comments, strings, and regexes."""
    return _strip_swift_comments_and_strings(text)


def _newline_offsets(text: str) -> list[int]:
    return [idx for idx, ch in enumerate(text) if ch == "\n"]


def _line_number(newlines: Sequence[int], offset: int) -> int:
    return bisect_right(newlines, offset) + 1


def discover_previews(paths: Iterable[Path]) -> list[PreviewTarget]:
    """Discover ``#Preview`` and ``PreviewProvider`` declarations in stable order."""

    found: list[PreviewTarget] = []
    for path in sorted((Path(p) for p in paths), key=lambda p: p.as_posix()):
        if path.suffix not in SWIFT_EXTENSIONS or not path.is_file():
            continue
        raw_text = path.read_text(encoding="utf-8")
        cleaned = _strip_swift_comments_and_strings(raw_text)
        newlines = _newline_offsets(cleaned)
        for match in PREVIEW_RE.finditer(cleaned):
            title_match = PREVIEW_TITLE_RE.match(raw_text, match.end())
            title = title_match.group(2) if title_match else path.stem
            found.append(PreviewTarget(str(path), _line_number(newlines, match.start()), "#Preview", "", title))
        for match in PROVIDER_RE.finditer(cleaned):
            symbol = match.group(1)
            found.append(PreviewTarget(str(path), _line_number(newlines, match.start()), "PreviewProvider", symbol, symbol))
    return sorted(found, key=lambda p: (p.file, p.line, p.kind, p.symbol, p.title))


def source_files(inputs: Sequence[str], *, exclude_dirs: Sequence[Path] = ()) -> list[Path]:
    excluded = tuple(Path(d).resolve() for d in exclude_dirs)

    def _is_excluded_in_dir(candidate: Path, scanned_dir: Path) -> bool:
        resolved = candidate.resolve()
        try:
            rel_parts = resolved.relative_to(scanned_dir).parts
        except ValueError:
            rel_parts = candidate.parts
        if ".inix" in rel_parts:
            return True
        if excluded:
            for ex in excluded:
                if ex == scanned_dir:
                    if resolved == (ex / "PreviewHarness.swift").resolve():
                        return True
                elif ex.is_relative_to(scanned_dir) and (resolved == ex or resolved.is_relative_to(ex)):
                    return True
        return False

    files: list[Path] = []
    for value in inputs:
        path = Path(value)
        if path.is_dir():
            scanned_dir = path.resolve()
            for p in path.rglob("*"):
                if p.suffix in SWIFT_EXTENSIONS and p.is_file() and not _is_excluded_in_dir(p, scanned_dir):
                    files.append(p)
        elif path.is_file():
            # Never exclude explicitly passed source files (e.g. `preview App.swift --work .`).
            files.append(path)
        else:
            raise ValueError(f"source does not exist: {value}")
    return sorted(set(files), key=lambda p: p.as_posix())


def generate_harness(targets: Sequence[PreviewTarget], platform: str, scheme: str = "") -> str:
    """Generate a stable Swift harness description for an external renderer."""

    validate_scheme(scheme)
    lines = [
        "// Generated by inix preview. Do not edit.",
        "// The source files remain the compilation unit. This file is a stable target manifest.",
        f"// platform: {platform}",
        f"// scheme: {scheme}",
        "import SwiftUI",
        "",
        "enum InixPreviewRegistry {",
        "    static let targets: [(file: String, line: Int, kind: String, symbol: String, title: String)] = [",
    ]
    for target in targets:
        values = (target.file, str(target.line), target.kind, target.symbol, target.title)
        escaped = [value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r") for value in values]
        lines.append('        ("%s", %s, "%s", "%s", "%s"),' % tuple(escaped))
    lines += ["    ]", "}", ""]
    return "\n".join(lines)


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)


_FONT_5X7: dict[str, tuple[str, ...]] = {
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "#": ("01010", "11111", "01010", "01010", "11111", "01010", "00000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "/": ("00001", "00010", "00100", "00100", "01000", "10000", "00000"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("01110", "00100", "00100", "00100", "00100", "00100", "01110"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
}


def _fill_rect(buf: bytearray, width: int, height: int, x0: int, y0: int, x1: int, y1: int, rgba: tuple[int, int, int, int]) -> None:
    xa, xb = max(0, x0), min(width, x1)
    ya, yb = max(0, y0), min(height, y1)
    if xa >= xb or ya >= yb:
        return
    row = bytes(rgba) * (xb - xa)
    stride = width * 4
    for y in range(ya, yb):
        start = y * stride + xa * 4
        buf[start:start + len(row)] = row


def _stroke_rect(buf: bytearray, width: int, height: int, x0: int, y0: int, x1: int, y1: int, rgba: tuple[int, int, int, int], thickness: int = 1) -> None:
    t = max(1, thickness)
    _fill_rect(buf, width, height, x0, y0, x1, y0 + t, rgba)
    _fill_rect(buf, width, height, x0, y1 - t, x1, y1, rgba)
    _fill_rect(buf, width, height, x0, y0, x0 + t, y1, rgba)
    _fill_rect(buf, width, height, x1 - t, y0, x1, y1, rgba)


def _draw_text(buf: bytearray, width: int, height: int, x: int, y: int, text: str, rgba: tuple[int, int, int, int], scale: int = 1, max_width: int = 0) -> None:
    cursor = x
    advance = 6 * scale
    limit = (x + max_width) if max_width > 0 else width
    for ch in text.upper():
        if cursor + 5 * scale > limit:
            break
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for row_idx, bits in enumerate(glyph):
            for col_idx, bit in enumerate(bits):
                if bit == "1":
                    _fill_rect(buf, width, height, cursor + col_idx * scale, y + row_idx * scale, cursor + (col_idx + 1) * scale, y + (row_idx + 1) * scale, rgba)
        cursor += advance


def write_placeholder_png(
    path: Path,
    targets: Sequence[PreviewTarget],
    width: int,
    height: int,
    seed: str,
    *,
    platform: str = "ios",
    device: str = "",
    scheme: str = "",
) -> None:
    """Write a deterministic wireframe RGBA PNG without external image libraries.

    Renders a readable layout card for each discovered preview target together
    with platform/device metadata so Linux/CI builds can verify preview PNG
    structure and layout without claiming to render real SwiftUI pixels.
    """

    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    accent = (40 + digest[0] % 110, 95 + digest[1] % 110, 175 + digest[2] % 60, 255)
    bg = (242, 244, 248, 255)
    surface = (255, 255, 255, 255)
    border = (196, 204, 218, 255)
    ink = (28, 34, 46, 255)
    muted = (92, 102, 120, 255)
    header_bg = (24, 30, 42, 255)
    header_fg = (242, 246, 252, 255)

    rgba = bytearray(bytes(bg) * (width * height))
    _stroke_rect(rgba, width, height, 0, 0, width, height, border, thickness=max(1, min(2, width // 64, height // 64)))

    # Compact header bar for platform / device / scheme metadata
    header_h = min(max(18, height // 14), max(24, height // 2))
    if header_h < height:
        _fill_rect(rgba, width, height, 0, 0, width, header_h, header_bg)
        _fill_rect(rgba, width, height, 0, header_h - 2, width, header_h, accent)
        scale = 2 if width >= 300 and header_h >= 34 else 1
        title_parts = [platform.upper()]
        if device:
            title_parts.append(device)
        if scheme:
            title_parts.append(scheme)
        header_text = " / ".join(title_parts)
        text_y = max(2, (header_h - 7 * scale) // 2)
        _draw_text(rgba, width, height, 10, text_y, header_text, header_fg, scale=scale, max_width=max(0, width - 20))

    # Draw wireframe card per discovered preview target
    pad = max(4, min(16, width // 24))
    top = min(height, header_h + pad)
    avail_h = max(0, height - top - pad)
    count = max(1, len(targets))
    gap = max(4, min(12, avail_h // (count * 6 + 1))) if count > 1 else 0
    card_h = max(12, (avail_h - gap * (count - 1)) // count) if avail_h > 0 else 0
    shown = min(len(targets), max(1, avail_h // 16)) if avail_h >= 16 else 0

    for idx in range(shown):
        target = targets[idx]
        y0 = top + idx * (card_h + gap)
        y1 = min(height - pad, y0 + card_h)
        if y1 <= y0 + 2:
            break
        _fill_rect(rgba, width, height, pad, y0, width - pad, y1, surface)
        _stroke_rect(rgba, width, height, pad, y0, width - pad, y1, border, thickness=1)
        # Subtle top badge bar (never a thick left accent border)
        bar_h = min(4, max(2, (y1 - y0) // 10))
        _fill_rect(rgba, width, height, pad, y0, width - pad, y0 + bar_h, accent)
        inner_x = pad + max(6, pad // 2)
        inner_w = max(0, width - 2 * pad - max(12, pad))
        text_y = y0 + bar_h + 6
        title_scale = 2 if width >= 300 and (y1 - y0) >= 64 else 1
        if text_y + 7 * title_scale <= y1 - 2:
            _draw_text(rgba, width, height, inner_x, text_y, target.title, ink, scale=title_scale, max_width=inner_w)
            sub_y = text_y + 7 * title_scale + 5
            if sub_y + 7 <= y1 - 2:
                subtitle = f"{target.kind} {Path(target.file).name}:{target.line}"
                _draw_text(rgba, width, height, inner_x, sub_y, subtitle, muted, scale=1, max_width=inner_w)

    # Encode scanlines with PNG filter type 0
    pixels = bytearray()
    stride = width * 4
    for y in range(height):
        pixels.append(0)
        pixels.extend(rgba[y * stride:(y + 1) * stride])
    raw = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(bytes(pixels), 9))
        + _png_chunk(b"IEND", b"")
    )
    _atomic_write_bytes(path, raw, label="output")


def verify_png(data: bytes, expected_width: int | None = None, expected_height: int | None = None) -> dict[str, int]:
    """Validate PNG signature, chunk CRCs, IHDR metadata, IDAT decompression, and scanline size."""

    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG signature")
    pos = 8
    ihdr: tuple[int, int, int, int, int, int, int] | None = None
    idat_parts: list[bytes] = []
    saw_iend = False
    while pos + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        pos += 8
        if pos + length + 4 > len(data):
            raise ValueError(f"truncated PNG chunk {kind!r}")
        payload = data[pos:pos + length]
        pos += length
        crc_got, = struct.unpack_from(">I", data, pos)
        pos += 4
        crc_want = zlib.crc32(kind + payload) & 0xFFFFFFFF
        if crc_got != crc_want:
            raise ValueError(f"CRC mismatch in PNG chunk {kind!r}")
        if kind == b"IHDR":
            if length != 13:
                raise ValueError(f"invalid IHDR chunk length {length}")
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat_parts.append(payload)
        elif kind == b"IEND":
            saw_iend = True
            break
    if ihdr is None or not saw_iend or not idat_parts:
        raise ValueError("PNG missing required IHDR, IDAT, or IEND chunk")
    width, height, bit_depth, color_type, comp, filt, interlace = ihdr
    if expected_width is not None and width != expected_width:
        raise ValueError(f"unexpected PNG width {width} != {expected_width}")
    if expected_height is not None and height != expected_height:
        raise ValueError(f"unexpected PNG height {height} != {expected_height}")
    if width <= 0 or height <= 0 or width > MAX_PNG_DIMENSION or height > MAX_PNG_DIMENSION:
        raise ValueError(f"PNG dimensions out of bounds: {width}x{height} (max {MAX_PNG_DIMENSION})")
    if bit_depth != 8 or color_type != 6 or comp != 0 or filt != 0 or interlace != 0:
        raise ValueError(f"unexpected PNG format: {ihdr}")
    expected_len = height * (1 + width * 4)
    if expected_len > MAX_PNG_RAW_BYTES:
        raise ValueError(f"PNG raw size {expected_len} exceeds limit {MAX_PNG_RAW_BYTES}")
    decomp = zlib.decompressobj()
    try:
        decompressed = decomp.decompress(b"".join(idat_parts), max_length=expected_len + 1)
    except zlib.error as exc:
        raise ValueError(f"invalid PNG IDAT stream: {exc}") from exc
    if decomp.unconsumed_tail or len(decompressed) > expected_len:
        raise ValueError(f"PNG IDAT exceeds expected decompressed size {expected_len}")
    try:
        tail = decomp.flush()
    except zlib.error as exc:
        raise ValueError(f"invalid PNG IDAT stream trailer: {exc}") from exc
    decompressed += tail
    if not decomp.eof:
        raise ValueError("truncated PNG IDAT stream")
    if len(decompressed) != expected_len:
        raise ValueError(f"unexpected decompressed PNG size {len(decompressed)} != {expected_len}")
    return {"width": width, "height": height, "bytes": len(data), "raw_bytes": len(decompressed)}


def _render_command(template: str, output: Path, work: Path, platform: str, device: str, project: str, scheme: str) -> list[str]:
    values = {"output": str(output), "work": str(work), "platform": platform, "device": device, "project": project, "scheme": scheme}
    try:
        return [part.format(**values) for part in shlex.split(template)]
    except (KeyError, ValueError, IndexError, AttributeError, TypeError) as exc:
        raise ValueError(f"unknown or invalid renderer placeholder: {exc}") from exc


def render_snapshot(
    targets: Sequence[PreviewTarget],
    output: Path,
    *,
    platform: str,
    device: str,
    project: str,
    scheme: str,
    work: Path,
    renderer: str = "",
    width: int = 390,
    height: int = 844,
) -> dict[str, object]:
    validate_scheme(scheme)
    raw_output = Path(output)
    raw_work = Path(work)
    _reject_symlink(raw_output, "output")
    _reject_symlink(raw_work, "work")
    resolved_output = raw_output.resolve()
    resolved_work = raw_work.resolve()
    resolved_project = str(Path(project).resolve()) if project else ""
    if renderer:
        resolved_work.mkdir(parents=True, exist_ok=True)
        resolved_output.parent.mkdir(parents=True, exist_ok=True)
        tmp_fd, tmp_name = tempfile.mkstemp(
            prefix=".inix-preview-",
            suffix=resolved_output.suffix or ".png",
            dir=resolved_output.parent,
        )
        os.close(tmp_fd)
        tmp_path = Path(tmp_name)
        tmp_path.unlink()
        try:
            command = _render_command(renderer, tmp_path, resolved_work, platform, device, resolved_project, scheme)
            completed = subprocess.run(command, cwd=resolved_work, check=False)
            if completed.returncode:
                raise RuntimeError(f"preview renderer exited with {completed.returncode}")
            if tmp_path.is_symlink() or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                raise RuntimeError(f"preview renderer did not create a non-empty file at {tmp_path}")
            _reject_symlink(raw_output, "output")
            os.replace(tmp_path, resolved_output)
        finally:
            if tmp_path.exists() or tmp_path.is_symlink():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        mode = "external"
    else:
        manifest = json.dumps([asdict(target) for target in targets], sort_keys=True, separators=(",", ":"))
        seed = "|".join((platform, device, project, scheme, manifest))
        write_placeholder_png(
            resolved_output,
            targets,
            width,
            height,
            seed,
            platform=platform,
            device=device,
            scheme=scheme,
        )
        mode = "placeholder"
    return {"output": str(resolved_output), "mode": mode, "targets": len(targets), "width": width, "height": height}


def _fingerprints(paths: Sequence[Path]) -> tuple[tuple[str, int, int], ...]:
    items: list[tuple[str, int, int]] = []
    for path in sorted(set(paths), key=lambda p: p.as_posix()):
        try:
            st = path.stat()
        except OSError:
            continue
        items.append((str(path), st.st_mtime_ns, st.st_size))
    return tuple(items)


def watch(
    paths: Sequence[Path],
    render: Callable[[], None],
    interval: float,
    *,
    scan: Callable[[], Sequence[Path]] | None = None,
) -> None:
    current_paths = scan() if scan is not None else paths
    previous = _fingerprints(current_paths)
    while True:
        time.sleep(interval)
        current_paths = scan() if scan is not None else paths
        current = _fingerprints(current_paths)
        if current != previous:
            previous = current
            render()


def _write_harness(work: Path, content: str) -> Path:
    _reject_symlink(work, "work")
    work.mkdir(parents=True, exist_ok=True)
    harness_path = work / "PreviewHarness.swift"
    _atomic_write_bytes(harness_path, content.encode("utf-8"), label="PreviewHarness.swift")
    return harness_path


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="inix-preview-selftest-") as tmp:
        root = Path(tmp)
        source = root / "ContentView.swift"
        source.write_text(
            'import SwiftUI\n'
            '// #Preview("CommentedOut") { Text("nope") }\n'
            '/* /* nested */ struct Ignored: PreviewProvider { static var previews: some View { Text("no") } } */\n'
            '#Preview("Card") { Text("hi") }\n'
            'struct Legacy: PreviewProvider { static var previews: some View { Text("x") } }\n',
            encoding="utf-8",
        )
        targets = discover_previews([source])
        assert [(t.kind, t.title, t.line) for t in targets] == [("#Preview", "Card", 4), ("PreviewProvider", "Legacy", 5)], targets

        # Swift lexer edge cases: raw strings, multiline """, nested \(...), regex literals
        complex_src = root / "LexerEdgeCases.swift"
        complex_src.write_text(
            'let raw = #"quote " #Preview("FakeRaw")"#\n'
            'let raw2 = ##"inner "# #Preview("FakeRaw2")"##\n'
            'let multi = """\n'
            '  #Preview("FakeMulti")\n'
            '  line with "quote"\n'
            '"""\n'
            'let interp = "prefix \\(format("inner")) suffix"\n'
            'let rawInterp = #"a \\#("b") c"#\n'
            'let rx1 = /"unmatched quote #Preview("FakeRx")/\n'
            'let rx2 = #/line with " and // #Preview("FakeRx2")/#\n'
            'let realRx = /foo/\n'
            'let ratio = a / b\n'
            'let optDiv = x? / 2 /* #Preview("FakeInBlockAfterOpt") */\n'
            'let forceDiv = w! / 2 /* #Preview("FakeInBlockAfterBang") */\n'
            'let m1 = try? /^\\/*foo/.firstMatch(in: p)\n'
            'let m2 = try! /^\\/*foo/.wholeMatch(in: p)\n'
            'let r1 = abs ? /^\\/*foo/ : /bar/\n'
            'let r2 = a ?? /^\\/*foo/\n'
            'if !/"""/.matches(x) {}\n'
            '#Preview("AfterEdgeCases") { Text("ok") }\n'
            'struct AfterEdge_Previews: PreviewProvider { static var previews: some View { Text("ok") } }\n',
            encoding="utf-8",
        )
        edge_targets = discover_previews([complex_src])
        assert [(t.kind, t.title, t.line) for t in edge_targets] == [
            ("#Preview", "AfterEdgeCases", 20),
            ("PreviewProvider", "AfterEdge_Previews", 21),
        ], edge_targets

        # Backtracking regression: 16 KB of repeated =/[ on one line must stay O(N) (< 0.5s)
        backtrack_src = root / "Backtrack.swift"
        backtrack_src.write_text("=/[" * (16 * 1024 // 3) + '\n#Preview("AfterBacktrack") { Text("ok") }\n', encoding="utf-8")
        t0 = time.monotonic()
        bt_targets = discover_previews([backtrack_src])
        bt_elapsed = time.monotonic() - t0
        assert bt_elapsed < 0.5, f"discover_previews took {bt_elapsed:.3f}s on 16KB =/[ line (expected < 0.5s)"
        assert [(t.kind, t.title, t.line) for t in bt_targets] == [("#Preview", "AfterBacktrack", 2)], bt_targets

        # PROVIDER_RE backtracking regression & multi-line conformance lists
        provider_bt_src = root / "ProviderBacktrack.swift"
        provider_bt_src.write_text(
            "struct A :" + " " * (64 * 1024) + "\n"
            "struct Real_Previews: PreviewProvider {}\n"
            "struct Card_Previews:\n    View,\n    PreviewProvider {}\n"
            "struct MultiA:\n  View, PreviewProvider {}\n",
            encoding="utf-8",
        )
        t0 = time.monotonic()
        pbt_targets = discover_previews([provider_bt_src])
        pbt_elapsed = time.monotonic() - t0
        assert pbt_elapsed < 0.1, f"discover_previews took {pbt_elapsed:.3f}s on 64KB PROVIDER_RE input (expected < 0.1s)"
        assert [(t.kind, t.title, t.line) for t in pbt_targets] == [
            ("PreviewProvider", "Real_Previews", 2),
            ("PreviewProvider", "Card_Previews", 3),
            ("PreviewProvider", "MultiA", 6),
        ], pbt_targets

        # PNG dimension & decompression bounds
        huge_png = (
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", MAX_PNG_DIMENSION + 1, 1, 8, 6, 0, 0, 0))
            + _png_chunk(b"IDAT", zlib.compress(b"\x00", 1))
            + _png_chunk(b"IEND", b"")
        )
        try:
            verify_png(huge_png)
        except ValueError as exc:
            assert "out of bounds" in str(exc), exc
        else:
            raise AssertionError("verify_png accepted oversized PNG dimensions")
        bomb_png = (
            b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 6, 0, 0, 0))
            + _png_chunk(b"IDAT", zlib.compress(b"\x00" * 1024, 9))
            + _png_chunk(b"IEND", b"")
        )
        try:
            verify_png(bomb_png)
        except ValueError as exc:
            assert "exceeds expected" in str(exc), exc
        else:
            raise AssertionError("verify_png accepted oversized IDAT decompression")

        # Valid & invalid schemes
        assert validate_scheme("Demo App (iOS)") == "Demo App (iOS)"
        for bad_scheme in ("Demo\n// injected", 'Demo"; exit(1)', "Demo\x00", "Demo\r\nBad"):
            try:
                validate_scheme(bad_scheme)
            except ValueError:
                pass
            else:
                raise AssertionError(f"expected ValueError for scheme {bad_scheme!r}")

        harness = generate_harness(targets, "ios", "Demo")
        assert "InixPreviewRegistry" in harness and '"Card"' in harness

        # Placeholder PNG mode, structural validity & determinism
        out = root / "snapshot.png"
        result = render_snapshot(targets, out, platform="ios", device="iPhone", project="", scheme="Demo", work=root)
        assert result["mode"] == "placeholder"
        png_bytes = out.read_bytes()
        info = verify_png(png_bytes, expected_width=390, expected_height=844)
        assert info["width"] == 390 and info["height"] == 844
        render_snapshot(targets, out, platform="ios", device="iPhone", project="", scheme="Demo", work=root)
        assert png_bytes == out.read_bytes()

        # Pre-existing preview.png + no-op renderer ("true") MUST fail
        stale = root / "preview.png"
        stale.write_bytes(b"stale-bytes")
        try:
            render_snapshot(
                targets,
                stale,
                platform="ios",
                device="iPhone",
                project="",
                scheme="Demo",
                work=root,
                renderer="true",
            )
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected RuntimeError when renderer does not write a new image")
        assert stale.read_bytes() == b"stale-bytes", "stale preview.png should remain untouched"

        # Relative --output and --work work with external renderer running cwd=work
        sub = root / "relproj"
        sub.mkdir()
        rel_work = Path(".inix/preview")
        rel_out = Path("out/rel.png")
        old_cwd = os.getcwd()
        try:
            os.chdir(sub)
            writer = f"{shlex.quote(sys.executable)} -I -c \"import pathlib, sys; pathlib.Path(sys.argv[1]).write_bytes(b'fresh')\" {{output}}"
            ext_result = render_snapshot(
                targets,
                rel_out,
                platform="ios",
                device="iPhone",
                project="",
                scheme="Demo",
                work=rel_work,
                renderer=writer,
            )
            assert ext_result["mode"] == "external"
            assert (sub / rel_out).read_bytes() == b"fresh"
        finally:
            os.chdir(old_cwd)

        # Symlinked PreviewHarness.swift must be refused and target untouched
        victim = root / "victim.txt"
        victim.write_text("do-not-overwrite", encoding="utf-8")
        sym_work = root / "symwork"
        sym_work.mkdir()
        sym_harness = sym_work / "PreviewHarness.swift"
        sym_harness.symlink_to(victim)
        try:
            _write_harness(sym_work, harness)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for symlinked PreviewHarness.swift")
        assert victim.read_text(encoding="utf-8") == "do-not-overwrite"

        # Symlinked output must be refused and target untouched
        sym_out = root / "sym_out.png"
        sym_out.symlink_to(victim)
        try:
            render_snapshot(targets, sym_out, platform="ios", device="iPhone", project="", scheme="Demo", work=root)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for symlinked output")
        assert victim.read_text(encoding="utf-8") == "do-not-overwrite"

        # Deleted file in _fingerprints does not raise FileNotFoundError
        missing = root / "deleted.swift"
        assert _fingerprints([source, missing]) == _fingerprints([source])

        # Unknown/invalid renderer placeholders raise ValueError and exit 2 cleanly
        for bad_tmpl in ("true {foo}", "true {output.foo}", "true {output[foo]}"):
            try:
                _render_command(bad_tmpl, out, root, "ios", "iPhone", "", "Demo")
            except ValueError as exc:
                assert "renderer placeholder" in str(exc), (bad_tmpl, exc)
            else:
                raise AssertionError(f"expected ValueError for renderer template {bad_tmpl!r}")
            assert main([str(source), "--work", str(root / "badtmpl"), "--output", str(root / "bad.png"), "--renderer", bad_tmpl]) == 2

        # work directory (and .inix/) excluded from discovery and watch rescans
        proj_dir = root / "proj"
        proj_dir.mkdir()
        app_view = proj_dir / "AppView.swift"
        app_view.write_text('import SwiftUI\n#Preview("Home") { Text("home") }\n', encoding="utf-8")
        proj_work = proj_dir / "custom_work"
        _write_harness(proj_work, harness)
        inix_dir = proj_dir / ".inix" / "preview"
        _write_harness(inix_dir, harness)
        discovered_files = source_files([str(proj_dir)], exclude_dirs=[proj_work])
        assert discovered_files == [app_view], discovered_files
        assert all(p.name != "PreviewHarness.swift" for p in discovered_files)

        # Explicit source file with --work . must NOT exclude user's Swift source file
        dot_work_dir = root / "dotwork"
        dot_work_dir.mkdir()
        app_swift = dot_work_dir / "App.swift"
        app_swift.write_text('import SwiftUI\n#Preview("Root") { Text("root") }\n', encoding="utf-8")
        _write_harness(dot_work_dir, harness)
        old_cwd = os.getcwd()
        try:
            os.chdir(dot_work_dir)
            assert source_files(["App.swift"], exclude_dirs=[Path(".")]) == [Path("App.swift")]
            assert source_files(["."], exclude_dirs=[Path(".")]) == [Path("./App.swift")] or source_files(["."], exclude_dirs=[Path(".")]) == [Path("App.swift")]
            assert main(["App.swift", "--work", ".", "--output", "out.png"]) == 0
            assert (dot_work_dir / "out.png").is_file()
        finally:
            os.chdir(old_cwd)

    print("preview self-test passed")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Discover and render SwiftUI previews without the Xcode canvas")
    parser.add_argument("sources", nargs="*", help="Swift source files or directories")
    parser.add_argument("--project", default="", help=".xcodeproj or .xcworkspace passed to an external renderer")
    parser.add_argument("--scheme", default="", help="Xcode scheme")
    parser.add_argument("--platform", default="ios", choices=sorted(PLATFORMS))
    parser.add_argument("--device", default="iPhone 17 Pro")
    parser.add_argument("--output", default="preview.png")
    parser.add_argument("--work", default=".inix/preview")
    parser.add_argument("--renderer", default=os.environ.get("INIX_PREVIEW_RENDERER", ""), help="command template with {output}, {work}, {platform}, {device}, {project}, {scheme}")
    parser.add_argument("--width", type=int, default=390)
    parser.add_argument("--height", type=int, default=844)
    parser.add_argument("--watch", action="store_true", help="rerender when a source file changes")
    parser.add_argument("--interval", type=float, default=0.25)
    parser.add_argument("--list", action="store_true", help="print discovered targets and exit")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if not args.sources:
        parser.error("at least one Swift source file or directory is required")
    if args.width < 1 or args.height < 1:
        parser.error("--width and --height must be positive")
    try:
        validate_scheme(args.scheme)
        work = Path(args.work)
        output = Path(args.output)
        exclude = (work,)
        paths = source_files(args.sources, exclude_dirs=exclude)
        targets = discover_previews(paths)
        if not targets:
            parser.error("no #Preview or PreviewProvider declarations found")
        if args.list:
            print(json.dumps([asdict(target) for target in targets], indent=2, sort_keys=True))
            return 0
        _write_harness(work, generate_harness(targets, args.platform, args.scheme))

        def render() -> None:
            result = render_snapshot(
                targets,
                output,
                platform=args.platform,
                device=args.device,
                project=args.project,
                scheme=args.scheme,
                work=work,
                renderer=args.renderer,
                width=args.width,
                height=args.height,
            )
            print(json.dumps(result, sort_keys=True), flush=True)

        render()
        if args.watch:
            def scan_and_refresh() -> Sequence[Path]:
                try:
                    return source_files(args.sources, exclude_dirs=exclude)
                except ValueError:
                    return ()

            def rerender() -> None:
                nonlocal targets
                try:
                    current_paths = source_files(args.sources, exclude_dirs=exclude)
                except ValueError:
                    return
                current_targets = discover_previews(current_paths)
                if not current_targets:
                    return
                targets = current_targets
                _write_harness(work, generate_harness(targets, args.platform, args.scheme))
                render()

            try:
                watch(paths, rerender, args.interval, scan=scan_and_refresh)
            except KeyboardInterrupt:
                return 0
        return 0
    except ValueError as exc:
        print(f"inix preview: {exc}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as exc:
        print(f"inix preview: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
