package applepack

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
	"syscall"
)

const (
	// minManifestLimit is the manifest.json size that is always accepted. A larger manifest is
	// accepted only up to the size that the entries already read from the archive can explain,
	// so a full simulator runtime (more than 500,000 entries) fits and an untrusted archive
	// still cannot make the reader allocate without limit.
	minManifestLimit = 64 << 20
	// manifestEntryOverhead bounds the JSON keys, digest, size and component name of one entry.
	manifestEntryOverhead = 512
	// manifestEscapeFactor is the most bytes that JSON needs for one byte of a path (\u00XX).
	manifestEscapeFactor = 6
	// maxPathBytes is PATH_MAX of Linux without its NUL. No system can create a longer path or link.
	maxPathBytes = 4095
	// maxSymlinkHops bounds iterative symlink chain resolution to detect loops.
	maxSymlinkHops = 40
)

// allowedGuestSymlinkPrefixes lists valid macOS/iOS guest-root absolute symlink prefixes
// inside dxroot and simroot that may be safely rewritten to component-relative symlinks.
var allowedGuestSymlinkPrefixes = []string{
	"/System",
	"/usr",
	"/Library",
	"/private",
	"/var",
	"/Applications",
	"/bin",
	"/sbin",
	"/Developer",
}

// UnpackOptions configures safe extraction and verification of a packed archive.
type UnpackOptions struct {
	// Context stops the extraction when it is cancelled. The staging folder is then removed.
	Context    context.Context
	DestDir    string
	Components []string
	Progress   io.Writer
}

// contextReader returns the context error from Read after the context is cancelled.
type contextReader struct {
	ctx context.Context
	r   io.Reader
}

func (c contextReader) Read(p []byte) (int, error) {
	if err := c.ctx.Err(); err != nil {
		return 0, err
	}
	return c.r.Read(p)
}

// extraction holds what was read from one archive.
type extraction struct {
	root     string // staging folder, with symlinks resolved
	selected map[string]bool
	hashes   map[string]string
	sizes    map[string]int64
	links    map[string]string // archive path to the target as stored in the archive
	diskLink map[string]string // archive path to the target to create on disk
	dirs     map[string]struct{}
	manifest *Manifest
	// manifestLimit grows with each entry. See minManifestLimit.
	manifestLimit int64
	count         int
	progress      io.Writer
}

