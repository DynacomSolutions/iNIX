#!/usr/bin/env python3
"""Writes the model sets of the .omo feature lab (4.INIX-468): python3 -I scripts/appletools/gen_omo_lab.py <out dir>.
Each set is a one-version <name>.xcdatamodeld holding one feature the Linux .omo writer used to refuse (uniqueness constraints without inheritance, many-to-many and bounded
relationships, user info with other than one entry, Float/Decimal/Date limits, transient attributes with relationships, and class hierarchies for the CFSet order of the
subentities). The macOS runner compiles them with momc (apple-tools-oracle.yml, mode omo3), several times each, so the order stability can be seen."""
import os, sys

HEAD = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<model type="com.apple.IDECoreDataModeler.DataModel" documentVersion="1.0" lastSavedToolsVersion="23605" '
        'systemVersion="24A335" minimumToolsVersion="Automatic" sourceLanguage="Swift" userDefinedModelVersionIdentifier="">\n')


def ent(name, body="", parent=None, abstract=False):
    return (f'    <entity name="{name}"' + (f' parentEntity="{parent}"' if parent else "") + f' representedClassName="{name}"' + (' isAbstract="YES"' if abstract else "")
            + f' syncable="YES">\n{body}    </entity>\n')


def attr(name, t="String", extra=""): return f'        <attribute name="{name}" optional="YES" attributeType="{t}"{extra}/>\n'
def uniq(*groups): return "        <uniquenessConstraints>\n" + "".join("            <uniquenessConstraint>\n" + "".join(f'                <constraint value="{c}"/>\n' for c in g) + "            </uniquenessConstraint>\n" for g in groups) + "        </uniquenessConstraints>\n"
def info(*pairs): return "        <userInfo>\n" + "".join(f'            <entry key="{k}" value="{v}"/>\n' for k, v in pairs) + "        </userInfo>\n"


def rel(name, dest, inv, many=False, extra="", rule="Nullify"):
    return (f'        <relationship name="{name}" optional="YES"' + (' toMany="YES"' if many else " maxCount=\"1\"") + f' deletionRule="{rule}" destinationEntity="{dest}" inverseName="{inv}" '
            f'inverseEntity="{dest}"{extra}/>\n')


def pair(a, b, ra, rb, ea="", eb="", many_a=True, many_b=True):
    """Two entities A and B joined by relationships ra (on A, to B) and rb (on B, to A)."""
    return ent(a, attr("name") + rel(ra, b, rb, many_a, ea)) + ent(b, attr("title") + rel(rb, a, ra, many_b, eb))


SETS = {}
# uniqueness constraints without inheritance
SETS["U01"] = ent("Book", attr("isbn") + attr("title") + uniq(["isbn"]))
SETS["U02"] = ent("Book", attr("isbn") + attr("title") + attr("year", "Integer 32", ' usesScalarValueType="YES"') + uniq(["title", "isbn"]))
SETS["U03"] = ent("Book", attr("isbn") + attr("title") + attr("year", "Integer 32", ' usesScalarValueType="YES"') + uniq(["year"], ["isbn", "title"]))
SETS["U04"] = ent("Book", attr("isbn") + uniq(["isbn"])) + ent("Author", attr("email") + attr("login") + uniq(["login"]))
SETS["U05"] = ent("Book", attr("isbn") + uniq(["isbn"])) + ent("Author", attr("email"))
SETS["U06"] = ent("Book", attr("isbn") + attr("title") + attr("year", "Integer 32", ' usesScalarValueType="YES"') + uniq(["year", "title", "isbn"], ["isbn"], ["title"]))
# many-to-many and bounded relationships
SETS["R01"] = pair("Student", "Course", "courses", "students")
SETS["R02"] = pair("Student", "Course", "courses", "students", ea=' ordered="YES"')
SETS["R03"] = pair("Student", "Course", "courses", "students", ea=' ordered="YES"', eb=' ordered="YES"')
SETS["R04"] = pair("Owner", "Pet", "pets", "owner", ea=' maxCount="5"', many_b=False)
SETS["R05"] = pair("Owner", "Pet", "pets", "owner", ea=' minCount="1" maxCount="3"', many_b=False)
SETS["R06"] = pair("Owner", "Pet", "pets", "owner", ea=' minCount="2"', many_b=False)
SETS["R07"] = pair("Owner", "Pet", "pets", "owner", ea=' maxCount="2" ordered="YES"', many_b=False)
SETS["R08"] = pair("Student", "Course", "courses", "students", ea=' maxCount="4"', eb=' maxCount="6"')
SETS["R09"] = pair("Owner", "Pet", "pets", "owner", ea=' maxCount="1"', many_b=False)
# user info with other than one entry (key order of the archived dictionary)
SETS["I01"] = ent("Note", attr("text") + info(("a", "1"), ("b", "2")))
SETS["I02"] = ent("Note", attr("text") + info(("zeta", "z"), ("alpha", "a"), ("mid", "m")))
SETS["I03"] = ent("Note", attr("text") + info(("k1", "v1"), ("k2", "v2"), ("k3", "v3"), ("k4", "v4")))
SETS["I04"] = ent("Note", attr("text") + info(*[(f"key{i}", f"value{i}") for i in range(9)]))
SETS["I05"] = ent("Note", attr("text") + info(*[(k, k.upper()) for k in ("name", "id", "color", "size", "kind", "owner", "level", "note", "tag", "zone", "x", "y", "z")]))
SETS["I06"] = ent("Note", attr("text") + "        <userInfo>\n        </userInfo>\n")
SETS["I07"] = ent("Note", attr("text") + info(("a", "1"), ("b", "2"))) + ent("Memo", attr("text") + info(("c", "3"), ("d", "4"), ("e", "5")))
# Float, Decimal and Date limits
SETS["L01"] = ent("Gauge", attr("level", "Float", ' defaultValueString="0.5" minValueString="0" maxValueString="1" usesScalarValueType="YES"'))
SETS["L02"] = ent("Gauge", attr("level", "Float", ' minValueString="-2.5" usesScalarValueType="YES"') + attr("peak", "Float", ' maxValueString="10.25" usesScalarValueType="YES"'))
SETS["L03"] = ent("Gauge", attr("price", "Decimal", ' defaultValueString="0.0" minValueString="1.5" maxValueString="99.99"'))
SETS["L04"] = ent("Gauge", attr("price", "Decimal", ' minValueString="0"') + attr("cap", "Decimal", ' maxValueString="100"'))
SETS["L05"] = ent("Gauge", attr("when", "Date", ' minDateTimeInterval="0" maxDateTimeInterval="1000000" usesScalarValueType="NO"'))
SETS["L06"] = ent("Gauge", attr("when", "Date", ' minDateTimeInterval="123456.5" usesScalarValueType="NO"') + attr("until", "Date", ' maxDateTimeInterval="-5000" usesScalarValueType="NO"'))
SETS["L07"] = ent("Gauge", attr("level", "Float", ' defaultValueString="0.25" minValueString="0.1" maxValueString="0.9" usesScalarValueType="YES"') + attr("n", "Double", ' minValueString="1" maxValueString="2"'))
# 4.INIX-478: negative fractional Decimal limits, and Decimal/Date/Float limits next to each other
SETS["L08"] = ent("Gauge", attr("price", "Decimal", ' minValueString="-1.5" maxValueString="-0.25"'))
SETS["L09"] = ent("Gauge", attr("price", "Decimal", ' minValueString="-99.99"') + attr("cap", "Decimal", ' maxValueString="2.75"') + attr("temp", "Decimal", ' minValueString="-0.5" maxValueString="0.5"'))
SETS["L10"] = ent("Gauge", attr("level", "Float", ' minValueString="-0.75" maxValueString="-0.125" usesScalarValueType="YES"') + attr("when", "Date", ' minDateTimeInterval="-61.5" maxDateTimeInterval="59" usesScalarValueType="NO"'))
# several relationship names shared by two entities, to-one, to-many and ordered (the SQL column order)
SETS["C01"] = (ent("Hub", attr("name") + rel("peer", "Node", "peer") + rel("next", "Node", "prev") + rel("prev", "Node", "next") + rel("tags", "Node", "tags", True)
                   + rel("kids", "Node", "owner", True) + rel("log", "Node", "logOf", True, ' ordered="YES"'))
               + ent("Node", attr("title") + rel("peer", "Hub", "peer") + rel("prev", "Hub", "next") + rel("next", "Hub", "prev") + rel("tags", "Hub", "tags", True)
                     + rel("owner", "Hub", "kids") + rel("logOf", "Hub", "log")))
SETS["C02"] = ent("Tree", attr("name") + rel("parent", "Tree", "children") + rel("children", "Tree", "parent", True) + rel("friends", "Tree", "friends", True)
                  + rel("best", "Tree", "bestOf") + rel("bestOf", "Tree", "best") + rel("trail", "Tree", "trailOf", True, ' ordered="YES"') + rel("trailOf", "Tree", "trail", True))
# transient attributes together with relationships
SETS["T01"] = ent("Owner", attr("name") + attr("scratch", "String", ' transient="YES"') + rel("pet", "Pet", "owner")) + ent("Pet", attr("title") + rel("owner", "Owner", "pet"))
SETS["T02"] = ent("Owner", attr("name") + attr("aaa", "String", ' transient="YES"') + rel("pets", "Pet", "owner", True)) + ent("Pet", attr("title") + rel("owner", "Owner", "pets"))
SETS["T03"] = ent("Owner", attr("name") + attr("zed", "String", ' transient="YES"') + attr("age", "Integer 32", ' usesScalarValueType="YES"') + attr("mid", "String", ' transient="YES"')
                  + rel("bff", "Pet", "bffOf") + rel("pets", "Pet", "owner", True) + rel("toys", "Pet", "toyOf", True, ' ordered="YES"'), ) \
    + ent("Pet", attr("title") + rel("owner", "Owner", "pets") + rel("bffOf", "Owner", "bff") + rel("toyOf", "Owner", "toys", True))
