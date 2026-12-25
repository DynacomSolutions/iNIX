package applepack_test

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"inix/inix/internal"
	"inix/inix/internal/applepack"
	"io"
	"math/rand"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func linkPlan(n int, target string) *applepack.PackPlan {
	plan := &applepack.PackPlan{Components: []string{"dxroot"}}
	for i := 0; i < n; i++ {
		plan.Items = append(plan.Items, applepack.PlannedItem{
			Component: "dxroot", ArchivePath: fmt.Sprintf("dxroot/l%06d", i), IsSymlink: true, LinkTarget: target, Mode: os.ModeSymlink | 0o777,
		})
	}
	return plan
}

func packPlan(t *testing.T, plan *applepack.PackPlan) []byte {
	t.Helper()
	var buf bytes.Buffer
	if _, err := applepack.PackPlanArchive(context.Background(), &buf, plan, nil); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func manifestBytes(t *testing.T, comp string, entries []applepack.FileEntry) []byte {
	t.Helper()
	b, err := json.Marshal(applepack.Manifest{
		Schema:     applepack.ManifestSchema,
		Components: []applepack.ComponentSummary{{Name: comp, SHA256: applepack.ComputeComponentDigest(entries)}},
		Files:      entries,
	})
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func addFile(tw *tar.Writer, name string, body []byte) {
	_ = tw.WriteHeader(&tar.Header{Name: name, Typeflag: tar.TypeReg, Size: int64(len(body)), Mode: 0o644})
	_, _ = tw.Write(body)
}

// A simulator runtime has more than 500,000 files, so its manifest is larger than 64 MiB. White
// space gives the size here: the limit grows with each entry, and one entry covers the excess.
func TestManifestLargerThan64MiBIsAccepted(t *testing.T) {
	entries := []applepack.FileEntry{{Path: "dxroot/a", Component: "dxroot", Type: "symlink", LinkTarget: "b"}}
	manifest := manifestBytes(t, "dxroot", entries)
	manifest = append(manifest, bytes.Repeat([]byte(" "), 64<<20+100-len(manifest))...)
	raw := makeRawTarGz(t, func(tw *tar.Writer) {
		_ = tw.WriteHeader(&tar.Header{Name: "dxroot/a", Typeflag: tar.TypeSymlink, Linkname: "b"})
		addFile(tw, "manifest.json", manifest)
	})
	if _, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: t.TempDir()}); err != nil {
		t.Fatal(err)
	}
}

func TestManifestLargerThanItsEntriesCanNeedIsRejected(t *testing.T) {
	// The size in the header is enough: the reader must refuse it before it reads the body.
	var raw bytes.Buffer
	gz := gzip.NewWriter(&raw)
	if err := tar.NewWriter(gz).WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: 65 << 20, Mode: 0o644}); err != nil {
		t.Fatal(err)
	}
	if err := gz.Close(); err != nil {
		t.Fatal(err)
	}
	_, err := applepack.Unpack(&raw, applepack.UnpackOptions{DestDir: t.TempDir()})
	if err == nil || !strings.Contains(err.Error(), "can need") {
		t.Fatalf("expected the size error, got %v", err)
	}
}

func TestUnpackNeverWritesThroughAnArchiveSymlink(t *testing.T) {
	file := []byte("attacker")
	for name, write := range map[string]func(tw *tar.Writer){
		"manifest is a symlink": func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{Name: "xcode-inputs/x", Typeflag: tar.TypeSymlink, Linkname: ".."})
			_ = tw.WriteHeader(&tar.Header{Name: "manifest.json", Typeflag: tar.TypeSymlink, Linkname: "xcode-inputs/x/../victim"})
			addFile(tw, "manifest.json", manifestBytes(t, "sdks", nil))
		},
		"file below a symlink": func(tw *tar.Writer) {
			_ = tw.WriteHeader(&tar.Header{Name: "xcode-inputs/x", Typeflag: tar.TypeSymlink, Linkname: "../.."})
			addFile(tw, "xcode-inputs/x/victim", file)
			addFile(tw, "manifest.json", manifestBytes(t, "sdks", nil))
		},
		"symlink below a symlink": func(tw *tar.Writer) {
			entries := []applepack.FileEntry{
				{Path: "xcode-inputs/d", Component: "sdks", Type: "symlink", LinkTarget: "e"},
				{Path: "xcode-inputs/d/victim", Component: "sdks", Type: "symlink", LinkTarget: "f"},
			}
			for _, e := range entries {
				_ = tw.WriteHeader(&tar.Header{Name: e.Path, Typeflag: tar.TypeSymlink, Linkname: e.LinkTarget})
			}
			addFile(tw, "manifest.json", manifestBytes(t, "sdks", entries))
		},
	} {
		t.Run(name, func(t *testing.T) {
			parent := t.TempDir()
			dest := filepath.Join(parent, "root")
			if _, err := applepack.Unpack(bytes.NewReader(makeRawTarGz(t, write)), applepack.UnpackOptions{DestDir: dest}); err == nil {
				t.Fatal("the archive was accepted")
			}
			_ = filepath.Walk(parent, func(p string, _ os.FileInfo, _ error) error {
				if strings.Contains(filepath.Base(p), "victim") || strings.Contains(p, ".inix-unpack-") {
					t.Errorf("left on disk: %s", p)
				}
				return nil
			})
		})
	}
}

