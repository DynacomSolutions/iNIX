package ibtool

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

const (
	// Pinned SHA-256 matching both scripts/ib/xib2nib.py and M3 Max Xcode 27.3 (27C47) ibtool.
	pinnedMainMenuSHA256 = "23c82d51590b7a2da66caeae3e41db5c82dfd18c252278d8c0c13beeaa46a38e"
	// Pinned SHA-256 of examples/ib-fixtures/macos/MenuBar.xib compiled by scripts/ib/xib2nib.py.
	pinnedMenuBarSHA256 = "1df41e3a44586ccfe7f6d49b2fa19d1185a1fe329c9d281cafa953096eb83164"
)

func repoRoot(t *testing.T) string {
	t.Helper()
	wd, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	return filepath.Clean(filepath.Join(wd, "..", ".."))
}

func sha256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func TestMainMenuFixtureExactSHA256(t *testing.T) {
	root := repoRoot(t)
	inPath := filepath.Join(root, "apps", "inix-parity-runner", "Resources", "fixtures", "MainMenu.xib")
	outPath := filepath.Join(t.TempDir(), "MainMenu.nib")
	if err := Compile(CompileOptions{InputPath: inPath, OutputPath: outPath}); err != nil {
		t.Fatalf("Compile MainMenu.xib: %v", err)
	}
	gotBytes, err := os.ReadFile(outPath)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.HasPrefix(gotBytes, []byte("NIBArchive")) {
		t.Fatalf("output missing NIBArchive magic")
	}
	got := sha256Hex(gotBytes)
	if got != pinnedMainMenuSHA256 {
		t.Fatalf("MainMenu.nib SHA-256 mismatch:\n  got:  %s\n  want: %s", got, pinnedMainMenuSHA256)
	}
}

func TestMacOSFixturesMatchPythonXib2Nib(t *testing.T) {
	root := repoRoot(t)
	pyScript := filepath.Join(root, "scripts", "ib", "xib2nib.py")
	fixtures := []struct {
		rel  string
		want string
	}{
		{"examples/ib-fixtures/macos/MainMenu.xib", pinnedMainMenuSHA256},
		{"examples/ib-fixtures/macos/MenuBar.xib", pinnedMenuBarSHA256},
	}

	tmp := t.TempDir()
	for _, tc := range fixtures {
		t.Run(tc.rel, func(t *testing.T) {
			inPath := filepath.Join(root, filepath.FromSlash(tc.rel))
			goOut := filepath.Join(tmp, filepath.Base(tc.rel)+".go.nib")
			if err := Compile(CompileOptions{InputPath: inPath, OutputPath: goOut}); err != nil {
				t.Fatalf("Go Compile %s: %v", tc.rel, err)
			}
			goBytes, err := os.ReadFile(goOut)
			if err != nil {
				t.Fatal(err)
			}
			if got := sha256Hex(goBytes); got != tc.want {
				t.Fatalf("Go SHA-256 mismatch for %s:\n  got:  %s\n  want: %s", tc.rel, got, tc.want)
			}

			if _, err := exec.LookPath("python3"); err == nil {
				pyOut := filepath.Join(tmp, filepath.Base(tc.rel)+".py.nib")
				cmd := exec.Command("python3", "-I", pyScript, inPath, pyOut)
				if out, err := cmd.CombinedOutput(); err != nil {
					t.Fatalf("python3 xib2nib.py failed: %v\n%s", err, string(out))
				}
				pyBytes, err := os.ReadFile(pyOut)
				if err != nil {
					t.Fatal(err)
				}
				if !bytes.Equal(goBytes, pyBytes) {
					t.Fatalf("Go and Python NIB outputs differ for %s (%d vs %d bytes)", tc.rel, len(goBytes), len(pyBytes))
				}
			}
		})
	}
}