SETS["T04"] = ent("Base", attr("id") + attr("tmp", "String", ' transient="YES"') + rel("kids", "Kid", "base", True), abstract=True) + ent("Kid", attr("name") + attr("note", "String", ' transient="YES"') + rel("base", "Base", "kids"), parent="Base")
# class hierarchies: the CFSet order of the flattened subentities
H = {
    "H01": {"R": None, "A": "R", "B": "R"}, "H02": {"R": None, "A": "R", "B": "R", "C": "R"}, "H03": {"R": None, "A": "R", "B": "A"},
    "H04": {"R": None, "A": "R", "B": "A", "C": "B"}, "H05": {"R": None, "A": "R", "B": "A", "C": "A", "D": "R"}, "H06": {"R": None, "S": None, "A": "R", "B": "R", "C": "S", "D": "S"},
    "H07": {"R": None, "A": "R", "B": "R", "C": "R", "D": "R", "E": "R", "F": "R"},
    "H08": {"Root": None, "Left": "Root", "Right": "Root", "LL": "Left", "LR": "Left", "RL": "Right", "RR": "Right"},
    "H09": {"Animal": None, "Dog": "Animal", "Cat": "Animal", "Puppy": "Dog", "Kitten": "Cat", "Tiger": "Cat", "Wolf": "Dog", "Lion": "Cat"},
    "H10": {"Z": None, "Y": "Z", "X": "Y", "W": "X", "V": "W", "U": "V"},
}
for k, h in H.items(): SETS[k] = "".join(ent(n, attr("v" + n.lower()), parent=p) for n, p in h.items())


# 4.INIX-492: relationship kinds, self-inverse relationships and configurations the 4.INIX-481 rules were only fitted to (mode mom5: momc once each, .mom, .omo and VersionInfo.plist in the log)
def conf(name, *members): return f'    <configuration name="{name}">\n' + "".join(f'        <memberEntity name="{m}"/>\n' for m in members) + "    </configuration>\n"


O = ' ordered="YES"'
# to-many with a to-one inverse, in both directions of ownership, names that collide in the column table
SETS["N01"] = ent("Team", attr("name") + rel("members", "Player", "team", True) + rel("coach", "Player", "coachOf") + rel("sponsors", "Sponsor", "teams", True) + rel("home", "Sponsor", "homeOf"),
                  ) + ent("Player", attr("title") + rel("team", "Team", "members") + rel("coachOf", "Team", "coach") + rel("fans", "Sponsor", "fanOf", True)
                          ) + ent("Sponsor", attr("label") + rel("teams", "Team", "sponsors", True) + rel("homeOf", "Team", "home", True) + rel("fanOf", "Player", "fans"))
# ordered to-many with a to-one inverse (the inverse gets the order column)
SETS["N02"] = ent("List", attr("name") + rel("items", "Item", "list", True, O) + rel("done", "Item", "doneIn", True, O) + rel("top", "Item", "topOf"),
                  ) + ent("Item", attr("title") + rel("list", "List", "items") + rel("doneIn", "List", "done") + rel("topOf", "List", "top"))
# ordered to-many with a to-many inverse, ordered on both sides, and next to unordered many-to-many
SETS["N03"] = ent("Album", attr("name") + rel("tracks", "Track", "albums", True, O) + rel("tags", "Track", "tagged", True) + rel("best", "Track", "bestOf", True, O)
                  ) + ent("Track", attr("title") + rel("albums", "Album", "tracks", True) + rel("tagged", "Album", "tags", True) + rel("bestOf", "Album", "best", True, O))
# to-one with an ordered inverse next to every other kind, seven relationships
SETS["N04"] = ent("Hub", attr("name") + rel("a", "Spoke", "hub", True, O) + rel("b", "Spoke", "bHub") + rel("c", "Spoke", "cHubs", True) + rel("d", "Spoke", "dHubs", True, O)
                  + rel("e", "Spoke", "eHub", True) + rel("f", "Spoke", "fHub") + rel("g", "Spoke", "gHubs", True)
                  ) + ent("Spoke", attr("title") + rel("hub", "Hub", "a") + rel("bHub", "Hub", "b", True) + rel("cHubs", "Hub", "c", True) + rel("dHubs", "Hub", "d", True)
                          + rel("eHub", "Hub", "e") + rel("fHub", "Hub", "f") + rel("gHubs", "Hub", "g", True, O))
# self-inverse relationships: to-many (friends), to-one (spouse), ordered to-many (links), each alone and together
SETS["N05"] = ent("Person", attr("name") + rel("friends", "Person", "friends", True))
SETS["N06"] = ent("Person", attr("name") + rel("spouse", "Person", "spouse"))
SETS["N07"] = ent("Person", attr("name") + rel("links", "Person", "links", True, O))
SETS["N08"] = ent("Person", attr("name") + rel("friends", "Person", "friends", True) + rel("spouse", "Person", "spouse") + rel("parent", "Person", "kids") + rel("kids", "Person", "parent", True),
                  ) + ent("Pet", attr("title") + rel("buddies", "Pet", "buddies", True))
# configurations with other members
SETS["N09"] = (ent("A", attr("a")) + ent("B", attr("b")) + ent("C", attr("c")) + ent("D", attr("d")) + conf("X", "A", "B") + conf("Y", "B", "C"))
SETS["N10"] = (ent("A", attr("a")) + ent("B", attr("b")) + ent("C", attr("c")) + ent("D", attr("d")) + ent("E", attr("e")) + conf("Left", "A", "C", "E") + conf("Right", "B", "D", "E")
               + conf("All", "A", "B", "C", "D", "E"))
SETS["N11"] = (ent("Zed", attr("z")) + ent("Mid", attr("m")) + ent("Alpha", attr("a")) + conf("One", "Zed") + conf("Two", "Zed", "Alpha") + conf("Three", "Alpha", "Mid", "Zed"))


# 4.INIX-496: probes that tell the orders of relationship kinds apart. Each probe is a pair of entities A and B joined by relationships of the nine kinds (kind of the A end:
# to-one?, inverse to-one?, inverse ordered?, ordered?, as lists), with names chosen offline so that the column tables of the candidate orders differ. Mode mom6.
PROBES = [
    {"a": "PA00", "b": "PB00", "attrs_a": ["timc", "snrmjh"], "attrs_b": ["btQd", "niRa"], "rels": [[[False, False, True, False], "hsg", "nkaya"], [[False, True, False, True], "cxhi", "itXqm"], [[False, False, False, True], "leDiy", "lcc"], [[False, False, True, True], "jkH", "laC"], [[True, False, True, False], "lxuwhd", "aqkdl"]]},
    {"a": "PA01", "b": "PB01", "attrs_a": ["imD"], "attrs_b": ["onycq"], "rels": [[[False, False, True, True], "ilO", "ffy"], [[False, False, False, True], "gsVhep", "tdXtrv"], [[False, False, False, True], "djctd", "sxsjoj"], [[False, True, False, True], "zzrose", "cvjbs"], [[False, False, False, False], "psuy", "vidsj"], [[False, False, False, False], "mrsc", "ibvi"]]},
    {"a": "PA02", "b": "PB02", "attrs_a": ["cixm"], "attrs_b": ["upa"], "rels": [[[False, True, False, True], "zjB", "cdc"], [[False, False, True, True], "qydo", "xwwzi"], [[False, False, False, False], "zcic", "xcm"], [[True, False, False, False], "uopbbe", "vyx"]]},
    {"a": "PA03", "b": "PB03", "attrs_a": ["lgk"], "attrs_b": ["pllc"], "rels": [[[False, True, False, True], "txZl", "xnz"], [[True, False, True, False], "rxpmh", "vaGwpr"], [[True, True, False, False], "xkOt", "tqNfiz"], [[True, True, False, False], "daT", "mkvs"], [[True, False, True, False], "aqF", "jrop"], [[False, True, False, True], "bnxr", "gaiue"]]},
    {"a": "PA04", "b": "PB04", "attrs_a": ["vzd"], "attrs_b": ["myyj"], "rels": [[[False, False, True, True], "bgf", "hfOies"], [[True, False, False, False], "yctnvy", "gpQlx"], [[False, False, False, False], "hxdnke", "mhflau"], [[False, False, False, True], "utrz", "fjgf"], [[False, True, False, True], "lkf", "yvxt"], [[True, False, False, False], "lvhn", "yyz"]]},
    {"a": "PA05", "b": "PB05", "attrs_a": [], "attrs_b": ["yyhty", "keazm"], "rels": [[[False, True, False, False], "mgimr", "rwyrai"], [[False, True, False, True], "jwd", "pwC"], [[True, False, False, False], "klzj", "iqFm"], [[False, False, False, False], "pyf", "giu"], [[False, False, True, True], "keNnq", "ybO"], [[True, True, False, False], "qied", "pqf"]]},
    {"a": "PA06", "b": "PB06", "attrs_a": ["peQz", "jhoifa"], "attrs_b": ["hpbcic", "vbtmv"], "rels": [[[False, True, False, False], "ljiw", "tzlz"], [[False, True, False, True], "xbpdk", "gxdji"], [[False, False, True, True], "icB", "nfJq"], [[False, False, True, False], "jdJgl", "ilh"], [[True, False, False, False], "deice", "onz"], [[False, False, True, True], "awazey", "pcZmj"]]},
    {"a": "PA07", "b": "PB07", "attrs_a": [], "attrs_b": ["cyq", "fvepoz"], "rels": [[[True, True, False, False], "soFng", "duqc"], [[False, False, False, True], "hyX", "zoyxiw"], [[True, False, False, False], "ghsywp", "zgn"], [[False, False, True, True], "aijva", "jnishv"], [[True, False, False, False], "hpun", "hdwbo"]]},
    {"a": "PA08", "b": "PB08", "attrs_a": ["oeNmp", "kvu"], "attrs_b": ["vrri", "wkSxzv"], "rels": [[[False, False, True, False], "eklb", "bwqgnb"], [[False, True, False, False], "ylpcl", "znyhcj"], [[False, False, True, False], "tfBxj", "ojii"], [[False, False, True, True], "dtKawh", "kfpel"], [[True, False, True, False], "ovw", "hzqaz"]]},
]