func TestManifestCannotAssignAPathToAnotherComponent(t *testing.T) {
	entries := []applepack.FileEntry{{Path: "dxroot/a", Component: "sdks", Type: "symlink", LinkTarget: "b"}}
	raw := makeRawTarGz(t, func(tw *tar.Writer) {
		_ = tw.WriteHeader(&tar.Header{Name: "dxroot/a", Typeflag: tar.TypeSymlink, Linkname: "b"})
		addFile(tw, "manifest.json", manifestBytes(t, "sdks", entries))
	})
	if _, err := applepack.Unpack(bytes.NewReader(raw), applepack.UnpackOptions{DestDir: t.TempDir()}); err == nil {
		t.Fatal("the manifest was accepted")
	}
}

func TestUnpackIntoASymlinkedRoot(t *testing.T) {
	real := t.TempDir()
	link := filepath.Join(t.TempDir(), "root")
	// Another filesystem shows the original failure (a rename across devices).
	if shm, err := os.MkdirTemp("/dev/shm", "inix-test-*"); err == nil {
		t.Cleanup(func() { _ = os.RemoveAll(shm) })
		real = shm
	}
	if err := os.Symlink(real, link); err != nil {
		t.Fatal(err)
	}
	if _, err := applepack.Unpack(bytes.NewReader(packPlan(t, linkPlan(1, "x"))), applepack.UnpackOptions{DestDir: link}); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Lstat(filepath.Join(real, "dxroot", "l000000")); err != nil {
		t.Fatal(err)
	}
}

