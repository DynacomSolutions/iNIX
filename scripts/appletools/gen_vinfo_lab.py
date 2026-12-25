#!/usr/bin/env python3
"""Writes the model sets of the VersionInfo.plist / .omo lab (4.INIX-391): python3 -I scripts/appletools/gen_vinfo_lab.py <out dir>.
Each set is a <name>.xcdatamodeld with the given versions, current version and entities (one String attribute each). The macOS runner compiles them with momc
(apple-tools-oracle.yml, mode vinfo), so Xcode's VersionInfo.plist and .omo exist for key orders, version names and entity counts that the earlier fixtures did not cover."""
import os, random, sys

SETS = {
    "V01": (["A", "B"], "B", ["E"]), "V02": (["A", "B", "C"], "C", ["E"]), "V03": (["Model", "Model 2"], "Model 2", ["E"]),
    "V04": (["Model", "Model 2", "Model 3"], "Model 3", ["E"]), "V05": (["v1", "v2"], "v2", ["E"]), "V06": (["V1", "V2", "V3", "V4"], "V4", ["E"]),
    "V07": (["Alpha", "Beta"], "Alpha", ["E"]), "V08": (["Version 1", "Version 2", "Version 10"], "Version 10", ["E"]), "V09": (["Release 1.0", "Release 1.1"], "Release 1.1", ["E"]),
    "V10": (["M1", "M2", "M10"], "M2", ["E"]), "V11": (["A very long version name", "A very long version name 2"], "A very long version name 2", ["E"]),
    "V12": (["Types", "Types 2"], "Types", ["E"]), "V13": (["Structure", "Structure 2"], "Structure", ["E"]), "V14": (["Options", "Options 2"], "Options", ["E"]),
    "V15": (["Fixture", "Fixture 2", "Fixture 3"], "Fixture 2", ["E"]), "V16": (["One", "Two", "Three", "Four", "Five"], "Three", ["E"]),
    "V17": (["Data", "Data 2", "Data 3", "Data 4", "Data 5", "Data 6"], "Data 6", ["E"]), "V18": (["Z"], "Z", ["E"]), "V19": (["Zeta Model"], "Zeta Model", ["E"]),
    "V20": (["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta"], "Theta", ["E"]),
}
words = ["Types", "Options", "Structure", "Fixture", "Group", "Base", "Leaf", "Twig", "Thing", "Opt", "Book", "Author", "Item", "Order", "Person", "Account", "Entry", "Tag", "Note",
         "Folder", "Document", "Task", "Project", "User", "Event", "Place", "Customer", "Invoice", "Line", "Address", "Phone", "Email", "Company", "Employee", "Department", "Product"]
rnd = random.Random(391)
for n in list(range(1, 15)) + [16, 18, 20, 24, 30]:
    SETS[f"E{n:02d}"] = (["Main", "Main 2"], "Main 2", rnd.sample(words, n))


# second batch (validation of the directory order model): many versions with names of all lengths and alphabets
rnd2 = random.Random(3910)
ALPHA = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ._-"
for i, n in enumerate([3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 20, 30]):
    vs = sorted({"".join(rnd2.choice(ALPHA) for _ in range(rnd2.randint(1, 14))).strip(" ") or "v" for _ in range(n)})
    vs = [v for v in vs if "." not in v[-1:] and not v.startswith("-")]
    SETS[f"W{i:02d}"] = (vs, rnd2.choice(vs), ["E"])


# third batch: one entity whose name has every length and alphabet, to see which entity names the writer shares between two versions
NAMES = ["Department", "DepartmentX", "Dep", "Customer", "CustomerInvoice", "CustomerInvoiceHeader", "customer", "Q", "Quality", "Zebra", "Zebras", "Xylophone", "Xylophones",
         "Reference", "References", "Application", "ApplicationX", "Organization", "Description", "Transaction", "Subscription", "Notification", "Item2", "Item_2", "Item10",
         "A1", "ABCDEFGHIJ", "abcdefghij", "abcdefghijk", "abcdefghijkl", "Entity", "EntityA", "Models", "Preferences", "Preference", "Profile", "ProfileImage", "Playlist"]
for i, n in enumerate(NAMES): SETS[f"N{i:02d}"] = (["Main", "Main 2"], "Main 2", [n])


def write(out):
    for name, (versions, current, entities) in sorted(SETS.items()):
        d = os.path.join(out, name + ".xcdatamodeld"); os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, ".xccurrentversion"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n\t<key>_XCCurrentVersionName</key>\n'
                    f"\t<string>{current}.xcdatamodel</string>\n</dict>\n</plist>\n")
        for v in versions:
            vd = os.path.join(d, v + ".xcdatamodel"); os.makedirs(vd, exist_ok=True)
            ents = "".join(f'    <entity name="{e}" representedClassName="{e}" syncable="YES">\n        <attribute name="name" optional="YES" attributeType="String"/>\n'
                           + ('        <attribute name="extra" optional="YES" attributeType="Integer 32" usesScalarValueType="YES"/>\n' if v != versions[0] else "") + "    </entity>\n" for e in entities)
            with open(os.path.join(vd, "contents"), "w") as f:
                f.write('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<model type="com.apple.IDECoreDataModeler.DataModel" documentVersion="1.0" lastSavedToolsVersion="23605" systemVersion="24A335" '
                        'minimumToolsVersion="Automatic" sourceLanguage="Swift" userDefinedModelVersionIdentifier="">\n' + ents + "</model>\n")


if __name__ == "__main__":
    write(sys.argv[1])