def probe_body(sp, kinds=None):
    out = ""
    for side in "ab":
        me, oth = (sp["a"], sp["b"]) if side == "a" else (sp["b"], sp["a"])
        body = "".join(attr(x) for x in sp["attrs_" + side])
        for kd, na, nb in sp["rels"]:
            k = kd if side == "a" else [kd[1], kd[0], kd[3], kd[2]]
            mn, on = (na, nb) if side == "a" else (nb, na)
            body += rel(mn, oth, on, many=not k[0], extra=' ordered="YES"' if k[3] else "")
        out += ent(me, body)
    return out


for i, sp in enumerate(PROBES): SETS[f"P{i + 1:02d}"] = probe_body(sp)

# 4.INIX-496, second round: the first four split the 36 remaining hypotheses of the column rule (found by design2); the others are random shapes as a check. Mode mom6, sets Q*.
PROBES2 = [
    {"a": "QA00", "b": "QB00", "attrs_a": ["jsdo", "gdbbb", "vetbrp", "bdqj"], "attrs_b": ["pgh", "bhnoh", "gPgbb", "qGy", "ekbk"], "rels": [[[True, False, True, False], "qrup", "vgc"], [[True, False, True, False], "uUo", "nxsk"], [[False, True, False, False], "kdb", "ySth"], [[True, False, True, False], "jOa", "jx"], [[True, False, True, False], "akjk", "tVcjt"], [[False, False, False, False], "jeimt", "salb"]]},
    {"a": "QA01", "b": "QB01", "attrs_a": ["ccebf", "ulf", "ztvy", "pbxbno", "kge"], "attrs_b": ["gqflno", "vLw", "klavpd"], "rels": []},
    {"a": "QA02", "b": "QB02", "attrs_a": [], "attrs_b": ["kxmk", "ead"], "rels": []},
    {"a": "QA03", "b": "QB03", "attrs_a": ["mw", "nta", "be", "wxxltk"], "attrs_b": ["nnuh", "xJ", "dp", "nEd", "wwkm", "ugpri", "uUrg", "qf", "bd"], "rels": [[[True, True, False, False], "wf", "urql"], [[True, False, True, False], "pK", "xR"], [[True, False, True, False], "pja", "fqzdmf"]]},
    {"a": "QA04", "b": "QB04", "attrs_a": ["diouyr"], "attrs_b": ["bymyst", "spm", "aBbpu", "yndi", "wpbupw"], "rels": [[[True, True, False, False], "hGd", "theruv"], [[True, False, False, False], "pf", "qmf"], [[False, True, False, True], "rY", "ghgcc"], [[False, False, False, True], "twrcd", "xgxkcds"]]},
    {"a": "QA05", "b": "QB05", "attrs_a": ["fEa"], "attrs_b": ["qymswxt", "iTdptn", "joga"], "rels": [[[True, False, False, False], "caplyn", "zP"], [[False, False, True, True], "ahcvodm", "eH"]]},
    {"a": "QA06", "b": "QB06", "attrs_a": ["oprw", "gunij", "qk", "yil", "pxyyuqm", "imxrw"], "attrs_b": ["vdee"], "rels": [[[False, False, True, True], "xE", "dQgvcyn"]]},
    {"a": "QA07", "b": "QB07", "attrs_a": ["trtvsb", "sDuweiz", "bvqx"], "attrs_b": ["wJ", "utxab", "pmz", "nA", "yebzu", "iUfrvc"], "rels": []},
    {"a": "QA08", "b": "QB08", "attrs_a": ["qovsa", "klvit", "lL", "wefbp"], "attrs_b": ["cviy", "kNw", "dqunhg", "bPdtna", "xl"], "rels": [[[False, False, False, True], "cfxpgrs", "kphg"], [[False, True, False, False], "mxvrzg", "gz"], [[True, False, False, False], "vkkungq", "gilzhfl"], [[True, False, False, False], "ojjphw", "sVcij"], [[False, False, True, True], "snnq", "wmzdv"], [[False, False, False, True], "ppmf", "ntyiat"]]},
    {"a": "QA09", "b": "QB09", "attrs_a": [], "attrs_b": [], "rels": [[[False, True, False, False], "cgqlqh", "bVvzswx"], [[False, False, False, True], "iLj", "rcqglu"], [[False, False, False, False], "drp", "xnsod"], [[False, True, False, True], "phjzzqk", "pLxk"]]},
    {"a": "QA10", "b": "QB10", "attrs_a": ["yta", "gx", "hTpwy", "hydu", "sPfmpn", "bB", "zpir", "in"], "attrs_b": ["tO", "oFdy", "iyjdwl", "iAfjio", "xKfu", "yPvfwzv", "aZwwnum", "edjzd"], "rels": []},
    {"a": "QA11", "b": "QB11", "attrs_a": ["jOw", "rC"], "attrs_b": ["mJeq", "aNonm", "vbdhjbq", "jJ", "gNkca", "vjja"], "rels": [[[False, False, True, False], "sOhrivm", "yadqsae"], [[False, True, False, True], "itehv", "yPz"], [[True, True, False, False], "xqhywn", "maggbtg"], [[False, True, False, False], "dR", "zltqsq"]]},
    {"a": "QA12", "b": "QB12", "attrs_a": ["vsnngat", "dc", "gKki", "zfkeyr", "bfnenm", "bzs"], "attrs_b": ["xNezyw", "femdue", "lguyhma", "tywppqp", "sJ", "abdx", "pdl", "wm"], "rels": [[[True, True, False, False], "gu", "qpdwk"], [[False, False, True, True], "symjhvu", "fshampb"], [[False, True, False, False], "tYjc", "rx"], [[False, True, False, False], "jahmlo", "kxmyyq"]]},
    {"a": "QA13", "b": "QB13", "attrs_a": ["dqbx", "fer", "gscflgf", "jbnbml", "dvs", "yYu"], "attrs_b": ["zgzkc", "bbtyabf", "bbpf", "juufdix", "pUrz"], "rels": [[[True, False, True, False], "dp", "ii"], [[False, False, False, False], "jwdv", "oUdeb"], [[False, False, True, True], "ko", "ohshjv"]]},
    {"a": "QA14", "b": "QB14", "attrs_a": ["qxvdg", "fpkri", "ompqov", "qrfnmt", "uespkhi", "psq", "xadyuj"], "attrs_b": ["hNsuqt", "afw", "zK"], "rels": []},
    {"a": "QA15", "b": "QB15", "attrs_a": ["vx", "nrurj", "djoks"], "attrs_b": ["jHu", "tnd", "vphrn", "ruj"], "rels": [[[False, True, False, False], "kftlt", "uomau"], [[True, True, False, False], "su", "prxjyiq"], [[False, False, False, False], "nCbgznz", "zy"], [[False, False, True, True], "ebi", "nR"], [[False, False, True, True], "vti", "kl"], [[False, True, False, False], "etkxka", "ypcincw"], [[True, False, False, False], "jrqvdw", "ha"]]},
]
for i, sp in enumerate(PROBES2): SETS[f"Q{i + 1:02d}"] = probe_body(sp)