func TestPackLeavesOutLinksThatPullRejectsAndKeepsEmptyFolders(t *testing.T) {
	mac := makeSyntheticMac(t)
	core := filepath.Join(mac.systemRoot, "System", "Library", "Frameworks", "Foundation.framework")
	for name, target := range map[string]string{"outside": "/etc/hosts", "loop-a": "loop-b", "loop-b": "loop-a"} {
		if err := os.Symlink(target, filepath.Join(core, name)); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.MkdirAll(filepath.Join(mac.simRuntimeRoot, "Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 27.0.simruntime/Contents/Resources/RuntimeRoot/private/var/empty"), 0o755); err != nil {
		t.Fatal(err)
	}
	opts := applepack.PackOptions{XcodePath: mac.xcodeApp, SimRuntimePath: mac.simRuntimeRoot, SystemRoot: mac.systemRoot, CryptexOSRoot: mac.cryptexRoot}
	plan, err := applepack.Plan(opts)
	if err != nil {
		t.Fatal(err)
	}
	skipped := map[string]bool{}
	for _, l := range plan.Skipped {
		skipped[filepath.Base(l.ArchivePath)] = true
	}
	if !skipped["outside"] || !skipped["loop-a"] || !skipped["loop-b"] {
		t.Errorf("skipped links: %+v", plan.Skipped)
	}
	dest := t.TempDir()
	if _, err := applepack.Unpack(bytes.NewReader(packPlan(t, plan)), applepack.UnpackOptions{DestDir: dest}); err != nil {
		t.Fatal(err)
	}
	if fi, err := os.Stat(filepath.Join(dest, "simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot/private/var/empty")); err != nil || !fi.IsDir() {
		t.Errorf("the empty folder is missing: %v", err)
	}
}

func TestPartialPullsKeepOneManifestOfTheWholeRoot(t *testing.T) {
	mac := makeSyntheticMac(t)
	var archive bytes.Buffer
	if _, err := applepack.Pack(&archive, applepack.PackOptions{XcodePath: mac.xcodeApp, SimRuntimePath: mac.simRuntimeRoot, SystemRoot: mac.systemRoot, CryptexOSRoot: mac.cryptexRoot}); err != nil {
		t.Fatal(err)
	}
	dest := t.TempDir()
	for i, want := range [][]string{{"sdks"}, {"dxroot", "sdks"}, {"dxroot", "sdks"}} {
		name := []string{"sdks", "dxroot", "dxroot"}[i]
		pulled, err := applepack.Unpack(bytes.NewReader(archive.Bytes()), applepack.UnpackOptions{DestDir: dest, Components: []string{name}})
		if err != nil {
			t.Fatal(err)
		}
		if len(pulled.Components) != 1 {
			t.Errorf("pull %d reports %d components", i, len(pulled.Components))
		}
		data, err := os.ReadFile(filepath.Join(dest, applepack.ManifestFilename))
		if err != nil {
			t.Fatal(err)
		}
		var m applepack.Manifest
		if err := json.Unmarshal(data, &m); err != nil {
			t.Fatal(err)
		}
		var got []string
		for _, c := range m.Components {
			got = append(got, c.Name)
		}
		if strings.Join(got, " ") != strings.Join(want, " ") {
			t.Errorf("pull %d: the manifest lists %v, want %v", i, got, want)
		}
		for _, f := range m.Files {
			if _, err := os.Lstat(filepath.Join(dest, f.Path)); err != nil {
				t.Errorf("pull %d: listed but not on disk: %v", i, err)
			}
		}
	}
	if _, err := os.Stat(filepath.Join(dest, "simroot")); !os.IsNotExist(err) {
		t.Errorf("simroot was not requested (err=%v)", err)
	}
}

func TestCancelledUnpackRemovesItsStagingFolder(t *testing.T) {
	archive := packPlan(t, linkPlan(10, "x"))
	ctx, cancel := context.WithCancel(context.Background())
	dest := t.TempDir()
	r := &cancelAfter{r: bytes.NewReader(archive), cancel: cancel}
	_, err := applepack.Unpack(r, applepack.UnpackOptions{Context: ctx, DestDir: dest})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("got %v", err)
	}
	if left, _ := os.ReadDir(dest); len(left) != 0 {
		t.Fatalf("left on disk: %v", left)
	}
}

type cancelAfter struct {
	r      io.Reader
	cancel func()
}

func (c *cancelAfter) Read(p []byte) (int, error) { c.cancel(); return c.r.Read(p[:min(len(p), 16)]) }

func TestPatchingUsesTheEmbeddedScriptAndNeverTheCurrentFolder(t *testing.T) {
	t.Setenv("INIX_REPO", "")
	planted := t.TempDir()
	writeFile(t, filepath.Join(planted, "scripts", "darwinuser", "mkroot.py"), "planted", 0o644)
	t.Chdir(planted)
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "dxroot", "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache", 0o644)
	want, err := os.ReadFile(filepath.Join(repoRoot(t), "scripts", "darwinuser", "mkroot.py"))
	if err != nil {
		t.Fatal(err)
	}
	var script string
	run := func(_ string, args ...string) error {
		script = args[1]
		got, err := os.ReadFile(script)
		if err != nil || !bytes.Equal(got, want) {
			t.Errorf("ran %s, which is not the script of this repository (err=%v)", script, err)
		}
		return nil
	}
	res, err := applepack.PostProcess(applepack.PostProcessOptions{Root: root, RunCommand: run})
	if err != nil || !res.PatchedDxroot {
		t.Fatalf("not patched: %+v, %v", res, err)
	}
	if _, err := os.Stat(script); !os.IsNotExist(err) {
		t.Errorf("the temporary script was not removed: %v", err)
	}
}

func repoRoot(t *testing.T) string {
	t.Helper()
	return repoRootAtStart
}

var repoRootAtStart = func() string {
	wd, _ := os.Getwd()
	return filepath.Dir(filepath.Dir(wd))
}()

