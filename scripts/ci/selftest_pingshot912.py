#!/usr/bin/env python3
"""10.INIX-912: offline self-test of scripts/render/pingshot-lane.sh with a stub sim-launch (no simulator, no Mac).

The lane tests the captured Mac reference and changes to the candidate screenshot.
It also tests missing reference, wrong screenshot size and missing environment variables.
Mac capture stub: startup and scene appearance cannot take a screenshot. A later rendered frame signal permits capture.
Selection (scripts/ci/pingshot-select.sh, examples/consumer-ci/check.sh): the screenshot runs only in a release run, with a Mac reference, or when an input changed; the lane projgen
needs INIX_SIMBRIDGE only when it runs; every file of the seed key (sb-lsd-seed-inputs.sh files) counts as an input; a failed git diff runs it (never a silent skip).
"""
import base64, hashlib, os, shutil, subprocess, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LANE = os.path.join(REPO, "scripts", "render", "pingshot-lane.sh")
REFERENCE = os.path.join(REPO, "docs", "research", "artifacts", "inix-912", "mac-pingapp-48939601537.png")
W, H = 1206, 2622

sys.path.insert(0, os.path.join(REPO, "scripts", "darwinuser"))
import imgcmp


def candidate(base, capture, name):
    path = os.path.join(base, name + ".png")
    white = b"\xff" * 4
    pixels = bytearray(capture)
    if name == "blank":
        pixels[:] = white * (W * H)
    elif name == "body":
        pixels[:180 * W * 4] = b"\x00\xff\x00\xff" * (180 * W)
        pixels[500 * W * 4:600 * W * 4] = b"\xff\x00\x00\xff" * (100 * W)
    elif name == "masked":
        pixels[179 * W * 4:180 * W * 4] = b"\xff\x00\x00\xff" * W
    else:
        # Edit the text only. Keep the system chrome from the real capture.
        for y in range(1320, 1395):
            left = (y * W + 500) * 4
            right = (y * W + 706) * 4
            if name == "missing":
                pixels[left:right] = white * 206
            elif name == "altered":
                pixels[(y * W + 643) * 4:right] = white * 63
            elif name == "shifted":
                pixels[left:right] = white + capture[left:right - 4]
            elif name == "within-tolerance":
                pixels[left:right] = bytes(min(v + 8, 255) for v in capture[left:right])
            else:
                raise ValueError(name)
    imgcmp.write_png(path, W, H, pixels)
    return path


def run(base, name, source=REFERENCE, ref=True, shot=(W, H), drop=None, rendered=True):
    d = os.path.join(base, name); os.makedirs(d)
    shotsrc = os.path.join(d, "stub-shot.png")
    if shot == (W, H):
        shutil.copyfile(source, shotsrc)
    else:
        imgcmp.write_png(shotsrc, *shot, b"\xff" * (4 * shot[0] * shot[1]))
    stub = os.path.join(d, "sim-launch")
    with open(stub, "w") as command:
        command.write('''#!/bin/sh
set -eu
test "$1" = --udid
logs=$SIM_LAUNCH_HOME/$2/Logs
mkdir -p "$logs"
log=$logs/launch-dev.inix.pingapp.log
echo "PingApp: started 9 bytes" > "$log"
shift 2
test "$1" = --springboard
test "$2" = --wait-log
test "$3" = "PingApp: foreground frame rendered"
test "$4" = --wait-log-exact
test "$5" = --alive
test "$6" = 30
test "$7" = --screenshot
test "$9" = --timeout
test "${10}" = 720
shift 6
''')
        if rendered:
            command.write('echo "PingApp: foreground frame rendered" >> "$log"\n')
        else:
            command.write('echo "PingApp: foreground frame rendered (extra)" >> "$log"\n'
                          'echo "sim-launch: no line equal to the marker within --timeout" >&2\nexit 1\n')
        command.write('cp "%s" "$2"\necho "screenshot $2 %dx%d"\n'
                      % (shotsrc, shot[0], shot[1]))
    os.chmod(stub, 0o755)
    app = os.path.join(d, "PingApp.app"); os.makedirs(app); open(os.path.join(app, "PingApp"), "w").write("x")
    refdir = os.path.join(d, "ref"); os.makedirs(refdir)
    if ref: shutil.copyfile(REFERENCE, os.path.join(refdir, os.path.basename(REFERENCE)))
    env = dict(os.environ, INIX_SIM_LAUNCH=stub, INIX_SIMBRIDGE="x", INIX_SIM_FRAMEBUFFER="x", SIMROOT=d, INIX_HOME=os.path.join(d, "home"),
               PINGSHOT_REF_DIR=refdir, SB865_EVICT_WAIT="20")
    evidence = os.path.join(d, "evidence")
    env.pop("INIX_SB_LSD_SEED", None)
    env.pop("PINGSHOT_ALIVE", None)
    env.pop("PINGSHOT_TIMEOUT", None)
    env["INIX_SIM_EVIDENCE_DIR"] = evidence
    os.makedirs(env["INIX_HOME"])
    if drop: env.pop(drop)
    p = subprocess.run(["bash", LANE, app, os.path.join(d, "out")], env=env, capture_output=True, text=True, timeout=300)
    return p.returncode, p.stdout + p.stderr