# third round: one probe that splits the last two table hypotheses and 24 random shapes with many ordered-inverse relationships (sets S*)
PROBES3 = [
    {"a": "SA00", "b": "SB00", "attrs_a": ["ibclk", "rigd"], "attrs_b": ["eXcg"], "rels": [[[True, False, True, False], "rDwk", "lur"], [[True, False, True, False], "fYnx", "zKb"], [[True, False, True, False], "rjized", "dQ"], [[True, False, False, False], "iboh", "yHofr"], [[True, False, True, False], "ugwv", "bi"], [[False, False, True, False], "lds", "xskwq"], [[True, False, True, False], "dkzzow", "ctxjvs"]]},
    {"attrs_a": ["fan", "mCakxo", "cV", "jn", "pbyj", "gtuqs", "amyu", "ruzvtpq", "qByu", "pV"], "attrs_b": ["rmcx", "ykagsc"], "rels": [[[True, False, True, False], "idbmr", "bfek"]], "a": "SA01", "b": "SB01"},
    {"attrs_a": ["uf", "nbxeo", "oxxx", "ojnzyaf", "qrekqd", "hSkc", "hgkimb"], "attrs_b": [], "rels": [[[True, False, True, False], "pferom", "ae"], [[True, False, True, False], "iz", "nUna"], [[True, False, True, False], "ql", "na"], [[False, False, True, True], "cRwum", "ipby"], [[False, False, False, False], "lauuf", "cwvel"], [[False, False, True, False], "cubyqmr", "yjymler"]], "a": "SA02", "b": "SB02"},
    {"attrs_a": ["nm", "rMl", "diqt", "bsmjd", "khuoios", "woq", "kBfd", "pxeprbp", "klh", "oq", "yjwsak", "wCi", "lnbta", "gbi"], "attrs_b": ["qgjpohj", "ot", "zgqc", "nZzod", "yUnql", "ggh", "gcm", "nu", "bh", "wJfjd", "kGqaxlz", "nhq", "mrgmc", "bjepx"], "rels": [[[False, False, True, True], "rrez", "zpp"], [[True, False, True, False], "iw", "pkmhqe"], [[False, True, False, True], "zz", "kWsdw"], [[False, True, False, True], "lVnkl", "kzygf"]], "a": "SA03", "b": "SB03"},
    {"attrs_a": [], "attrs_b": ["kB"], "rels": [[[True, False, True, False], "taoqlj", "bdqyd"], [[True, True, False, False], "xCyv", "fnepe"]], "a": "SA04", "b": "SB04"},
    {"attrs_a": [], "attrs_b": ["qYau", "xftko", "tXrgmuv", "xln", "urrf", "xayu", "lFd", "tdidclb", "einc", "zrdvrd", "jzzu", "jOhacdt", "mlvfe", "gHazn"], "rels": [[[False, False, True, False], "cevbloz", "hzn"], [[False, False, True, True], "cVa", "mLzhbbr"], [[True, False, True, False], "jhe", "zt"], [[True, False, True, False], "rInrllu", "btjlk"]], "a": "SA05", "b": "SB05"},
    {"attrs_a": ["aVej", "nGp", "zz", "vBr", "os", "swnwr", "gc", "jWagvb", "qdwbnzx", "mkvfuv"], "attrs_b": ["vdcbgev", "zwv", "qNwi", "rqv"], "rels": [[[True, False, True, False], "yMj", "dz"], [[True, False, True, False], "sbuv", "jjt"]], "a": "SA06", "b": "SB06"},
    {"attrs_a": ["blb"], "attrs_b": ["ynvf", "tchsmeq", "yp", "uzq"], "rels": [[[False, False, True, True], "ytvtdo", "uzr"], [[True, False, True, False], "jzyo", "jryssuz"]], "a": "SA07", "b": "SB07"},
    {"attrs_a": ["dR", "atpqnm", "zG", "kwn", "mc", "dGicw", "gcc", "uoxnowb", "jq", "kLlcktf", "mqkbg", "wjek", "hryb", "gkh"], "attrs_b": ["jYf", "zkpuo", "nxjc", "dtkms", "ehybfw", "ovtith", "qhw"], "rels": [[[False, True, False, False], "qWyelbe", "fvvmxzf"], [[True, False, False, False], "quf", "qVape"], [[True, False, True, False], "quohcnx", "mkbun"], [[False, False, True, False], "ckooadb", "lkyh"], [[True, False, True, False], "wvrpxy", "kvhbfeu"], [[False, False, True, True], "pNualue", "rjvc"]], "a": "SA08", "b": "SB08"},
    {"attrs_a": ["yGto", "ykt", "kBd", "gcfo", "rQ", "hudnehv", "yeslx", "tp", "xTfse", "xvzo", "sWzgfqf", "ddjufwa", "vmhruzh", "wczii"], "attrs_b": ["etg", "vw"], "rels": [[[False, False, False, True], "wuefl", "ezj"], [[True, False, True, False], "oIt", "jgs"]], "a": "SA09", "b": "SB09"},
    {"attrs_a": ["efuizm"], "attrs_b": [], "rels": [[[False, False, False, False], "eozx", "dwpp"], [[True, False, True, False], "dHlw", "qcdauw"], [[False, False, False, True], "oMefh", "kgxoyey"], [[True, False, True, False], "xzn", "isl"], [[False, True, False, True], "rWnvu", "phv"], [[False, False, True, True], "tlo", "kwauok"], [[True, False, True, False], "bHaiezi", "vyu"]], "a": "SA10", "b": "SB10"},
    {"attrs_a": ["fU", "unho", "gskj", "wyviup", "lfopqc", "uNx", "mVpu", "aGuh", "eihnes", "xgacx"], "attrs_b": ["thvfhbp", "vmm", "rj", "wfsnf", "rxss", "ynu", "zWdap"], "rels": [[[True, False, False, False], "iyorx", "bH"], [[True, True, False, False], "hdqpb", "tZlegh"], [[False, True, False, True], "cq", "rupju"], [[True, False, True, False], "zmzu", "tggbvv"], [[True, False, False, False], "uji", "eRmk"], [[True, True, False, False], "cLu", "dtob"], [[True, False, True, False], "lt", "butmxy"]], "a": "SA11", "b": "SB11"},
    {"attrs_a": ["krewf"], "attrs_b": ["pSvthdn", "vx", "cEosrhr", "hfc"], "rels": [[[True, False, True, False], "dEkugih", "oAb"]], "a": "SA12", "b": "SB12"},
    {"attrs_a": ["okdeove", "rttjrx", "puus", "gyh", "kccph", "wmj", "wivrsr", "qdoveep", "vox", "eZhc", "jKekvn", "sxb", "lNyub", "jov"], "attrs_b": ["gg", "qVj", "jcm", "nxo"], "rels": [[[True, False, False, False], "qja", "xwicyvw"], [[True, False, True, False], "mHlkot", "pBczy"], [[True, False, True, False], "dp", "wqwxar"], [[True, True, False, False], "lXe", "sftsuwj"], [[False, True, False, True], "oa", "qcin"]], "a": "SA13", "b": "SB13"},
    {"attrs_a": ["hablj"], "attrs_b": ["xvscg"], "rels": [[[True, False, True, False], "awhonf", "jyyb"]], "a": "SA14", "b": "SB14"},
    {"attrs_a": ["xjezd", "pwkcgl", "gj", "nbyywty", "ohgmd", "mLdugg", "yUzyqx"], "attrs_b": ["jYvxv", "aj"], "rels": [[[True, False, True, False], "rRqabc", "vYqql"], [[False, True, False, True], "pDawt", "mTukxqs"], [[True, False, True, False], "fgj", "amekt"]], "a": "SA15", "b": "SB15"},
    {"attrs_a": ["du", "fkigqw", "xvhpjwr", "shkvpy", "nwlyppb", "dMrerjp", "ddfp", "ulwcuzv", "cndv", "wo"], "attrs_b": ["hBgqff"], "rels": [[[False, False, True, True], "yFcnvcl", "bwanftu"], [[True, False, True, False], "hj", "yIsfjr"], [[True, False, True, False], "rbjjj", "crblxci"], [[True, True, False, False], "gbrqwt", "eJ"], [[False, False, False, False], "rNit", "zgs"], [[False, False, False, False], "hafin", "kj"], [[True, False, True, False], "gP", "lwllkrl"]], "a": "SA16", "b": "SB16"},
    {"attrs_a": [], "attrs_b": ["hqdit"], "rels": [[[False, False, False, True], "ydh", "xHpzml"]], "a": "SA17", "b": "SB17"},
    {"attrs_a": [], "attrs_b": ["bmoyro", "en"], "rels": [[[True, False, True, False], "evyw", "nobbhc"], [[False, True, False, True], "my", "gqy"]], "a": "SA18", "b": "SB18"},
    {"attrs_a": ["nxbpyfo", "aO", "mQ", "iue", "xe", "lk", "ttm", "jgrcj", "yYm", "bddhtoz", "emu", "cZkndj", "rgfkvri", "sknt"], "attrs_b": ["az", "gv", "fkkme", "tKj", "oqirr", "lIlyxq", "ylvafzz"], "rels": [[[True, False, True, False], "lDu", "xcoqi"], [[True, True, False, False], "xpsc", "fn"], [[False, True, False, False], "mxoqjjy", "phspkv"], [[True, False, True, False], "kHgy", "wrk"]], "a": "SA19", "b": "SB19"},
    {"attrs_a": [], "attrs_b": ["iSrvpi", "wtzrk", "aklhoir", "aNw", "oap", "uqfnu", "vlwtpr", "lwtj", "rkqi", "mygysft"], "rels": [[[False, True, False, True], "fdzxh", "bAtqze"], [[False, False, True, False], "mv", "gpfbcp"], [[True, False, True, False], "wwc", "nLktb"]], "a": "SA20", "b": "SB20"},
    {"attrs_a": ["yaap", "uDsot", "hkcu", "xnnxhi", "lq", "twjh", "pwd", "bSm", "ux", "pMc"], "attrs_b": ["jlmcrg", "psxxp", "yyxln", "mpjhewo", "qpjao", "jpzsdk", "iBbavw", "gRd", "bwyygx", "ok", "lo", "ch", "xk", "aidgkcj"], "rels": [[[True, True, False, False], "kYsd", "yri"], [[False, False, False, False], "pi", "ylenxb"], [[False, True, False, True], "tNvcqti", "sgi"]], "a": "SA21", "b": "SB21"},
    {"attrs_a": ["oyi", "kbml", "iImzqf", "berhf"], "attrs_b": ["pki", "yok", "yuzdit", "vs", "thbsyf", "xnc", "paszrro"], "rels": [[[True, False, True, False], "mOtngzc", "tHj"], [[True, True, False, False], "bnmwyne", "mTks"]], "a": "SA22", "b": "SB22"},
    {"attrs_a": ["vvm", "iTfrl", "rJzazuz", "nZ", "eCml", "zgw", "tzmxyr", "xs", "zBndvpy", "mXurhdy"], "attrs_b": ["zsi", "ivfztih"], "rels": [[[True, False, False, False], "lgpb", "tWee"], [[False, False, True, True], "np", "rXzkfu"], [[True, True, False, False], "uwp", "asuavug"], [[True, False, True, False], "oLaeo", "erwv"], [[False, True, False, False], "yknwyh", "yehiuzd"], [[True, False, True, False], "qcby", "taxc"]], "a": "SA23", "b": "SB23"},
    {"attrs_a": ["kngfrb", "pXz"], "attrs_b": ["wEghesk", "zCwquj", "pwx", "jayeif", "nPgrv", "wLysm", "iz"], "rels": [[[False, False, False, False], "wg", "au"]], "a": "SA24", "b": "SB24"},
]
for i, sp in enumerate(PROBES3): SETS[f"S{i + 1:02d}"] = probe_body(sp)