func TestSkippedPatchIsReported(t *testing.T) {
	root := t.TempDir()
	writeFile(t, filepath.Join(root, "dxroot", "System", "Library", "dyld", "dyld_shared_cache_arm64e"), "cache", 0o644)
	res, err := applepack.PostProcess(applepack.PostProcessOptions{Root: root, SkipPatch: true})
	if err != nil || len(res.Unpatched) != 1 {
		t.Fatalf("got %+v, %v", res, err)
	}
	rep, err := internal.RunDoctor(internal.DoctorOptions{Root: root, Component: "all", Getenv: func(string) string { return "" }, LookPath: func(string) (string, error) { return "", errors.New("none") }})
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range rep.Checks {
		if c.Name == "DXROOT" && (c.Status != internal.DoctorStatusMissing || !strings.Contains(c.Detail, "not patched")) {
			t.Errorf("doctor accepts an unpatched root: %+v", c)
		}
	}
}

func TestPackOutputIsOneStandardGzipStream(t *testing.T) {
	// Several compression blocks of data that does not compress.
	src := filepath.Join(t.TempDir(), "blob")
	want := make([]byte, 5<<20+123)
	rand.New(rand.NewSource(1)).Read(want)
	if err := os.WriteFile(src, want, 0o644); err != nil {
		t.Fatal(err)
	}
	archive := packPlan(t, &applepack.PackPlan{Components: []string{"dxroot"}, Items: []applepack.PlannedItem{{Component: "dxroot", SourcePath: src, ArchivePath: "dxroot/blob"}}})
	gz, err := gzip.NewReader(bytes.NewReader(archive))
	if err != nil {
		t.Fatal(err)
	}
	tr := tar.NewReader(gz)
	if _, err := tr.Next(); err != nil {
		t.Fatal(err)
	}
	if got, err := io.ReadAll(tr); err != nil || !bytes.Equal(got, want) {
		t.Fatalf("content differs (err=%v)", err)
	}
}

type failingWriter struct{}

func (failingWriter) Write([]byte) (int, error) { return 0, errors.New("disk full") }

func TestPackReportsAWriteError(t *testing.T) {
	_, err := applepack.PackPlanArchive(context.Background(), failingWriter{}, linkPlan(1, "x"), nil)
	if err == nil || !strings.Contains(err.Error(), "disk full") {
		t.Fatalf("got %v", err)
	}
}

type compLinks map[string]map[string]string

// linkArchive builds a bundle that holds only symlinks, for each component.
func linkArchive(t *testing.T, comps compLinks) []byte {
	t.Helper()
	m := applepack.Manifest{Schema: applepack.ManifestSchema}
	for comp, links := range comps {
		var es []applepack.FileEntry
		for p, target := range links {
			es = append(es, applepack.FileEntry{Path: p, Component: comp, Type: "symlink", LinkTarget: target})
		}
		m.Components = append(m.Components, applepack.ComponentSummary{Name: comp, SHA256: applepack.ComputeComponentDigest(es)})
		m.Files = append(m.Files, es...)
	}
	b, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	return makeRawTarGz(t, func(tw *tar.Writer) {
		for _, e := range m.Files {
			_ = tw.WriteHeader(&tar.Header{Name: e.Path, Typeflag: tar.TypeSymlink, Linkname: e.LinkTarget})
		}
		addFile(tw, applepack.ManifestFilename, b)
	})
}

