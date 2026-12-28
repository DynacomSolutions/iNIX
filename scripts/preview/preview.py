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
PREVIEW_RE = re.compile(r"#Preview(?:\s*\(\s*([\"'])(.*?)\1)?", re.MULTILINE)
PROVIDER_RE = re.compile(
    r"(?:struct|class|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?:[^\n{]*,\s*)?PreviewProvider\b",
    re.MULTILINE,
)
SWIFT_EXTENSIONS = {".swift", ".m", ".mm"}
SCHEME_RE = re.compile(r"^[A-Za-z0-9._+\- /()]+$")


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


def _line_number(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def discover_previews(paths: Iterable[Path]) -> list[PreviewTarget]:
    """Discover ``#Preview`` and ``PreviewProvider`` declarations in stable order."""

    found: list[PreviewTarget] = []
    for path in sorted((Path(p) for p in paths), key=lambda p: p.as_posix()):
        if path.suffix not in SWIFT_EXTENSIONS or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for match in PREVIEW_RE.finditer(text):
            title = match.group(2) or path.stem
            found.append(PreviewTarget(str(path), _line_number(text, match.start()), "#Preview", "", title))
        for match in PROVIDER_RE.finditer(text):
            symbol = match.group(1)
            found.append(PreviewTarget(str(path), _line_number(text, match.start()), "PreviewProvider", symbol, symbol))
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


def write_placeholder_png(path: Path, targets: Sequence[PreviewTarget], width: int, height: int, seed: str) -> None:
    """Write a placeholder RGBA PNG without external image libraries.

    The colour and simple target stripes are derived from the manifest digest,
    so the placeholder is deterministic across hosts.
    """

    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    base = tuple(digest[:3])
    pixels = bytearray()
    count = max(1, len(targets))
    for y in range(height):
        pixels.append(0)
        for x in range(width):
            stripe = (y * count) // height
            accent = digest[(stripe + x // max(1, width // 32)) % len(digest)]
            edge = x < 2 or y < 2 or x >= width - 2 or y >= height - 2
            pixels.extend((255, 255, 255, 255) if edge else (base[0] ^ accent // 3, base[1] ^ accent // 5, base[2] ^ accent // 7, 255))
    raw = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + _png_chunk(b"IDAT", zlib.compress(bytes(pixels), 9)) + _png_chunk(b"IEND", b"")
    _atomic_write_bytes(path, raw, label="output")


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
        write_placeholder_png(resolved_output, targets, width, height, seed)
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
        source.write_text("import SwiftUI\n#Preview(\"Card\") { Text(\"hi\") }\nstruct Legacy: PreviewProvider { static var previews: some View { Text(\"x\") } }\n", encoding="utf-8")
        targets = discover_previews([source])
        assert [(t.kind, t.title) for t in targets] == [("#Preview", "Card"), ("PreviewProvider", "Legacy")], targets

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

        # Placeholder PNG mode & determinism
        out = root / "snapshot.png"
        result = render_snapshot(targets, out, platform="ios", device="iPhone", project="", scheme="Demo", work=root)
        assert result["mode"] == "placeholder" and out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        digest = out.read_bytes()
        render_snapshot(targets, out, platform="ios", device="iPhone", project="", scheme="Demo", work=root)
        assert digest == out.read_bytes()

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