# fourth round: three probes that split the 81 combinations of hash keys for the order columns (design4), nine random shapes with many of them (sets V*)
PROBES4 = [
    {"a": "VA00", "b": "VB00", "attrs_a": ["vbmj", "umcjfn", "qm"], "attrs_b": ["rvym", "xxm", "lflzno", "oyw", "lifqx"], "rels": [[[True, False, True, False], "hdm", "gfktd"], [[True, False, True, False], "dtbz", "jizozjp"], [[True, False, True, False], "ria", "ulkc"], [[True, False, True, False], "vn", "st"], [[True, False, True, False], "da", "cafqbpb"], [[True, False, True, False], "uqk", "ypk"]]},
    {"a": "VA01", "b": "VB01", "attrs_a": [], "attrs_b": [], "rels": [[[True, False, True, False], "yilqx", "biix"], [[True, False, True, False], "qg", "nuwndq"], [[True, False, True, False], "zcf", "vcska"], [[False, False, False, False], "kerkr", "blz"], [[True, False, True, False], "ghnatl", "gip"], [[True, False, True, False], "mi", "mnt"], [[True, False, True, False], "jaq", "zi"]]},
    {"a": "VA02", "b": "VB02", "attrs_a": ["yleytz", "xcn", "zudvk"], "attrs_b": [], "rels": [[[True, False, True, False], "nuei", "wvmamdt"], [[True, False, True, False], "nncawgw", "aj"], [[True, False, True, False], "zv", "zsd"], [[True, False, True, False], "qgdfg", "rldjj"], [[True, False, True, False], "hyqsd", "lkei"], [[True, False, True, False], "jki", "wpjac"]]},
    {"attrs_a": ["rwy", "toae", "bpobdv", "ck", "tzxnti", "ezwu"], "attrs_b": [], "rels": [[[True, False, True, False], "wubruh", "jkfx"], [[True, False, True, False], "zwz", "ychc"], [[False, True, False, True], "gjvvyw", "inhd"], [[True, False, True, False], "iprg", "cvk"]], "a": "VA03", "b": "VB03"},
    {"attrs_a": ["iywl"], "attrs_b": [], "rels": [[[True, False, True, False], "nfxxg", "gdvm"], [[True, False, True, False], "hkcstp", "iwf"], [[True, False, True, False], "xaadx", "elgfxoz"], [[True, False, True, False], "ec", "vivzfpe"], [[True, False, True, False], "enpvx", "wcl"], [[False, False, False, False], "tq", "co"], [[True, False, True, False], "ituebnw", "gxywpt"], [[True, False, True, False], "mbpciom", "tiz"]], "a": "VA04", "b": "VB04"},
    {"attrs_a": ["qgvfn", "twwfzx", "yyeit", "fnmwyu", "al", "ksaqsnj"], "attrs_b": [], "rels": [[[True, False, True, False], "xee", "xoquvxn"], [[True, False, True, False], "jbpzrjr", "tl"], [[True, False, True, False], "scvtw", "gpvtu"], [[True, False, True, False], "lpzafhf", "qu"], [[True, False, True, False], "jtmjw", "snvf"]], "a": "VA05", "b": "VB05"},
    {"attrs_a": ["gntlk"], "attrs_b": ["vmisk"], "rels": [[[False, False, True, False], "uyakvo", "sibepk"], [[True, False, True, False], "ialyk", "fjtgxe"], [[True, False, True, False], "jyv", "ukpisz"], [[True, False, True, False], "myapsz", "yx"], [[True, False, True, False], "wyrho", "gm"]], "a": "VA06", "b": "VB06"},
    {"attrs_a": [], "attrs_b": [], "rels": [[[True, False, True, False], "qapg", "zouy"], [[True, False, True, False], "vpksoq", "uo"], [[True, False, True, False], "erjbv", "gxpc"], [[True, False, True, False], "gmzgbzt", "clvg"], [[True, False, True, False], "qfhwru", "gzp"], [[True, False, True, False], "rkf", "ic"], [[True, False, True, False], "zysixx", "ub"]], "a": "VA07", "b": "VB07"},
    {"attrs_a": [], "attrs_b": ["ik"], "rels": [[[False, False, True, True], "xwtxfje", "ykksks"], [[True, False, True, False], "eevo", "tbrwfe"], [[True, False, True, False], "qjirmx", "oyy"], [[True, False, True, False], "fvsof", "zr"], [[True, False, True, False], "fk", "vnuj"], [[True, False, True, False], "vpo", "yyczvc"], [[True, False, True, False], "cmpdarb", "wymehe"], [[True, False, True, False], "kt", "kjqtm"]], "a": "VA08", "b": "VB08"},
    {"attrs_a": ["cnuwedd", "ydow", "qynt"], "attrs_b": [], "rels": [[[True, False, True, False], "cfkxvbp", "agpqerj"], [[True, False, True, False], "lflrhp", "zgm"], [[True, False, True, False], "dgqsid", "vmzljk"], [[True, False, True, False], "jtyialq", "zj"], [[True, False, True, False], "plzk", "cnrme"], [[True, False, False, False], "fzenpuw", "gec"], [[True, False, True, False], "dbak", "wdms"], [[False, False, False, False], "cynra", "jdabm"]], "a": "VA09", "b": "VB09"},
    {"attrs_a": ["vuihi", "lci", "uy", "wm", "mvn", "eh"], "attrs_b": ["ll", "rg", "sugl"], "rels": [[[True, False, True, False], "br", "apkimha"], [[True, False, True, False], "yprckgb", "iuqqykh"], [[False, False, False, False], "dbqexm", "qynffz"]], "a": "VA10", "b": "VB10"},
    {"attrs_a": ["yjnb", "mlvtt", "qpm"], "attrs_b": ["zi", "udknvp", "egbah", "vfshwv", "mwxsy", "srhize"], "rels": [[[False, False, True, False], "kowlm", "dkrky"], [[False, True, False, False], "dk", "upbnbz"], [[True, True, False, False], "zgu", "rukxlbw"], [[True, False, True, False], "dpak", "wdspq"]], "a": "VA11", "b": "VB11"},
]
for i, sp in enumerate(PROBES4): SETS[f"V{i + 1:02d}"] = probe_body(sp)