// Components are installed one by one, so a link must not pass through another component: a pull
// that brings the first half of a chain and a pull that brings the second half are each harmless.
func TestUnpackRejectsLinksThatLeaveTheirComponent(t *testing.T) {
	up := map[string]string{"metal/up/a/b": "../../.."}
	through := map[string]string{
		"dxroot/p/q/r":               "../..",
		"dxroot/var/db/mds/messages": "../../../p/q/r/../metal/up/a/b/../victim",
	}
	for name, tc := range map[string]struct {
		archive    compLinks
		components []string
	}{
		"link to the root":          {compLinks{"metal": up}, nil},
		"chain through a component": {compLinks{"dxroot": through}, nil},
		"unselected component":      {compLinks{"metal": up, "dxroot": through}, []string{"dxroot"}},
		"component is a link":       {compLinks{"metal": {"metal": "dxroot"}}, nil},
	} {
		t.Run(name, func(t *testing.T) {
			parent := t.TempDir()
			dest := filepath.Join(parent, "root")
			// The component of an earlier pull is a link to another disk.
			if err := os.MkdirAll(filepath.Join(parent, "disk", "up", "a"), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.Mkdir(dest, 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink("../disk", filepath.Join(dest, "metal")); err != nil {
				t.Fatal(err)
			}
			_, err := applepack.Unpack(bytes.NewReader(linkArchive(t, tc.archive)), applepack.UnpackOptions{DestDir: dest, Components: tc.components})
			if err == nil {
				t.Fatal("the archive was accepted")
			}
			if _, err := os.Lstat(filepath.Join(dest, "dxroot")); !os.IsNotExist(err) {
				t.Fatalf("dxroot was installed: %v", err)
			}
		})
	}
}

func TestRepeatedFoldersDoNotRaiseTheManifestLimit(t *testing.T) {
	var raw bytes.Buffer
	gz := gzip.NewWriter(&raw)
	tw := tar.NewWriter(gz)
	for i := 0; i < 20; i++ {
		if err := tw.WriteHeader(&tar.Header{Name: strings.Repeat("./", 400000) + "dxroot", Typeflag: tar.TypeDir, Mode: 0o755}); err != nil {
			t.Fatal(err)
		}
	}
	if err := tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: 65 << 20, Mode: 0o644}); err != nil {
		t.Fatal(err)
	}
	if err := gz.Close(); err != nil {
		t.Fatal(err)
	}
	_, err := applepack.Unpack(&raw, applepack.UnpackOptions{DestDir: t.TempDir()})
	if err == nil || !strings.Contains(err.Error(), "can need") {
		t.Fatalf("expected the size error, got %v", err)
	}
}

// Only a symlink keeps its link name, so the link name of a folder must not raise the limit.
func TestLinkNamesOfFoldersDoNotRaiseTheManifestLimit(t *testing.T) {
	var raw bytes.Buffer
	gz := gzip.NewWriter(&raw)
	tw := tar.NewWriter(gz)
	for i := 0; i < 1000; i++ {
		if err := tw.WriteHeader(&tar.Header{Name: fmt.Sprintf("dxroot/%d", i), Linkname: strings.Repeat("a", 4000), Typeflag: tar.TypeDir, Mode: 0o755}); err != nil {
			t.Fatal(err)
		}
	}
	if err := tw.WriteHeader(&tar.Header{Name: applepack.ManifestFilename, Typeflag: tar.TypeReg, Size: 70 << 20, Mode: 0o644}); err != nil {
		t.Fatal(err)
	}
	if err := gz.Close(); err != nil {
		t.Fatal(err)
	}
	_, err := applepack.Unpack(&raw, applepack.UnpackOptions{DestDir: t.TempDir()})
	if err == nil || !strings.Contains(err.Error(), "can need") {
		t.Fatalf("expected the size error, got %v", err)
	}
}

func TestUnpackRejectsSparseAndOversizedFiles(t *testing.T) {
	// archive/tar does not write GNU sparse records, so the test writes a key of the same length and renames it.
	var sparse bytes.Buffer
	tw := tar.NewWriter(&sparse)
	if err := tw.WriteHeader(&tar.Header{Name: "dxroot/a", Typeflag: tar.TypeReg, Mode: 0o644, Size: 512, PAXRecords: map[string]string{
		"XNU.sparse.major": "1", "XNU.sparse.minor": "0", "XNU.sparse.name": "dxroot/a", "XNU.sparse.realsize": "1099511627776",
	}}); err != nil {
		t.Fatal(err)
	}
	_, _ = tw.Write(append([]byte("1\n1099511627776\n0\n"), make([]byte, 494)...))
	var large bytes.Buffer
	if err := tar.NewWriter(&large).WriteHeader(&tar.Header{Name: "dxroot/a", Typeflag: tar.TypeReg, Mode: 0o644, Size: 1 << 60}); err != nil {
		t.Fatal(err)
	}
	for want, raw := range map[string][]byte{
		"sparse file": bytes.ReplaceAll(sparse.Bytes(), []byte("XNU.sparse"), []byte("GNU.sparse")),
		"disk space":  large.Bytes(),
	} {
		var packed bytes.Buffer
		gz := gzip.NewWriter(&packed)
		_, _ = gz.Write(raw)
		if err := gz.Close(); err != nil {
			t.Fatal(err)
		}
		_, err := applepack.Unpack(&packed, applepack.UnpackOptions{DestDir: t.TempDir()})
		if err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("expected an error with %q, got %v", want, err)
		}
	}
}
