package applepack

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
)

const (
	// ManifestSchema identifies the manifest.json schema version stored in packed archives.
	ManifestSchema = "inix-pack-manifest-v1"
	// ManifestFilename is the archive path of the bundle manifest.
	ManifestFilename = "manifest.json"

	ComponentSDKs    = "sdks"
	ComponentDxroot  = "dxroot"
	ComponentSimroot = "simroot"
	ComponentMetal   = "metal"
)

// DefaultComponents are packed when --components is omitted.
var DefaultComponents = []string{
	ComponentSDKs,
	ComponentDxroot,
	ComponentSimroot,
}

// ValidComponents lists every component accepted by `inix pack` and `inix pull`.
var ValidComponents = []string{
	ComponentSDKs,
	ComponentDxroot,
	ComponentSimroot,
	ComponentMetal,
}

// ComponentLayout maps each component name to its top-level archive directory.
var ComponentLayout = map[string]string{
	ComponentSDKs:    "xcode-inputs",
	ComponentDxroot:  "dxroot",
	ComponentSimroot: "simroot",
	ComponentMetal:   "metal",
}

// XcodeMeta records metadata read from Xcode's Contents/version.plist.
type XcodeMeta struct {
	Path                string `json:"path,omitempty"`
	AppName             string `json:"app_name,omitempty"`
	ShortVersion        string `json:"short_version,omitempty"`
	ProductBuildVersion string `json:"product_build_version,omitempty"`
}

// FileEntry describes a single file or symlink recorded in manifest.json.
type FileEntry struct {
	Path       string `json:"path"`
	Component  string `json:"component"`
	Type       string `json:"type"`
	Size       int64  `json:"size,omitempty"`
	SHA256     string `json:"sha256,omitempty"`
	LinkTarget string `json:"link_target,omitempty"`
}

// ComponentSummary summarizes one packed component and its aggregate digest.
type ComponentSummary struct {
	Name       string `json:"name"`
	RootPath   string `json:"root_path"`
	FileCount  int    `json:"file_count"`
	TotalBytes int64  `json:"total_bytes"`
	SHA256     string `json:"sha256"`
}

// Manifest is the top-level JSON document written to manifest.json inside a bundle.
type Manifest struct {
	Schema     string             `json:"schema"`
	CreatedAt  string             `json:"created_at"`
	HostOS     string             `json:"host_os,omitempty"`
	HostArch   string             `json:"host_arch,omitempty"`
	Xcode      XcodeMeta          `json:"xcode,omitempty"`
	SimRuntime string             `json:"sim_runtime,omitempty"`
	Components []ComponentSummary `json:"components"`
	Layout     map[string]string  `json:"layout"`
	Files      []FileEntry        `json:"files"`
}

// IsValidComponent reports whether name is a supported bundle component.
func IsValidComponent(name string) bool {
	for _, c := range ValidComponents {
		if c == name {
			return true
		}
	}
	return false
}

// ParseComponents parses a comma- or space-separated component specification.
// An empty specification returns a copy of DefaultComponents.
func ParseComponents(spec string) ([]string, error) {
	spec = strings.TrimSpace(spec)
	if spec == "" {
		out := make([]string, len(DefaultComponents))
		copy(out, DefaultComponents)
		return out, nil
	}
	fields := strings.FieldsFunc(spec, func(r rune) bool {
		return r == ',' || r == ' ' || r == '\t' || r == '\n'
	})
	if len(fields) == 0 {
		out := make([]string, len(DefaultComponents))
		copy(out, DefaultComponents)
		return out, nil
	}
	seen := make(map[string]struct{}, len(fields))
	var out []string
	for _, raw := range fields {
		c := strings.ToLower(strings.TrimSpace(raw))
		if c == "" {
			continue
		}
		if !IsValidComponent(c) {
			return nil, fmt.Errorf("unknown component %q (expected one of: %s)", c, strings.Join(ValidComponents, ", "))
		}
		if _, dup := seen[c]; !dup {
			seen[c] = struct{}{}
			out = append(out, c)
		}
	}
	return out, nil
}

// HasComponent reports whether target is present in components.
func HasComponent(components []string, target string) bool {
	for _, c := range components {
		if c == target {
			return true
		}
	}
	return false
}

// Validate checks manifest schema and structural invariants.
func (m *Manifest) Validate() error {
	if m == nil {
		return fmt.Errorf("manifest is nil")
	}
	if m.Schema != ManifestSchema {
		return fmt.Errorf("unsupported manifest schema %q (expected %q)", m.Schema, ManifestSchema)
	}
	if len(m.Components) == 0 {
		return fmt.Errorf("manifest has no components")
	}
	for _, c := range m.Components {
		if !IsValidComponent(c.Name) {
			return fmt.Errorf("manifest references unknown component %q", c.Name)
		}
	}
	return nil
}

// ComputeComponentDigest computes a deterministic SHA-256 digest over the sorted
// file entries belonging to a component.
func ComputeComponentDigest(entries []FileEntry) string {
	sorted := make([]FileEntry, len(entries))
	copy(sorted, entries)
	sort.Slice(sorted, func(i, j int) bool {
		return sorted[i].Path < sorted[j].Path
	})
	h := sha256.New()
	for _, e := range sorted {
		fmt.Fprintf(h, "%s\x00%s\x00%d\x00%s\x00%s\n", e.Path, e.Type, e.Size, e.SHA256, e.LinkTarget)
	}
	return hex.EncodeToString(h.Sum(nil))
}