// Unpack safely extracts a .tar.gz bundle produced by Pack into a fresh staging directory,
// guards against path traversal, hardlinks, and escaping or chained symlinks, verifies
// manifest.json strictly 1-to-1 with SHA-256 checksums, and only then moves the verified
// components into opts.DestDir.
//
// No symlink exists in the staging folder while files are written: all symlinks are created
// after the last archive entry. An archive entry therefore cannot be written through a link.
func Unpack(r io.Reader, opts UnpackOptions) (*Manifest, error) {
	if strings.TrimSpace(opts.DestDir) == "" {
		return nil, fmt.Errorf("destination directory is required")
	}
	for _, c := range opts.Components {
		if !IsValidComponent(c) {
			return nil, fmt.Errorf("unknown component %q", c)
		}
	}
	ctx := opts.Context
	if ctx == nil {
		ctx = context.Background()
	}

	absDest, err := filepath.Abs(opts.DestDir)
	if err != nil {
		return nil, fmt.Errorf("resolve destination directory: %w", err)
	}
	if err := os.MkdirAll(absDest, 0o755); err != nil {
		return nil, fmt.Errorf("create destination directory: %w", err)
	}

	// Stage inside the destination. It is then on the filesystem of the destination also when
	// that is a mount point or a symlink to another disk, so the final renames cannot fail
	// with a cross-device error. A partial or invalid archive never changes a live component.
	stagingDir, err := os.MkdirTemp(absDest, ".inix-unpack-*")
	if err != nil {
		return nil, fmt.Errorf("create staging directory: %w", err)
	}
	defer os.RemoveAll(stagingDir)

	absStaging, err := filepath.EvalSymlinks(stagingDir)
	if err != nil {
		return nil, fmt.Errorf("resolve staging directory: %w", err)
	}

	gz, err := gzip.NewReader(contextReader{ctx: ctx, r: r})
	if err != nil {
		return nil, fmt.Errorf("open gzip stream: %w", err)
	}
	defer gz.Close()

	x := &extraction{
		root:          absStaging,
		hashes:        map[string]string{},
		sizes:         map[string]int64{},
		links:         map[string]string{},
		diskLink:      map[string]string{},
		dirs:          map[string]struct{}{},
		manifestLimit: minManifestLimit,
		progress:      opts.Progress,
	}
	if len(opts.Components) > 0 {
		x.selected = make(map[string]bool, len(opts.Components))
		for _, c := range opts.Components {
			x.selected[c] = true
		}
	}

	tr := tar.NewReader(gz)
	for {
		hdr, err := tr.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("read tar stream: %w", err)
		}
		if err := x.readEntry(hdr, tr); err != nil {
			return nil, err
		}
	}

	if x.manifest == nil {
		return nil, fmt.Errorf("archive is missing required %s", ManifestFilename)
	}
	if err := x.createSymlinks(); err != nil {
		return nil, err
	}
	if err := x.verifyManifest(); err != nil {
		return nil, err
	}
	manifest := x.manifest
	if x.selected != nil {
		if manifest, err = selectComponents(manifest, opts.Components); err != nil {
			return nil, err
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}

	// Atomically move each verified component directory from staging into DestDir.
	for _, comp := range manifest.Components {
		compRoot := ComponentLayout[comp.Name]
		srcComp := filepath.Join(absStaging, filepath.FromSlash(compRoot))
		if _, err := os.Lstat(srcComp); os.IsNotExist(err) {
			continue
		}
		dstComp := filepath.Join(absDest, filepath.FromSlash(compRoot))
		if err := replaceDirAtomic(srcComp, dstComp); err != nil {
			return nil, fmt.Errorf("install component %q into %s: %w", comp.Name, dstComp, err)
		}
	}

	if err := installManifest(filepath.Join(absDest, ManifestFilename), manifest); err != nil {
		return nil, err
	}
	return manifest, nil
}

// readEntry checks one archive entry and writes it to the staging folder. Entries of components
// that were not selected are hashed for the manifest check, but not written.
func (x *extraction) readEntry(hdr *tar.Header, body io.Reader) error {
	cleanRel, target, err := safeArchivePath(x.root, hdr.Name)
	if err != nil {
		return err
	}
	if cleanRel == "." {
		return nil
	}
	if len(cleanRel) > maxPathBytes || len(hdr.Linkname) > maxPathBytes {
		return fmt.Errorf("archive entry %.80q has a path or a link target longer than %d bytes", cleanRel, maxPathBytes)
	}
	if cleanRel == ManifestFilename {
		if hdr.Typeflag != tar.TypeReg {
			return fmt.Errorf("unsafe %s: it is not a regular file", ManifestFilename)
		}
		return x.readManifest(hdr, body)
	}

	switch hdr.Typeflag {
	case tar.TypeDir, tar.TypeSymlink, tar.TypeReg:
	case tar.TypeLink:
		return fmt.Errorf("unsafe hardlink %q -> %q: hardlinks are not permitted in archives", cleanRel, hdr.Linkname)
	default:
		return fmt.Errorf("unsupported tar entry type %d for %q", hdr.Typeflag, cleanRel)
	}

	// The reader of archive/tar fills the holes of a sparse file, so some bytes can state terabytes.
	for key := range hdr.PAXRecords {
		if strings.HasPrefix(key, "GNU.sparse.") {
			return fmt.Errorf("unsupported sparse file %q", cleanRel)
		}
	}

	_, dupFile := x.hashes[cleanRel]
	_, dupLink := x.links[cleanRel]
	if dupFile || dupLink {
		return fmt.Errorf("duplicate archive entry %q", cleanRel)
	}
	// Only a new entry raises the limit, and only by the names that are kept: a folder can occur
	// many times, with a raw name of any length, and a header of any type can carry a link name.
	if _, dupDir := x.dirs[cleanRel]; !dupDir {
		kept := len(cleanRel)
		if hdr.Typeflag == tar.TypeSymlink {
			kept += len(hdr.Linkname)
		}
		x.manifestLimit += manifestEntryOverhead + manifestEscapeFactor*int64(kept)
	}
	write := x.selected == nil || x.selected[componentOfPath(cleanRel)]

	switch hdr.Typeflag {
	case tar.TypeDir:
		if write {
			if err := os.MkdirAll(target, sanitizeDirMode(hdr.Mode)); err != nil {
				return fmt.Errorf("mkdir %s: %w", cleanRel, err)
			}
		}
		x.dirs[cleanRel] = struct{}{}
		return nil

	case tar.TypeSymlink:
		diskTarget, err := resolveSafeSymlinkTarget(x.root, cleanRel, target, hdr.Linkname)
		if err != nil {
			return fmt.Errorf("unsafe symlink %q -> %q: %w", cleanRel, hdr.Linkname, err)
		}
		x.links[cleanRel] = hdr.Linkname
		if write {
			x.diskLink[cleanRel] = diskTarget
		}

	case tar.TypeReg:
		if write {
			if free, err := freeBytes(x.root); err == nil && uint64(hdr.Size) > free {
				return fmt.Errorf("not enough disk space for %q: it needs %d bytes and %d are free", cleanRel, hdr.Size, free)
			}
		}
		digest, n, err := extractFile(target, cleanRel, sanitizeFileMode(hdr.Mode), body, write)
		if err != nil {
			return err
		}
		x.hashes[cleanRel] = digest
		x.sizes[cleanRel] = n
	}

	x.count++
	if x.progress != nil && (x.count == 1 || x.count%500 == 0) {
		fmt.Fprintf(x.progress, "unpacked %d entries: %s\n", x.count, cleanRel)
	}
	return nil
}