func TestSyntheticXIBsMatchPythonByteForByte(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("python3 not available")
	}
	root := repoRoot(t)
	pyScript := filepath.Join(root, "scripts", "ib", "xib2nib.py")
	tmp := t.TempDir()

	cases := []struct {
		name string
		xib  string
	}{
		{
			name: "custom_app_titles_module_and_window",
			xib: `<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" version="3.0" toolsVersion="23504" targetRuntime="MacOSX.Cocoa" propertyAccessControl="none" useAutolayout="YES">
    <objects>
        <customObject id="-2" userLabel="File's Owner" customClass="NSApplication"/>
        <customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/>
        <customObject id="-3" userLabel="Application" customClass="NSObject"/>
        <customObject id="APP-ad" customClass="CustomCoordinator" customModule="DemoApp" customModuleProvider="target">
            <connections>
                <outlet property="mainWindow" destination="APP-wn" id="APP-o1"/>
            </connections>
        </customObject>
        <menu title="Main Menu" systemMenu="main" id="APP-mm">
            <items>
                <menuItem title="DemoApp" id="APP-i1">
                    <modifierMask key="keyEquivalentModifierMask"/>
                    <menu key="submenu" title="DemoApp" systemMenu="apple" id="APP-s1">
                        <items>
                            <menuItem title="Preferences…" keyEquivalent="," id="APP-i2">
                                <connections>
                                    <action selector="openPrefs:" target="APP-ad" id="APP-a1"/>
                                </connections>
                            </menuItem>
                            <menuItem isSeparatorItem="YES" id="APP-i3"/>
                            <menuItem title="Hide DemoApp" keyEquivalent="h" id="APP-i4">
                                <modifierMask key="keyEquivalentModifierMask" option="YES" command="YES"/>
                                <connections>
                                    <action selector="hide:" target="-1" id="APP-a2"/>
                                </connections>
                            </menuItem>
                            <menuItem title="Quit DemoApp" keyEquivalent="q" id="APP-i5">
                                <connections>
                                    <action selector="terminate:" target="-1" id="APP-a3"/>
                                </connections>
                            </menuItem>
                        </items>
                    </menu>
                </menuItem>
                <menuItem title="Help" id="APP-h1">
                    <modifierMask key="keyEquivalentModifierMask"/>
                    <menu key="submenu" title="Help" systemMenu="help" id="APP-h2">
                        <items>
                            <menuItem title="DemoApp Help" keyEquivalent="?" id="APP-h3">
                                <connections>
                                    <action selector="showHelp:" target="-1" id="APP-ha1"/>
                                </connections>
                            </menuItem>
                        </items>
                    </menu>
                </menuItem>
            </items>
        </menu>
        <window title="Workspace Inspector" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" animationBehavior="documentWindow" id="APP-wn">
            <windowStyleMask key="styleMask" titled="YES" closable="YES" resizable="YES"/>
            <windowPositionMask key="initialPositionMask" topStrut="YES" rightStrut="YES"/>
            <rect key="contentRect" x="120" y="180" width="640" height="400"/>
            <rect key="screenRect" x="0.0" y="0.0" width="1440" height="900"/>
            <view key="contentView" id="APP-cv">
                <rect key="frame" x="0.0" y="0.0" width="640" height="400"/>
                <autoresizingMask key="autoresizingMask"/>
            </view>
        </window>
    </objects>
</document>`,
		},
		{
			name: "centered_window_no_position_mask",
			xib: `<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" version="3.0" toolsVersion="23504" targetRuntime="MacOSX.Cocoa">
    <objects>
        <customObject id="-2" userLabel="File's Owner" customClass="NSApplication"/>
        <customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/>
        <customObject id="-3" userLabel="Application" customClass="NSObject"/>
        <window title="Centered" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" id="W1">
            <windowStyleMask key="styleMask" titled="YES" closable="YES"/>
            <rect key="contentRect" x="10" y="20" width="320" height="200"/>
            <rect key="screenRect" x="0.0" y="0.0" width="1280" height="720"/>
            <view key="contentView" id="V1">
                <rect key="frame" x="0.0" y="0.0" width="320" height="200"/>
            </view>
        </window>
    </objects>
</document>`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			inPath := filepath.Join(tmp, tc.name+".xib")
			pyOut := filepath.Join(tmp, tc.name+".py.nib")
			if err := os.WriteFile(inPath, []byte(tc.xib), 0o644); err != nil {
				t.Fatal(err)
			}
			goBytes, err := CompileXIB([]byte(tc.xib))
			if err != nil {
				t.Fatalf("CompileXIB failed: %v", err)
			}
			cmd := exec.Command("python3", "-I", pyScript, inPath, pyOut)
			if out, err := cmd.CombinedOutput(); err != nil {
				t.Fatalf("python3 xib2nib.py failed: %v\n%s", err, string(out))
			}
			pyBytes, err := os.ReadFile(pyOut)
			if err != nil {
				t.Fatal(err)
			}
			if !bytes.Equal(goBytes, pyBytes) {
				t.Fatalf("byte mismatch for %s:\n  go: %s (%d bytes)\n  py: %s (%d bytes)",
					tc.name, sha256Hex(goBytes), len(goBytes), sha256Hex(pyBytes), len(pyBytes))
			}
		})
	}
}

func TestErrorHandling(t *testing.T) {
	cases := []struct {
		name string
		xml  string
		want string
	}{
		{"empty", "", "empty XIB"},
		{"malformed_xml", "<document><objects></document>", "malformed XML"},
		{"wrong_root", "<plist version=\"1.0\"/>", "expected <document>"},
		{"wrong_type", `<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB"><objects/></document>`, "only macOS XIB"},
		{"unsupported_element", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><button id="b1"/></objects></document>`, "unsupported element <button>"},
		{"missing_files_owner", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-1"/></objects></document>`, "missing File's Owner"},
		{"unknown_system_menu", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="M" systemMenu="bogus"/></objects></document>`, "unsupported system menu"},
		{"unknown_outlet_dest", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="o1" customClass="A"><connections><outlet property="w" destination="NOPE"/></connections></customObject></objects></document>`, "unknown destination"},
		{"unknown_action_target", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="M" systemMenu="main"><items><menuItem id="i1" title="X"><connections><action selector="go:" target="NOPE"/></connections></menuItem></items></menu></objects></document>`, "unknown target"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := CompileXIB([]byte(tc.xml))
			if err == nil {
				t.Fatalf("expected error containing %q, got nil", tc.want)
			}
			if !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("expected error containing %q, got %q", tc.want, err.Error())
			}
		})
	}

	t.Run("missing_file", func(t *testing.T) {
		err := Compile(CompileOptions{
			InputPath:  filepath.Join(t.TempDir(), "does-not-exist.xib"),
			OutputPath: filepath.Join(t.TempDir(), "out.nib"),
		})
		if err == nil {
			t.Fatal("expected error for missing input file, got nil")
		}
	})

	t.Run("missing_output_path", func(t *testing.T) {
		err := Compile(CompileOptions{
			InputPath: "MainMenu.xib",
		})
		if err == nil {
			t.Fatal("expected error for missing output path, got nil")
		}
	})
}
