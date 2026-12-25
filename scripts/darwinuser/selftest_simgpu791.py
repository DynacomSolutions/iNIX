#!/usr/bin/env python3
"""Check simulator GPU set-up and swapchain capture (14.791, 14.793).

Set INIX_QUARTZCORE_METALLIB to the iOS 27 simulator's QuartzCore default.metallib
and VK_DRIVER_FILES to the Lavapipe ICD to run the tile screenshot test.
"""
import importlib.util
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
IOSURF_M = os.path.join(HERE, "iosurf", "iosurf.m")
IOSURF_GEN = os.path.join(HERE, "iosurf", "gen.py")
SOFTMTL_M = os.path.join(HERE, "softmtl", "softmtl.m")
SOFTMTL_BUILD = os.path.join(HERE, "softmtl", "build.sh")
SIMLAUNCH_PY = os.path.join(HERE, "simlaunch.py")


def load_simlaunch():
    spec = importlib.util.spec_from_file_location("simlaunch_test", SIMLAUNCH_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_iosurf_gen_and_source():
    src = open(IOSURF_M).read()
    for needle in (
        "INIX_MAX_PLANES",
        "kIOSurfacePlaneInfo",
        "my_CreateXPCObject(IOSurfaceRef s) NS_RETURNS_RETAINED",
        "my_LookupFromXPCObject(xpc_object_t x)",
        "my_GetElementWidthOfPlane",
        "my_GetElementHeightOfPlane",
        "I(CreateXPCObject)",
        "I(LookupFromXPCObject)",
        "I(GetElementWidthOfPlane)",
        "I(GetElementHeightOfPlane)",
    ):
        assert needle in src, "iosurf.m missing %r" % needle

    tbd = (
        "--- !tapi-tbd\n"
        "exports:\n"
        "  - symbols: [\n"
        "      _IOSurfaceCreate, _IOSurfaceLookup,\n"
        "      _IOSurfaceCreateMachPort, _IOSurfaceLookupFromMachPort,\n"
        "      _IOSurfaceCreateXPCObject, _IOSurfaceLookupFromXPCObject,\n"
        "      _IOSurfaceGetPlaneCount, _IOSurfaceGetBaseAddressOfPlane,\n"
        "      _IOSurfaceGetElementWidthOfPlane, _IOSurfaceGetElementHeightOfPlane,\n"
        "      _IOSurfaceCopyExtraStub\n"
        "    ]\n"
    )
    with tempfile.TemporaryDirectory() as td:
        tbd_p = os.path.join(td, "IOSurface.tbd")
        out_s = os.path.join(td, "fwd.S")
        open(tbd_p, "w").write(tbd)
        subprocess.run([sys.executable, "-I", IOSURF_GEN, tbd_p, IOSURF_M, out_s], check=True)
        asm = open(out_s).read()
        for covered in (
            "IOSurfaceCreateXPCObject",
            "IOSurfaceLookupFromXPCObject",
            "IOSurfaceGetElementWidthOfPlane",
            "IOSurfaceGetElementHeightOfPlane",
            "IOSurfaceCreateMachPort",
        ):
            assert ("_fwd_" + covered) not in asm, "gen.py forwarded covered symbol %s" % covered
        assert "_fwd_IOSurfaceCopyExtraStub:" in asm, "gen.py did not forward uncovered symbol"


def test_softmtl_source():
    src = open(SOFTMTL_M).read()
    for needle in (
        "#include <TargetConditionals.h>",
        "#import <IOSurface/IOSurfaceRef.h>",
        "#if TARGET_OS_OSX",
        "static BOOL iosurface_pull(INXTexture *t, BOOL recover)",
        "static BOOL iosurface_push(INXTexture *t, const MTLRegion *region, BOOL rebuild)",
        "initWithDevice:(id)dev descriptor:(MTLTextureDescriptor *)d iosurface:(IOSurfaceRef)surface plane:(NSUInteger)plane",
        "newTextureWithDescriptor:(MTLTextureDescriptor *)d iosurface:(IOSurfaceRef)surface plane:(NSUInteger)plane",
        "- (IOSurfaceRef)iosurface { return _iosurface; }",
        "- (NSUInteger)iosurfacePlane { return _iosurfacePlane; }",
        "{ (const void *)softmtl_create, (const void *)MTLCreateSystemDefaultDevice }",
        "- (NSUInteger)imageblockMemoryLengthForDimensions:(MTLSize)d",
        "- (NSUInteger)maxTextureWidth2D { return 16384; }",
        "- (NSUInteger)maxTextureHeight2D { return 16384; }",
        "- (NSUInteger)maxColorAttachments { return 8; }",
        "- (NSUInteger)maxFragmentTextures { return 96; }",
        "- (NSUInteger)maxFragmentSamplers { return 16; }",
        "- (NSUInteger)maxVertexAttributes { return 16; }",
        "- (NSUInteger)minConstantBufferAlignmentBytes { return 16; }",
        "- (NSUInteger)iosurfaceReadOnlyTextureAlignmentBytes { return 16; }",
        "- (NSUInteger)maxComputeThreadgroupMemoryAlignmentBytes { return 16; }",
        "- (BOOL)supportsMemorylessRenderTargets { return YES; }",
        "- (BOOL)supportsNonUniformThreadgroupSize { return NO; }",
        "- (BOOL)isFramebufferReadSupported { return YES; }",
        "- (BOOL)supportsRasterOrderGroups { return [self areRasterOrderGroupsSupported]; }",
        "- (BOOL)supportsYCBCRFormats12 { return NO; }",
        "- (BOOL)supportsYCBCRPackedFormats12 { return NO; }",
        "- (BOOL)supportsLossyCompression { return NO; }",
        "- (id<MTLRenderPipelineState>)newRenderPipelineStateWithTileDescriptor:(MTLTileRenderPipelineDescriptor *)d error:(NSError **)err",
        "- (id<MTLComputePipelineState>)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d error:(NSError **)err",
        "- (void)newComputePipelineStateWithDescriptor:(MTLComputePipelineDescriptor *)d completionHandler:(MTLNewComputePipelineStateCompletionHandler)h",
        "- (void)setResponsibleProcess:(pid_t)pid { (void)pid; }",
        "- (NSUInteger)protectionOptions { return _protectionOptions; }",
        "- (void)setProtectionOptions:(NSUInteger)o { _protectionOptions = o; }",
    ):
        assert needle in src, "softmtl.m missing %r" % needle

    # Verify macOS-only interposers are guarded inside TARGET_OS_OSX.
    interpose = src[src.index("softmtl_interpose[]"):]
    assert "#if TARGET_OS_OSX" in interpose, "softmtl_interpose must guard macOS-only entries"
    assert "MTLCopyAllDevices" in interpose.split("#if TARGET_OS_OSX", 1)[1]


def test_softmtl_build_script():
    with tempfile.TemporaryDirectory() as td:
        fake_cc = os.path.join(td, "fake-clang")
        log_p = os.path.join(td, "argv.txt")
        open(fake_cc, "w").write(
            "#!/bin/sh\n"
            "printf '%s\\n' \"$@\" > \"$FAKE_CC_LOG\"\n"
            "while [ $# -gt 0 ]; do\n"
            "  if [ \"$1\" = \"-o\" ]; then shift; : > \"$1\"; fi\n"
            "  shift\n"
            "done\n"
        )
        os.chmod(fake_cc, stat.S_IRWXU)
        launcher = os.path.join(td, "fake-xcrun")
        open(launcher, "w").write('#!/bin/sh\nexec "$@"\n')
        os.chmod(launcher, stat.S_IRWXU)
        fake_sdk = os.path.join(td, "Fake.sdk")
        os.makedirs(fake_sdk)

        # 1) Simulator mode (--sim)
        out_sim = os.path.join(td, "libinix_softmtl.dylib")
        env = dict(os.environ, INIX_CLANG=fake_cc, INIX_SDK_IPHONESIMULATOR=fake_sdk, FAKE_CC_LOG=log_p)
        env.pop("INIX_SIM_TARGET", None)
        env.pop("SOFTMTL_TARGET", None)
        subprocess.run(["sh", SOFTMTL_BUILD, "--sim", out_sim], env=env, check=True, stdout=subprocess.PIPE)
        argv = open(log_p).read().splitlines()
        assert "--target=arm64-apple-ios17.0-simulator" in argv, argv
        assert "@rpath/libinix_softmtl.dylib" in argv, argv
        assert "IOSurface" in argv and "Metal" in argv, argv
        assert "CoreVideo" not in argv, "simulator build must not link CoreVideo"
        assert not any(a.endswith("softlink.m") for a in argv), "simulator build must omit softlink.m"
        assert any(a.endswith("softmtl.m") for a in argv) and any(a.endswith("bridge.c") for a in argv)

        # 2) Custom simulator target and compiler launcher via CC
        del env["INIX_CLANG"]
        env["CC"] = launcher + " " + fake_cc
        env["INIX_SIM_TARGET"] = "arm64-apple-ios18.0-simulator"
        subprocess.run(["sh", SOFTMTL_BUILD, "--sim", out_sim], env=env, check=True, stdout=subprocess.PIPE)
        argv = open(log_p).read().splitlines()
        assert "--target=arm64-apple-ios18.0-simulator" in argv, argv

        # 3) macOS mode (backwards-compatible)
        out_mac = os.path.join(td, "softmtl.dylib")
        env_mac = dict(os.environ, CC=launcher + " " + fake_cc, FAKE_CC_LOG=log_p)
        env_mac.pop("SOFTMTL_TARGET", None)
        subprocess.run(["sh", SOFTMTL_BUILD, fake_sdk, out_mac], env=env_mac, check=True, stdout=subprocess.PIPE)
        argv = open(log_p).read().splitlines()
        assert "--target=arm64-apple-macos14.0" in argv, argv
        assert "CoreVideo" in argv and "IOSurface" in argv, argv
        assert any(a.endswith("softlink.m") for a in argv), "macOS build must keep softlink.m"


def test_simlaunch_gpu_wiring():
    sl = load_simlaunch()
    assert sl.sim_standin_inserts({"INIX_IOSURFACE": "/a/iosurf.dylib"}) == ["/a/iosurf.dylib"]
    assert sl.sim_standin_inserts({"INIX_IOSURFACE": "/a/iosurf.dylib", "INIX_SOFTMTL": "/a/softmtl.dylib"}) == [
        "/a/iosurf.dylib",
        "/a/softmtl.dylib",
    ]

    # Opt-in: when INIX_SOFTMTL is unset, env stays unchanged.
    env_off = {"LSHOST_SINK": "com.apple.diagnosticd"}
    sl.apply_softmtl_env(env_off, {"INIX_IOSURFACE": "/a/iosurf.dylib", "INIX_SOFTMTL_GPU": "/tmp/gpu"})
    assert env_off == {"LSHOST_SINK": "com.apple.diagnosticd"}, env_off

    # Opt-in enabled: forwards softmtl vars, adds com.apple.metal.simulator sink, and sets LSHOST_SUBMIT_INSERT.
    env_on = {"LSHOST_SINK": "com.apple.diagnosticd"}
    src_env = {
        "INIX_IOSURFACE": "/a/iosurf.dylib",
        "INIX_SOFTMTL": "/a/softmtl.dylib",
        "INIX_SOFTMTL_GPU": "/run/mtlhost",
        "INIX_SOFTMTL_TRACE": "1",
    }
    sl.apply_softmtl_env(env_on, src_env)
    assert env_on["LSHOST_SINK"] == "com.apple.diagnosticd,com.apple.metal.simulator", env_on
    assert env_on["INIX_SOFTMTL_GPU"] == "/run/mtlhost", env_on
    assert env_on["INIX_SOFTMTL_TRACE"] == "1", env_on
    assert env_on["LSHOST_SUBMIT_INSERT"] == "/a/iosurf.dylib:/a/softmtl.dylib", env_on

    # Idempotence check
    sl.apply_softmtl_env(env_on, src_env)
    assert env_on["LSHOST_SINK"] == "com.apple.diagnosticd,com.apple.metal.simulator", env_on
    assert env_on["LSHOST_SUBMIT_INSERT"] == "/a/iosurf.dylib:/a/softmtl.dylib", env_on


def test_capture_completion():
    simfb = open(os.path.join(HERE, "simfb", "simfb.m")).read()
    assert '#include "swap_capture.h"' in simfb
    assert "if ([sync respondsToSelector:@selector(inixLockForCapture)]) return [sync inixLockForCapture];" in simfb
    iosurf = open(IOSURF_M).read()
    assert "inix_surface_capture_lock(&h->pixel_lock, &h->metal_completion," in iosurf
    softmtl = open(SOFTMTL_M).read()
    assert "if (smb_configured() || rateMapped) {" in softmtl
    assert 'if (!smb_on()) seg_refuse(g, @"GPU bridge unavailable");' in softmtl
    assert "count = inix_order_metal_targets(targets, count);" in softmtl
    assert "[surface inixEndMetalWrite:complete]" in softmtl
    assert "track_surface(g->_surfaces, (INXTexture *)t);" in softmtl
    assert "track_surface(g->_surfaces, (INXTexture *)a.resolveTexture);" in softmtl
    source = os.path.join(HERE, "simfb", "surface_completion_test.c")
    bridge = os.path.join(HERE, "softmtl", "bridge.c")
    compiler = shlex.split(os.environ.get("CC", "cc"))
    with tempfile.TemporaryDirectory() as td:
        binary = os.path.join(td, "surface_completion_test")
        subprocess.run([*compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread", source,
                        "-D_POSIX_C_SOURCE=200809L", bridge, "-o", binary],
                       check=True, timeout=30)
        subprocess.run([binary, td], check=True, timeout=15)
        metallib = os.environ.get("INIX_QUARTZCORE_METALLIB")
        if metallib:
            test_quartz_screenshot(Path(td), Path(binary), Path(metallib).resolve(), compiler)


def test_quartz_screenshot(work, writer, metallib, compiler):
    assert metallib.is_file(), metallib
    assert "lvp_icd" in os.environ.get("VK_DRIVER_FILES", ""), "set VK_DRIVER_FILES to the Lavapipe ICD"
    metal = Path(HERE).parent / "metal-linux"
    host = Path(HERE) / "softmtl"
    subprocess.run([*compiler, "-std=c11", "-D_POSIX_C_SOURCE=200809L", "-O2", "-fPIC", "-shared",
                    "-pthread", "-o", work / "bridge717.so", host / "bridge.c"], check=True, timeout=30)
    subprocess.run(["sh", host / "hostbuild.sh", work / "mtlhost"], check=True, timeout=60)
    cache = Path(os.environ.get("INIX_AIR_CACHE", work / "air-cache"))
    cache.mkdir(parents=True, exist_ok=True)
    jobs = os.environ.get("INIX_AIR_JOBS") or str(max(1, len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)))
    for bounds in ("0", "2"):
        env = {**os.environ, "INIX_MTL_BOUNDS": bounds, "LP_NATIVE_VECTOR_WIDTH": "256",
               "INIX_MTL_TMPDIR": str(work), "INIX_AIR_CACHE": str(cache), "INIX_AIR_JOBS": jobs}
        print(f"QuartzCore screenshot on Lavapipe, bounds mode {bounds}", flush=True)
        subprocess.run([sys.executable, "-IB", metal / "bridge717.py", "quartz-screenshot", work,
                        metallib, work / f"bounds-{bounds}", writer], env=env, check=True, timeout=310)