// freeBytes is the space that the user can still write on the filesystem of dir.
func freeBytes(dir string) (uint64, error) {
	var st syscall.Statfs_t
	if err := syscall.Statfs(dir, &st); err != nil {
		return 0, err
	}
	return uint64(st.Bavail) * uint64(st.Bsize), nil
}

// extractFile hashes body, and writes it to a new file at target when write is set.
func extractFile(target, cleanRel string, mode os.FileMode, body io.Reader, write bool) (string, int64, error) {
	h := sha256.New()
	if !write {
		n, err := io.Copy(h, body)
		if err != nil {
			return "", 0, fmt.Errorf("read %s: %w", cleanRel, err)
		}
		return hex.EncodeToString(h.Sum(nil)), n, nil
	}
	if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
		return "", 0, fmt.Errorf("mkdir parent for %s: %w", cleanRel, err)
	}
	f, err := os.OpenFile(target, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
	if err != nil {
		return "", 0, fmt.Errorf("create %s: %w", cleanRel, err)
	}
	n, copyErr := io.Copy(io.MultiWriter(f, h), body)
	closeErr := f.Close()
	if copyErr != nil {
		return "", 0, fmt.Errorf("extract %s: %w", cleanRel, copyErr)
	}
	if closeErr != nil {
		return "", 0, fmt.Errorf("close %s: %w", cleanRel, closeErr)
	}
	return hex.EncodeToString(h.Sum(nil)), n, nil
}

// readManifest parses manifest.json. It stays in memory: nothing is written to the staging folder.
func (x *extraction) readManifest(hdr *tar.Header, body io.Reader) error {
	if x.manifest != nil {
		return fmt.Errorf("duplicate %s in archive", ManifestFilename)
	}
	if hdr.Size > x.manifestLimit {
		return fmt.Errorf("%s has %d bytes, more than the %d bytes that the entries of this archive can need", ManifestFilename, hdr.Size, x.manifestLimit)
	}
	data, err := io.ReadAll(io.LimitReader(body, x.manifestLimit))
	if err != nil {
		return fmt.Errorf("read %s: %w", ManifestFilename, err)
	}
	m := &Manifest{}
	if err := json.Unmarshal(data, m); err != nil {
		return fmt.Errorf("parse %s: %w", ManifestFilename, err)
	}
	if err := m.Validate(); err != nil {
		return fmt.Errorf("invalid %s: %w", ManifestFilename, err)
	}
	x.manifest = m
	return nil
}