def check_evidence(base, name, compared):
    evidence = os.path.join(base, name, "evidence", "pingshot")
    with open(os.path.join(evidence, "ping.png"), "rb") as result:
        with open(os.path.join(base, name, "stub-shot.png"), "rb") as source:
            assert result.read() == source.read()
    for filename in ("imgcmp.txt", "diff.png"):
        assert os.path.isfile(os.path.join(evidence, filename)) == compared


def check_preview(base, output):
    output = "\n".join(output.splitlines()[-40:])
    header = "--- pingshot preview PNG base64 (60x122, first 180 rows excluded)\n"
    payload = output.split(header)[1].split("\n--- end pingshot preview PNG base64")[0]
    assert len(payload) < 41_000
    preview = os.path.join(base, "preview.png")
    with open(preview, "wb") as f:
        f.write(base64.b64decode("".join(payload.splitlines()), validate=True))
    width, height, pixels = imgcmp.read_png(preview)
    assert (width, height) == (60, 122)
    assert pixels[:4] == b"\xff" * 4
    assert pixels[16 * width * 4:16 * width * 4 + 4] == b"\xff\x00\x00\xff"
    with open(os.path.join(base, "body", "stub-shot.png"), "rb") as f:
        assert "native Linux PNG SHA-256 " + hashlib.sha256(f.read()).hexdigest() in output


SELECT = os.path.join(REPO, "scripts", "ci", "pingshot-select.sh")
CHECK = os.path.join(REPO, "examples", "consumer-ci", "check.sh")


