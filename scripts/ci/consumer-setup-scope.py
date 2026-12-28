#!/usr/bin/env python3
"""10.INIX-858, 13.INIX-933, 10.INIX-918: consumer-setup-scope.py   select which consumer-setup.yml jobs and lanes a change needs.

Modes:
  consumer-setup-scope.py WORKFLOW [FILE...]              print "setup=true" or "setup=false" (legacy boolean mode)
  consumer-setup-scope.py --plan WORKFLOW [--all] [FILE...]   print GITHUB_OUTPUT lines for every job and matrix lane
  consumer-setup-scope.py --gate --dxinputs-selftest BOOL --dxinputs-toolchain BOOL --dxinputs-qemu BOOL \
      --dxinputs-xcodeproj BOOL --dxinputs-rust BOOL --dxinputs-tauri BOOL --dxinputs-xcodegen BOOL \
      --dxinputs-cocoapods BOOL --dxinputs-protobuf BOOL --dxroot BOOL --simroot BOOL \
      --sample-lanes JSON --seed-sample-lanes JSON --tauri-lanes JSON \
      --darwin-only BOOL --timing BOOL --result JOB=RESULT ...   verify every selected job succeeded and every unselected job was skipped
  consumer-setup-scope.py --self-test WORKFLOW            run offline self-tests on fixed cases and the real workflow

Every pull_request path of consumer-setup.yml maps to the narrowest set of jobs and lanes that test it.
Shared inputs (setup action, workflow file, shared scripts, SDK pins) and any unmapped pull_request path fall back
to the full suite (fail-closed: never a silent skip). Files are read from stdin, one per line, when none are given.
An empty file list selects the full suite (nothing to judge by, so everything runs).
"""
import fnmatch, json, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tauri-apple"))
from spctl929 import INPUTS as SPCTL_INPUTS, spctl_inputs

SAMPLE_LANES = (
    # Put groups with the longest observed jobs first in the matrix.
    {"lane": "appshot", "simulator": "true", "timeout": 45},
    {"lane": "xcbuild", "simulator": "true", "timeout": 30},
    {"lane": "projgen", "simulator": "true", "timeout": 30},
    {"lane": "build", "simulator": "false", "timeout": 30},
    {"lane": "darwinapps", "simulator": "false", "timeout": 30},
    {"lane": "simrun", "simulator": "true", "timeout": 20},
    {"lane": "simsvc", "simulator": "true", "timeout": 20},
    {"lane": "simlaunch", "simulator": "true", "timeout": 20},
    {"lane": "springboard", "simulator": "true", "timeout": 30},
    {"lane": "siminput", "simulator": "true", "timeout": 30},
    {"lane": "iosnap", "simulator": "true", "timeout": 30},
    {"lane": "simaccept466-share", "simulator": "true", "timeout": 30},
    {"lane": "simaccept466-safari", "simulator": "true", "timeout": 30},
    {"lane": "cargodarwin", "simulator": "false", "timeout": 20},
    {"lane": "cargoios", "simulator": "true", "timeout": 20},
)
ALL_SAMPLE = tuple(x["lane"] for x in SAMPLE_LANES)
SIM_SAMPLE = tuple(x["lane"] for x in SAMPLE_LANES if x["simulator"] == "true")
CHECK_SH_LANES = tuple(x["lane"] for x in SAMPLE_LANES if not x["lane"].startswith("cargo") and not x["lane"].startswith("simaccept466"))
SEED_LANES = ("springboard", "siminput", "iosnap", "pingshot", "simaccept466-share", "simaccept466-safari")

TAURI_LANES = (
    {"lane": "tauri2", "cli": "2.12.4", "timeout": 20},
    {"lane": "tauri3", "cli": "3.0.0-alpha.4", "timeout": 20},
    {"lane": "ios", "cli": "3.0.0-alpha.4", "timeout": 25},
    {"lane": "tauri2run", "cli": "2.12.4", "simulator": "false", "timeout": 45},
)
ALL_TAURI = tuple(x["lane"] for x in TAURI_LANES)

# Expand each selected check group into its independent Runwarden jobs.
SAMPLE_SHARDS = {
    "build": ({"lane": "sdks"}, {"lane": "darwinrun"}),
    "darwinapps": ({"lane": "darwinservices"}, {"lane": "darwinwebkit"}),
    "simrun": ({"lane": "simrun"}, {"lane": "simprefs"}),
    "simsvc": ({"lane": "simservices"}, {"lane": "simrender"}),
    "simlaunch": ({"lane": "simapp"}, {"lane": "simdevice"}),
    "xcbuild": ({"lane": "xctest"}, {"lane": "xcarchive", "simulator": "false"}),
    "projgen": ({"lane": "projgenrun"}, {"lane": "pingshot"}),
    "appshot": ({"lane": "snapshot"}, {"lane": "wkhost"}),
}
TAURI_SHARDS = {
    "ios": ({"lane": "iosarchive", "phase": "archive"}, {"lane": "iossign", "phase": "sign"}, {"lane": "iosrefuse", "phase": "refuse"}, {"lane": "pods"}),
    "tauri2run": (
        {"lane": "tauritar", "archive": "targz"},
        {"lane": "tauridmg", "archive": "dmg"},
        {"lane": "tauripolicy"},
        {"lane": "tauriupdate"},
    ),
}


def matrix(entries, selected, shards, seed_only=None):
    rows = []
    for entry in entries:
        for shard in shards.get(entry["lane"], ({},)):
            if entry["lane"] not in selected and shard.get("lane") not in selected:
                continue
            row = {**entry, **shard}
            is_seed = row["lane"] in SEED_LANES
            if seed_only is True and not is_seed:
                continue
            if seed_only is False and is_seed:
                continue
            rows.append(row)
    return rows


# Shared inputs: any change here runs the full suite (every job and lane).
FULL_SUITE_PATTERNS = (
    ".github/actions/setup/**",
    ".github/workflows/consumer-setup.yml",
    "scripts/ci/consumer-setup-scope.py",
    "scripts/ci/xcode-inputs.sh",
    "scripts/ci/common.sh",
    "scripts/ci/linux-host.sh",
    "scripts/ci/common-transport.sh",
    "scripts/ci/darwin_bundle.py",
    "scripts/ci/darwin-ld64-trampoline.sh",
    "scripts/ci/oras-replica*.sh",
    "scripts/ci/oras-replica*.py",
    "scripts/ci/root-unpack.sh",
    "scripts/ci/layerstream.py",
    "scripts/ci/toolchains-inputs.sh",
    "scripts/ci/toolchains.lock",
    "scripts/ci/shims/**",
    "scripts/ci/pip-fsapfs.txt",
    "scripts/ci/pip-build.txt",
    "scripts/ci/numpy-requirements.txt",
    "scripts/ci/numpy-wheels.txt",
    "scripts/sdk/**",
)