# 4.INIX-505, fifth round: entities with two to seven order columns and long names (the second hash table hashes names of more than 23 characters by their first and last 16), 3 to 55 keys (bucket counts 11 to 113), one name of over 96 characters (sets W*)
PROBES5 = [
    {"a": "WA00", "b": "WB00", "attrs_a": ["sfpasjWY", "tlu"], "attrs_b": ["ylajR", "tWi", "yjnpja", "yximmXq"], "rels": [[[True, False, True, False], "oqaowyFeiibzbllPrnnygsjyk", "pgqkAbdllsnexlevrFuPieagL"], [[True, False, True, False], "dCwbakiPbywnUaWgaGmvzantw", "mfpdaybdqgqdJltapfezfddmlpUa"], [[True, False, True, False], "xaqwtxlzOteCcriqjytayyfVvph", "gkorgGoKlMJdspcsaxfrdGgeba"], [[True, False, True, False], "ijIkwpjrzrulbntmsrUxdxkr", "liafftvknuaQytkTJuckmrqSdqoc"], [[True, False, True, False], "ayprecOaPqgurmcxrOgdufevmRk", "aVhcyrgvhoghhkRwidsDkqii"], [[True, False, True, False], "ljiczvckwlwgHcTzpsexxszrfV", "feLvivggdiLdbjoxxoohjsufryruv"]]},
    {"a": "WA01", "b": "WB01", "attrs_a": [], "attrs_b": ["cSfud", "cjzrex", "nyjrrtg", "nlbqjDnl"], "rels": [[[True, False, True, False], "dmmtaderZwlrOmsomUdzefrlaThb", "sePczcPquciiWotgrrmzbpAorafqqv"], [[True, False, True, False], "muweMpeqgmaknqhFevkpvaxQi", "uyZWpufMkpamxZGuhpNdcwp"], [[True, False, True, False], "ivllikeqwwmjblnYCGohiGb", "fwnhwlsutlhcCwpBaimqps"], [[True, False, True, False], "zrmpMtriocnilylvkFQfgugcn", "ivkibxjoqKqcbbbjaqcsuae"], [[True, False, True, False], "iytcdLDmFfWmjmiHovxsTb", "ezurCqxkykyilkuyGPvvnlFFj"], [[True, False, True, False], "fwdZgFcIlyxdfsbaodubukggp", "wzdpxivfHicsstQtumytwkKJc"]]},
    {"a": "WA02", "b": "WB02", "attrs_a": ["nng", "pdiiou", "xycfmHq"], "attrs_b": [], "rels": [[[True, False, True, False], "bfiyerujFjcclwXnagxlbzYuMmmrf", "ezXTCUdliRoPzXqJDXazgqqecpg"], [[True, False, True, False], "fAHctqhQyhjvufyotuxNolyzzNiyuwrYJ", "dtnsazidjjxsorGnneuxgiPktZzfAZyvl"], [[True, False, True, False], "zjzfhkivyhbrvhzitzzwoujyugcjabrrcc", "sqpjnPhODykwithbyxfsknxlwg"], [[True, False, True, False], "fSktsrotPvooctbiSlpNszqdcnuu", "icowJjLwgtdonazblxhwjlRasWllvx"], [[True, False, True, False], "kxnetfttncusWwpkqoqaycwZdvm", "oojotmzyzPlihwakmsFFcdjhluPbqvxli"], [[True, False, True, False], "pabiUasrzsnenuOoASlcbdogubuvvuanqgcdsX", "xcQqdyvsuGcdytjdduqegsqkWbTjzqErfnrousU"]]},
    {"a": "WA03", "b": "WB03", "attrs_a": ["gdsdu"], "attrs_b": ["uxB"], "rels": [[[True, False, True, False], "nimbjfiwyyYVtjvycbslbq", "rptowboiSjMWsimtuoiZB"], [[True, False, True, False], "esgyoeejoddgequshoxlz", "hpobmrnjfbegbpjxwh"], [[True, False, True, False], "vggekpkvyklxnxcntxmTtu", "kwfmhwdwGHbggpfpgrullyl"], [[True, False, True, False], "dvuyalaXgnKbwvkzes", "wXcdzvyKihReUasjnIv"], [[True, False, True, False], "mdoAcntqPkNajnopd", "shuohmarjwtcjqsfZdyGp"]]},
    {"a": "WA04", "b": "WB04", "attrs_a": ["gDkr", "sxjrHmb", "qngcrf", "msr", "qwv", "pofj", "woivObmc", "qodwd", "jBkj", "yjNi", "idfCDo", "woo"], "attrs_b": [], "rels": [[[True, False, True, False], "xpNr", "yeaun"], [[True, False, True, False], "lkpvnFn", "ocosvf"], [[True, False, True, False], "wtkil", "njaayjmx"], [[True, False, True, False], "cmww", "qyco"]]},
    {"a": "WA05", "b": "WB05", "attrs_a": ["fXv", "pwIrpo", "zjnzuuid", "kUm", "cMgCzs", "daaz", "nquB", "pxjbdFr", "jzgpi", "ppq", "ryOtT", "ucaled", "bsibuj", "fwvv", "zrVcl", "lrrcvzq", "bblRzmw", "fVskeeaN", "ghhzyif", "ureCLumc", "gMejtp", "dwbxfnpg", "nwbx", "nwb"], "attrs_b": ["sowq", "wSbjTnda", "gDizfoT", "swk"], "rels": [[[True, False, True, False], "ouxchUCW", "uqfmnejv"], [[True, False, True, False], "sxgw", "vWqdLpzn"], [[True, False, True, False], "wlj", "xsUy"], [[True, False, True, False], "dgnxXZpf", "qHojlnq"], [[True, False, True, False], "kzcdvGfbl", "rCdufhtsx"]]},
    {"a": "WA06", "b": "WB06", "attrs_a": ["uxntqP", "eqrsLJdc", "ifx", "nhYpkeC", "deOx", "vwhccM", "zvpWhjpy", "iyUxjrvf", "bCee", "qmb", "csqt", "yqasvits", "vdxzsrxB", "bpcDiu", "rxOz", "kjrpyn", "jdauxkx", "mtDzl", "wWuuws", "xfw", "kpV", "lqtterf", "suutvjk", "yModvjh", "lvin", "qfDz", "nyjb", "kkEedl", "hsbz", "uladokj", "rFj", "upsuvix", "pxaz", "swyheti", "gcm", "uxq", "xPuXngk", "fkfa", "eciBp", "xzAzyrs"], "attrs_b": ["sbu", "tdao"], "rels": [[[True, False, True, False], "yeqfpwir", "xeMdI"], [[True, False, True, False], "jteolqj", "luRjSqbag"], [[True, False, True, False], "zwmb", "dqwmphWfc"], [[True, False, True, False], "bhpgSzP", "bqvmw"], [[True, True, False, False], "umls", "ged"], [[True, False, True, False], "rlf", "nmWfq"]]},
    {"a": "WA07", "b": "WB07", "attrs_a": ["wyyx", "hleWn", "eyd", "hHd", "wzttx", "pjh", "xcelv", "ssbcz", "teajD", "eqMfi"], "attrs_b": ["uaK", "laa", "ipv"], "rels": [[[True, False, True, False], "czKqnuxrtdcfwBKwcBr", "wkbnfgrdfARldinkiiyd"], [[False, True, False, False], "vhtZwvdnzpiljpnzsms", "gtgdTxVouraaheSvubyg"], [[True, False, True, False], "rnZqxfXfdTdlttxAtkBrorKoxoe", "qQvNCTljsjHwbzcbicufpdyjs"], [[False, False, False, True], "tqkxbeJflMctkerzTqpjf", "fidnNctbIjqnsbdwrnfsDgnb"], [[True, False, True, False], "idoasitbtnCziwhBGypuzzcd", "fiuxmylrxryjxdSvaybDCec"], [[True, False, True, False], "iwpeRthrecjilvoayq", "rCtAordasbFdraduUdAkjgjheym"]]},
    {"a": "WA08", "b": "WB08", "attrs_a": ["czupu", "jGqgbzn", "jcjy", "pbpciB", "gnMrbyb", "ltrjA", "zrezip", "tykaf", "gxyb", "csHvIEqe", "hyfleqw", "dyjZIupn", "carfwnv", "cTnkm", "vgepy", "kxt", "wtOdpp", "bwos", "uwhq", "jim", "otoewra", "qql", "dazels", "exeTsmcW", "dDiExa", "whqUknbk", "avh", "cvg", "kgXxDuip", "mhFa"], "attrs_b": [], "rels": [[[True, False, True, False], "wpebsTJupcqgi", "sEAimrdxibxAwblgvcf"], [[True, False, True, False], "bkMzilffKcobzozpoKJzfsq", "qnwpxtoQeumtrmtmyjsfgd"], [[True, False, True, False], "vzotmhpJmMrjlpcjskkjiaeqh", "pwigjblvVnrgbqsNpjnf"], [[False, False, False, True], "yesqWitaqadcxxspgmyu", "nquffRtnmxyu"], [[True, False, True, False], "akcwkgjkfigialSWksf", "sfGrdvfYIsochuoshrrcy"], [[True, False, True, False], "wkvytbnbokd", "trhzhpidcSgqejmLlEJbsejqj"]]},
    {"a": "WA09", "b": "WB09", "attrs_a": ["bsAcpyoO", "rkhqjRo"], "attrs_b": ["bziu", "nwif", "ziaQymT", "uotBNbp"], "rels": [[[True, False, True, False], "knnfoouzqjagzohpqruixGTZooJvZewVwmnKuslsuwgdhbmzJiVnminrbklltnllBsxudXcrcavvPldVfvwmqMsxHydGdeFJOa", "iDmmtoDHabeenawnehbuwfMcYqampqkjpvuoxVQgkzlblyoXZauijssylmwczaooKdzrotihrddlhtzxenrqkpAwgnaimqcvtlur"], [[True, False, True, False], "drEvkyniuzpaHanhfjzxkemaekivPprfahcluiemmuDnuewxfuvokNrqepKXbhmqbifqDMfwrvpzziiYueauycgtjdsuneuinUtrWbdxdb", "rWghxkckjMikzpLBwnvWjvjIqwjrndgfDzoorgatunFHFjxGnxtdcxmvmeXiAywnrxKjgkateoxLxfdmMilqcEruzsTvjkpuQwlM"], [[True, False, True, False], "zyfwbioSiFxWyjmtrxdndhKkbtwxtJswijtqzbgplmbnhjworTNzssgVmzgswFqbamrvwsucmhfzEWiVwPdvbwsLRcxvrgbbzvawiVbnkahcoX", "icywitOHlOJuzomnqulVkoscwynhKicmfnbOsxsggtvJokqzlJBcuElsKzPhxjdOrzapbGtjttmgxlxgzrjjFptyzgjLlxjafi"]]},
    {"a": "WA10", "b": "WB10", "attrs_a": ["ogm", "iulufyAs", "dhlltn", "pdqtvaf", "erieh", "txvjgNyp"], "attrs_b": [], "rels": [[[True, False, True, False], "oqiodicnsCpbs", "avkbsmx"], [[True, False, True, False], "unfoSkjt", "zZbjjvbRooq"], [[True, False, True, False], "kyqemgtnzK", "gHzingswFeFtr"], [[True, False, True, False], "xpjhahcha", "jetBukEbvYOqc"], [[True, False, True, False], "unLypSHgceafW", "gsessbpaNkqxi"], [[True, False, True, False], "hgbfqMahMbeo", "dzaupokQuaEqAWd"], [[False, False, False, False], "tepzmldat", "ozqopSgYLbixrdG"], [[False, False, False, True], "czuqEvhgwa", "uoitvjy"]]},
    {"a": "WA11", "b": "WB11", "attrs_a": ["vhNb", "miHcv", "gxN", "dhxzwgsg", "gddmmj", "hZGy", "tfIg", "iSrovgO", "mofc", "ibY", "fknhizbf", "txD", "fHTUtaS", "syqha", "rzsrlw", "lIire", "qlpled", "ronwc", "fqw", "wzLkpml"], "attrs_b": ["wvxgxd"], "rels": [[[True, False, True, False], "vgtfwkchwaq", "awqqqc"], [[True, False, True, False], "cfmneiak", "woejfz"], [[True, False, True, False], "ebrlt", "kzMoiqbjkqko"], [[True, False, True, False], "vNas", "kwinkle"], [[True, False, True, False], "mesgxp", "xwywoyankt"], [[True, False, True, False], "fRmuphoncg", "soqucI"], [[True, False, True, False], "gtddojd", "yuIA"], [[False, False, False, True], "tozastjti", "tdpfxrbzixu"]]},
    {"a": "WA12", "b": "WB12", "attrs_a": [], "attrs_b": [], "rels": [[[True, False, True, False], "nVvBwxswJajiqpaglglsulnFqjYvgvwngSpo", "vytRmhWswbibsaVjzfghtptjcmpdMosZavKmqVe"], [[True, False, True, False], "gjcqybstspjacDyHMytrklnhoyawjozvxJgmvizHsubgl", "xtmupwrvrfjshmetmuuagaeuctbmahUwsodctyvm"], [[True, False, True, False], "fiQiQaVKwjJykeFatpktQxovkhmkqsNocvhB", "qcagMOmhocOwzrbrrNuRanchyyuskotcrjvb"], [[True, False, True, False], "odNAbMjfkhrfbQwzekjrrvtfyTxqngBmUuqxpgny", "iaoEnfmpksvdxcfsejpNbgodgatwikkcyIqi"], [[True, False, True, False], "qzdvvpaqzyYsnggXidexmijiicotfannweirlYbjf", "dyyrwAihxwukzceyzmdtwqtsfeXcCbhgnte"], [[True, False, True, False], "urzwsWowbXkUyytzjlunrepJpZsbywsrmiy", "slxzxtfsykakvpnjaynVrmSdllsFxl"]]},
    {"a": "WA13", "b": "WB13", "attrs_a": ["xru", "lptmBgP", "jazqokbn", "urpbzc", "nlxrtAs"], "attrs_b": ["taEjihs"], "rels": [[[True, False, True, False], "ndcylflbegtqiiqxnkasvpRyvzQ", "aFsvmjgzWmxlnqgiydnfmgrcrC"], [[True, False, True, False], "bpxAemfpjwiobuspStbljwskhoG", "rlkNeousxLbqvahqbsapprt"], [[True, False, True, False], "dimnwKKkgwfQRddfwfvroBs", "yvskzRghvKweleUSwuhhady"], [[True, False, True, False], "jhcgggkvogPDduqybLalxZZXs", "xhlxihdieyddRfeaxLxypft"], [[True, False, True, False], "zCmVsgmarXmXlqykcWjmcr", "qcfXugUmadUajkcugbZauexhL"], [[True, False, True, False], "menonCcxftkPhsmzjVko", "lBoccTcqpdhrpqglZmkqhtAmtyk"]]},
]
for i, sp in enumerate(PROBES5): SETS[f"W{i + 1:02d}"] = probe_body(sp)

