package ibtool

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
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

func TestMacOS625WindowPositionMasks(t *testing.T) {
	root := repoRoot(t)
	cases := []struct {
		name string
		want string
	}{
		{"XibB.xib", "90e133f15e2ea01d2fc8ef0dec1d7424487194ab07c012bb9eac27ccc3a675f9"},
		{"XibL.xib", "fbddc5d213043c810941c3444d9f1c1c2b365431dce6c357f999cf9f8eaaa806"},
		{"XibLB.xib", "aa6e43a67a4c79ab3d2acc09fca5e4959d9389cb2a1cfcaa32646b40cb7712aa"},
		{"XibLR.xib", "b61d046e3369e764bc6baad27c253853ba344cf858489b621ff0c97fa35c0a85"},
		{"XibLRB.xib", "7b139d992bd7a60931637bd4998f433046471af2dfe1cabf1794858289aaaa2d"},
		{"XibLRT.xib", "8be17ca27bf28601c53f7abf5c0a6aa9109110100dff02607654a9516d46ba37"},
		{"XibLRTB.xib", "23c82d51590b7a2da66caeae3e41db5c82dfd18c252278d8c0c13beeaa46a38e"},
		{"XibLT.xib", "0e6bf3c0836a949cf9fdccc9210feb1c13c52ccad3f3bd2bc3a9330aaaf3175e"},
		{"XibLTB.xib", "5af441d81c2e68274f80027b8c7c5c3644a609c2f5d0d9159c736940abe41323"},
		{"XibNoMask.xib", "bdd38cae107e6ad23ae2c0ead7875b4f8c0737fe5b65b3b261d6a0040fc5a4a7"},
		{"XibNone.xib", "bdd38cae107e6ad23ae2c0ead7875b4f8c0737fe5b65b3b261d6a0040fc5a4a7"},
		{"XibR.xib", "43cf788196a10474fe8c13efc43cfedc563edf536f6e2a4315ea704ab244ef2a"},
		{"XibRB.xib", "7fbf8df7dbc527b8e4655f66dcbe4ef9fa202b95cc0d3f1a385c2c7a336e4e19"},
		{"XibRT.xib", "0fb6ee8384a3a318312ba1f1e28079e7904c740c2ed86e512f0b1d06068ac12e"},
		{"XibRTB.xib", "82049235586bd96980d558a2cf963e125e0ec92073a7836fe5e42670ae2b9c15"},
		{"XibT.xib", "9b9fb089fdf14e445f989b5dbef5ef55e58f914f7c1876f457c38347263879c9"},
		{"XibTB.xib", "2e32281a3eb2bc6aa6554741b4befc0c9b87adc7da220bb0f60f89142f1915e3"},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			inPath := filepath.Join(root, "examples", "ib-fixtures", "macos625", tc.name)
			data, err := os.ReadFile(inPath)
			if err != nil {
				t.Fatalf("read %s: %v", tc.name, err)
			}
			gotBytes, err := CompileXIB(data)
			if err != nil {
				t.Fatalf("CompileXIB %s: %v", tc.name, err)
			}
			if got := sha256Hex(gotBytes); got != tc.want {
				t.Fatalf("SHA-256 mismatch for %s:\n  got:  %s\n  want: %s", tc.name, got, tc.want)
			}
		})
	}
}

func TestSyntheticXIBsMatchPythonAndPinnedDigests(t *testing.T) {
	root := repoRoot(t)
	pyScript := filepath.Join(root, "scripts", "ib", "xib2nib.py")
	hasPy := false
	if _, err := exec.LookPath("python3"); err == nil {
		hasPy = true
	}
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
                                <modifierMask key="keyEquivalentModifierMask" control="YES" shift="YES"/>
                                <connections>
                                    <action selector="terminate:" target="-1" id="APP-a3"/>
                                </connections>
                            </menuItem>
                        </items>
                    </menu>
                </menuItem>
                <menuItem title="Format" id="APP-f1">
                    <modifierMask key="keyEquivalentModifierMask"/>
                    <menu key="submenu" title="Format" systemMenu="font" id="APP-f2">
                        <items>
                            <menuItem title="Show Fonts" keyEquivalent="t" id="APP-f3"/>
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
        <window title="Workspace Inspector" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" animationBehavior="utilityWindow" id="APP-wn">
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
		{
			name: "direct_xib_nsclassswapper",
			xib: `<?xml version="1.0" encoding="UTF-8"?>
<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" version="3.0" toolsVersion="23504" targetRuntime="MacOSX.Cocoa" customObjectInstantitationMethod="direct">
    <objects>
        <customObject id="-2" userLabel="File's Owner"/>
        <customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/>
        <customObject id="-3" userLabel="Application" customClass="NSObject"/>
        <customObject id="D1" customClass="NSCollectionViewItem"/>
    </objects>
</document>`,
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			goBytes, err := CompileXIB([]byte(tc.xib))
			if err != nil {
				t.Fatalf("CompileXIB failed: %v", err)
			}
			if !bytes.HasPrefix(goBytes, []byte("NIBArchive")) {
				t.Fatalf("missing NIBArchive header")
			}
			if hasPy {
				inPath := filepath.Join(tmp, tc.name+".xib")
				pyOut := filepath.Join(tmp, tc.name+".py.nib")
				if err := os.WriteFile(inPath, []byte(tc.xib), 0o644); err != nil {
					t.Fatal(err)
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
			}
		})
	}
}