# Ordered narrow rules: (glob_patterns, selection_dict).
# First matching rules are unioned across all changed files. Any file that matches consumer-setup.yml's
# pull_request.paths but matches no rule below falls back to the full suite (fail-closed).
NARROW_RULES = (
    # Offline self-tests that run inside dxinputs-selftest only
    (
        (
            "scripts/ci/selftest_oras*.py",
            "scripts/ci/selftest_layerstream.py",
            "scripts/ci/selftest_simroot_layout.py",
            "scripts/ci/selftest_sb_lsd_seed.py",
            "scripts/ci/selftest_cache_keys_and_dxinputs.py",
            "scripts/ci/selftest_metal_and_darwin_run_inputs.py",
            "scripts/darwinuser/selftest_cryptex.py",
        ),
        {"dxinputs_selftest": True},
    ),
    # mo-12zzrk: standalone Metal toolchain and darwin-run bundle recipes
    (
        ("scripts/ci/metal-toolchain-inputs.sh",),
        {"metal_toolchain": True},
    ),
    (
        ("scripts/ci/darwin-run-inputs.sh",),
        {"darwin_run": True},
    ),
    # spctl add-on root lists (dxroot-spctl-inputs.sh only, before scripts/darwinuser/root/**)
    (
        ("scripts/darwinuser/root/spctl929*.txt",),
        {"tauri": ("tauri2run",)},
    ),
    # Darwin root reader and stall bound (hashed by both dxroot-inputs.sh and dxroot-spctl-inputs.sh)
    (
        (
            "scripts/darwinuser/sysvol.py",
            "scripts/darwinuser/stallbound.py",
        ),
        {"sample": ALL_SAMPLE, "tauri": ("tauri2run",), "darwin_only": True, "metal_toolchain": True},
    ),
    # Core dxrun / qemu / dxtrap / Darwin root (all sample lanes + tauri2run + darwin-only; not tauri2/tauri3/ios)
    (
        (
            "scripts/darwinuser/build.sh",
            "scripts/darwinuser/broker.sh",
            "scripts/darwinuser/dxrun/**",
            "scripts/darwinuser/run.sh",
            "scripts/darwinuser/session.sh",
            "scripts/darwinuser/machbroker/**",
            "scripts/darwinuser/qemu/**",
            "scripts/darwinuser/dxtrap/**",
            "scripts/darwinuser/fetchroot.sh",
            "scripts/darwinuser/mkroot.py",
            "scripts/darwinuser/sysvol_stream.py",
            "scripts/darwinuser/cryptex_check.sh",
            "scripts/darwinuser/root/**",
        ),
        {"sample": ALL_SAMPLE, "tauri": ("tauri2run",), "darwin_only": True, "metal_toolchain": True, "darwin_run": True},
    ),
    # dxqemu / dxroot registry recipes also affect setup download timing
    (
        (
            "scripts/ci/dxqemu-inputs.sh",
            "scripts/ci/dxroot-inputs.sh",
        ),
        {"sample": ALL_SAMPLE, "tauri": ("tauri2run",), "darwin_only": True, "timing": True},
    ),
    # Simulator runtime core
    (
        ("scripts/darwinuser/fetchsim.sh",),
        {"sample": SIM_SAMPLE},
    ),
    (
        (
            "scripts/ci/simroot-inputs.sh",
            "scripts/ci/simroot-layout.sh",
        ),
        {"sample": SIM_SAMPLE, "timing": True},
    ),
    # Host-side self-tests run in darwinrun before setup.
    (
        (
            "scripts/darwinuser/psynch877_test.*",
            "scripts/darwinuser/lshost_spool_guard_test.*",
            "scripts/darwinuser/netif943_test.*",
            "scripts/darwinuser/mktimer949_test.*",
            "scripts/darwinuser/xpcindex952_test.py",
        ),
        {"sample": ("darwinrun",)},
    ),
    # Darwin build and runtime checks
    (
        (
            "scripts/darwinuser/launchctl.py",
            "scripts/darwinuser/launchd751*",
            "scripts/darwinuser/fixtures/agent751.c",
            "docs/research/artifacts/inix-751/**",
            "scripts/darwinuser/fixtures/forkrace.c",
            "scripts/darwinuser/fixtures/portnames945.c",
            "scripts/darwinuser/fixtures/cgevent804.c",
        ),
        {"sample": ("build",)},
    ),
    # The build lane uses wshost through darwin-run for macOS self-tests and XCTest.
    (
        (
            "scripts/darwinuser/ws752/wshost.c",
            "scripts/darwinuser/ws752/wsdata.h",
            "scripts/darwinuser/ws752/wstxn.h",
        ),
        {"sample": ("build", "darwinapps"), "darwin_run": True},
    ),
    # Darwin app and service checks
    (
        (
            "scripts/darwinuser/ws752/**",
            "examples/test-apps/macOS/**",
            "scripts/darwinuser/mac688.py",
            "docs/research/artifacts/inix-752/**",
            "scripts/darwinuser/fixtures/xpcsvc814.c",
            "scripts/darwinuser/xpcsvc814_linux.sh",
            "scripts/darwinuser/fixtures/brokerfeat.c",
            "scripts/darwinuser/fixtures/sys814.c",
            "scripts/darwinuser/sys814_linux.sh",
            "scripts/darwinuser/wk927_linux.sh",
            "docs/research/artifacts/inix-render-plan/wkprobe.m",
            "scripts/darwinuser/wk749_linux.sh",
            "scripts/darwinuser/wk749_snap.py",
            "scripts/darwinuser/selftest_wk749.py",
            "docs/research/artifacts/inix-render-plan/wkpage.m",
            "docs/research/artifacts/inix-render-plan/mac-wkpage-*.png",
        ),
        {"sample": ("darwinapps",)},
    ),
    # simrun lane only
    (
        (
            "scripts/darwinuser/simxctest.sh",
            "scripts/darwinuser/fixtures/dtimer790.c",
            "scripts/darwinuser/fixtures/iosurf.c",
            "scripts/darwinuser/prefs862*",
            "scripts/darwinuser/fixtures/prefs862.m",
            "docs/research/artifacts/inix-862/**",
        ),
        {"sample": ("simrun",)},
    ),
    # simsvc lane only
    (
        (
            "scripts/darwinuser/rbs738*",
            "scripts/darwinuser/fixtures/rbsprobe.m",
            "scripts/darwinuser/fixtures/rblaunch.m",
            "docs/research/artifacts/inix-738/**",
            "scripts/darwinuser/osservice830*",
            "scripts/darwinuser/events838.py",
            "scripts/darwinuser/fixtures/osprobe.m",
            "scripts/darwinuser/fixtures/ms830.c",
            "docs/research/artifacts/inix-830/**",
        ),
        {"sample": ("simsvc",)},
    ),
    # simlaunch lane only
    (
        (
            "scripts/darwinuser/cadisplay_eq.py",
            "docs/research/artifacts/inix-807/**",
        ),
        {"sample": ("simlaunch",)},
    ),
    # ShareSheet / VoiceOver helpers affect simlaunch (self-test) and simaccept466 (live acceptance)
    (
        ("scripts/darwinuser/vo_share815.py",),
        {"sample": ("simlaunch", "simaccept466-share", "simaccept466-safari")},
    ),
    # 10.466 live ShareSheet and Mobile Safari acceptance lanes
    (
        ("scripts/darwinuser/sim_accept466*",),
        {"sample": ("simaccept466-share", "simaccept466-safari")},
    ),
    (
        ("scripts/darwinuser/fixtures/shareprobe*",),
        {"sample": ("simaccept466-share",)},
    ),
    # appshot lane only
    (
        (
            "scripts/darwinuser/appsnap/**",
            "scripts/darwinuser/fixtures/appsnap-probe*",
            "scripts/darwinuser/fixtures/wkhost-probe*",
            "scripts/render/wkhost-lane.sh",
            "scripts/render/wkhost-dumpsym.py",
            "scripts/darwinuser/simsym.py",
        ),
        {"sample": ("appshot",)},
    ),
    # siminput lane only
    (
        (
            "scripts/darwinuser/siminput*",
            "scripts/darwinuser/sim_input.py",
            "scripts/darwinuser/sim_ui.py",
            "scripts/darwinuser/fixtures/touchprobe*",
            "docs/research/artifacts/inix-812/**",
        ),
        {"sample": ("siminput",)},
    ),
    # Seed / SpringBoard lanes
    (
        (
            "scripts/darwinuser/sb865*",
            "scripts/darwinuser/fixtures/frametap*",
            "scripts/darwinuser/simbridge/**",
            "scripts/darwinuser/sim_axt.py",
            "scripts/ci/sb-lsd-seed-inputs.sh",
            "docs/research/artifacts/inix-922/**",
            "docs/research/artifacts/inix-923/**",
            "docs/research/artifacts/inix-934/**",
            "docs/research/artifacts/inix-947/**",
        ),
        {"sample": SEED_LANES},
    ),
    # Visual / framebuffer / simlaunch shared inputs
    (
        ("docs/research/artifacts/inix-865/**",),
        {"sample": ("springboard", "appshot", "iosnap")},
    ),
    (
        ("docs/research/artifacts/inix-809/**",),
        {"sample": ("simlaunch", "springboard")},
    ),
    (
        ("scripts/darwinuser/fixtures/screenprobe*",),
        {"sample": ("simlaunch", "springboard", "appshot", "iosnap")},
    ),
    # PingApp comparison inputs are read by pingshot.
    (
        (
            "scripts/render/pingshot-lane.sh",
            "scripts/ci/pingshot-select.sh",
            "docs/research/artifacts/inix-912/**",
        ),
        {"sample": ("pingshot",)},
    ),
    # The comparator is shared by the screenshot and render checks.
    (
        ("scripts/darwinuser/imgcmp.py",),
        {"sample": ("darwinwebkit", "simrender", "simdevice", "springboard", "pingshot", "snapshot", "iosnap")},
    ),
    (
        (
            "scripts/darwinuser/sfbraw2png.py",
            "scripts/render/**",
        ),
        {"sample": ("simsvc", "simlaunch", "springboard", "appshot", "iosnap")},
    ),
    (
        ("scripts/darwinuser/simfb/cadence.h",),
        {"sample": ("simrun", "simlaunch", "springboard", "siminput", "appshot", "iosnap"), "darwin_run": True},
    ),
    (
        (
            "scripts/darwinuser/simfb/**",
            "scripts/darwinuser/iosurf/**",
            "scripts/darwinuser/fixtures/simfw.sh",
        ),
        {"sample": ("simrun", "simlaunch", "springboard", "siminput", "appshot", "iosnap")},
    ),
    (
        (
            "scripts/darwinuser/simlaunch.py",
            "scripts/darwinuser/coresim_catalogue.json",
            "scripts/darwinuser/fixtures/notifyhost.c",
            "scripts/darwinuser/devicetypes/**",
        ),
        {"sample": ("simlaunch", "springboard", "siminput", "iosnap", "simaccept466-share", "simaccept466-safari", "projgen", "appshot")},
    ),
    (
        (
            "scripts/darwinuser/simrun.sh",
            "scripts/darwinuser/fixtures/lshost.c",
        ),
        {"sample": ("build", "darwinapps", "simrun", "simsvc", "simlaunch", "xcbuild", "springboard", "siminput", "iosnap", "simaccept466-share", "simaccept466-safari", "projgen", "appshot", "cargoios"), "tauri": ("tauri2run",), "darwin_run": True},
    ),
    # projgen / xcodeproj / swiftbuild
    (
        (
            "examples/xcodegen-protobuf/**",
            "scripts/ci/protobuf-inputs.sh",
        ),
        {"sample": ("projgen",)},
    ),
    (
        ("scripts/ci/xcodegen-inputs.sh",),
        {"sample": ("projgen",), "tauri": ("ios",)},
    ),
    (
        (
            "scripts/xcodeproj-ingest/**",
            "scripts/swiftbuild/**",
            "scripts/ci/swiftpm-driver-inputs.sh",
            "scripts/ci/swbuild-inputs.sh",
            "scripts/ci/swift-pod-prep.sh",
            "scripts/darwinuser/fixtures/xcconfig.m",
        ),
        {"sample": ("xcbuild", "projgen"), "tauri": ("ios",)},
    ),
    # Cargo / Rust / ld64
    (
        (
            "scripts/cargo-apple/**",
            "examples/cargo-apple-probe/**",
        ),
        {"sample": ("cargodarwin", "cargoios")},
    ),
    (
        (
            "scripts/ci/rust-inputs.sh",
            "scripts/ci/ld64-inputs.sh",
            "scripts/lld-arm64e/**",
        ),
        {"sample": ("cargodarwin", "cargoios"), "tauri": ALL_TAURI},
    ),
    # Tauri / CocoaPods / spctl
    (
        ("scripts/ci/dxroot-spctl-inputs.sh",),
        {"tauri": ("tauri2run",)},
    ),
    (
        (
            "scripts/tauri-apple/spctl929*",
            "scripts/distribute/**",
            "scripts/gatekeeper/**",
            "scripts/hfsdmg/**",
            "scripts/ci/build-unless-pushed.sh",
        ),
        {"tauri": ("tauri2run",)},
    ),
    (
        ("scripts/tauri-apple/**",),
        {"tauri": ALL_TAURI},
    ),
    (
        ("examples/tauri-apple-probe/**",),
        {"tauri": ("tauri2", "tauri2run")},
    ),
    (
        ("examples/tauri-apple-probe-v3/**",),
        {"tauri": ("tauri3",)},
    ),
    (
        ("examples/tauri-ios-probe/**",),
        {"tauri": ("ios",)},
    ),
    (
        ("scripts/ci/tauri-inputs.sh",),
        {"tauri": ALL_TAURI},
    ),
    (
        (
            "scripts/cocoapods/**",
            "examples/cocoapods-probe/**",
            "scripts/ci/cocoapods-inputs.sh",
            "scripts/ci/cocoapods_lock.py",
        ),
        {"tauri": ("ios",)},
    ),
    # examples/consumer-ci
    (
        ("examples/consumer-ci/c/selftest.c",),
        {"sample": ("darwinrun",), "darwin_only": True},
    ),
    (
        (
            "examples/consumer-ci/ConsumerHostApp.xcodeproj/**",
            "examples/consumer-ci/ConsumerRenamedApp.xcodeproj/**",
            "examples/consumer-ci/ConsumerHostApp.xcarchive.txt",
        ),
        {"sample": ("xcbuild",)},
    ),
    (
        ("examples/consumer-ci/check.sh",),
        {"sample": CHECK_SH_LANES},
    ),
    (
        ("examples/consumer-ci/**",),
        {"sample": ("build", "simrun", "simlaunch", "xcbuild"), "darwin_only": True},
    ),
    # tvOS, watchOS and visionOS simulator runtimes and vm-runtime-sim-run (10.INIX-918)
    (
        (
            "scripts/ci/simrt-inputs.sh",
            "scripts/ci/selftest_simrt_inputs.py",
            "scripts/darwinuser/vmrtsim772.py",
            "examples/vm-runtime-sim-fixtures/**",
            "examples/vm-runtime-fixtures/**",
            "docs/research/artifacts/inix-245/**",
            "docs/research/artifacts/inix-441-runtime-slices.json",
        ),
        {"vmrtsim": True},
    ),
    # 14.793 Pass 6: live Lavapipe backboardd GPU blur verification (simgpu793)
    (
        (
            "scripts/darwinuser/softmtl/**",
            "scripts/metal-linux/**",
            "scripts/darwinuser/run_liveblur793.sh",
            "scripts/darwinuser/fixtures/blurprobe793*",
            "scripts/darwinuser/selftest_simgpu791.py",
        ),
        {"simgpu793": True},
    ),
    # 14.789: live VoiceOver XCUITest acceptance lane (vo789)
    (
        ("scripts/darwinuser/vo_share789_linux.sh",),
        {"vo789": True},
    ),
    # mo-4zvmmv: watchOS and visionOS simulator devices: run and UI tests of examples/sim-probe (job watchvision)
    (
        (
            "scripts/darwinuser/simdevice.sh",
            "scripts/darwinuser/uiready/**",
            "scripts/darwinuser/watchvision*",
            "scripts/darwinuser/coresim_catalogue_watchos.json",
            "scripts/darwinuser/coresim_catalogue_xros.json",
            "examples/sim-probe/**",
        ),
        {"watchvision": True},
    ),
    # mo-jd0wzg: the XCTest limits, the library for SpringBoard and the verdict helper of the lanes vo789 and xcuitest787
    (
        (
            "scripts/darwinuser/xcuitest787_limits.m",
            "scripts/darwinuser/xcuitest787_springboard.m",
            "scripts/darwinuser/xcuitest787_verdict.py",
        ),
        {"vo789": True, "xcuitest787": True},
    ),
    # 14.787: live iOS and tvOS XCUITest acceptance lanes under dxrun (xcuitest787-ios, xcuitest787-tvos)
    (
        (
            "scripts/darwinuser/xcuitest_run.py",
            "scripts/darwinuser/xcuitest787_linux.sh",
            "scripts/darwinuser/coresim_catalogue_tvos.json",
            "scripts/xctest/uitest_layout.py",
            "examples/xctest-probe/**",
            "examples/tvos-lab/**",
            "examples/shared-core/**",
            "examples/api-canaries/src/compiler_rt_shim.c",
            "scripts/bundle/**",
        ),
        {"sample": ("simapp",), "xcuitest787": True},
    ),
)