def select(base, name, changed=None, cold=False, ref=False, nogit=False):
    d = os.path.join(base, name); os.makedirs(d)
    env = {k: v for k, v in os.environ.items() if not k.startswith("INIX_PINGSHOT") and k != "GIT_DIR"}
    env["INIX_PINGSHOT_REF_DIR"] = d
    if ref: open(os.path.join(d, "mac-pingapp-1.png"), "w").write("x")
    if cold: env["INIX_PINGSHOT_COLD"] = "true"
    if changed is not None: env["INIX_PINGSHOT_CHANGED"] = "\n".join(changed)
    if nogit: env["GIT_DIR"] = os.path.join(d, "no-git")
    p = subprocess.run(["sh", SELECT], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    kv = dict(l.split("=", 1) for l in p.stdout.splitlines())
    return kv["INIX_PINGSHOT"], kv["INIX_CHECK_TIMEOUT"], kv["INIX_PINGSHOT_REASON"]


def check_select(base):
    assert select(base, "s-note", ["TASKS.md", "docs/consumer-ci.md"])[:2] == ("skip", "1080"), "a note starts no SpringBoard boot"
    assert select(base, "s-other", ["scripts/darwinuser/psynch877_test.sh", "scripts/cargo-apple/ci.py"])[0] == "skip"
    assert select(base, "s-cold", ["TASKS.md"], cold=True)[:2] == ("run", "1500"), "a release run takes the screenshot"
    assert select(base, "s-ref", ["TASKS.md"], ref=True)[0] == "run", "a Mac reference makes the gate binding"
    for f in ("scripts/render/pingshot-lane.sh", "scripts/ci/pingshot-select.sh", "scripts/darwinuser/imgcmp.py", "examples/xcodegen-protobuf/Package.resolved",
              "docs/research/artifacts/inix-912/mac-pingapp-5.png", "scripts/darwinuser/simfb/new-file.c", "scripts/darwinuser/simlaunch.py"):
        assert select(base, "s-" + f.replace("/", "_"), ["TASKS.md", f])[0] == "run", f
    seed = subprocess.run(["sh", os.path.join(REPO, "scripts", "ci", "sb-lsd-seed-inputs.sh"), "files"], capture_output=True, text=True, timeout=60).stdout.split()
    assert len(seed) > 20, seed
    miss = [f for f in seed if select(base, "k-" + f.replace("/", "_"), [f])[0] != "run"]
    assert not miss, ("a file of the SpringBoard seed key does not select the screenshot", miss)
    assert select(base, "s-nogit", nogit=True)[0] == "run", "no answer from git runs the screenshot"
    assert select(base, "s-empty", [])[0] == "run", "an empty file list runs it"


def check_gate(base):
    """check.sh, lane projgen: INIX_SIMBRIDGE is required only when step 15d runs. The run stops after the variable check, at the missing xcodegen."""
    home = os.path.join(base, "gate-home"); os.makedirs(os.path.join(home, "swift-sdks", "darwin.artifactbundle"))
    open(os.path.join(home, "swift-sdks", "darwin.artifactbundle", "swift-sdk.json"), "w").write("{}")
    bare = os.path.join(base, "gate-bin"); os.makedirs(bare)
    for tool in ("sh", "dirname", "mkdir", "uname", "cat", "tail"):
        src = shutil.which(tool)
        if src: os.symlink(src, os.path.join(bare, tool))
    def run(pingshot):
        env = {"PATH": bare, "INIX_HOME": home, "INIX_SWIFT_SDKS_PATH": os.path.join(home, "swift-sdks"), "CONSUMER_CI_LANE": "projgen", "SIMROOT": "x", "INIX_SIM_LAUNCH": "x",
               "INIX_SIM_FRAMEBUFFER": "x", "INIX_XCODEBUILD": "x", "INIX_PROTOBUF_DIR": "x"}
        if pingshot: env["INIX_PINGSHOT"] = pingshot
        p = subprocess.run(["sh", CHECK], env=env, capture_output=True, text=True, timeout=60)
        return p.returncode, p.stdout + p.stderr
    for v in (None, "run"):
        rc, out = run(v)
        assert rc != 0 and "INIX_SIMBRIDGE is not set" in out, (v, rc, out)
    rc, out = run("skip")
    assert "INIX_SIMBRIDGE" not in out and "no xcodegen on PATH" in out, ("skip needs no INIX_SIMBRIDGE", rc, out)


def check_oracle_failure(base):
    """A failed Mac preflight must fail the capture and remove its working directory."""
    tools = os.path.join(base, "oracle-bin")
    scratch = os.path.join(base, "oracle-scratch")
    os.makedirs(tools)
    os.makedirs(scratch)
    for name, body in {"uname": "echo Darwin", "xcrun": "exit 98", "sw_vers": "exit 0",
                       "xcodebuild": "exit 42"}.items():
        path = os.path.join(tools, name)
        with open(path, "w") as command:
            command.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)
    oracle = os.path.join(REPO, "scripts", "darwinuser", "oracle912.sh")
    env = dict(os.environ, PATH=tools + os.pathsep + os.environ["PATH"], TMPDIR=scratch)
    env.pop("GITHUB_ACTIONS", None)
    result = subprocess.run(["bash", oracle], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2, result
    env["GITHUB_ACTIONS"] = "true"
    result = subprocess.run(["bash", oracle], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 42 and "--- ping.png base64" not in result.stdout, result
    assert not os.listdir(scratch)


def check_oracle_rendered_frame(base):
    scratch = os.path.join(base, "oracle-frame-scratch")
    os.makedirs(scratch)
    stubs = os.path.join(base, "oracle-functions.sh")
    capture = os.path.join(base, "oracle-capture")
    with open(stubs, "w") as commands:
        commands.write(r"""
uname() { echo Darwin; }
sw_vers() { :; }
curl() { :; }
shasum() { if [ "$3" = -c ]; then cat >/dev/null; fi; }
unzip() {
  case "$2" in
    */xcodegen.zip)
      mkdir -p "$W/xcodegen"
      printf '#!/bin/sh\nexit 0\n' > "$W/xcodegen/xcodegen"
      chmod +x "$W/xcodegen/xcodegen"
      ;;
    */protoc.zip)
      mkdir -p "$W/protoc/bin"
      printf '#!/bin/sh\necho "libprotoc 36.2"\n' > "$W/protoc/bin/protoc"
      chmod +x "$W/protoc/bin/protoc"
      ;;
  esac
}
xcodebuild() {
  if [ "$1" = -project ]; then
    mkdir -p "$W/dd/Build/Products/Debug-iphonesimulator/PingApp.app"
    touch "$W/dd/Build/Products/Debug-iphonesimulator/PingApp.app/PingApp"
  fi
}
xcrun() {
  case "$2" in
    create) echo test-device ;;
    launch)
      echo 'PingApp: started 9 bytes'
      echo 'PingApp: env model iPhone18,1 mainscreen 1206x2622'
      echo 'PingApp: foreground scene appeared'
      touch "$W/launch-ready"
      if [ "$ORACLE_TEST_RENDER" = yes ]; then
        while [ ! -f "$W/allow-render" ]; do
          /bin/sleep 0.01
        done
        echo 'PingApp: foreground frame rendered'
        touch "$W/frame-ready"
      fi
      exec /bin/sleep 30
      ;;
    io)
      touch "$ORACLE_TEST_CAPTURE"
      echo 'stub screenshot' > "$6"
      ;;
  esac
}
sleep() {
  while [ ! -f "$W/launch-ready" ]; do
    /bin/sleep 0.01
  done
  if [ "$ORACLE_TEST_RENDER" = yes ]; then
    touch "$W/allow-render"
    while [ ! -f "$W/frame-ready" ]; do
      /bin/sleep 0.01
    done
  fi
}
sips() { printf 'pixelWidth: 1206\npixelHeight: 2622\n'; }
base64() { cat; }
""")
    oracle = os.path.join(REPO, "scripts", "darwinuser", "oracle912.sh")
    env = dict(os.environ, BASH_ENV=stubs, GITHUB_ACTIONS="true", TMPDIR=scratch, ORACLE_TEST_CAPTURE=capture)
    result = subprocess.run(["bash", oracle], env=dict(env, ORACLE_TEST_RENDER="no"),
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 1 and "did not report a rendered foreground frame" in result.stderr, result
    assert "PingApp: foreground scene appeared" in result.stdout, result
    assert not os.path.exists(capture) and "--- ping.png base64" not in result.stdout, result
    assert not os.listdir(scratch)

    result = subprocess.run(["bash", oracle], env=dict(env, ORACLE_TEST_RENDER="yes"),
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0 and "--- ping.png base64" in result.stdout, result
    assert os.path.isfile(capture) and not os.listdir(scratch)


def main():
    base = tempfile.mkdtemp(prefix="pingshot912.", dir=os.environ.get("INIX_SELFTEST_DIR") or None)
    try:
        rc, out = run(base, "pending", ref=False)
        assert rc == 0 and "pingshot: PENDING" in out, (rc, out)
        check_evidence(base, "pending", compared=False)
        rc, out = run(base, "equal")
        assert rc == 0 and "pingshot: ok" in out and "foreground ok" in out, (rc, out)
        assert "pingshot preview PNG base64" not in out
        check_evidence(base, "equal", compared=True)
        w, h, capture = imgcmp.read_png(REFERENCE)
        assert (w, h) == (W, H)
        rc, out = run(base, "body", source=candidate(base, capture, "body"))
        assert rc == 1 and "imgcmp: FAIL" in out and "foreground ok" in out, (rc, out)
        assert "pingshot: PingApp reported a rendered foreground frame" in out
        check_evidence(base, "body", compared=True)
        check_preview(base, out)
        for name in ("masked", "within-tolerance"):
            rc, out = run(base, name, source=candidate(base, capture, name))
            assert rc == 0 and "pingshot: ok" in out, (name, rc, out)
        for name in ("missing", "altered", "shifted", "blank"):
            rc, out = run(base, name, source=candidate(base, capture, name))
            assert rc == 1 and "imgcmp: ok" in out and "foreground FAIL" in out, (name, rc, out)
            assert "pingshot: PingApp reported a rendered foreground frame" in out
            check_evidence(base, name, compared=True)
        rc, out = run(base, "readiness-timeout", rendered=False)
        assert rc == 1 and "no line equal to the marker within --timeout" in out, (rc, out)
        assert "pingshot: no rendered foreground frame report" in out
        evidence = os.path.join(base, "readiness-timeout", "evidence", "pingshot")
        assert set(os.listdir(evidence)) == {"sim-launch.out", "launch-dev.inix.pingapp.log"}
        rc, out = run(base, "size", shot=(100, 200))
        assert rc == 1 and "wrote no 1206x2622 PNG" in out, (rc, out)
        rc, out = run(base, "novar", drop="INIX_SIMBRIDGE")
        assert rc == 2 and "INIX_SIMBRIDGE is not set" in out, (rc, out)
        check_select(base)
        check_gate(base)
        check_oracle_failure(base)
        check_oracle_rendered_frame(base)
        print("pingshot912 self-test: ok (screen, masked rows, matching label, missing label, altered label, shifted label, blank screen, "
              "pending, size, missing variable, evidence, selection, environment gate, readiness timeout, Mac capture failure, rendered frame gate)")
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