// createSymlinks creates the symlinks of the selected components and rejects each chain that
// leaves its own component. A chain through another component is not safe although it ends in
// the staging folder: each component is installed on its own, so a later pull can put a
// different component, with different links, beside this one. The caller removes the staging folder on an error.
func (x *extraction) createSymlinks() error {
	paths := make([]string, 0, len(x.diskLink))
	for rel := range x.diskLink {
		paths = append(paths, rel)
	}
	sort.Strings(paths)
	for _, rel := range paths {
		for dir := path.Dir(rel); dir != "."; dir = path.Dir(dir) {
			if _, ok := x.links[dir]; ok {
				return fmt.Errorf("unsafe symlink %q: its parent %q is a symlink", rel, dir)
			}
		}
		target := filepath.Join(x.root, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return fmt.Errorf("mkdir parent for %s: %w", rel, err)
		}
		// Symlink fails when the path exists, so a link never replaces a folder or a file.
		if err := os.Symlink(x.diskLink[rel], target); err != nil {
			return fmt.Errorf("unsafe symlink %q: %w", rel, err)
		}
	}
	for _, rel := range paths {
		if err := verifySymlinkChain(componentDir(x.root, rel), filepath.Join(x.root, filepath.FromSlash(rel)), diskLinkLookup); err != nil {
			return err
		}
	}
	return nil
}

// selectComponents returns a manifest that lists only the named components.
func selectComponents(m *Manifest, names []string) (*Manifest, error) {
	byName := make(map[string]ComponentSummary, len(m.Components))
	for _, c := range m.Components {
		byName[c.Name] = c
	}
	out := *m
	out.Components = nil
	out.Layout = map[string]string{}
	out.Files = nil
	selected := make(map[string]struct{}, len(names))
	for _, name := range names {
		cs, ok := byName[name]
		if !ok {
			return nil, fmt.Errorf("requested component %q is not present in archive", name)
		}
		if _, dup := selected[name]; dup {
			continue
		}
		selected[name] = struct{}{}
		out.Components = append(out.Components, cs)
		out.Layout[name] = ComponentLayout[name]
	}
	for _, f := range m.Files {
		if _, ok := selected[f.Component]; ok {
			out.Files = append(out.Files, f)
		}
	}
	return &out, nil
}

// installManifest writes the manifest of the root. It keeps the entries of components that an
// earlier pull installed and this pull did not replace, so the file describes what is on disk.
func installManifest(dest string, pulled *Manifest) error {
	onDisk := *pulled
	if fi, err := os.Lstat(dest); err == nil && fi.Mode().IsRegular() {
		if data, err := os.ReadFile(dest); err == nil {
			var old Manifest
			if json.Unmarshal(data, &old) == nil && old.Validate() == nil {
				onDisk = mergeManifests(&old, pulled)
			}
		}
	}
	data, err := json.Marshal(&onDisk)
	if err != nil {
		return fmt.Errorf("marshal %s: %w", ManifestFilename, err)
	}
	if err := atomicWriteFile(dest, append(data, '\n'), 0o644); err != nil {
		return fmt.Errorf("install %s: %w", ManifestFilename, err)
	}
	return nil
}

func mergeManifests(old, pulled *Manifest) Manifest {
	out := *pulled
	out.Components = append([]ComponentSummary(nil), pulled.Components...)
	out.Files = append([]FileEntry(nil), pulled.Files...)
	out.Layout = make(map[string]string, len(ComponentLayout))
	kept := map[string]bool{}
	for _, c := range old.Components {
		if !manifestHasComponent(pulled, c.Name) {
			kept[c.Name] = true
			out.Components = append(out.Components, c)
		}
	}
	for _, c := range out.Components {
		out.Layout[c.Name] = ComponentLayout[c.Name]
	}
	for _, f := range old.Files {
		if kept[f.Component] {
			out.Files = append(out.Files, f)
		}
	}
	if out.SimRuntime == "" {
		out.SimRuntime = old.SimRuntime
	}
	return out
}

// componentOfPath names the component that owns an archive path, or "" when none does.
func componentOfPath(cleanRel string) string {
	top, _, _ := strings.Cut(cleanRel, "/")
	for name, root := range ComponentLayout {
		if root == top {
			return name
		}
	}
	return ""
}