# 14.787: inputs of jobs xcuitest787-ios and xcuitest787-tvos (live iOS and tvOS XCUITest acceptance under dxrun).
XCUITEST787_PATHS = [
    ".github/workflows/consumer-setup.yml",
    "scripts/darwinuser/xcuitest_run.py",
    "scripts/darwinuser/xcuitest787_linux.sh",
    "scripts/darwinuser/coresim_catalogue_tvos.json",
    "scripts/xctest/uitest_layout.py",
    "examples/xctest-probe/**",
    "examples/tvos-lab/**",
    "examples/shared-core/**",
    "examples/api-canaries/src/compiler_rt_shim.c",
    "scripts/bundle/**",
    "scripts/darwinuser/fixtures/lshost.c",
    "scripts/darwinuser/simlaunch.py",
    "scripts/darwinuser/xcuitest787_limits.m",
    "scripts/darwinuser/xcuitest787_springboard.m",
    "scripts/darwinuser/xcuitest787_verdict.py",
    "scripts/darwinuser/dxrun/**",  # mo-jd0wzg: #1310 changed dxrun/vm.c without a run of these lanes; 5 of the next 22 tvOS runs then failed at the boot
]


# mo-4zvmmv: inputs of job watchvision (watchOS and visionOS simulator devices): the lane and its probe, the launcher, every device stand-in, the loader and the runtime recipe.
WATCHVISION_PATHS = [
    ".github/workflows/consumer-setup.yml",
    "examples/sim-probe/**",
    "examples/api-canaries/src/compiler_rt_shim.c",
    "scripts/bundle/**",
    "scripts/ci/simrt-inputs.sh",
    "scripts/ci/simroot-layout.sh",
    "scripts/darwinuser/coresim_catalogue_watchos.json",
    "scripts/darwinuser/coresim_catalogue_xros.json",
    "scripts/darwinuser/dxrun/**",
    "scripts/darwinuser/fixtures/lshost.c",
    "scripts/darwinuser/fixtures/notifyhost.c",
    "scripts/darwinuser/fixtures/simfw.sh",
    "scripts/darwinuser/fixtures/xcconfig.m",
    "scripts/darwinuser/iosurf/**",
    "scripts/darwinuser/simbridge/**",
    "scripts/darwinuser/simdevice.sh",
    "scripts/darwinuser/simfb/**",
    "scripts/darwinuser/simlaunch.py",
    "scripts/darwinuser/softmtl/**",
    "scripts/darwinuser/uiready/**",
    "scripts/darwinuser/watchvision*",
    "scripts/darwinuser/xcuitest_run.py",
    "scripts/metal-linux/**",
    "scripts/xctest/uitest_layout.py",
]