def test_mtlhost_and_liveblur793_safety():
    softmtl = open(SOFTMTL_M).read()
    mtlhost = open(os.path.join(HERE, "softmtl", "mtlhost.c")).read()
    inixmtl = open(os.path.join(HERE, "..", "metal-linux", "runtime", "inixmtl.c")).read()
    liveblur = open(os.path.join(HERE, "run_liveblur793.sh")).read()

    # setViewport: must emit MR_VIEWPORT for all render passes (not only rate-mapped passes).
    assert '!_seg->_rateMapped' not in softmtl, "softmtl.m still restricts setViewport: to rate-mapped passes"
    assert '[self note:"setViewport"]' not in softmtl, "softmtl.m still logs ignored setViewport"
    assert "seg_rec(_seg, MR_VIEWPORT, &viewport, sizeof viewport, NULL, 0);" in softmtl
    assert "- (void)setViewports:(const MTLViewport *)v count:(NSUInteger)c" in softmtl
    assert "case MR_VIEWPORT:" in mtlhost and "r.len != sizeof viewport" in mtlhost
    assert "im_cmd_set_viewport(c, viewport.x, viewport.y, viewport.width, viewport.height, viewport.near, viewport.far);" in mtlhost
    assert "void im_cmd_set_viewport(IMCmd *c, double x, double y, double width, double height, double near, double far)" in inixmtl
    assert "if (!c->rate_count) vkCmdSetViewport(c->cb, 0, 1, &c->viewport);" in inixmtl
    assert "c->scissor_set = c->viewport_set = 0;" in inixmtl

    # Function constants must not be truncated at 32 (QuartzCore fixed_frag_lpf_cpf uses 60+).
    assert "IMConstant vals[32]" not in mtlhost, "mtlhost.c still caps function constants at 32"
    assert "nv < 32" not in mtlhost, "mtlhost.c still caps function constant loop at 32"
    assert "FConst consts[32]" not in inixmtl, "inixmtl.c still caps LibFn consts at 32"
    assert "IMConstant vals[32]" not in inixmtl, "inixmtl.c still caps IMFunction vals at 32"
    assert "#define SPEC_MAX" not in inixmtl, "inixmtl.c still uses fixed SPEC_MAX"
    assert "stage >= 0 && stage < 5 && slot >= 0 && slot < 128" in inixmtl, "im_cmd_set_texture must bounds-check stage"
    assert "stage >= 0 && stage < 5 && slot >= 0 && slot < 16" in inixmtl, "im_cmd_set_sampler must bounds-check stage"

    # IOSurface writeback must only touch textures bound for writing, never read-only sampled inputs.
    assert "static void seg_mark_tex_written(INXSeg *g, id<MTLTexture> tex)" in softmtl
    assert "if ([writeback containsObject:t]) {" in softmtl
    assert "if (written) [writeback addObject:t];" in softmtl
    assert "seg_mark_tex_written(g, t);" in softmtl
    assert "seg_mark_tex_written(g, a.resolveTexture);" in softmtl

    # liveblur793 must scope INIX_SOFTMTL_GPU to backboardd, monitor mtlhost liveness, keep sfb frames, and dump mtlhost.log on failure.
    assert 'export INIX_SOFTMTL_GPU=' not in liveblur, "run_liveblur793.sh must not export INIX_SOFTMTL_GPU globally"
    assert 'INIX_SOFTMTL_GPU=$work/gpu' in liveblur, "run_liveblur793.sh must pass INIX_SOFTMTL_GPU to backboardd"
    assert 'INIX_SFB_KEEP=' in liveblur, "run_liveblur793.sh must enable INIX_SFB_KEEP for frame diagnostics"
    assert 'ALIVE=${BLUR793_ALIVE:-240}' in liveblur, "run_liveblur793.sh must set ALIVE ceiling to 240s"
    assert 'TIMEOUT=${BLUR793_TIMEOUT:-1500}' in liveblur, "run_liveblur793.sh must set TIMEOUT default to 1500s"
    assert '--done-file "$work/.frame-ready"' in liveblur, "run_liveblur793.sh must pass --done-file to sim-launch"
    assert 'tail -n 100 "$work/mtlhost.log"' in liveblur, "run_liveblur793.sh must dump mtlhost.log on failure"
    assert 'kill -0 "$host"' in liveblur, "run_liveblur793.sh must monitor mtlhost liveness"

    blurprobe = open(os.path.join(HERE, "fixtures", "blurprobe793.m")).read()
    assert "scheduledTimerWithTimeInterval:1.0" in blurprobe, "blurprobe793.m must schedule repeating swap-pulse timer"
    assert "CGRectMake(0.0, 0.0, 1.0, 1.0)" in blurprobe, "blurprobe793.m must place 1x1 pulse view at (0, 0)"

    # Exercise the inline frame-ready watcher against partial, black, and rendered BGRA frames.
    import struct
    import time

    marker = "<<'FRAME_WATCH_PY' &\n"
    assert marker in liveblur, "run_liveblur793.sh missing FRAME_WATCH_PY watcher"
    watcher_src = liveblur.split(marker, 1)[1].split("\nFRAME_WATCH_PY\n", 1)[0]

    def write_sfb(path, w, h, fmt_bytes, left_rgb, right_rgb):
        pf = int.from_bytes(fmt_bytes, "big")
        bpr = w * 4
        hdr = struct.pack("<5I", 0x46424653, w, h, bpr, pf)
        row = bytearray(bpr)
        for x in range(w):
            r, g, b = left_rgb if x < w // 2 else right_rgb
            o = x * 4
            if fmt_bytes == b"BGRA":
                row[o:o + 4] = bytes((b, g, r, 255))
            else:
                row[o:o + 4] = bytes((r, g, b, 255))
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(hdr + bytes(row) * h)
        os.replace(tmp, path)

    with tempfile.TemporaryDirectory() as td:
        frames = os.path.join(td, "frames")
        os.makedirs(frames)
        done_file = os.path.join(td, ".frame-ready")
        raw_path = os.path.join(frames, "sfbframe-1-last.raw")
        # Start with a truncated/partial file to verify the watcher does not crash or trigger early.
        open(raw_path, "wb").write(b"SFBF\x00\x00")
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", watcher_src, frames, done_file, str(os.getpid()), "0.05", "0.05"]
        )
        try:
            time.sleep(0.15)
            assert proc.poll() is None, "frame watcher exited on partial .raw file"
            assert not os.path.exists(done_file), "frame watcher triggered on partial .raw file"

            # Valid black frame must not trigger done_file.
            write_sfb(raw_path, 20, 20, b"BGRA", (0, 0, 0), (0, 0, 0))
            time.sleep(0.15)
            assert proc.poll() is None, "frame watcher exited on black frame"
            assert not os.path.exists(done_file), "frame watcher triggered on black frame"

            # Intermediate fade-in frame (below Step 5 >= 220 / <= 35 thresholds) must not trigger done_file.
            write_sfb(raw_path, 20, 20, b"BGRA", (210, 0, 0), (0, 0, 210))
            time.sleep(0.15)
            assert proc.poll() is None, "frame watcher exited on intermediate fade frame"
            assert not os.path.exists(done_file), "frame watcher triggered on intermediate fade frame"

            # Rendered red/blue BGRA frame must touch done_file and exit 0.
            write_sfb(raw_path, 20, 20, b"BGRA", (255, 0, 0), (0, 0, 255))
            assert proc.wait(timeout=5) == 0, "frame watcher did not exit 0 after rendered frame"
            assert os.path.exists(done_file), "frame watcher did not touch done_file"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def main():
    test_iosurf_gen_and_source()
    test_softmtl_source()
    test_softmtl_build_script()
    test_simlaunch_gpu_wiring()
    test_capture_completion()
    test_mtlhost_and_liveblur793_safety()
    print("selftest_simgpu791: ok (6/6)")


if __name__ == "__main__":
    main()