// componentDir is the folder of the component that holds the archive path cleanRel.
func componentDir(absRoot, cleanRel string) string {
	top, _, _ := strings.Cut(cleanRel, "/")
	return filepath.Join(absRoot, top)
}

func replaceDirAtomic(srcDir, dstDir string) error {
	var backup string
	if _, err := os.Lstat(dstDir); err == nil {
		tmpBackup, err := os.MkdirTemp(filepath.Dir(dstDir), ".inix-old-*")
		if err != nil {
			return fmt.Errorf("create backup path: %w", err)
		}
		// Remove the empty placeholder dir so os.Rename can move dstDir into it.
		if err := os.Remove(tmpBackup); err != nil {
			return err
		}
		backup = tmpBackup
		if err := os.Rename(dstDir, backup); err != nil {
			return fmt.Errorf("move existing %s aside: %w", dstDir, err)
		}
	}

	if err := os.Rename(srcDir, dstDir); err != nil {
		if backup != "" {
			_ = os.Rename(backup, dstDir)
		}
		return err
	}

	if backup != "" {
		_ = os.RemoveAll(backup)
	}
	return nil
}

func safeArchivePath(absDest, rawName string) (string, string, error) {
	if rawName == "" {
		return "", "", fmt.Errorf("empty tar entry path")
	}
	if strings.ContainsRune(rawName, '\x00') {
		return "", "", fmt.Errorf("tar entry path contains NUL byte")
	}
	// Reject Windows-style backslashes or absolute paths.
	if strings.HasPrefix(rawName, "/") || filepath.IsAbs(rawName) {
		return "", "", fmt.Errorf("unsafe absolute path in archive: %q", rawName)
	}
	// Check raw segments before Clean to catch any ".." traversal attempts explicitly.
	for _, seg := range strings.Split(strings.ReplaceAll(rawName, "\\", "/"), "/") {
		if seg == ".." {
			return "", "", fmt.Errorf("path traversal detected in archive entry: %q", rawName)
		}
	}
	clean := path.Clean(strings.TrimPrefix(rawName, "./"))
	if clean == ".." || strings.HasPrefix(clean, "../") || strings.HasPrefix(clean, "/") {
		return "", "", fmt.Errorf("path traversal detected in archive entry: %q", rawName)
	}
	target := filepath.Join(absDest, filepath.FromSlash(clean))
	if !isPathWithinRoot(absDest, target) {
		return "", "", fmt.Errorf("archive entry %q escapes destination root", rawName)
	}
	return clean, target, nil
}

// resolveSafeSymlinkTarget validates a symlink target and rewrites valid Apple guest-rooted
// absolute symlinks inside dxroot/ or simroot/ into safe component-relative symlinks.
func resolveSafeSymlinkTarget(absRoot, cleanRel, linkPath, linkTarget string) (string, error) {
	if linkTarget == "" {
		return "", fmt.Errorf("empty symlink target")
	}
	if strings.ContainsRune(linkTarget, '\x00') {
		return "", fmt.Errorf("symlink target contains NUL byte")
	}

	if componentOfPath(cleanRel) == "" || !strings.Contains(cleanRel, "/") {
		return "", fmt.Errorf("symlink is not inside a component")
	}

	diskTarget := linkTarget
	if strings.HasPrefix(linkTarget, "/") || filepath.IsAbs(linkTarget) {
		rewritten, ok, err := rewriteGuestSymlink(cleanRel, linkTarget)
		if err != nil {
			return "", err
		}
		if !ok {
			return "", fmt.Errorf("absolute symlink target escapes destination root")
		}
		diskTarget = rewritten
	}

	resolved := filepath.Clean(filepath.Join(filepath.Dir(linkPath), filepath.FromSlash(diskTarget)))
	if !isPathWithinRoot(absRoot, resolved) {
		return "", fmt.Errorf("relative symlink target escapes destination root")
	}
	if !isPathWithinRoot(componentDir(absRoot, cleanRel), resolved) {
		return "", fmt.Errorf("relative symlink target escapes its component")
	}

	// If the symlink lives inside a guest root, also ensure the resolved path stays inside that root.
	if guestRoot, ok := guestRootForPath(cleanRel); ok {
		absGuestRoot := filepath.Join(absRoot, filepath.FromSlash(guestRoot))
		if !isPathWithinRoot(absGuestRoot, resolved) {
			return "", fmt.Errorf("symlink target escapes component root %s", guestRoot)
		}
	}

	return diskTarget, nil
}