# 14.793 Pass 6: inputs of job simgpu793 (live Lavapipe backboardd GPU blur + QuartzCore tile-blur self-test).
SIMGPU793_PATHS = [
    ".github/workflows/consumer-setup.yml",
    "scripts/darwinuser/softmtl/**",
    "scripts/darwinuser/fixtures/simfw.sh",
    "scripts/darwinuser/simfb/**",
    "scripts/metal-linux/**",
    "scripts/darwinuser/run_liveblur793.sh",
    "scripts/darwinuser/fixtures/blurprobe793*",
    "scripts/darwinuser/selftest_simgpu791.py",
]


# 14.789: inputs of job vo789 (live VoiceOver XCUITest acceptance lane).
VO789_PATHS = [
    ".github/workflows/consumer-setup.yml",
    "scripts/darwinuser/vo_share815.py",
    "scripts/darwinuser/vo_share789_linux.sh",
    "scripts/darwinuser/xcuitest_run.py",
    "examples/xctest-probe/**",
    "scripts/darwinuser/fixtures/lshost.c",
    "scripts/darwinuser/simlaunch.py",
    "scripts/darwinuser/xcuitest787_limits.m",
    "scripts/darwinuser/xcuitest787_springboard.m",
    "scripts/darwinuser/xcuitest787_verdict.py",
    "scripts/darwinuser/dxrun/**",  # mo-jd0wzg, as in XCUITEST787_PATHS
]


# 10.INIX-918: the inputs of job vmrtsim: the simulator runtime recipe and its key inputs, the harness and its fixtures, the dxrun sources, the SDK scripts and the job itself.
VMRTSIM_PATHS = [
    ".github/workflows/consumer-setup.yml",
    "scripts/ci/simrt-inputs.sh",
    "scripts/ci/selftest_simrt_inputs.py",
    "scripts/ci/common.sh",
    "scripts/ci/common-transport.sh",
    "scripts/ci/simroot-layout.sh",
    "scripts/ci/pip-fsapfs.txt",
    "scripts/ci/numpy-requirements.txt",
    "scripts/darwinuser/vmrtsim772.py",
    "scripts/darwinuser/fetchsim.sh",
    "scripts/darwinuser/sysvol.py",
    "scripts/darwinuser/sysvol_stream.py",
    "scripts/darwinuser/dxrun/**",
    "examples/vm-runtime-sim-fixtures/**",
    "examples/vm-runtime-fixtures/**",
    "scripts/sdk/**",
    "docs/research/artifacts/inix-245/**",
    "docs/research/artifacts/inix-441-runtime-slices.json",
]


def pr_paths(workflow):
    out, inside = [], False
    for line in open(workflow, encoding="utf-8"):
        if re.match(r"^  pull_request:\s*$", line):
            inside = True
            continue
        if inside:
            m = re.match(r"^      - (\S+)\s*$", line)
            if m:
                out.append(m.group(1))
            elif re.match(r"^  \S", line):
                break
    return out


def glob_match(path, pattern):
    """GitHub-style path match: ** crosses /, * stays within a segment."""
    rx = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")
    return re.fullmatch(rx, path) is not None


def setup(files, paths):
    if not files:
        return True
    return any(glob_match(f, p) for f in files for p in paths)


DXINPUTS_JOBS = (
    ("dxinputs-selftest", "dxinputs_selftest"),
    ("dxinputs-toolchain", "dxinputs_toolchain"),
    ("dxinputs-qemu", "dxinputs_qemu"),
    ("dxinputs-xcodeproj", "dxinputs_xcodeproj"),
    ("dxinputs-rust", "dxinputs_rust"),
    ("dxinputs-tauri", "dxinputs_tauri"),
    ("dxinputs-xcodegen", "dxinputs_xcodegen"),
    ("dxinputs-cocoapods", "dxinputs_cocoapods"),
    ("dxinputs-protobuf", "dxinputs_protobuf"),
)


def full_plan():
    return {
        "setup": True,
        "dxinputs_selftest": True,
        "dxinputs_toolchain": True,
        "dxinputs_qemu": True,
        "dxinputs_xcodeproj": True,
        "dxinputs_rust": True,
        "dxinputs_tauri": True,
        "dxinputs_xcodegen": True,
        "dxinputs_cocoapods": True,
        "dxinputs_protobuf": True,
        "dxroot": True,
        "dxspctl": True,
        "metal_toolchain": True,
        "darwin_run": True,
        "simroot": True,
        "simrt": True,
        "vmrtsim": True,
        "simgpu793": True,
        "vo789": True,
        "xcuitest787": True,
        "watchvision": True,
        "sbseed": True,
        "sample_lanes": matrix(SAMPLE_LANES, ALL_SAMPLE, SAMPLE_SHARDS, seed_only=False),
        "seed_sample_lanes": matrix(SAMPLE_LANES, ALL_SAMPLE, SAMPLE_SHARDS, seed_only=True),
        "tauri_lanes": matrix(TAURI_LANES, ALL_TAURI, TAURI_SHARDS),
        "darwin_only": True,
        "timing": True,
    }


def empty_plan():
    return {
        "setup": False,
        "dxinputs_selftest": False,
        "dxinputs_toolchain": False,
        "dxinputs_qemu": False,
        "dxinputs_xcodeproj": False,
        "dxinputs_rust": False,
        "dxinputs_tauri": False,
        "dxinputs_xcodegen": False,
        "dxinputs_cocoapods": False,
        "dxinputs_protobuf": False,
        "dxroot": False,
        "dxspctl": False,
        "metal_toolchain": False,
        "darwin_run": False,
        "simroot": False,
        "simrt": False,
        "vmrtsim": False,
        "simgpu793": False,
        "vo789": False,
        "xcuitest787": False,
        "watchvision": False,
        "sbseed": False,
        "sample_lanes": [],
        "seed_sample_lanes": [],
        "tauri_lanes": [],
        "darwin_only": False,
        "timing": False,
    }