# 4.INIX-522, sixth round: non-ASCII names (NFC and NFD, CJK, astral characters, long names) and entities with 1366 and more SQL keys (sets X* and Y*, mode mom6)
import random, unicodedata
NFC, NFD = "Caf\u00e9", unicodedata.normalize("NFD", "Caf\u00e9")
_NA = [  # (entity A, entity B, attributes of A, [(to-one name on A, to-many name on B)]): every set has the ordered to-many that gives a to-one an order column
    ("Caf\u00e9A", "Caf\u00e9B", [NFC, "na\u00efve", "\u00fcber"], [(NFC + "R", "Stra\u00dfe"), ("\u00e9t\u00e9", "\u00c9T\u00c9s"), ("zo\u00eb", "zoe")]),
    ("CafA\u00e9", "CafB\u00e9", [NFD, "nai\u0308ve", "u\u0308ber"], [(NFD + "R", "Stra\u00dfe"), ("e\u0301te\u0301", "E\u0301TE\u0301s"), ("zoe\u0308", "zoe")]),
    ("A" + NFC, "B" + NFD, [NFC, NFD, "x" + NFC, "x" + NFD], [(NFC + "1", "m" + NFC), (NFD + "1", "m" + NFD)]),
    ("\u65e5\u672c\u8a9e", "\u4e2d\u6587", ["\u540d\u524d", "\u0928\u093e\u092e", "\u0627\u0633\u0645", "\u0418\u043c\u044f"], [("\u5b50", "\u89aa"), ("\u0434\u0435\u0442\u0438", "\u0440\u043e\u0434"), ("\u03b1\u03b2\u03b3", "\u0394\u0395")]),
    ("Emoji\U0001f600", "\U0001d49cB", ["\U0001f600", "a\U0001f600b", "\U0001d49c", "\U00010400x", "\uffeeq"], [("\U0001f600r", "\U0001f601"), ("\U0001d49cr", "\U0001d49d"), ("\U00010428", "\U00010400")]),
    ("LongA\u00e9", "LongB\u00e9", ["\u00e9" * 24, "x" * 20 + "\u00e9" * 6, "\u65e5" * 30, "\U0001f600" * 12, "abcdefgh" + "\u00e9" * 20 + "ijklmnopqrstuvwx"],
     [("r" + "\u00e9" * 25, "s" + "\u00fc" * 30), ("\u65e5" * 24 + "q", "\U0001f600" * 13), ("n" * 40 + "\u00e9", "m\u00e9" * 20)]),
    ("VeryLong\u00e9", "VeryLongB", ["\u00e9" * 97, "ab\u00e9" * 40, "\U0001f600" * 49, "x" * 95 + "\u65e5\u65e5\u65e5", "\u00fc" * 130], [("t" + "\u00e9" * 100, "u" + "\u00fc" * 110)]),
]
# X01 to X07: ASCII entity names (momc compiles them); X08 to X10: the first three with non-ASCII entity names, which momc refuses (NSKnownKeysDictionary exception in -[NSSQLModel _generateModelWithError:], mode mom6 run 40821913092)
for i, (ea, eb, attrs, rels) in enumerate(_NA):
    ae, be = (f"Ea{i + 1}", f"Eb{i + 1}")
    for k, (x, y) in enumerate(((ae, be), (ea, eb))):
        if k == 1 and i > 2: continue
        SETS[f"X{i + 1:02d}" if k == 0 else f"X{i + 8:02d}"] = ent(x, "".join(attr(a) for a in attrs) + "".join(rel(r, y, i2, False) for r, i2 in rels)) + ent(y, attr("title") + "".join(rel(i2, x, r, True, ' ordered="YES"') for r, i2 in rels))

# Z01 to Z10: which of those momc accepts. X01 to X10 all have non-ASCII relationship names and fail in `-[NSSQLEntity _generateInverseRelationshipsAndMore]` (nil object), so the
# parts are split: attributes only, relationships only, entity names only, long names, case, and the order of UTF-16 units against code points.
_O = lambda r, i2, big="B": rel(r, big, i2, False)   # a to-one relationship; its inverse is built by _Zinv
def _zpair(ea, eb, attrs_a, rels, ordered=True, attrs_b=("title",)):
    """`ea` with `attrs_a` and to-one relationships (name, inverse name) to `eb`, whose to-many inverses are ordered (unordered when `ordered` is False)."""
    return (ent(ea, "".join(attr(x) for x in attrs_a) + "".join(rel(r, eb, i2, False) for r, i2 in rels))
            + ent(eb, "".join(attr(x) for x in attrs_b) + "".join(rel(i2, ea, r, True, ' ordered="YES"' if ordered else "") for r, i2 in rels)))
_AN = [NFC, NFD, "\u65e5\u672c\u8a9e", "\U0001f600", "na\u00efve", "\u00fcber"]
_LONG = ["a\u00e9" * 12, "\u00e9" * 24, "\u65e5" * 30, "\U0001f600" * 12, "abcdefgh" + "\u00e9" * 20 + "ijklmnopqrstuvwx", "\u00e9" * 97, "ab\u00e9" * 40, "\U0001f600" * 49]
_ASCII_R = [("r1", "i1"), ("r2", "i2"), ("r3", "i3")]
SETS["Z01"] = ent("Ea", "".join(attr(x) for x in _AN))
SETS["Z02"] = _zpair("Ea", "Eb", _AN + ["plain"], _ASCII_R)
SETS["Z03"] = _zpair("Ea", "Eb", ["x"], [("r1", "i1"), (NFC, "i2")], ordered=False)
SETS["Z04"] = _zpair("Ea", "Eb", ["x"], [("r1", "i1"), ("r2", NFC)], ordered=False)
SETS["Z05"] = ent("Caf\u00e9", attr("x"))
SETS["Z06"] = _zpair("Caf\u00e9", "Eb", ["x"], [("r1", "i1")], ordered=False)
SETS["Z07"] = _zpair("Ea", "Eb", _LONG + ["plain"], _ASCII_R)
SETS["Z08"] = _zpair("Ea", "Eb", [f"{c}{k}" for k in range(4) for c in ("\u00c9", "\u00e9", "e\u0301", "\u00c4", "\u00e4", "\u00df", "\u0130", "\u0131", "\u03a3", "\u03c3", "\u03c2")], _ASCII_R)
SETS["Z09"] = _zpair("Ea", "Eb", ["\uffee", "\U0001f600", "\ue000", "\ud7ff", "\U00010400", "\uff21", "\U0001d49c", "\u2603", "z", "\u00ff"], _ASCII_R)
SETS["Z10"] = ent("Ea", "".join(attr(f"{c}{k}") for k in range(60) for c in ("\u00e9", "\u65e5", "\U0001f600")))
SETS["Z11"] = _zpair("Ea", "Eb", [f"{c}{k}" for k in range(40) for c in ("\u00e9", "\u65e5", "\U0001f600", "x")], _ASCII_R)
SETS["Z12"] = ent("Ea", "".join(attr(f"{c}{k}") for k in range(500) for c in ("\u00e9", "a", "\U0001f600")))