func guestRootForPath(cleanRel string) (string, bool) {
	const simRuntimeRoot = "simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot"
	if strings.HasPrefix(cleanRel, simRuntimeRoot+"/") {
		return simRuntimeRoot, true
	}
	if strings.HasPrefix(cleanRel, "simroot/") {
		return "simroot", true
	}
	if strings.HasPrefix(cleanRel, "dxroot/") {
		return "dxroot", true
	}
	return "", false
}

func isAllowedGuestAbsTarget(linkTarget string) bool {
	if !strings.HasPrefix(linkTarget, "/") {
		return false
	}
	for _, seg := range strings.Split(strings.ReplaceAll(linkTarget, "\\", "/"), "/") {
		if seg == ".." {
			return false
		}
	}
	cleaned := path.Clean(linkTarget)
	for _, prefix := range allowedGuestSymlinkPrefixes {
		if cleaned == prefix || strings.HasPrefix(cleaned, prefix+"/") {
			return true
		}
	}
	return false
}

func rewriteGuestSymlink(cleanRel, linkTarget string) (string, bool, error) {
	guestRoot, ok := guestRootForPath(cleanRel)
	if !ok {
		return "", false, nil
	}
	if !isAllowedGuestAbsTarget(linkTarget) {
		return "", false, nil
	}
	cleanedTarget := path.Clean(linkTarget)
	destInArchive := path.Join(guestRoot, strings.TrimPrefix(cleanedTarget, "/"))
	linkDir := path.Dir(cleanRel)
	rel, err := filepath.Rel(filepath.FromSlash(linkDir), filepath.FromSlash(destInArchive))
	if err != nil {
		return "", false, fmt.Errorf("compute relative guest symlink: %w", err)
	}
	return filepath.ToSlash(rel), true, nil
}

// linkLookup reports the target of the symlink at path p. isLink is false for any other file
// and for a path that does not exist.
type linkLookup func(p string) (target string, isLink bool, err error)

func diskLinkLookup(p string) (string, bool, error) {
	fi, err := os.Lstat(p)
	if os.IsNotExist(err) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	if fi.Mode()&os.ModeSymlink == 0 {
		return "", false, nil
	}
	target, err := os.Readlink(p)
	return target, err == nil, err
}

// verifySymlinkChain resolves a symlink component by component, follows intermediate symlinks
// up to maxSymlinkHops, and rejects any chain that steps outside absRoot (or loops). A path
// that does not exist is resolved by name, so each later ".." is still checked.
func verifySymlinkChain(absRoot, linkPath string, lookup linkLookup) error {
	absRoot = filepath.Clean(absRoot)
	cur := filepath.Dir(linkPath)
	queue := []string{filepath.Base(linkPath)}
	hops := 0

	for len(queue) > 0 {
		seg := queue[0]
		queue = queue[1:]

		if seg == ".." {
			if cur == absRoot {
				return fmt.Errorf("unsafe symlink %s: chained symlink escapes destination root", linkPath)
			}
			cur = filepath.Dir(cur)
			continue
		}

		next := filepath.Join(cur, seg)
		target, isLink, err := lookup(next)
		if err != nil {
			return fmt.Errorf("inspect %s while verifying symlink %s: %w", next, linkPath, err)
		}
		if !isLink {
			cur = next
			continue
		}
		hops++
		if hops > maxSymlinkHops {
			return fmt.Errorf("unsafe symlink %s: symlink chain exceeds %d hops", linkPath, maxSymlinkHops)
		}
		if strings.HasPrefix(target, "/") || filepath.IsAbs(target) {
			return fmt.Errorf("unsafe symlink %s: absolute target %q", linkPath, target)
		}
		queue = append(splitPathSegments(target), queue...)
	}
	return nil
}

func splitPathSegments(p string) []string {
	parts := strings.Split(filepath.ToSlash(p), "/")
	out := make([]string, 0, len(parts))
	for _, seg := range parts {
		if seg != "" && seg != "." {
			out = append(out, seg)
		}
	}
	return out
}