def plan_for(files, paths, force_all=False):
    """Return the job and lane plan for `files` (None or empty -> full suite)."""
    if force_all or not files:
        return full_plan()
    if not setup(files, paths):
        return empty_plan()

    sample_set, tauri_set = set(), set()
    dxinputs_selftest = dxroot = metal_toolchain = darwin_run = simroot = simrt = vmrtsim_sel = simgpu793_sel = vo789_sel = xcuitest787_sel = watchvision_sel = sbseed = darwin_only = timing = False
    dxspctl = bool(spctl_inputs(files))

    for f in files:
        if not any(glob_match(f, p) for p in paths):
            continue
        if any(glob_match(f, p) for p in FULL_SUITE_PATTERNS):
            return full_plan()
        if any(glob_match(f, p) for p in VMRTSIM_PATHS):
            vmrtsim_sel = True
        if any(glob_match(f, p) for p in SIMGPU793_PATHS):
            simgpu793_sel = True
        if any(glob_match(f, p) for p in VO789_PATHS):
            vo789_sel = True
        if any(glob_match(f, p) for p in XCUITEST787_PATHS):
            xcuitest787_sel = True
        if any(glob_match(f, p) for p in WATCHVISION_PATHS):
            watchvision_sel = True
        matched = False
        for pats, sel in NARROW_RULES:
            if any(glob_match(f, p) for p in pats):
                matched = True
                sample_set.update(sel.get("sample", ()))
                tauri_set.update(sel.get("tauri", ()))
                dxinputs_selftest = dxinputs_selftest or sel.get("dxinputs_selftest", False)
                dxroot = dxroot or sel.get("dxroot", False)
                metal_toolchain = metal_toolchain or sel.get("metal_toolchain", False)
                darwin_run = darwin_run or sel.get("darwin_run", False)
                simroot = simroot or sel.get("simroot", False)
                simrt = simrt or sel.get("simrt", False)
                vmrtsim_sel = vmrtsim_sel or sel.get("vmrtsim", False)
                simgpu793_sel = simgpu793_sel or sel.get("simgpu793", False)
                vo789_sel = vo789_sel or sel.get("vo789", False)
                xcuitest787_sel = xcuitest787_sel or sel.get("xcuitest787", False)
                watchvision_sel = watchvision_sel or sel.get("watchvision", False)
                sbseed = sbseed or sel.get("sbseed", False)
                darwin_only = darwin_only or sel.get("darwin_only", False)
                timing = timing or sel.get("timing", False)
                break
        if not matched:
            # Fail-closed: an unmapped pull_request path runs the full suite.
            return full_plan()

    sample_lanes = matrix(SAMPLE_LANES, sample_set, SAMPLE_SHARDS, seed_only=False)
    seed_sample_lanes = matrix(SAMPLE_LANES, sample_set, SAMPLE_SHARDS, seed_only=True)
    tauri_lanes = matrix(TAURI_LANES, tauri_set, TAURI_SHARDS)

    all_sample_names = {x["lane"] for x in sample_lanes + seed_sample_lanes}
    all_tauri_names = {x["lane"] for x in tauri_lanes}

    # Derive required input and seed jobs from selected lanes.
    if seed_sample_lanes or simgpu793_sel or vo789_sel or xcuitest787_sel:
        sbseed = True
    if vmrtsim_sel or xcuitest787_sel or watchvision_sel:
        simrt = True
    dxinputs_toolchain = bool(
        all_sample_names or all_tauri_names or darwin_only or timing or sbseed
        or vmrtsim_sel or simgpu793_sel or vo789_sel or xcuitest787_sel or watchvision_sel or darwin_run
    )
    dxinputs_qemu = bool(
        (all_sample_names - {"sdks", "xcarchive"})
        or (all_tauri_names & {"tauritar", "tauridmg", "tauripolicy", "tauriupdate"})
        or darwin_only or timing or sbseed or vmrtsim_sel or simgpu793_sel or vo789_sel or xcuitest787_sel or watchvision_sel
    )
    dxinputs_xcodeproj = bool(
        (all_sample_names & {"xctest", "xcarchive", "projgenrun", "pingshot", "cargodarwin", "cargoios"})
        or (all_tauri_names & {"iosarchive", "iossign", "iosrefuse", "pods"})
        or timing
    )
    dxinputs_rust = bool(
        (all_sample_names & {"projgenrun", "pingshot", "cargodarwin", "cargoios"})
        or (all_tauri_names - {"pods"})
        or timing
    )
    dxinputs_tauri = bool(
        (all_sample_names & {"projgenrun", "pingshot", "cargodarwin", "cargoios"})
        or (all_tauri_names - {"pods"})
        or timing
    )
    dxinputs_xcodegen = bool(
        (all_sample_names & {"projgenrun", "pingshot", "cargodarwin", "cargoios"})
        or (all_tauri_names & {"iosarchive", "iossign", "iosrefuse"})
        or timing
    )
    dxinputs_cocoapods = "pods" in all_tauri_names
    dxinputs_protobuf = bool(all_sample_names & {"projgenrun", "pingshot"})
    if sample_lanes or "tauri2run" in tauri_set or darwin_only or timing or sbseed or vmrtsim_sel or simgpu793_sel or vo789_sel or xcuitest787_sel or watchvision_sel:
        dxroot = True
    if any(x["simulator"] == "true" for x in sample_lanes) or timing or sbseed or simgpu793_sel or vo789_sel or xcuitest787_sel:
        simroot = True

    any_work = bool(
        dxinputs_selftest or dxinputs_toolchain or dxinputs_qemu or dxinputs_xcodeproj
        or dxinputs_rust or dxinputs_tauri or dxinputs_xcodegen or dxinputs_cocoapods or dxinputs_protobuf
        or dxroot or dxspctl or metal_toolchain or darwin_run or simroot or simrt or vmrtsim_sel or simgpu793_sel or vo789_sel
        or xcuitest787_sel or watchvision_sel or sbseed or sample_lanes or tauri_lanes or darwin_only or timing
    )
    return {
        "setup": any_work,
        "dxinputs_selftest": dxinputs_selftest,
        "dxinputs_toolchain": dxinputs_toolchain,
        "dxinputs_qemu": dxinputs_qemu,
        "dxinputs_xcodeproj": dxinputs_xcodeproj,
        "dxinputs_rust": dxinputs_rust,
        "dxinputs_tauri": dxinputs_tauri,
        "dxinputs_xcodegen": dxinputs_xcodegen,
        "dxinputs_cocoapods": dxinputs_cocoapods,
        "dxinputs_protobuf": dxinputs_protobuf,
        "dxroot": dxroot,
        "dxspctl": dxspctl,
        "metal_toolchain": metal_toolchain,
        "darwin_run": darwin_run,
        "simroot": simroot,
        "simrt": simrt,
        "vmrtsim": vmrtsim_sel,
        "simgpu793": simgpu793_sel,
        "vo789": vo789_sel,
        "xcuitest787": xcuitest787_sel,
        "watchvision": watchvision_sel,
        "sbseed": sbseed,
        "sample_lanes": sample_lanes,
        "seed_sample_lanes": seed_sample_lanes,
        "tauri_lanes": tauri_lanes,
        "darwin_only": darwin_only,
        "timing": timing,
    }


def format_plan(plan):
    lines = []
    for k, v in plan.items():
        if isinstance(v, bool):
            lines.append(f"{k}={'true' if v else 'false'}")
        else:
            lines.append(f"{k}={json.dumps(v, separators=(',', ':'))}")
    return "\n".join(lines)


def gate_verdict(plan, results):
    """(ok, lines). Every selected job must succeed; every unselected job must be skipped.
    Best-effort jobs (sbseed, dxspctl) are continue-on-error and are not gated."""
    want = {"scope": "success"}
    for job, key in (
        *DXINPUTS_JOBS,
        ("dxroot", "dxroot"),
        ("metal-toolchain", "metal_toolchain"),
        ("darwin-run", "darwin_run"),
        ("simroot", "simroot"),
        ("simrt", "simrt"),
        ("vmrtsim", "vmrtsim"),
        ("simgpu793", "simgpu793"),
        ("vo789", "vo789"),
        ("xcuitest787-ios", "xcuitest787"),
        ("xcuitest787-tvos", "xcuitest787"),
        ("watchvision", "watchvision"),
        ("sample", "sample_lanes"),
        ("sample-seed", "seed_sample_lanes"),
        ("tauri", "tauri_lanes"),
        ("darwin-only", "darwin_only"),
        ("timing", "timing"),
    ):
        part = plan.get(key)
        if isinstance(part, bool):
            want[job] = "success" if part else "skipped"
        elif isinstance(part, list):
            want[job] = "success" if part else "skipped"
        else:
            want[job] = "no plan"
    lines, ok = [], True
    for job, w in want.items():
        got = results.get(job, "missing")
        good = got == w
        ok = ok and good
        lines.append(f"{'ok  ' if good else 'FAIL'} {job}: {got} (wanted {w})")
    return ok, lines


def _probe_for_pattern(pat):
    """Generate a representative concrete file path that matches a glob pattern."""
    return pat.replace("**", "sub/probe.txt").replace("*", "probe")


def vmrtsim(files):
    return setup(files, VMRTSIM_PATHS)


