package applepack

import (
	"context"
	"debug/macho"
	"encoding/json"
	"encoding/xml"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

const (
	defaultXcodeApp        = "/Applications/Xcode.app"
	defaultSystemRoot      = "/"
	defaultCryptexOSRoot   = "/System/Volumes/Preboot/Cryptexes/OS"
	defaultMetalAssetsRoot = "/System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain"
	defaultSimVolumesRoot  = "/Library/Developer/CoreSimulator/Volumes"
)

// PackOptions configures Mac-side asset discovery and archive packing.
type PackOptions struct {
	XcodePath      string
	SimRuntimePath string
	Components     []string
	DryRun         bool
	Context        context.Context // stops Pack when it is cancelled

	// Optional filesystem and command overrides (used for unit tests).
	SystemRoot      string
	CryptexOSRoot   string
	MetalAssetsRoot string
	SimVolumesRoot  string
	RunCommand      func(name string, args ...string) ([]byte, error)
	Progress        io.Writer
}

// PlannedItem maps one resolved source file or symlink to an archive path.
type PlannedItem struct {
	Component   string
	SourcePath  string
	ArchivePath string // forward-slash relative path inside the tar archive
	Size        int64
	Mode        os.FileMode
	IsSymlink   bool
	LinkTarget  string
}

// PlannedSourceGroup summarizes one top-level source path resolved for --dry-run.
type PlannedSourceGroup struct {
	Component   string
	SourcePath  string
	ArchiveDest string
	FileCount   int
	TotalBytes  int64
}

// SkippedLink is a source symlink that Unpack would reject, so it is left out of the bundle.
type SkippedLink struct {
	ArchivePath string
	Target      string
	Reason      string
}

// PackPlan holds the resolved sources and deterministic file list for a pack run.
type PackPlan struct {
	Components []string
	Xcode      XcodeMeta
	SimRuntime string
	Groups     []PlannedSourceGroup
	Items      []PlannedItem
	Skipped    []SkippedLink
	TotalBytes int64
}

func (o PackOptions) systemRoot() string {
	if o.SystemRoot != "" {
		return o.SystemRoot
	}
	return defaultSystemRoot
}

func (o PackOptions) cryptexOSRoot() string {
	if o.CryptexOSRoot != "" {
		return o.CryptexOSRoot
	}
	return defaultCryptexOSRoot
}

func (o PackOptions) metalAssetsRoot() string {
	if o.MetalAssetsRoot != "" {
		return o.MetalAssetsRoot
	}
	return defaultMetalAssetsRoot
}

func (o PackOptions) simVolumesRoot() string {
	if o.SimVolumesRoot != "" {
		return o.SimVolumesRoot
	}
	return defaultSimVolumesRoot
}

func (o PackOptions) runCmd(name string, args ...string) ([]byte, error) {
	if o.RunCommand != nil {
		return o.RunCommand(name, args...)
	}
	return exec.Command(name, args...).Output()
}

// NormalizeXcodePath strips /Contents/Developer or /Contents suffixes to return the .app root.
func NormalizeXcodePath(p string) string {
	cleaned := filepath.Clean(strings.TrimSpace(p))
	if cleaned == "" || cleaned == "." {
		return ""
	}
	devSuffix := filepath.Join("Contents", "Developer")
	if strings.HasSuffix(cleaned, string(filepath.Separator)+devSuffix) {
		return strings.TrimSuffix(cleaned, string(filepath.Separator)+devSuffix)
	}
	if strings.HasSuffix(cleaned, string(filepath.Separator)+"Contents") {
		return strings.TrimSuffix(cleaned, string(filepath.Separator)+"Contents")
	}
	return cleaned
}

// DetectXcode resolves the Xcode.app directory from opts.XcodePath, `xcode-select -p`,
// or `/Applications/Xcode.app`.
func DetectXcode(opts PackOptions) (string, error) {
	if opts.XcodePath != "" {
		cand := NormalizeXcodePath(opts.XcodePath)
		if info, err := os.Stat(cand); err == nil && info.IsDir() {
			return cand, nil
		}
		return "", fmt.Errorf("Xcode path %q does not exist or is not a directory", opts.XcodePath)
	}
	if out, err := opts.runCmd("xcode-select", "-p"); err == nil {
		cand := NormalizeXcodePath(string(out))
		if cand != "" {
			if info, statErr := os.Stat(cand); statErr == nil && info.IsDir() {
				return cand, nil
			}
		}
	}
	if info, err := os.Stat(defaultXcodeApp); err == nil && info.IsDir() {
		return defaultXcodeApp, nil
	}
	return "", fmt.Errorf("could not locate Xcode.app (pass --xcode /Applications/Xcode.app)")
}

// ReadXcodeMeta parses CFBundleShortVersionString and ProductBuildVersion from Contents/version.plist.
func ReadXcodeMeta(xcodeApp string) XcodeMeta {
	meta := XcodeMeta{
		Path:    xcodeApp,
		AppName: filepath.Base(xcodeApp),
	}
	data, err := os.ReadFile(filepath.Join(xcodeApp, "Contents", "version.plist"))
	if err != nil {
		return meta
	}
	kv := parseSimpleXMLPlist(data)
	meta.ShortVersion = kv["CFBundleShortVersionString"]
	meta.ProductBuildVersion = kv["ProductBuildVersion"]
	return meta
}

// parseSimpleXMLPlist extracts top-level string values from an Apple XML plist <dict>.
func parseSimpleXMLPlist(data []byte) map[string]string {
	out := map[string]string{}
	dec := xml.NewDecoder(strings.NewReader(string(data)))
	var currentKey string
	for {
		tok, err := dec.Token()
		if err != nil {
			break
		}
		se, ok := tok.(xml.StartElement)
		if !ok {
			continue
		}
		switch se.Name.Local {
		case "key":
			var k string
			if err := dec.DecodeElement(&k, &se); err == nil {
				currentKey = strings.TrimSpace(k)
			}
		case "string":
			if currentKey != "" {
				var v string
				if err := dec.DecodeElement(&v, &se); err == nil {
					out[currentKey] = strings.TrimSpace(v)
				}
				currentKey = ""
			}
		default:
			if se.Name.Local != "plist" && se.Name.Local != "dict" {
				currentKey = ""
			}
		}
	}
	return out
}

type simctlRuntimeEntry struct {
	PlatformIdentifier string `json:"platformIdentifier"`
	Version            string `json:"version"`
	Build              string `json:"build"`
	MountPath          string `json:"mountPath"`
	State              string `json:"state"`
}

// resolveRuntimeRootFromDir normalizes a RuntimeRoot, *.simruntime, or CoreSimulator volume mount path.
func resolveRuntimeRootFromDir(p string) (string, bool) {
	if p == "" {
		return "", false
	}
	if filepath.Base(p) == "RuntimeRoot" && isDirPath(p) {
		return p, true
	}
	direct := filepath.Join(p, "Contents", "Resources", "RuntimeRoot")
	if isDirPath(direct) {
		return direct, true
	}
	nested := filepath.Join(p, "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
	if isDirPath(nested) {
		return nested, true
	}
	matches, _ := filepath.Glob(filepath.Join(p, "Library", "Developer", "CoreSimulator", "Profiles", "Runtimes", "*.simruntime", "Contents", "Resources", "RuntimeRoot"))
	sort.Strings(matches)
	for _, m := range matches {
		if isDirPath(m) {
			return m, true
		}
	}
	return "", false
}

// DetectSimRuntime locates an iOS Simulator RuntimeRoot via opts.SimRuntimePath,
// `xcrun simctl runtime list -j`, or `/Library/Developer/CoreSimulator/Volumes/iOS_*`.
func DetectSimRuntime(opts PackOptions) (string, string, error) {
	if opts.SimRuntimePath != "" {
		if rt, ok := resolveRuntimeRootFromDir(opts.SimRuntimePath); ok {
			return rt, filepath.Base(opts.SimRuntimePath), nil
		}
		return "", "", fmt.Errorf("simulator runtime %q does not contain a RuntimeRoot directory", opts.SimRuntimePath)
	}

	if out, err := opts.runCmd("xcrun", "simctl", "runtime", "list", "-j"); err == nil {
		var parsed map[string]simctlRuntimeEntry
		if jsonErr := json.Unmarshal(out, &parsed); jsonErr == nil {
			var keys []string
			for k := range parsed {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys {
				e := parsed[k]
				if !strings.Contains(strings.ToLower(e.PlatformIdentifier), "ios") &&
					!strings.Contains(strings.ToLower(e.PlatformIdentifier), "iphonesimulator") {
					continue
				}
				if rt, ok := resolveRuntimeRootFromDir(e.MountPath); ok {
					desc := strings.TrimSpace(fmt.Sprintf("iOS %s (%s)", e.Version, e.Build))
					return rt, desc, nil
				}
			}
		}
	}

	volGlob := filepath.Join(opts.simVolumesRoot(), "iOS_*")
	vols, _ := filepath.Glob(volGlob)
	sort.Strings(vols)
	for _, vol := range vols {
		if rt, ok := resolveRuntimeRootFromDir(vol); ok {
			return rt, filepath.Base(vol), nil
		}
	}

	return "", "", fmt.Errorf("could not locate an iOS simulator RuntimeRoot (pass --sim-runtime)")
}

// Plan resolves every source path and file item for the requested components without writing an archive.
func Plan(opts PackOptions) (*PackPlan, error) {
	comps := opts.Components
	if len(comps) == 0 {
		comps = append([]string(nil), DefaultComponents...)
	}
	for _, c := range comps {
		if !IsValidComponent(c) {
			return nil, fmt.Errorf("unknown component %q", c)
		}
	}

	needXcode := HasComponent(comps, ComponentSDKs) ||
		HasComponent(comps, ComponentDxroot) ||
		HasComponent(comps, ComponentSimroot) ||
		HasComponent(comps, ComponentMetal)

	var xcodeApp string
	var xcodeMeta XcodeMeta
	if needXcode {
		var err error
		xcodeApp, err = DetectXcode(opts)
		if err != nil {
			if HasComponent(comps, ComponentSDKs) {
				return nil, err
			}
			// For non-sdks-only packs, warn if Xcode is missing only when required.
			xcodeApp = ""
		} else {
			xcodeMeta = ReadXcodeMeta(xcodeApp)
		}
	}

	plan := &PackPlan{
		Components: comps,
		Xcode:      xcodeMeta,
	}

	seen := map[string]struct{}{}
	addTree := func(comp, src, archiveDest string, excludeSuffixes []string, excludeSubpaths []string) (int, int64, error) {
		info, err := os.Lstat(src)
		if err != nil {
			return 0, 0, err
		}
		var count int
		var bytes int64
		addOne := func(srcFile, archPath string, fi os.FileInfo) error {
			archPath = path.Clean(strings.TrimPrefix(archPath, "/"))
			if _, exists := seen[archPath]; exists {
				return nil
			}
			item := PlannedItem{
				Component:   comp,
				SourcePath:  srcFile,
				ArchivePath: archPath,
				Mode:        fi.Mode(),
			}
			if fi.Mode()&os.ModeSymlink != 0 {
				target, err := os.Readlink(srcFile)
				if err != nil {
					return err
				}
				if _, err := planLinkTarget(archPath, target); err != nil {
					seen[archPath] = struct{}{}
					plan.Skipped = append(plan.Skipped, SkippedLink{ArchivePath: archPath, Target: target, Reason: err.Error()})
					return nil
				}
				item.IsSymlink = true
				item.LinkTarget = target
			} else if fi.Mode().IsRegular() {
				item.Size = fi.Size()
				bytes += fi.Size()
			} else {
				return nil
			}
			seen[archPath] = struct{}{}
			plan.Items = append(plan.Items, item)
			count++
			return nil
		}

		if info.Mode()&os.ModeSymlink != 0 || info.Mode().IsRegular() {
			if err := addOne(src, archiveDest, info); err != nil {
				return 0, 0, err
			}
		} else if info.IsDir() {
			// Folders that hold no packed file. filepath.Walk visits a parent before its children.
			var emptyDirs []PlannedItem
			hasChild := map[string]struct{}{}
			markParents := func(archPath string) {
				for dir := path.Dir(archPath); dir != "."; dir = path.Dir(dir) {
					if _, done := hasChild[dir]; done {
						return
					}
					hasChild[dir] = struct{}{}
				}
			}
			err = filepath.Walk(src, func(p string, fi os.FileInfo, walkErr error) error {
				if walkErr != nil {
					return walkErr
				}
				rel, err := filepath.Rel(src, p)
				if err != nil {
					return err
				}
				if rel == "." {
					return nil
				}
				relSlash := filepath.ToSlash(rel)
				for _, suf := range excludeSuffixes {
					if strings.HasSuffix(fi.Name(), suf) {
						if fi.IsDir() {
							return filepath.SkipDir
						}
						return nil
					}
				}
				for _, excl := range excludeSubpaths {
					if relSlash == excl || strings.HasPrefix(relSlash, excl+"/") {
						if fi.IsDir() {
							return filepath.SkipDir
						}
						return nil
					}
				}
				archPath := path.Clean(strings.TrimPrefix(path.Join(archiveDest, relSlash), "/"))
				if fi.IsDir() {
					emptyDirs = append(emptyDirs, PlannedItem{Component: comp, SourcePath: p, ArchivePath: archPath, Mode: fi.Mode()})
					return nil
				}
				if err := addOne(p, archPath, fi); err != nil {
					return err
				}
				if _, planned := seen[archPath]; planned {
					markParents(archPath)
				}
				return nil
			})
			if err != nil {
				return 0, 0, err
			}
			for i := len(emptyDirs) - 1; i >= 0; i-- {
				d := emptyDirs[i]
				if _, ok := hasChild[d.ArchivePath]; ok {
					continue
				}
				if _, ok := seen[d.ArchivePath]; ok {
					continue
				}
				seen[d.ArchivePath] = struct{}{}
				plan.Items = append(plan.Items, d)
				markParents(d.ArchivePath)
			}
		}

		if count > 0 {
			plan.Groups = append(plan.Groups, PlannedSourceGroup{
				Component:   comp,
				SourcePath:  src,
				ArchiveDest: archiveDest,
				FileCount:   count,
				TotalBytes:  bytes,
			})
			plan.TotalBytes += bytes
		}
		return count, bytes, nil
	}

	// 1. SDKs component
	if HasComponent(comps, ComponentSDKs) {
		platformsDir := filepath.Join(xcodeApp, "Contents", "Developer", "Platforms")
		for _, p := range RequiredSDKPlatforms {
			sdkDir := filepath.Join(platformsDir, p+".platform", "Developer", "SDKs")
			if !isDirPath(sdkDir) {
				return nil, fmt.Errorf("required SDK directory missing: %s", sdkDir)
			}
			if _, _, err := addTree(ComponentSDKs, sdkDir, path.Join("xcode-inputs", "sdks", p+".platform", "Developer", "SDKs"), nil, nil); err != nil {
				return nil, err
			}
			infoPlist := filepath.Join(platformsDir, p+".platform", "Info.plist")
			if _, err := os.Lstat(infoPlist); err == nil {
				if _, _, err := addTree(ComponentSDKs, infoPlist, path.Join("xcode-inputs", "sdks", p+".platform", "Info.plist"), nil, nil); err != nil {
					return nil, err
				}
			}
		}
		for _, p := range OptionalSDKPlatforms {
			sdkDir := filepath.Join(platformsDir, p+".platform", "Developer", "SDKs")
			if isDirPath(sdkDir) {
				if _, _, err := addTree(ComponentSDKs, sdkDir, path.Join("xcode-inputs", "sdks", p+".platform", "Developer", "SDKs"), nil, nil); err != nil {
					return nil, err
				}
				infoPlist := filepath.Join(platformsDir, p+".platform", "Info.plist")
				if _, err := os.Lstat(infoPlist); err == nil {
					if _, _, err := addTree(ComponentSDKs, infoPlist, path.Join("xcode-inputs", "sdks", p+".platform", "Info.plist"), nil, nil); err != nil {
						return nil, err
					}
				}
			}
		}

		tcLibBase := filepath.Join(xcodeApp, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "lib")
		for _, d := range ToolchainLibDirs {
			src := filepath.Join(tcLibBase, d)
			if !isDirPath(src) {
				continue
			}
			var excl []string
			if d == "swift" {
				excl = []string{"host"}
			}
			if _, _, err := addTree(ComponentSDKs, src, path.Join("xcode-inputs", "toolchain", "usr", "lib", d), nil, excl); err != nil {
				return nil, err
			}
		}

		versionPlist := filepath.Join(xcodeApp, "Contents", "version.plist")
		if _, err := os.Lstat(versionPlist); err != nil {
			return nil, fmt.Errorf("Xcode version.plist missing: %s", versionPlist)
		}
		if _, _, err := addTree(ComponentSDKs, versionPlist, path.Join("xcode-inputs", "meta", "version.plist"), nil, nil); err != nil {
			return nil, err
		}

		ssuDir := filepath.Join(xcodeApp, "Contents", "Frameworks", "SiriSSUKitModel.framework", "Versions", "A", "Resources")
		if isDirPath(ssuDir) {
			_, _, _ = addTree(ComponentSDKs, ssuDir, path.Join("xcode-inputs", "ssu-resources"), nil, nil)
		}
	}

	// 2. dxroot component
	if HasComponent(comps, ComponentDxroot) {
		sysRoot := opts.systemRoot()
		dxCount := 0
		for _, spec := range DxrootSystemSpecs {
			src := joinUnderRoot(sysRoot, spec.Source)
			if _, err := os.Lstat(src); err != nil {
				continue
			}
			n, _, err := addTree(ComponentDxroot, src, path.Join("dxroot", spec.Dest), spec.ExcludeSuffixes, nil)
			if err != nil {
				return nil, err
			}
			dxCount += n
		}
		for _, spec := range DxrootConsumerDataSpecs {
			var src, dest string
			if spec.FromXcode {
				if xcodeApp == "" {
					continue
				}
				src = filepath.Join(xcodeApp, filepath.FromSlash(spec.Source))
				dest = path.Join("dxroot", "Applications", filepath.Base(xcodeApp), spec.Dest)
			} else {
				src = joinUnderRoot(sysRoot, spec.Source)
				dest = path.Join("dxroot", spec.Dest)
			}
			if _, err := os.Lstat(src); err != nil {
				continue
			}
			n, _, err := addTree(ComponentDxroot, src, dest, spec.ExcludeSuffixes, nil)
			if err != nil {
				return nil, err
			}
			dxCount += n
		}

		cryptexRoot := opts.cryptexOSRoot()
		for _, cp := range DxrootCryptexPaths {
			src := joinUnderRoot(cryptexRoot, cp)
			if _, err := os.Lstat(src); err != nil {
				continue
			}
			dest := path.Join("dxroot", "System", "Cryptexes", "OS", strings.TrimPrefix(cp, "/"))
			n, _, err := addTree(ComponentDxroot, src, dest, nil, nil)
			if err != nil {
				return nil, err
			}
			dxCount += n
		}

		dyldGlob := filepath.Join(cryptexRoot, "System", "Library", "dyld", "dyld_shared_cache_arm64e*")
		dyldMatches, _ := filepath.Glob(dyldGlob)
		sort.Strings(dyldMatches)
		for _, m := range dyldMatches {
			dest := path.Join("dxroot", "System", "Library", "dyld", filepath.Base(m))
			n, _, err := addTree(ComponentDxroot, m, dest, nil, nil)
			if err != nil {
				return nil, err
			}
			dxCount += n
		}

		// Discover framework/bundle Info.plist + standard symlinks listed in dyld_shared_cache_arm64e.map
		// (mirrors scripts/darwinuser/root/system.txt `bundles` / sysvol.py:410-439).
		addSymlink := func(comp, archPath, target string) {
			archPath = path.Clean(strings.TrimPrefix(archPath, "/"))
			if _, exists := seen[archPath]; exists {
				return
			}
			seen[archPath] = struct{}{}
			plan.Items = append(plan.Items, PlannedItem{
				Component:   comp,
				ArchivePath: archPath,
				Mode:        os.ModeSymlink | 0o777,
				IsSymlink:   true,
				LinkTarget:  target,
			})
			dxCount++
		}

		nBundles, err := discoverSharedCacheBundles(sysRoot, cryptexRoot, addTree, addSymlink)
		if err != nil {
			return nil, err
		}
		dxCount += nBundles

		// Discover Mach-O dylib closure for Xcode's xctest binary
		// (mirrors scripts/darwinuser/root/consumer-data.txt `closure` / sysvol.py:350-408).
		if xcodeApp != "" {
			nClosure, err := discoverXctestClosure(xcodeApp, sysRoot, addTree, addSymlink)
			if err != nil {
				return nil, err
			}
			dxCount += nClosure
		}

		if dxCount == 0 {
			return nil, fmt.Errorf("dxroot component resolved 0 files under %s and %s", sysRoot, cryptexRoot)
		}
	}

	// 3. simroot component
	if HasComponent(comps, ComponentSimroot) {
		rtPath, rtDesc, err := DetectSimRuntime(opts)
		if err != nil {
			return nil, err
		}
		plan.SimRuntime = rtDesc
		simDest := path.Join("simroot", "Runtime.simruntime", "Contents", "Resources", "RuntimeRoot")
		if _, _, err := addTree(ComponentSimroot, rtPath, simDest, nil, nil); err != nil {
			return nil, err
		}
		if xcodeApp != "" {
			for _, spec := range SimDeveloperSpecs {
				src := filepath.Join(xcodeApp, filepath.FromSlash(spec.Source))
				if _, err := os.Lstat(src); err != nil {
					continue
				}
				dest := path.Join("simroot", spec.Dest)
				if _, _, err := addTree(ComponentSimroot, src, dest, spec.ExcludeSuffixes, nil); err != nil {
					return nil, err
				}
			}
		}
	}

	// 4. Optional metal component
	if HasComponent(comps, ComponentMetal) {
		metalCount := 0
		if xcodeApp != "" {
			metalBin := filepath.Join(xcodeApp, "Contents", "Developer", "Toolchains", "XcodeDefault.xctoolchain", "usr", "bin", "metal")
			if _, err := os.Lstat(metalBin); err == nil {
				n, _, err := addTree(ComponentMetal, metalBin, path.Join("metal", "usr", "bin", "metal"), nil, nil)
				if err != nil {
					return nil, err
				}
				metalCount += n
			}
		}
		metalAssets := opts.metalAssetsRoot()
		if isDirPath(metalAssets) {
			n, _, err := addTree(ComponentMetal, metalAssets, path.Join("metal", "Assets"), nil, nil)
			if err != nil {
				return nil, err
			}
			metalCount += n
		}
		if metalCount == 0 {
			return nil, fmt.Errorf("metal component requested, but neither Xcode metal binary nor %s was found", metalAssets)
		}
	}

	dropUnsafeLinkChains(plan)
	sort.Slice(plan.Items, func(i, j int) bool {
		return plan.Items[i].ArchivePath < plan.Items[j].ArchivePath
	})
	sort.Slice(plan.Skipped, func(i, j int) bool {
		return plan.Skipped[i].ArchivePath < plan.Skipped[j].ArchivePath
	})

	return plan, nil
}

// planRoot stands for the staging folder of Unpack when the planner applies its link policy.
const planRoot = "/inix-bundle"

// planLinkTarget applies the symlink policy of Unpack and returns the target it would create.
func planLinkTarget(archPath, target string) (string, error) {
	return resolveSafeSymlinkTarget(planRoot, archPath, filepath.Join(planRoot, filepath.FromSlash(archPath)), target)
}

// dropUnsafeLinkChains removes links whose chain leaves their component or loops. Unpack rejects a
// whole archive that holds one.
func dropUnsafeLinkChains(plan *PackPlan) {
	links := map[string]string{}
	for _, item := range plan.Items {
		if item.IsSymlink {
			if target, err := planLinkTarget(item.ArchivePath, item.LinkTarget); err == nil {
				links[filepath.Join(planRoot, filepath.FromSlash(item.ArchivePath))] = target
			}
		}
	}
	lookup := func(p string) (string, bool, error) {
		target, ok := links[p]
		return target, ok, nil
	}
	kept := plan.Items[:0]
	for _, item := range plan.Items {
		if item.IsSymlink {
			_, err := planLinkTarget(item.ArchivePath, item.LinkTarget)
			if err == nil {
				err = verifySymlinkChain(componentDir(planRoot, item.ArchivePath), filepath.Join(planRoot, filepath.FromSlash(item.ArchivePath)), lookup)
			}
			if err != nil {
				plan.Skipped = append(plan.Skipped, SkippedLink{ArchivePath: item.ArchivePath, Target: item.LinkTarget, Reason: err.Error()})
				continue
			}
		}
		kept = append(kept, item)
	}
	plan.Items = kept
}

func joinUnderRoot(root, absPath string) string {
	rel := strings.TrimPrefix(absPath, "/")
	return filepath.Join(root, filepath.FromSlash(rel))
}

func isDirPath(p string) bool {
	if p == "" {
		return false
	}
	info, err := os.Stat(p)
	return err == nil && info.IsDir()
}

var dyldMapBundleRe = regexp.MustCompile(`(?m)^(/\S.*\.(?:framework|bundle))/`)

type addTreeFunc func(comp, src, archiveDest string, excludeSuffixes []string, excludeSubpaths []string) (int, int64, error)
type addSymlinkFunc func(comp, archPath, target string)

// discoverSharedCacheBundles mirrors scripts/darwinuser/sysvol.py:bundles().
// It parses dyld_shared_cache_arm64e.map and collects Info.plist + standard bundle symlinks
// for every framework/bundle present under sysRoot.
func discoverSharedCacheBundles(sysRoot, cryptexRoot string, addTree addTreeFunc, addSymlink addSymlinkFunc) (int, error) {
	mapCandidates := []string{
		filepath.Join(cryptexRoot, "System", "Library", "dyld", "dyld_shared_cache_arm64e.map"),
		filepath.Join(sysRoot, "System", "Library", "dyld", "dyld_shared_cache_arm64e.map"),
	}
	var mapData []byte
	for _, cand := range mapCandidates {
		if b, err := os.ReadFile(cand); err == nil {
			mapData = b
			break
		}
	}
	if len(mapData) == 0 {
		return 0, nil
	}

	matches := dyldMapBundleRe.FindAllStringSubmatch(string(mapData), -1)
	nameSet := make(map[string]struct{}, len(matches))
	names := make([]string, 0, len(matches))
	for _, m := range matches {
		if len(m) < 2 {
			continue
		}
		fw := m[1]
		if _, dup := nameSet[fw]; !dup {
			nameSet[fw] = struct{}{}
			names = append(names, fw)
		}
	}
	sort.Strings(names)

	added := 0
	for _, fw := range names {
		src := joinUnderRoot(sysRoot, fw)
		fi, err := os.Lstat(src)
		if err != nil {
			continue
		}
		destBase := path.Join("dxroot", strings.TrimPrefix(fw, "/"))
		if fi.Mode()&os.ModeSymlink != 0 {
			n, _, err := addTree(ComponentDxroot, src, destBase, nil, nil)
			if err != nil {
				return added, err
			}
			added += n
			continue
		}
		if !fi.IsDir() {
			continue
		}

		for _, sub := range []string{"Versions/A/Resources", "Versions/C/Resources", "Resources", "Contents"} {
			plistSrc := filepath.Join(src, filepath.FromSlash(sub), "Info.plist")
			if _, err := os.Lstat(plistSrc); err != nil {
				continue
			}
			n, _, err := addTree(ComponentDxroot, plistSrc, path.Join(destBase, sub, "Info.plist"), nil, nil)
			if err != nil {
				return added, err
			}
			added += n

			if strings.HasPrefix(sub, "Versions/") {
				parts := strings.Split(sub, "/")
				if len(parts) >= 2 {
					ver := parts[1]
					base := strings.TrimSuffix(path.Base(fw), path.Ext(fw))
					addSymlink(ComponentDxroot, path.Join(destBase, "Versions", "Current"), ver)
					addSymlink(ComponentDxroot, path.Join(destBase, base), path.Join("Versions", "Current", base))
					addSymlink(ComponentDxroot, path.Join(destBase, "Resources"), path.Join("Versions", "Current", "Resources"))

					umbrellaPrefix := fw + "/Versions/" + ver + "/Frameworks/"
					for _, other := range names {
						if strings.HasPrefix(other, umbrellaPrefix) {
							addSymlink(ComponentDxroot, path.Join(destBase, "Frameworks"), "Versions/Current/Frameworks")
							break
						}
					}
				}
			}
			break
		}
	}
	return added, nil
}

// discoverXctestClosure mirrors scripts/darwinuser/sysvol.py:closure() for Xcode's xctest binary.
// It walks Mach-O LC_LOAD_DYLIB / LC_RPATH dependencies outside the dyld shared cache and adds
// each required dylib/framework (plus Resources and standard bundle symlinks) to dxroot.
func discoverXctestClosure(xcodeApp, sysRoot string, addTree addTreeFunc, addSymlink addSymlinkFunc) (int, error) {
	xcodeName := filepath.Base(xcodeApp)
	xcodeGuestPrefix := "/Applications/" + xcodeName
	exeGuest := path.Join(xcodeGuestPrefix, "Contents", "Developer", "usr", "bin", "xctest")

	guestToHost := func(guestPath string) (string, string, bool) {
		gp := path.Clean(guestPath)
		if gp == xcodeGuestPrefix || strings.HasPrefix(gp, xcodeGuestPrefix+"/") {
			rel := strings.TrimPrefix(gp, xcodeGuestPrefix)
			rel = strings.TrimPrefix(rel, "/")
			return filepath.Join(xcodeApp, filepath.FromSlash(rel)), path.Join("dxroot", "Applications", xcodeName, rel), true
		}
		if strings.HasPrefix(gp, "/") {
			return joinUnderRoot(sysRoot, gp), path.Join("dxroot", strings.TrimPrefix(gp, "/")), true
		}
		return "", "", false
	}

	todo := []string{exeGuest}
	visited := map[string]bool{}
	var exeRpaths []string
	added := 0

	for len(todo) > 0 {
		curGuest := todo[len(todo)-1]
		todo = todo[:len(todo)-1]
		curGuest = path.Clean(curGuest)
		if visited[curGuest] {
			continue
		}
		visited[curGuest] = true

		hostPath, archPath, ok := guestToHost(curGuest)
		if !ok {
			continue
		}
		fi, err := os.Lstat(hostPath)
		if err != nil {
			continue
		}
		if fi.Mode()&os.ModeSymlink != 0 {
			n, _, err := addTree(ComponentDxroot, hostPath, archPath, nil, nil)
			if err != nil {
				return added, err
			}
			added += n
			if tgt, rerr := os.Readlink(hostPath); rerr == nil && tgt != "" {
				nextGuest := tgt
				if !strings.HasPrefix(tgt, "/") {
					nextGuest = path.Clean(path.Join(path.Dir(curGuest), tgt))
				}
				todo = append(todo, nextGuest)
			}
			continue
		}
		if fi.IsDir() {
			continue
		}

		n, _, err := addTree(ComponentDxroot, hostPath, archPath, nil, nil)
		if err != nil {
			return added, err
		}
		added += n

		if idx := strings.Index(curGuest, ".framework/Versions/"); idx >= 0 {
			fwGuest := curGuest[:idx+len(".framework")]
			rest := curGuest[idx+len(".framework/Versions/"):]
			ver := strings.SplitN(rest, "/", 2)[0]
			if _, fwArch, ok := guestToHost(fwGuest); ok && ver != "" {
				binBase := path.Base(curGuest)
				addSymlink(ComponentDxroot, path.Join(fwArch, "Versions", "Current"), ver)
				addSymlink(ComponentDxroot, path.Join(fwArch, binBase), path.Join("Versions", "Current", binBase))
				addSymlink(ComponentDxroot, path.Join(fwArch, "Resources"), path.Join("Versions", "Current", "Resources"))
			}
		}
		if strings.Contains(curGuest, ".framework/") {
			resHost := filepath.Join(filepath.Dir(hostPath), "Resources")
			if isDirPath(resHost) {
				resArch := path.Join(path.Dir(archPath), "Resources")
				rn, _, rerr := addTree(ComponentDxroot, resHost, resArch, []string{".dSYM"}, nil)
				if rerr != nil {
					return added, rerr
				}
				added += rn
			}
		}

		libs, rpaths, ok := readMachODeps(hostPath)
		if !ok {
			continue
		}
		if curGuest == exeGuest {
			exeRpaths = rpaths
		}

		exeDir := path.Dir(exeGuest)
		loaderDir := path.Dir(curGuest)
		var expandedRpaths []string
		for _, rp := range append(append([]string(nil), rpaths...), exeRpaths...) {
			rp = strings.ReplaceAll(rp, "@executable_path", exeDir)
			rp = strings.ReplaceAll(rp, "@loader_path", loaderDir)
			expandedRpaths = append(expandedRpaths, rp)
		}

		for _, lib := range libs {
			if strings.HasPrefix(lib, "/usr/lib/") || strings.HasPrefix(lib, "/System/") {
				appleGuest := "/Library/Apple" + lib
				appleHost, _, ok := guestToHost(appleGuest)
				if !ok {
					continue
				}
				if _, err := os.Lstat(appleHost); err != nil {
					continue
				}
				linkGuest := lib
				if idx := strings.Index(lib, ".framework/"); idx >= 0 {
					linkGuest = lib[:idx+len(".framework")]
				}
				_, linkArch, _ := guestToHost(linkGuest)
				_, appleLinkArch, _ := guestToHost("/Library/Apple" + linkGuest)
				if rel, rerr := filepath.Rel(filepath.FromSlash(path.Dir(linkArch)), filepath.FromSlash(appleLinkArch)); rerr == nil {
					addSymlink(ComponentDxroot, linkArch, filepath.ToSlash(rel))
				}
				todo = append(todo, appleGuest)
				continue
			}

			var cands []string
			if strings.HasPrefix(lib, "@rpath/") {
				suffix := lib[len("@rpath"):]
				for _, rp := range append(expandedRpaths, exeDir) {
					cands = append(cands, path.Clean(rp+suffix))
				}
			} else {
				c := strings.ReplaceAll(lib, "@executable_path", exeDir)
				c = strings.ReplaceAll(c, "@loader_path", loaderDir)
				cands = append(cands, path.Clean(c))
			}

			for _, cand := range cands {
				cHost, _, ok := guestToHost(cand)
				if !ok {
					continue
				}
				if _, err := os.Lstat(cHost); err == nil {
					todo = append(todo, cand)
					break
				}
			}
		}
	}

	return added, nil
}

func readMachODeps(hostPath string) ([]string, []string, bool) {
	extract := func(f *macho.File) ([]string, []string) {
		libs, _ := f.ImportedLibraries()
		var rpaths []string
		for _, load := range f.Loads {
			if rp, ok := load.(*macho.Rpath); ok && rp.Path != "" {
				rpaths = append(rpaths, rp.Path)
			}
		}
		return libs, rpaths
	}

	if fat, err := macho.OpenFat(hostPath); err == nil {
		defer fat.Close()
		var chosen *macho.File
		for _, arch := range fat.Arches {
			if arch.Cpu == macho.CpuArm64 {
				chosen = arch.File
				break
			}
		}
		if chosen == nil && len(fat.Arches) > 0 {
			chosen = fat.Arches[0].File
		}
		if chosen == nil {
			return nil, nil, false
		}
		libs, rpaths := extract(chosen)
		return libs, rpaths, true
	}

	f, err := macho.Open(hostPath)
	if err != nil {
		return nil, nil, false
	}
	defer f.Close()
	libs, rpaths := extract(f)
	return libs, rpaths, true
}