func TestNIBArchiveLNETailSuperclassAndHashGrowth(t *testing.T) {
	objs := []Object{
		{
			Class: "UIColor",
			Values: []Value{
				{Key: "IBUINibLNEVersionKey", Type: ValInt8, Int: 1},
				{Key: "k01", Type: ValInt8, Int: 1},
				{Key: "k02", Type: ValInt8, Int: 2},
				{Key: "k03", Type: ValInt8, Int: 3},
				{Key: "k04", Type: ValInt8, Int: 4},
				{Key: "k05", Type: ValInt8, Int: 5},
				{Key: "k06", Type: ValInt8, Int: 6},
				{Key: "k07", Type: ValInt8, Int: 7},
				{Key: "k08", Type: ValInt8, Int: 8},
				{Key: "k09", Type: ValInt8, Int: 9},
				{Key: "k10", Type: ValInt8, Int: 10},
				{Key: "k11", Type: ValInt8, Int: 11},
				{Key: "k12", Type: ValInt8, Int: 12},
			},
		},
	}
	raw, err := WriteNIBArchive(objs)
	if err != nil {
		t.Fatalf("WriteNIBArchive failed: %v", err)
	}
	if !bytes.HasPrefix(raw, []byte("NIBArchive")) {
		t.Fatal("missing NIBArchive header")
	}
	if !bytes.HasSuffix(raw, []byte("LNE\x00")) {
		t.Fatal("expected LNE\\x00 tail when IBUINibLNEVersionKey is present")
	}
	if !bytes.Contains(raw, []byte("NSColor\x00")) {
		t.Fatal("expected superclass NSColor to be appended for UIColor")
	}
}

func TestFormatNum(t *testing.T) {
	cases := []struct {
		in   float64
		want string
	}{
		{0, "0"},
		{120, "120"},
		{1234567.5, "1234567.5"},
		{-42.25, "-42.25"},
	}
	for _, tc := range cases {
		if got := formatNum(tc.in); got != tc.want {
			t.Fatalf("formatNum(%v) = %q, want %q", tc.in, got, tc.want)
		}
	}
}

func TestInt16ObjectIDAndOverflow(t *testing.T) {
	b := newBuilder()
	o128, err := b.num(128)
	if err != nil {
		t.Fatalf("b.num(128): %v", err)
	}
	if o128.fields[0].typ != "int16" {
		t.Fatalf("expected int16 for 128, got %s", o128.fields[0].typ)
	}
	if _, err := b.num(maxInt16Value + 1); err == nil {
		t.Fatal("expected error for object id > MaxInt16")
	}
}