def self_test(workflow):
    paths = pr_paths(workflow)
    cases = [
        (["TASKS.md"], False),
        (["TASKS.md", "docs/consumer-ci.md"], False),
        (["docs/research/inix-858.md"], False),
        (["docs/research/artifacts/inix-751/mac.txt"], True),
        (["docs/research/artifacts/inix-738/mac-oracle-43577666804.txt"], True),
        (["TASKS.md", "scripts/darwinuser/dxrun/x.c"], True),
        (["README.md"], False),
        (["scripts/ci/selftest_retry911.py"], False),
        (["scripts/ci/xcode-inputs.sh"], True),
        (["scripts/darwinuser/fixtures/frametap809.c"], True),
        (["scripts/render/x.py"], True),
        (["examples/consumer-ci/check.sh", "TASKS.md"], True),
        (["go.mod", "internal/stage.go"], False),
        ([], True),
    ]
    bad = [(f, want) for f, want in cases if setup(f, paths) != want]

    workflow_text = open(workflow, encoding="utf-8").read()
    limits = {"sample": 12, "sample-seed": 6, "tauri": 6}
    for job, limit in limits.items():
        block = re.search(rf"^  {job}:\n((?:^ +.*\n|^\n)*)", workflow_text, re.M)
        if block is None or not re.search(rf"^    strategy:\n(?:^      .*\n)*^      max-parallel: {limit}$",
                                           block[1], re.M):
            bad.append(("matrix_limit", job, limit))

    first_sample = [row["lane"] for row in full_plan()["sample_lanes"][:6]]
    if first_sample != ["snapshot", "wkhost", "xctest", "xcarchive", "projgenrun", "sdks"]:
        bad.append(("first_sample_lanes", first_sample))
    # 10.INIX-918: job vmrtsim runs only for its own inputs; every path it names is also a pull_request path, so that its inputs always start this workflow
    vcases = [
        (["TASKS.md"], False),
        (["docs/research/inix-918.md"], False),
        (["scripts/render/x.py"], False),
        (["scripts/darwinuser/sb865_phases.py"], False),
        (["examples/consumer-ci/check.sh"], False),
        (["scripts/ci/simroot-inputs.sh"], False),
        (["scripts/ci/simrt-inputs.sh"], True),
        (["scripts/darwinuser/vmrtsim772.py"], True),
        (["examples/vm-runtime-sim-fixtures/a.c"], True),
        (["examples/vm-runtime-fixtures/src/asan.c"], True),
        (["scripts/darwinuser/dxrun/x.c"], True),
        (["scripts/sdk/dyldcache.py"], True),
        (["TASKS.md", "scripts/sdk/lazy_sdks.py"], True),
        ([".github/workflows/consumer-setup.yml"], True),
        ([], True),
    ]
    vbad = [(f, want) for f, want in vcases if vmrtsim(f) != want]
    unlisted = [p for p in VMRTSIM_PATHS if not any(glob_match(_probe_for_pattern(p), q) for q in paths)]
    if vbad:
        bad.append(("vmrtsim_cases", vbad))
    if unlisted:
        bad.append(("vmrtsim_unlisted", unlisted))

    # Every pull_request path must be explicitly classified (full-suite or narrow rule), never silently unmapped.
    unmapped = []
    for p in paths:
        probe = _probe_for_pattern(p)
        in_full = any(glob_match(probe, fp) for fp in FULL_SUITE_PATTERNS)
        in_narrow = any(glob_match(probe, np) for pats, _ in NARROW_RULES for np in pats)
        if not (in_full or in_narrow):
            unmapped.append(p)
    if unmapped:
        bad.append(("unmapped_pr_paths", unmapped))

    # Plan checks: narrow changes skip unrelated jobs and lanes.
    groups = {
        shard["lane"]: group
        for group, shards in (SAMPLE_SHARDS | TAURI_SHARDS).items()
        for shard in shards
    }

    def lanes_of(plan, key):
        return list(dict.fromkeys(groups.get(entry["lane"], entry["lane"]) for entry in plan[key]))

    p_none = plan_for(["TASKS.md", "docs/consumer-ci.md"], paths)
    if p_none["setup"] or any(p_none[k] for _, k in DXINPUTS_JOBS) or p_none["simrt"] or p_none["vmrtsim"] or p_none["sample_lanes"] or p_none["tauri_lanes"]:
        bad.append(("unrelated_selects_nothing", p_none))

    p_ws = plan_for(["scripts/darwinuser/ws752/wshost.c"], paths)
    if (
        lanes_of(p_ws, "sample_lanes") != ["build", "darwinapps"]
        or p_ws["tauri_lanes"] or p_ws["simroot"] or p_ws["simrt"] or p_ws["vmrtsim"] or p_ws["sbseed"] or p_ws["timing"]
        or not (p_ws["dxinputs_toolchain"] and p_ws["dxinputs_qemu"] and p_ws["dxroot"])
        or any(p_ws[k] for k in ("dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
    ):
        bad.append(("wshost_build_and_darwinapps", p_ws))

    # Check the emitted matrix rows and prerequisite jobs, including group and shard overlap.
    projgen_dx = {"dxinputs_toolchain", "dxinputs_qemu", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_protobuf"}
    base_dx = {"dxinputs_toolchain", "dxinputs_qemu"}
    shard_cases = (
        (["scripts/darwinuser/imgcmp.py"],
         ["snapshot", "darwinwebkit", "simrender", "simdevice"],
         ["pingshot", "springboard", "iosnap"], projgen_dx | {"dxroot", "simroot", "sbseed"}),
        *(
            ([path], [], ["pingshot"], projgen_dx | {"dxroot", "simroot", "sbseed"})
            for path in (
                "scripts/render/pingshot-lane.sh",
                "scripts/ci/pingshot-select.sh",
                "docs/research/artifacts/inix-912/mac-pingapp-7.png",
            )
        ),
        (["scripts/render/pingshot-lane.sh", "examples/xcodegen-protobuf/Package.resolved"],
         ["projgenrun"], ["pingshot"], projgen_dx | {"dxroot", "simroot", "sbseed"}),
        (["examples/consumer-ci/c/selftest.c"],
         ["darwinrun"], [], base_dx | {"dxroot", "darwin_only"}),
        (["scripts/darwinuser/lshost_spool_guard_test.sh"],
         ["darwinrun"], [], base_dx | {"dxroot"}),
        (["scripts/ci/selftest_sb_lsd_seed.py"],
         [], [], {"dxinputs_selftest"}),
        (["scripts/darwinuser/sim_accept466_linux.sh"],
         [], ["simaccept466-share", "simaccept466-safari"], base_dx | {"dxroot", "simroot", "sbseed"}),
        (["scripts/darwinuser/fixtures/shareprobe.m"],
         [], ["simaccept466-share"], base_dx | {"dxroot", "simroot", "sbseed"}),
        (["scripts/darwinuser/vo_share815.py"],
         ["simapp", "simdevice"], ["simaccept466-share", "simaccept466-safari"], base_dx | {"dxroot", "simroot", "sbseed", "vo789"}),
    )
    for files, sample, seed, jobs in shard_cases:
        selected = plan_for(files, paths)
        enabled = {k for k, v in selected.items() if v is True}
        if (enabled != jobs | {"setup"}
                or [x["lane"] for x in selected["sample_lanes"]] != sample
                or [x["lane"] for x in selected["seed_sample_lanes"]] != seed
                or selected["tauri_lanes"]):
            bad.append(("shard_scope", files, selected))

    p_pods = plan_for(["scripts/cocoapods/ci.py"], paths)
    if (
        lanes_of(p_pods, "tauri_lanes") != ["ios"]
        or p_pods["sample_lanes"] or p_pods["dxroot"] or p_pods["simroot"] or p_pods["simrt"] or p_pods["vmrtsim"] or p_pods["sbseed"] or p_pods["timing"]
        or not (p_pods["dxinputs_toolchain"] and p_pods["dxinputs_xcodeproj"] and p_pods["dxinputs_rust"] and p_pods["dxinputs_tauri"] and p_pods["dxinputs_xcodegen"] and p_pods["dxinputs_cocoapods"])
        or p_pods["dxinputs_qemu"] or p_pods["dxinputs_protobuf"] or p_pods["dxinputs_selftest"]
    ):
        bad.append(("cocoapods_only_tauri_ios", p_pods))

    p_cargo = plan_for(["scripts/cargo-apple/ci.py"], paths)
    if lanes_of(p_cargo, "sample_lanes") != ["cargodarwin", "cargoios"] or p_cargo["tauri_lanes"] or p_cargo["simrt"] or p_cargo["vmrtsim"] or p_cargo["sbseed"] or p_cargo["timing"] or p_cargo["darwin_only"]:
        bad.append(("cargo_only_cargo_lanes", p_cargo))

    p_t3 = plan_for(["examples/tauri-apple-probe-v3/src-tauri/src/main.rs"], paths)
    if (
        lanes_of(p_t3, "tauri_lanes") != ["tauri3"]
        or p_t3["sample_lanes"] or p_t3["dxroot"] or p_t3["simroot"] or p_t3["simrt"] or p_t3["vmrtsim"]
        or not (p_t3["dxinputs_toolchain"] and p_t3["dxinputs_rust"] and p_t3["dxinputs_tauri"])
        or any(p_t3[k] for k in ("dxinputs_qemu", "dxinputs_xcodeproj", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf", "dxinputs_selftest"))
    ):
        bad.append(("tauri3_only", p_t3))

    p_dxrun = plan_for(["scripts/darwinuser/dxrun/main.c"], paths)
    if lanes_of(p_dxrun, "sample_lanes") != [lane for lane in ALL_SAMPLE if lane not in SEED_LANES] or [x["lane"] for x in p_dxrun["seed_sample_lanes"]] != ["pingshot", "springboard", "siminput", "iosnap", "simaccept466-share", "simaccept466-safari"] or lanes_of(p_dxrun, "tauri_lanes") != ["tauri2run"] or not p_dxrun["darwin_only"] or not p_dxrun["simrt"] or not p_dxrun["vmrtsim"] or p_dxrun["timing"]:
        bad.append(("dxrun_skips_non_dxrun_tauri", p_dxrun))
    if not (p_dxrun["vo789"] and p_dxrun["xcuitest787"]):
        bad.append(("dxrun_runs_the_live_xcuitest_lanes", p_dxrun))

    p_vmrt = plan_for(["scripts/ci/simrt-inputs.sh"], paths)
    if (
        not (p_vmrt["dxinputs_toolchain"] and p_vmrt["dxinputs_qemu"] and p_vmrt["dxroot"] and p_vmrt["simrt"] and p_vmrt["vmrtsim"])
        or any(p_vmrt[k] for k in ("dxinputs_selftest", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
        or p_vmrt["simroot"] or p_vmrt["simgpu793"] or p_vmrt["sample_lanes"] or p_vmrt["tauri_lanes"] or p_vmrt["sbseed"] or p_vmrt["darwin_only"] or p_vmrt["timing"]
    ):
        bad.append(("simrt_only_vmrtsim", p_vmrt))

    p_gpu793 = plan_for(["scripts/darwinuser/run_liveblur793.sh"], paths)
    if (
        not (p_gpu793["dxinputs_toolchain"] and p_gpu793["dxinputs_qemu"] and p_gpu793["dxroot"] and p_gpu793["simroot"] and p_gpu793["sbseed"] and p_gpu793["simgpu793"])
        or any(p_gpu793[k] for k in ("dxinputs_selftest", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
        or p_gpu793["simrt"] or p_gpu793["vmrtsim"] or p_gpu793["sample_lanes"] or p_gpu793["seed_sample_lanes"] or p_gpu793["tauri_lanes"] or p_gpu793["darwin_only"] or p_gpu793["timing"]
    ):
        bad.append(("liveblur793_only_simgpu793", p_gpu793))

    p_simfb = plan_for(["scripts/darwinuser/simfb/simfb.m"], paths)
    if not p_simfb["simgpu793"] or not p_simfb["sample_lanes"] or not p_simfb["seed_sample_lanes"]:
        bad.append(("simfb_includes_simgpu793", p_simfb))

    p_vo789 = plan_for(["scripts/darwinuser/vo_share789_linux.sh"], paths)
    if (
        not (p_vo789["dxinputs_toolchain"] and p_vo789["dxinputs_qemu"] and p_vo789["dxroot"] and p_vo789["simroot"] and p_vo789["sbseed"] and p_vo789["vo789"])
        or any(p_vo789[k] for k in ("dxinputs_selftest", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
        or p_vo789["xcuitest787"]
        or p_vo789["simrt"]
        or p_vo789["vmrtsim"]
        or p_vo789["simgpu793"]
        or p_vo789["sample_lanes"]
        or p_vo789["seed_sample_lanes"]
        or p_vo789["tauri_lanes"]
        or p_vo789["darwin_only"]
        or p_vo789["timing"]
    ):
        bad.append(("vo789_only_vo_share789_linux.sh", p_vo789))

    for both_file in (
        "scripts/darwinuser/xcuitest_run.py",
        "examples/xctest-probe/Tests/UITests.swift",
    ):
        p_both = plan_for([both_file], paths)
        if (
            not (p_both["dxinputs_toolchain"] and p_both["dxinputs_qemu"] and p_both["dxroot"] and p_both["simroot"] and p_both["simrt"] and p_both["sbseed"] and p_both["vo789"] and p_both["xcuitest787"])
            or any(p_both[k] for k in ("dxinputs_selftest", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
            or [x["lane"] for x in p_both["sample_lanes"]] != ["simapp"]
            or p_both["seed_sample_lanes"]
            or p_both["vmrtsim"]
            or p_both["simgpu793"]
            or p_both["tauri_lanes"]
            or p_both["darwin_only"]
            or p_both["timing"]
        ):
            bad.append((f"vo789_and_xcuitest787_{both_file}", p_both))

    for vo_shared in ("scripts/darwinuser/simlaunch.py", "scripts/darwinuser/fixtures/lshost.c"):
        p_vs = plan_for([vo_shared], paths)
        if not (p_vs["vo789"] and p_vs["xcuitest787"] and p_vs["simrt"] and p_vs["simroot"] and p_vs["sbseed"]) or not p_vs["sample_lanes"] or not p_vs["seed_sample_lanes"]:
            bad.append((f"vo789_xcuitest787_shared_{vo_shared}", p_vs))

    for lane_file in ("scripts/darwinuser/xcuitest787_limits.m", "scripts/darwinuser/xcuitest787_springboard.m", "scripts/darwinuser/xcuitest787_verdict.py"):
        p_lf = plan_for([lane_file], paths)
        if not (p_lf["vo789"] and p_lf["xcuitest787"] and p_lf["simrt"] and p_lf["simroot"] and p_lf["sbseed"]) or any(
                p_lf[k] for k in ("sample_lanes", "seed_sample_lanes", "tauri_lanes", "vmrtsim", "simgpu793", "darwin_only", "timing")):
            bad.append((f"vo789_and_xcuitest787_only_{lane_file}", p_lf))

    vo789_unlisted = [p for p in VO789_PATHS if not any(glob_match(_probe_for_pattern(p), q) for q in paths)]
    if vo789_unlisted:
        bad.append(("vo789_unlisted", vo789_unlisted))

    for xcui_file in (
        "scripts/darwinuser/xcuitest787_linux.sh",
        "examples/tvos-lab/Sources/TVLab/App.swift",
        "examples/shared-core/Sources/ShareCore/Core.swift",
        "examples/api-canaries/src/compiler_rt_shim.c",
        "scripts/bundle/assemble.py",
    ):
        p_xcui = plan_for([xcui_file], paths)
        if (
            not (p_xcui["dxinputs_toolchain"] and p_xcui["dxinputs_qemu"] and p_xcui["dxroot"] and p_xcui["simroot"] and p_xcui["simrt"] and p_xcui["sbseed"] and p_xcui["xcuitest787"])
            or any(p_xcui[k] for k in ("dxinputs_selftest", "dxinputs_xcodeproj", "dxinputs_rust", "dxinputs_tauri", "dxinputs_xcodegen", "dxinputs_cocoapods", "dxinputs_protobuf"))
            or p_xcui["vo789"]
            or [x["lane"] for x in p_xcui["sample_lanes"]] != ["simapp"]
            or p_xcui["seed_sample_lanes"]
            or p_xcui["vmrtsim"]
            or p_xcui["simgpu793"]
            or p_xcui["tauri_lanes"]
            or p_xcui["darwin_only"]
            or p_xcui["timing"]
        ):
            bad.append((f"xcuitest787_only_xcuitest_and_simapp_{xcui_file}", p_xcui))
    p_xcui = plan_for(["scripts/darwinuser/xcuitest787_linux.sh"], paths)

    xcui_unlisted = [p for p in XCUITEST787_PATHS if not any(glob_match(_probe_for_pattern(p), q) for q in paths)]
    if xcui_unlisted:
        bad.append(("xcuitest787_unlisted", xcui_unlisted))

    for wv_file in ("scripts/darwinuser/simdevice.sh", "scripts/darwinuser/uiready/uiready.m", "scripts/darwinuser/watchvision_linux.sh", "scripts/darwinuser/coresim_catalogue_xros.json", "examples/sim-probe/SimProbe.swift"):
        p_wv = plan_for([wv_file], paths)
        if {k for k, v in p_wv.items() if v} != {"setup", "dxinputs_toolchain", "dxinputs_qemu", "dxroot", "simrt", "watchvision"}:
            bad.append((f"watchvision_only_{wv_file}", p_wv))
    for wv_shared in ("scripts/darwinuser/simlaunch.py", "scripts/darwinuser/fixtures/lshost.c", "scripts/darwinuser/dxrun/mach.c", "scripts/darwinuser/softmtl/softmtl.m", "scripts/ci/simrt-inputs.sh"):
        if not plan_for([wv_shared], paths)["watchvision"]:
            bad.append((f"watchvision_shared_{wv_shared}", wv_shared))
    wv_unlisted = [p for p in WATCHVISION_PATHS if not any(glob_match(_probe_for_pattern(p), q) for q in paths)]
    if wv_unlisted:
        bad.append(("watchvision_unlisted", wv_unlisted))

    p_sb = plan_for(["scripts/darwinuser/sb865_linux.sh"], paths)
    if p_sb["sample_lanes"] or [x["lane"] for x in p_sb["seed_sample_lanes"]] != ["pingshot", "springboard", "siminput", "iosnap", "simaccept466-share", "simaccept466-safari"] or not p_sb["sbseed"] or p_sb["simrt"] or p_sb["vmrtsim"] or p_sb["tauri_lanes"] or p_sb["timing"]:
        bad.append(("sb865_seed_lanes", p_sb))

    p_selftest = plan_for(["scripts/ci/selftest_oras_login.py"], paths)
    if (
        not p_selftest["dxinputs_selftest"]
        or any(p_selftest[k] for _, k in DXINPUTS_JOBS if k != "dxinputs_selftest")
        or p_selftest["dxroot"] or p_selftest["metal_toolchain"] or p_selftest["darwin_run"] or p_selftest["simroot"] or p_selftest["simrt"] or p_selftest["vmrtsim"] or p_selftest["sample_lanes"] or p_selftest["tauri_lanes"]
    ):
        bad.append(("selftest_only_dxinputs_selftest", p_selftest))

    p_mt = plan_for(["scripts/ci/metal-toolchain-inputs.sh"], paths)
    if (
        not p_mt["metal_toolchain"]
        or p_mt["darwin_run"] or p_mt["dxroot"] or p_mt["simroot"] or any(p_mt[k] for _, k in DXINPUTS_JOBS)
        or p_mt["sample_lanes"] or p_mt["tauri_lanes"]
    ):
        bad.append(("metal_toolchain_only", p_mt))

    p_dr = plan_for(["scripts/ci/darwin-run-inputs.sh"], paths)
    if (
        not (p_dr["darwin_run"] and p_dr["dxinputs_toolchain"])
        or p_dr["metal_toolchain"] or p_dr["dxroot"] or p_dr["simroot"]
        or any(p_dr[k] for _, k in DXINPUTS_JOBS if k != "dxinputs_toolchain")
        or p_dr["sample_lanes"] or p_dr["tauri_lanes"]
    ):
        bad.append(("darwin_run_only", p_dr))

    p_spctl = plan_for(["scripts/ci/dxroot-spctl-inputs.sh"], paths)
    if lanes_of(p_spctl, "tauri_lanes") != ["tauri2run"] or not p_spctl["dxspctl"] or p_spctl["sample_lanes"] or p_spctl["simroot"] or p_spctl["simrt"] or p_spctl["vmrtsim"]:
        bad.append(("spctl_only_tauri2run", p_spctl))

    p_probe = plan_for(["examples/tauri-apple-probe/src-tauri/src/main.rs"], paths)
    if lanes_of(p_probe, "tauri_lanes") != ["tauri2", "tauri2run"] or not p_probe["dxspctl"]:
        bad.append(("tauri2_probe_needs_dxspctl", p_probe))

    for spctl_input in SPCTL_INPUTS:
        path = spctl_input + "test-input" if spctl_input.endswith("/") else spctl_input
        p_in = plan_for([path], paths)
        if not p_in["dxspctl"] or "tauri2run" not in lanes_of(p_in, "tauri_lanes"):
            bad.append((f"spctl_scope_{path}", p_in))

    for spctl_input in (
        "scripts/darwinuser/sysvol.py",
        "scripts/darwinuser/stallbound.py",
        "scripts/darwinuser/root/spctl929.txt",
        "scripts/darwinuser/root/spctl929-data.txt",
    ):
        p_in = plan_for([spctl_input], paths)
        if not p_in["dxspctl"] or lanes_of(p_in, "tauri_lanes") != ["tauri2run"]:
            bad.append((f"dxspctl_input_{spctl_input}", p_in))

    p_full = plan_for([".github/actions/setup/setup.sh"], paths)
    if p_full != full_plan():
        bad.append(("shared_runs_full", p_full))

    p_empty = plan_for([], paths)
    if p_empty != full_plan():
        bad.append(("empty_runs_full", p_empty))

    p_unmapped = plan_for(["scripts/ci/unmapped-new-file.sh"], paths + ["scripts/ci/unmapped-new-file.sh"])
    if p_unmapped != full_plan():
        bad.append(("unmapped_fails_closed", p_unmapped))

    p_build = plan_for(["scripts/darwinuser/fixtures/forkrace.c"], paths)
    if lanes_of(p_build, "sample_lanes") != ["build"] or not p_build["dxroot"] or p_build["simroot"]:
        bad.append(("forkrace_only_build", p_build))

    if [x["lane"] for x in p_ws["sample_lanes"]] != ["sdks", "darwinrun", "darwinservices", "darwinwebkit"]:
        bad.append(("sample_groups_expand_to_all_shards", p_ws))
    if [x["lane"] for x in p_probe["tauri_lanes"]] != ["tauri2", "tauritar", "tauridmg", "tauripolicy", "tauriupdate"]:
        bad.append(("tauri_groups_expand_to_all_shards", p_probe))

    # Gate checks
    full_results = {job: "success" for job in (
        "scope", *(j for j, _ in DXINPUTS_JOBS), "dxroot", "metal-toolchain", "darwin-run", "simroot", "simrt", "vmrtsim", "simgpu793", "vo789", "xcuitest787-ios", "xcuitest787-tvos", "watchvision", "sample", "sample-seed", "tauri", "darwin-only", "timing"
    )}
    empty_results = dict.fromkeys(full_results, "skipped") | {"scope": "success"}
    pods_results = empty_results | {
        "dxinputs-toolchain": "success", "dxinputs-xcodeproj": "success", "dxinputs-rust": "success",
        "dxinputs-tauri": "success", "dxinputs-xcodegen": "success", "dxinputs-cocoapods": "success",
        "tauri": "success",
    }
    seed_results = empty_results | {
        "dxinputs-toolchain": "success", "dxinputs-qemu": "success", "dxinputs-xcodeproj": "success",
        "dxinputs-rust": "success", "dxinputs-tauri": "success", "dxinputs-xcodegen": "success",
        "dxinputs-protobuf": "success", "dxroot": "success", "simroot": "success", "sample-seed": "success",
    }
    vo789_plan = plan_for(["scripts/darwinuser/vo_share789_linux.sh"], paths)
    vo789_results = empty_results | {"dxinputs-toolchain": "success", "dxinputs-qemu": "success", "dxroot": "success", "simroot": "success", "vo789": "success"}
    xcui_results = empty_results | {"dxinputs-toolchain": "success", "dxinputs-qemu": "success", "dxroot": "success", "simroot": "success", "simrt": "success", "sample": "success", "xcuitest787-ios": "success", "xcuitest787-tvos": "success"}
    wv_results = empty_results | {"dxinputs-toolchain": "success", "dxinputs-qemu": "success", "dxroot": "success", "simrt": "success", "watchvision": "success"}
    gate_cases = (
        (p_wv, wv_results, True),
        (p_wv, wv_results | {"watchvision": "failure"}, False),
        (p_wv, wv_results | {"watchvision": "skipped"}, False),
        (full_plan(), full_results, True),
        (empty_plan(), empty_results, True),
        (p_pods, pods_results, True),
        (p_pods, pods_results | {"tauri": "failure"}, False),
        (p_pods, pods_results | {"tauri": "skipped"}, False),
        (p_pods, pods_results | {"sample": "success"}, False),
        (empty_plan(), empty_results | {"scope": "failure"}, False),
        (p_sb, seed_results, True),
        (p_sb, seed_results | {"sample-seed": "skipped"}, False),
        (vo789_plan, vo789_results, True),
        (vo789_plan, vo789_results | {"vo789": "failure"}, False),
        (vo789_plan, vo789_results | {"vo789": "skipped"}, False),
        (full_plan(), full_results | {"sample-seed": "failure"}, False),
        (p_xcui, xcui_results, True),
        (p_xcui, xcui_results | {"xcuitest787-tvos": "failure"}, False),
        (p_xcui, xcui_results | {"xcuitest787-ios": "skipped"}, False),
    )
    for plan, results, want in gate_cases:
        got, lines = gate_verdict(plan, results)
        if got != want:
            bad.append(("gate_verdict", lines))

    # Every sample lane in examples/consumer-ci/check.sh is covered by SAMPLE_LANES.
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(workflow))))
    check_sh = os.path.join(repo, "examples/consumer-ci/check.sh")
    if os.path.isfile(check_sh):
        ck_lanes = set(re.findall(r"^(\w+)\) need ", open(check_sh, encoding="utf-8").read(), re.M))
        full = full_plan()
        selected = {entry["lane"] for entry in full["sample_lanes"] + full["seed_sample_lanes"]}
        if (set(ALL_SAMPLE) | selected) != ck_lanes | {"cargodarwin", "cargoios", "simaccept466-share", "simaccept466-safari"}:
            bad.append(("sample_lanes_mismatch", (sorted(ALL_SAMPLE), sorted(ck_lanes))))

    ok = len(paths) > 20 and "docs/research/artifacts/inix-751/**" in paths and not bad
    print(f"consumer-setup-scope self-test: {len(paths)} pull_request paths, {len(cases)} scope cases, {len(vcases)} vmrtsim cases, {17 + len(shard_cases)} plan cases, {len(gate_cases)} gate cases: " + ("PASS" if ok else f"FAIL {bad}"))
    return 0 if ok else 1


def cmd_gate(argv):
    opts = {}
    results = {}
    i = 0
    while i < len(argv):
        k = argv[i]
        if k == "--result":
            job, res = argv[i + 1].split("=", 1)
            results[job] = res
            i += 2
        elif k.startswith("--"):
            opts[k[2:].replace("-", "_")] = argv[i + 1]
            i += 2
        else:
            print(f"unexpected argument: {k}", file=sys.stderr)
            return 2
    plan = {}
    for k in (*(key for _, key in DXINPUTS_JOBS), "dxroot", "metal_toolchain", "darwin_run", "simroot", "simrt", "vmrtsim", "simgpu793", "vo789", "xcuitest787", "watchvision", "darwin_only", "timing"):
        v = opts.get(k, "")
        if v in ("true", "false"):
            plan[k] = v == "true"
    for k in ("sample_lanes", "seed_sample_lanes", "tauri_lanes"):
        v = opts.get(k, "")
        if v:
            try:
                plan[k] = json.loads(v)
            except ValueError:
                pass
    ok, lines = gate_verdict(plan, results)
    print("\n".join(lines))
    return 0 if ok else 1


def main():
    a = sys.argv[1:]
    if len(a) == 2 and a[0] == "--self-test":
        return self_test(a[1])
    if a[:1] == ["--gate"]:
        return cmd_gate(a[1:])
    if a[:1] == ["--plan"]:
        rest = a[1:]
        force_all = False
        if "--all" in rest:
            force_all = True
            rest = [x for x in rest if x != "--all"]
        if not rest:
            sys.exit(__doc__)
        wf, files = rest[0], rest[1:]
        if not force_all and not files:
            files = [l.strip() for l in sys.stdin if l.strip()]
        p = plan_for(files, pr_paths(wf), force_all=force_all)
        print(format_plan(p))
        return 0
    if not a:
        sys.exit(__doc__)
    files = a[1:] or [l.strip() for l in sys.stdin if l.strip()]
    print("setup=" + ("true" if setup(files, pr_paths(a[0])) else "false"))
    print("vmrtsim=" + ("true" if vmrtsim(files) else "false"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