# Z01 to Z12 (run 40839690751): momc compiles Z05 and Z06 (a non-ASCII entity name, ASCII properties) and fails on every set with a non-ASCII attribute or relationship name
# (`-[NSSQLEntity _generateInverseRelationshipsAndMore]`, nil object). Z13 to Z19: one non-ASCII property each, to see which characters fail; Z20 to Z31: non-ASCII entity names only.
for i, nm in enumerate(["\u00e9", "e\u0301", "\u65e5", "\U0001f600", "ab\u00e9", "\u00df", "\u00ff"]): SETS[f"Z{13 + i}"] = ent("Ea", attr(nm))
def _ents(names, rels=True):
    """entities `names` (a ring: every entity has a to-one relationship `next` to the following one and an ordered to-many `prev`, the second pair an ordered inverse as well)"""
    out = ""
    for i, n in enumerate(names):
        m = names[(i + 1) % len(names)]
        out += ent(n, attr("a" + str(i)) + (rel("next", m, "prev", False) + rel("prev", names[i - 1], "next", True, ' ordered="YES"') if rels else ""))
    return out
_EN = [("Caf\u00e9", "Cafe\u0301"), ("\u65e5\u672c\u8a9e",), ("\U0001f600",), ("\U0001d49c", "\U00010400", "\uffee"), ("\u00e9" * 24,), ("\u00e9" * 97,), ("a\u00e9" * 40, "b\u00e9" * 55), ("Stra\u00dfe", "STRASSE", "Strasse"), ("\u00c9t\u00e9", "\u00e9t\u00e9", "ETE", "ete"), ("\u0130stanbul", "istanbul", "\u0131stanbul", "ISTANBUL")]
for i, names in enumerate(_EN):
    SETS[f"Z{20 + i}"] = "".join(ent(n, attr("a" + str(k))) for k, n in enumerate(names))
    if len(names) > 1 or i < 3: SETS[f"Z{30 + i}"] = _ents(list(names) if len(names) > 1 else [names[0], "Plain"])
SETS["Z40"] = "".join(ent(f"{c}{k}", attr("x")) for k in range(25) for c in ("\u00e9", "\u65e5", "\U0001f600", "e"))
SETS["Z41"] = _ents([f"{c}{k}" for k in range(12) for c in ("\u00e9", "\u65e5", "\U0001f600", "e")])

# 4.INIX-536, K sets: the cases between the Z sets that pass (one non-ASCII name) and fail (two, or a relationship name), to find the rule of the NSKnownKeysDictionary failure
SETS["K01"] = ent("Ea", attr("\u00e9")) + ent("Eb", attr("\u00fc"))
SETS["K02"] = ent("Caf\u00e9", attr("\u00e9"))
SETS["K03"] = ent("Ea", attr("\u00e9")) + ent("Eb", attr("\u00e9"))
SETS["K04"] = _zpair("Ea", "Eb", ["\u00e9"], _ASCII_R)
SETS["K05"] = ent("Ea", attr("\u00e9")) + ent("Caf\u00e9", attr("x"))
SETS["K06"] = ent("Ea", attr("\u00e9") + attr("\u00c9"))
SETS["K07"] = (ent("Ea", attr("x") + rel("Caf\u00e9", "Eb", "i1", True)) + ent("Eb", attr("y") + rel("i1", "Ea", "Caf\u00e9", True)))
SETS["K08"] = ent("Ea", attr("a\u00e9") + attr("a") + attr("b"))
SETS["K09"] = ent("Ea", attr("\u00e9") + attr("\u00e8"))
SETS["K10"] = ent("Ea", attr("e\u0301") + attr("\u00e9"))
SETS["K11"] = ent("Ea", attr("\u65e5") + attr("\u672c"))
SETS["K12"] = ent("Ea", attr("\u00e9") + attr("x") + attr("y") + attr("z") + attr("w") + attr("v") + attr("u") + attr("t") + attr("s"))
SETS["K13"] = ent("Ea", attr("\u00e9")) + ent("Eb", attr("x")) + ent("Ec", attr("y")) + ent("Ed", attr("\u00fc"))

# 4.INIX-541, M sets: one non-ASCII name next to ASCII names of every length, as entity names (M01 to M09) and as attribute names (M10 to M19), to see where a key that is
# searched by UTF-16 units but stored by UTF-8 bytes is still found
for _l in range(1, 10): SETS[f"M{_l:02d}"] = ent("x" * _l, attr("p")) + ent("Caf\u00e9", attr("q"))
for _i, _names in enumerate([("\u00e9", "x"), ("\u00e9", "xx"), ("\u00e9", "xxx"), ("\u00e9", "xxxx"), ("a\u00e9", "a"), ("a\u00e9", "a", "b"), ("a\u00e9", "abc"), ("\u00e9", "a", "b"),
                             ("\u00e9", "abc", "def"), ("\u65e5", "x")]):
    SETS[f"M{10 + _i:02d}"] = ent("Ea", "".join(attr(n) for n in _names))

# 4.INIX-541, F sets: non-ASCII names of fetch requests, configurations, fetch indexes and the properties they use (mode mom6, runs on both Xcodes)
def _fr(name, entity, key="x", text="a"): return f'    <fetchRequest name="{name}" entity="{entity}" predicateString="{key} == &quot;{text}&quot;"/>\n'
def _idx(name, *props): return f'        <fetchIndex name="{name}">\n' + "".join(f'            <fetchIndexElement property="{p}" type="Binary" order="ascending"/>\n' for p in props) + "        </fetchIndex>\n"
SETS["F01"] = ent("Ea", attr("x")) + _fr("Caf\u00e9", "Ea")
SETS["F02"] = ent("Ea", attr("x")) + _fr("Caf\u00e9", "Ea") + _fr("byX", "Ea")
SETS["F03"] = ent("Ea", attr("x")) + ent("Eb", attr("y")) + conf("Caf\u00e9", "Ea")
SETS["F04"] = ent("Ea", attr("x")) + ent("Eb", attr("y")) + conf("Caf\u00e9", "Ea") + conf("Caf", "Eb")
SETS["F05"] = ent("Ea", attr("x") + _idx("Caf\u00e9", "x"))
SETS["F06"] = ent("Ea", attr("x") + attr("y") + _idx("Caf\u00e9", "x") + _idx("byY", "y"))
SETS["F07"] = ent("Ea", attr("\u00e9") + uniq(["\u00e9"]))
SETS["F08"] = ent("Ea", attr("\u00e9") + attr("x") + uniq(["\u00e9", "x"]))
SETS["F09"] = ent("Ea", attr("\u00e9")) + _fr("byE", "Ea", key="\u00e9")
SETS["F10"] = ent("Ea", attr("\u00e9") + _idx("byE", "\u00e9"))
SETS["F11"] = ent("Ea", attr("x")) + _fr("\u65e5\u672c", "Ea") + _fr("\U0001f600", "Ea") + _fr("\u00e9", "Ea")
SETS["F12"] = ent("Ea", attr("x")) + ent("Eb", attr("y")) + conf("\u65e5\u672c", "Ea") + conf("\u00e9", "Eb") + conf("\U0001f600", "Ea", "Eb")


def _many(n, fok):
    """One entity with `n` attributes and `fok` to-one relationships with an ordered inverse (n + 3 + 2 * fok SQL keys), names of 2 to 40 characters from a fixed seed."""
    rnd, seen, attrs = random.Random(522), set(), []
    while len(attrs) < n:
        w = "".join(rnd.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(rnd.choice((2, 3, 4, 5, 6, 8, 12, 24, 40))))
        if w.lower() not in seen: seen.add(w.lower()); attrs.append(w)
    rels = [(f"fk{j}{rnd.choice('abcdefgh')}", f"back{j}") for j in range(fok)]
    return ent("Big", "".join(attr(a) for a in attrs) + "".join(rel(r, "Small", b, False) for r, b in rels)) + ent("Small", attr("title") + "".join(rel(b, "Big", r, True, ' ordered="YES"') for r, b in rels))


# (attributes, order columns): the keys before the order columns are attributes + 3 + 2 * order columns; 1364/1365/1366, 2207/2208 and 3571/3572 sit on the edges of the bucket classes (CoreData `188017828`)
for i, (n, f) in enumerate([(400, 0), (700, 0), (1000, 3), (1355, 3), (1356, 3), (1357, 3), (1358, 3), (1500, 3), (2000, 0), (2198, 3), (2199, 3), (2500, 4), (3562, 3), (3563, 3), (4000, 3)]):
    SETS[f"Y{i + 1:02d}"] = _many(n, f)


def write(out):
    for name, body in sorted(SETS.items()):
        d = os.path.join(out, name + ".xcdatamodeld"); vd = os.path.join(d, "Lab.xcdatamodel"); os.makedirs(vd, exist_ok=True)
        with open(os.path.join(d, ".xccurrentversion"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n\t'
                    "<key>_XCCurrentVersionName</key>\n\t<string>Lab.xcdatamodel</string>\n</dict>\n</plist>\n")
        with open(os.path.join(vd, "contents"), "w") as f: f.write(HEAD + body + "</model>\n")


if __name__ == "__main__":
    write(sys.argv[1])