func TestErrorHandling(t *testing.T) {
	root := repoRoot(t)

	// Verify attributedTitle fixture is rejected cleanly instead of silently dropping it.
	t.Run("attributed_title_fixture_rejected", func(t *testing.T) {
		p := filepath.Join(root, "examples", "ib-fixtures", "mac-hmukin", "e2-mj-mi1-00.xib")
		data, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := CompileXIB(data); err == nil {
			t.Fatal("expected error for e2-mj-mi1-00.xib, got nil")
		}
	})

	// Deeply nested menu should fail with depth error instead of overflowing the stack.
	t.Run("deep_menu_nesting", func(t *testing.T) {
		var sb strings.Builder
		sb.WriteString(`<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/>`)
		sb.WriteString(`<menu id="m0" title="Main" systemMenu="main"><items>`)
		for i := 1; i <= maxMenuDepth+5; i++ {
			fmt.Fprintf(&sb, `<menuItem id="i%d" title="I"><menu key="submenu" id="m%d" title="S"><items>`, i, i)
		}
		for i := 1; i <= maxMenuDepth+5; i++ {
			sb.WriteString(`</items></menu></menuItem>`)
		}
		sb.WriteString(`</items></menu></objects></document>`)
		_, err := CompileXIB([]byte(sb.String()))
		if err == nil || !strings.Contains(err.Error(), "maximum depth") {
			t.Fatalf("expected maximum depth error, got %v", err)
		}
	})

	cases := []struct {
		name string
		xml  string
		want string
	}{
		{"empty", "", "empty XIB"},
		{"malformed_xml", "<document><objects></document>", "malformed XML"},
		{"duplicate_attr", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects/></document>`, "duplicate attribute"},
		{"wrong_root", `<plist version="1.0"/>`, "expected <document>"},
		{"wrong_type", `<document type="com.apple.InterfaceBuilder3.CocoaTouch.XIB"><objects/></document>`, "only macOS XIB"},
		{"unsupported_element", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><button id="b1"/></objects></document>`, "unsupported element <button>"},
		{"custom_view_rejected", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB" customObjectInstantitationMethod="direct"><objects><customObject id="-2"/><customView id="v1"/></objects></document>`, "top-level <customView>"},
		{"missing_files_owner", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-1"/></objects></document>`, "missing File's Owner"},
		{"outlet_to_first_responder", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="-1"/><customObject id="o" customClass="A"><connections><outlet property="x" destination="-1"/></connections></customObject></objects></document>`, "nil destination"},
		{"unknown_system_menu", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="M" systemMenu="bogus"/></objects></document>`, "top-level <menu"},
		{"context_menu_outside_main", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="Ctx"/></objects></document>`, "top-level <menu"},
		{"missing_menu_title", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" systemMenu="main"/></objects></document>`, "missing required title"},
		{"custom_object_missing_class", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="o1"/></objects></document>`, "missing required customClass"},
		{"empty_animation_behavior", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><window id="w1" title="W" animationBehavior=""><windowStyleMask key="styleMask" titled="YES"/></window></objects></document>`, "empty animationBehavior"},
		{"unsupported_style_mask_flag", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><window id="w1" title="W"><windowStyleMask key="styleMask" utility="YES"/></window></objects></document>`, "unsupported attribute"},
		{"non_finite_rect", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><window id="w1" title="W"><windowStyleMask key="styleMask" titled="YES"/><rect key="contentRect" x="NaN" y="0" width="100" height="100"/></window></objects></document>`, "non-finite"},
		{"out_of_range_rect", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><window id="w1" title="W"><windowStyleMask key="styleMask" titled="YES"/><rect key="contentRect" x="1e300" y="0" width="100" height="100"/></window></objects></document>`, "out-of-range"},
		{"proxy_custom_module_files_owner", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication" customModule="Mod"/></objects></document>`, "customModule is not supported on File's Owner"},
		{"proxy_custom_module_provider_first_responder", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="-1" customModuleProvider="target"/></objects></document>`, "customModuleProvider is not supported on First Responder"},
		{"proxy_custom_module_application", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="-3" customClass="NSApplication" customModule="Mod"/></objects></document>`, "customModule is not supported on Application"},
		{"content_view_autoresizing_flag", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><window id="w1" title="W"><windowStyleMask key="styleMask" titled="YES"/><view key="contentView" id="v1"><rect key="frame" x="0" y="0" width="100" height="100"/><autoresizingMask key="autoresizingMask" widthSizable="YES"/></view></window></objects></document>`, "unsupported autoresizingMask flag widthSizable=\"YES\""},
		{"duplicate_connections", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="o1" customClass="A"><connections/><connections/></customObject></objects></document>`, "duplicate <connections>"},
		{"duplicate_object_id", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><customObject id="o1" customClass="A"/><customObject id="o1" customClass="B"/></objects></document>`, "duplicate object id"},
		{"invalid_is_separator_item", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="M" systemMenu="main"><items><menuItem id="i1" title="X" isSeparatorItem="maybe"/></items></menu></objects></document>`, "isSeparatorItem=\"maybe\" must be YES or NO"},
		{"attributed_title_in_main_menu", `<document type="com.apple.InterfaceBuilder3.Cocoa.XIB"><objects><customObject id="-2" customClass="NSApplication"/><menu id="m1" title="M" systemMenu="main"><items><menuItem id="i1" title="X"><attributedTitle key="attributedTitle"/></menuItem></items></menu></objects></document>`, "attributedTitle"},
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

	t.Run("invalid_deployment_target", func(t *testing.T) {
		err := Compile(CompileOptions{
			InputPath:               "MainMenu.xib",
			OutputPath:              filepath.Join(t.TempDir(), "out.nib"),
			MinimumDeploymentTarget: "garbage",
		})
		if err == nil || !strings.Contains(err.Error(), "minimum-deployment-target") {
			t.Fatalf("expected deployment target error, got %v", err)
		}
	})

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