func isPathWithinRoot(absRoot, candidate string) bool {
	absRoot = filepath.Clean(absRoot)
	candidate = filepath.Clean(candidate)
	if candidate == absRoot {
		return true
	}
	prefix := absRoot
	if !strings.HasSuffix(prefix, string(filepath.Separator)) {
		prefix += string(filepath.Separator)
	}
	return strings.HasPrefix(candidate, prefix)
}

func sanitizeFileMode(mode int64) os.FileMode {
	perm := os.FileMode(mode) & 0o777
	if perm == 0 {
		perm = 0o644
	}
	return perm | 0o600
}

func sanitizeDirMode(mode int64) os.FileMode {
	perm := os.FileMode(mode) & 0o777
	if perm == 0 {
		perm = 0o755
	}
	return perm | 0o700
}

// verifyManifest checks the manifest 1-to-1 with the files and symlinks of the archive.
func (x *extraction) verifyManifest() error {
	m, actualHashes, actualSizes, actualLinks := x.manifest, x.hashes, x.sizes, x.links
	byComp := map[string][]FileEntry{}
	seenInManifest := make(map[string]struct{}, len(m.Files))

	for _, entry := range m.Files {
		if entry.Path == "" {
			return fmt.Errorf("manifest contains entry with empty path")
		}
		if _, dup := seenInManifest[entry.Path]; dup {
			return fmt.Errorf("manifest contains duplicate path: %s", entry.Path)
		}
		seenInManifest[entry.Path] = struct{}{}
		if owner := componentOfPath(entry.Path); owner == "" || owner != entry.Component {
			return fmt.Errorf("manifest assigns %s to component %q, but the path belongs to %q", entry.Path, entry.Component, owner)
		}
		byComp[entry.Component] = append(byComp[entry.Component], entry)

		switch entry.Type {
		case "file":
			if entry.SHA256 == "" {
				return fmt.Errorf("manifest file %s is missing required sha256", entry.Path)
			}
			gotHash, ok := actualHashes[entry.Path]
			if !ok {
				return fmt.Errorf("manifest file missing from archive: %s", entry.Path)
			}
			if gotHash != entry.SHA256 {
				return fmt.Errorf("checksum mismatch for %s: got %s, expected %s", entry.Path, gotHash, entry.SHA256)
			}
			if gotSize := actualSizes[entry.Path]; gotSize != entry.Size {
				return fmt.Errorf("size mismatch for %s: got %d, expected %d", entry.Path, gotSize, entry.Size)
			}
		case "symlink":
			if entry.LinkTarget == "" {
				return fmt.Errorf("manifest symlink %s is missing required link_target", entry.Path)
			}
			gotTarget, ok := actualLinks[entry.Path]
			if !ok {
				return fmt.Errorf("manifest symlink missing from archive: %s", entry.Path)
			}
			if gotTarget != entry.LinkTarget {
				return fmt.Errorf("symlink target mismatch for %s: got %q, expected %q", entry.Path, gotTarget, entry.LinkTarget)
			}
		case "dir":
			if _, ok := x.dirs[entry.Path]; !ok {
				return fmt.Errorf("manifest directory missing from archive: %s", entry.Path)
			}
		default:
			return fmt.Errorf("manifest entry %s has unsupported type %q", entry.Path, entry.Type)
		}
	}

	// Enforce exact 1-to-1 match: reject any unpacked file or symlink not listed in manifest.json.
	for p := range actualHashes {
		if _, ok := seenInManifest[p]; !ok {
			return fmt.Errorf("archive contains unlisted file not in %s: %s", ManifestFilename, p)
		}
	}
	for p := range actualLinks {
		if _, ok := seenInManifest[p]; !ok {
			return fmt.Errorf("archive contains unlisted symlink not in %s: %s", ManifestFilename, p)
		}
	}

	for _, comp := range m.Components {
		if comp.SHA256 == "" {
			return fmt.Errorf("manifest component %q is missing required sha256", comp.Name)
		}
		got := ComputeComponentDigest(byComp[comp.Name])
		if got != comp.SHA256 {
			return fmt.Errorf("component %q digest mismatch: got %s, expected %s", comp.Name, got, comp.SHA256)
		}
	}
	return nil
}
