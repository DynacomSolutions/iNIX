package applepack

import (
	"archive/tar"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"runtime"
	"time"
)

// Pack streams a gzip-compressed tar archive containing all planned Apple assets
// plus a trailing manifest.json with per-file and per-component SHA-256 checksums.
func Pack(w io.Writer, opts PackOptions) (*Manifest, error) {
	plan, err := Plan(opts)
	if err != nil {
		return nil, err
	}
	return PackPlanArchive(opts.Context, w, plan, opts.Progress)
}

// PackPlanArchive streams a previously computed PackPlan into a .tar.gz writer. It stops with
// the context error when ctx is cancelled. A nil ctx is never cancelled.
func PackPlanArchive(ctx context.Context, w io.Writer, plan *PackPlan, progress io.Writer) (*Manifest, error) {
	if plan == nil {
		return nil, fmt.Errorf("pack plan is nil")
	}

	if ctx == nil {
		ctx = context.Background()
	}

	gz := newParallelGzipWriter(w)
	gzOpen := true
	defer func() {
		if gzOpen {
			_ = gz.Close() // stops the compression goroutines after an error
		}
	}()
	tw := tar.NewWriter(gz)

	byComp := make(map[string][]FileEntry, len(plan.Components))
	compBytes := make(map[string]int64, len(plan.Components))
	files := make([]FileEntry, 0, len(plan.Items))

	for i, item := range plan.Items {
		if progress != nil && (i == 0 || (i+1)%500 == 0 || i+1 == len(plan.Items)) {
			fmt.Fprintf(progress, "packing %d/%d: %s\n", i+1, len(plan.Items), item.ArchivePath)
		}

		if err := ctx.Err(); err != nil {
			return nil, err
		}

		if item.Mode.IsDir() {
			hdr := &tar.Header{
				Name:     item.ArchivePath + "/",
				Typeflag: tar.TypeDir,
				Mode:     int64(item.Mode.Perm()),
				ModTime:  time.Now().UTC(),
			}
			if err := tw.WriteHeader(hdr); err != nil {
				return nil, fmt.Errorf("write directory header %s: %w", item.ArchivePath, err)
			}
			fe := FileEntry{Path: item.ArchivePath, Component: item.Component, Type: "dir"}
			files = append(files, fe)
			byComp[item.Component] = append(byComp[item.Component], fe)
			continue
		}

		if item.IsSymlink {
			hdr := &tar.Header{
				Name:     item.ArchivePath,
				Typeflag: tar.TypeSymlink,
				Linkname: item.LinkTarget,
				Mode:     0o777,
				ModTime:  time.Now().UTC(),
			}
			if err := tw.WriteHeader(hdr); err != nil {
				return nil, fmt.Errorf("write symlink header %s: %w", item.ArchivePath, err)
			}
			fe := FileEntry{
				Path:       item.ArchivePath,
				Component:  item.Component,
				Type:       "symlink",
				LinkTarget: item.LinkTarget,
			}
			files = append(files, fe)
			byComp[item.Component] = append(byComp[item.Component], fe)
			continue
		}

		f, err := os.Open(item.SourcePath)
		if err != nil {
			return nil, fmt.Errorf("open %s: %w", item.SourcePath, err)
		}
		fi, err := f.Stat()
		if err != nil {
			_ = f.Close()
			return nil, fmt.Errorf("stat %s: %w", item.SourcePath, err)
		}

		hdr := &tar.Header{
			Name:     item.ArchivePath,
			Typeflag: tar.TypeReg,
			Size:     fi.Size(),
			Mode:     int64(fi.Mode().Perm()),
			ModTime:  fi.ModTime().UTC(),
		}
		if err := tw.WriteHeader(hdr); err != nil {
			_ = f.Close()
			return nil, fmt.Errorf("write header %s: %w", item.ArchivePath, err)
		}

		h := sha256.New()
		written, err := io.Copy(io.MultiWriter(tw, h), io.LimitReader(contextReader{ctx: ctx, r: f}, fi.Size()))
		closeErr := f.Close()
		if err != nil {
			return nil, fmt.Errorf("copy %s: %w", item.SourcePath, err)
		}
		if closeErr != nil {
			return nil, fmt.Errorf("close %s: %w", item.SourcePath, closeErr)
		}
		if written != fi.Size() {
			return nil, fmt.Errorf("short read for %s: got %d bytes, expected %d", item.SourcePath, written, fi.Size())
		}

		fe := FileEntry{
			Path:      item.ArchivePath,
			Component: item.Component,
			Type:      "file",
			Size:      written,
			SHA256:    hex.EncodeToString(h.Sum(nil)),
		}
		files = append(files, fe)
		byComp[item.Component] = append(byComp[item.Component], fe)
		compBytes[item.Component] += written
	}

	layout := make(map[string]string, len(plan.Components))
	summaries := make([]ComponentSummary, 0, len(plan.Components))
	for _, c := range plan.Components {
		rootPath := ComponentLayout[c]
		layout[c] = rootPath
		entries := byComp[c]
		summaries = append(summaries, ComponentSummary{
			Name:       c,
			RootPath:   rootPath,
			FileCount:  len(entries),
			TotalBytes: compBytes[c],
			SHA256:     ComputeComponentDigest(entries),
		})
	}

	manifest := &Manifest{
		Schema:     ManifestSchema,
		CreatedAt:  time.Now().UTC().Format(time.RFC3339),
		HostOS:     runtime.GOOS,
		HostArch:   runtime.GOARCH,
		Xcode:      plan.Xcode,
		SimRuntime: plan.SimRuntime,
		Components: summaries,
		Layout:     layout,
		Files:      files,
	}

	manifestBytes, err := json.Marshal(manifest)
	if err != nil {
		return nil, fmt.Errorf("marshal manifest: %w", err)
	}
	manifestBytes = append(manifestBytes, '\n')

	mHdr := &tar.Header{
		Name:     ManifestFilename,
		Typeflag: tar.TypeReg,
		Size:     int64(len(manifestBytes)),
		Mode:     0o644,
		ModTime:  time.Now().UTC(),
	}
	if err := tw.WriteHeader(mHdr); err != nil {
		return nil, fmt.Errorf("write manifest header: %w", err)
	}
	if _, err := tw.Write(manifestBytes); err != nil {
		return nil, fmt.Errorf("write manifest body: %w", err)
	}

	if err := tw.Close(); err != nil {
		return nil, fmt.Errorf("close tar writer: %w", err)
	}
	gzOpen = false
	if err := gz.Close(); err != nil {
		return nil, fmt.Errorf("close gzip writer: %w", err)
	}

	return manifest, nil
}
