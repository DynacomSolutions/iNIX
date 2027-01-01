#!/usr/bin/env python3
"""Linux prototype for Core Data model compilation (4.INIX-021).

  python3 -I scripts/appletools/coredata.py compile <X.xcdatamodeld> <out.momd>
  python3 -I scripts/appletools/coredata.py infer <source model contents> <destination model contents> <out.cdm>   (mapping model inference)
  python3 -I scripts/appletools/coredata.py mapc <X.xcmappingmodel> <out.cdm>   (byte-equal to Apple's mapc: entity mappings with attribute and relationship mappings when the models are XDPMModel archives, 4.INIX-392)

Compiles the subset the momc oracle covers (docs/research/artifacts/inix-021/oracle): entities with String attributes and
relationships. Writes one <version>.mom per model version as an NSKeyedArchiver binary plist, VersionInfo.plist (4.INIX-391) and the optimised model
<version>.omo of the current version (4.INIX-402; models whose features the oracle does not cover get a note instead). Anything outside the subset raises Unsupported.
4.INIX-608 (examples/coredata-codegen, apple-tools-oracle.yml mode momcgen, Xcode 26.0 and 27.0): codeGenerationType, the layout <elements>, <compoundIndexes>
(compoundIndex, compoundIndex1), customClassName on a plain attribute, defaultDateTimeInterval (.mom only), transient Undefined attributes, the relationship minCount
in the .mom, `.Name` classes with --module (`module`), and a model without a current version (no CurrentVersionName, no .omo). Indexes in a model of an old
model editor (saved before tools 12141, or minimumToolsVersion other than Automatic) are refused: momc writes them another way.
"""
import os, plistlib, re, struct, sys
import xml.etree.ElementTree as ET

UID = plistlib.UID
TOOL_VERSION, XCODE_VERSION = 24299.0, 260000  # what the Xcode 26.0 momc wrote; they change with the Xcode release
XCODE_RELEASE = os.environ.get("INIX_COREDATA_XCODE", "")
if XCODE_RELEASE == "27":  # Xcode 27.0 momc (4.INIX-519): only these two numbers differ in the .mom, and .omo, VersionInfo.plist are unchanged
    TOOL_VERSION, XCODE_VERSION = 25249.0, 270000
elif XCODE_RELEASE == "27.1":  # Xcode 27.1 momc (mo-0qz0na): CDMCompilerXcodeVersion advances to 270100; single-element fetchIndex omits NSIsIndexed
    TOOL_VERSION, XCODE_VERSION = 25249.0, 270100
elif XCODE_RELEASE == "27.3":  # Xcode 27.3 momc (mo-jtlhfd): verified byte-for-byte on M3 Max Xcode 27.3 (Build 27C47)
    TOOL_VERSION, XCODE_VERSION = 25533.0, 270300
elif XCODE_RELEASE not in ("", "26"):
    _m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", XCODE_RELEASE.strip())
    if not _m:
        raise SystemExit(f"INIX_COREDATA_XCODE must be a numeric version such as 26, 27, 27.1, or 28 (got {XCODE_RELEASE!r})")
    _maj, _min, _pat = int(_m.group(1)), int(_m.group(2) or 0), int(_m.group(3) or 0)
    if _maj < 1:
        raise SystemExit(f"INIX_COREDATA_XCODE must be a positive Xcode version (got {XCODE_RELEASE!r})")
    XCODE_VERSION = _maj * 10000 + _min * 100 + _pat
    TOOL_VERSION = 25249.0 if _maj >= 27 else 24299.0
IS_XCODE_27 = XCODE_VERSION >= 270000
IS_XCODE_27_1 = XCODE_VERSION >= 270100
DELETE_RULE = {"No Action": 0, "Nullify": 1, "Cascade": 2, "Deny": 3}  # NSDeleteRule values from the public header
CHAIN = {
    "NSMutableDictionary": ["NSMutableDictionary", "NSDictionary", "NSObject"], "NSMutableArray": ["NSMutableArray", "NSArray", "NSObject"],
    "NSMutableSet": ["NSMutableSet", "NSSet", "NSObject"], "NSAttributeDescription": ["NSAttributeDescription", "NSPropertyDescription", "NSObject"],
    "NSRelationshipDescription": ["NSRelationshipDescription", "NSPropertyDescription", "NSObject"],
    "NSFunctionExpression": ["NSFunctionExpression", "NSExpression", "NSObject"], "NSVariableExpression": ["NSVariableExpression", "NSExpression", "NSObject"],
    "NSMutableString": ["NSMutableString", "NSString", "NSObject"], "NSConstantValueExpression": ["NSConstantValueExpression", "NSExpression", "NSObject"], "NSSelfExpression": ["NSSelfExpression", "NSExpression", "NSObject"],
    "NSFetchRequestExpression": ["NSFetchRequestExpression", "NSExpression", "NSObject"], "NSKeyPathSpecifierExpression": ["NSKeyPathSpecifierExpression", "NSExpression", "NSObject"],
    "NSKeyPathExpression": ["NSKeyPathExpression", "NSFunctionExpression", "NSExpression", "NSObject"],
    # seen in the 4.INIX-127 oracle; a wrong chain makes Core Data's unarchiver reject the object (NSDecimalNumber: "archived data is wrong size")
    "NSComparisonPredicate": ["NSComparisonPredicate", "NSPredicate", "NSObject"], "NSComparisonPredicateOperator": ["NSComparisonPredicateOperator", "NSPredicateOperator", "NSObject"],
    "NSEqualityPredicateOperator": ["NSEqualityPredicateOperator", "NSPredicateOperator", "NSObject"], "NSFetchRequest": ["NSFetchRequest", "NSPersistentStoreRequest", "NSObject"],
    "NSMatchingPredicateOperator": ["NSMatchingPredicateOperator", "NSStringPredicateOperator", "NSPredicateOperator", "NSObject"],
    "NSDecimalNumberPlaceholder": ["NSDecimalNumberPlaceholder", "NSDecimalNumber", "NSNumber", "NSValue", "NSObject"],
}


class Unsupported(Exception):
    pass




class Obj:
    """kind: 'obj' (keyed fields), 'dict' (ordered key/value pairs), 'list' (NS.objects)."""
    def __init__(self, cls, fields=None, kind="obj"):
        self.cls, self.fields, self.kind = cls, fields if fields is not None else {}, kind


class Raw:
    """A value stored inline in its parent's dictionary instead of as a separate archive object (NSDecimalNumber's mantissa bytes)."""
    def __init__(self, v): self.v = v


class Cond:
    """An object archived with encodeConditionalObject:forKey: (Core Data does it for entity and inverse references): it gets its number at the first reference,
    but its contents are written where the object is encoded unconditionally."""
    def __init__(self, v): self.v = v


class Box(Raw):
    """A number stored as an archive object (NSNumber) and referenced by UID, as NSKeyedArchiver does for encodeObject:; primitives stay inline."""


def D(cls, items=()): return Obj(cls, list(items), "dict")
def L(cls, items=()): return Obj(cls, list(items), "list")


def archive(root):
    objs, strs, ids, classes = ["$null"], {}, {}, {}

    def cls_uid(name):
        if name not in classes:
            objs.append({"$classname": name, "$classes": CHAIN.get(name, [name, "NSObject"])}); classes[name] = UID(len(objs) - 1)
        return classes[name]

    def enc(v):
        if isinstance(v, Box):
            if (type(v.v), v.v) not in strs:
                objs.append(v.v); strs[(type(v.v), v.v)] = UID(len(objs) - 1)
            return strs[(type(v.v), v.v)]
        if isinstance(v, Raw): return v.v
        if v is None: return UID(0)
        if isinstance(v, (bool, int, float)): return v
        if isinstance(v, (str, bytes)):
            if (type(v), v) not in strs:
                objs.append(v); strs[(type(v), v)] = UID(len(objs) - 1)
            return strs[(type(v), v)]
        if id(v) in ids: return ids[id(v)]
        objs.append(None); u = ids[id(v)] = UID(len(objs) - 1)
        if v.kind == "obj": d = {k: enc(x) for k, x in v.fields.items()}
        elif v.kind == "dict": d = {"NS.keys": [enc(k) for k, _ in v.fields], "NS.objects": [enc(x) for _, x in v.fields]}
        else: d = {"NS.objects": [enc(x) for x in v.fields]}
        d["$class"] = cls_uid(v.cls)
        objs[u.data] = d
        return u

    top = enc(root)
    return plistlib.dumps({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": top}, "$objects": objs}, fmt=plistlib.FMT_BINARY)


# Xcode attributeType -> (NSAttributeType, value class). Values from the Xcode 26.0 momc oracle (docs/research/artifacts/inix-127/oracle/wide/momc/Types.momd).
ATTR_TYPE = {"Integer 16": (100, "NSNumber"), "Integer 32": (200, "NSNumber"), "Integer 64": (300, "NSNumber"), "Decimal": (400, "NSDecimalNumber"),
             "Double": (500, "NSNumber"), "Float": (600, "NSNumber"), "String": (700, "NSString"), "Boolean": (800, "NSNumber"), "Date": (900, "NSDate"),
             "Binary": (1000, "NSData"), "UUID": (1100, "NSUUID"), "URI": (1200, "NSURL"), "Transformable": (1800, None), "Undefined": (0, None)}  # Undefined: transient only (4.INIX-608)
ATTR_KEYS = {"name", "attributeType", "optional", "defaultValueString", "minValueString", "maxValueString", "regularExpressionString", "usesScalarValueType", "syncable",
             "transient", "indexed", "spotlightIndexingEnabled", "allowsCloudEncryption", "allowsExternalBinaryDataStorage", "preserveAfterDeletion", "valueTransformerName", "customClassName", "minDateTimeInterval", "maxDateTimeInterval", "defaultDateTimeInterval"}
ENTITY_KEYS = {"name", "representedClassName", "syncable", "parentEntity", "isAbstract", "codeGenerationType"}
CODEGEN = (None, "class", "category")  # 4.INIX-608: Swift code generation only (scripts/swiftbuild/standins/momc.py); the .mom does not change with it (examples/coredata-codegen oracle)
REL_KEYS = {"name", "optional", "toMany", "maxCount", "minCount", "deletionRule", "destinationEntity", "inverseName", "inverseEntity", "ordered", "syncable"}
GE, LE = 3, 1  # NSPredicateOperatorType of >= and <=
# NSManagedObjectValidation error codes the compiler stores as the warning of each generated predicate
TOO_LARGE, TOO_SMALL, DATE_LATE, DATE_EARLY, STR_LONG, STR_SHORT, REGEX = 1610, 1620, 1630, 1640, 1660, 1670, 1680


def yes(e, k): return e.get(k) == "YES"


def number(a, text, what):
    try:
        if a["type"] == "Decimal": return int(float(text))   # a Decimal limit is cut toward zero (1.5 gives 1, -1.5 gives -1, -0.25 gives 0) in the .mom and the .omo (4.INIX-478)
        return int(text) if a["type"] in ("Integer 16", "Integer 32", "Integer 64") else float(text)
    except ValueError: raise Unsupported(f"attribute {a['name']}: {what} {text!r} is not a number")


def parse_attribute(c):
    if set(c.attrib) - ATTR_KEYS: raise Unsupported(f"attribute {c.get('name')}: unverified attributes {sorted(set(c.attrib) - ATTR_KEYS)}")
    if c.get("attributeType") not in ATTR_TYPE: raise Unsupported(f"attribute {c.get('name')}: type {c.get('attributeType')!r} not verified")
    info = {}
    for ch in c:
        if ch.tag != "userInfo":
            raise Unsupported(f"attribute {c.get('name')}: child element <{ch.tag}> not supported")
        for k in ch:
            if k.tag != "entry":
                raise Unsupported(f"attribute {c.get('name')}: userInfo child <{k.tag}> not supported")
            key = k.get("key")
            if key is None:
                raise Unsupported(f"attribute {c.get('name')}: userInfo <entry> missing key attribute")
            info[key] = k.get("value")
    a = {"name": c.get("name"), "type": c.get("attributeType"), "optional": yes(c, "optional"), "default": c.get("defaultValueString"), "transient": yes(c, "transient"),
         "indexed": yes(c, "indexed"), "spotlight": yes(c, "spotlightIndexingEnabled"), "cloud": yes(c, "allowsCloudEncryption"), "external": yes(c, "allowsExternalBinaryDataStorage"),
         "preserve": yes(c, "preserveAfterDeletion"), "transformer": c.get("valueTransformerName"), "custom": c.get("customClassName"), "regex": c.get("regularExpressionString"),
         "date_default": c.get("defaultDateTimeInterval"), "info": info}
    # 4.INIX-608: customClassName on a plain attribute only replaces the value class name in the .mom (CustomAttr of examples/coredata-codegen)
    if a["transformer"] and a["type"] != "Transformable": raise Unsupported(f"attribute {a['name']}: transformer on a non-transformable attribute")
    if a["date_default"] is not None and a["type"] != "Date": raise Unsupported(f"attribute {a['name']}: a date default on a {a['type']}")
    if a["type"] == "Undefined" and not a["transient"]: raise Unsupported(f"attribute {a['name']}: an Undefined attribute must be transient")
    if a["regex"] and a["type"] != "String": raise Unsupported(f"attribute {a['name']}: regular expression on a non-string")
    lo, hi = ("minDateTimeInterval", "maxDateTimeInterval") if a["type"] == "Date" else ("minValueString", "maxValueString")
    if a["type"] != "Date" and (c.get("minDateTimeInterval") or c.get("maxDateTimeInterval")): raise Unsupported(f"attribute {a['name']}: date limits on a {a['type']}")
    a["min"] = number(a, c.get(lo), lo) if c.get(lo) is not None else None
    a["max"] = number(a, c.get(hi), hi) if c.get(hi) is not None else None
    if a["type"] == "String" and any(isinstance(x, float) for x in (a["min"], a["max"])): a["min"], a["max"] = [None if x is None else int(x) for x in (a["min"], a["max"])]
    return a


def parse_model(xml_path, module=None):
    r = ET.parse(xml_path).getroot()
    if r.tag != "model": raise Unsupported("root element is not <model>")
    odd = [c.tag for c in r if c.tag not in ("entity", "configuration", "fetchRequest", "elements")]  # <elements> is the model editor's layout (4.INIX-608: momc ignores it)
    if odd: raise Unsupported(f"model element <{odd[0]}> not verified")
    ents, configs, fetches = {}, {}, {}
    for e in r.findall("entity"):
        if set(e.attrib) - ENTITY_KEYS or not e.get("representedClassName"):
            raise Unsupported(f"entity {e.get('name')}: only {sorted(ENTITY_KEYS)} are verified, and representedClassName is required")
        if e.get("codeGenerationType") not in CODEGEN: raise Unsupported(f"entity {e.get('name')}: codeGenerationType {e.get('codeGenerationType')!r} not verified")
        attrs, rels, indexes, uniq, info = {}, {}, [], [], {}
        for c in e:
            if c.tag == "attribute":
                attrs[c.get("name")] = parse_attribute(c)
            elif c.tag == "relationship":
                if set(c.attrib) - REL_KEYS:
                    raise Unsupported(f"relationship {c.get('name')}: unverified attributes")
                if c.get("deletionRule") not in DELETE_RULE or not c.get("inverseName"):
                    raise Unsupported(f"relationship {c.get('name')}: needs a known deletionRule and an inverse")
                many = c.get("toMany") == "YES"
                rels[c.get("name")] = {"optional": yes(c, "optional"), "dest": c.get("destinationEntity"), "inverse": c.get("inverseName"),
                                       "rule": DELETE_RULE[c.get("deletionRule")], "max": int(c.get("maxCount", 0 if many else 1)), "min": int(c.get("minCount", 0)), "ordered": yes(c, "ordered")}
            elif c.tag == "fetchIndex":
                els = []
                for x in c:
                    if x.tag != "fetchIndexElement" or x.get("type") != "Binary" or x.get("order") not in ("ascending", "descending") or set(x.attrib) - {"property", "type", "order"}:
                        raise Unsupported(f"fetch index {c.get('name')}: only Binary elements with an order are verified")
                    els.append((x.get("property"), x.get("order") == "ascending"))
                if set(c.attrib) - {"name"} or not els: raise Unsupported(f"fetch index {c.get('name')}: unverified")
                indexes.append((c.get("name"), els))
            elif c.tag == "compoundIndexes":
                # 4.INIX-608: old compound indexes are the ascending fetch indexes `compoundIndex`, `compoundIndex1` (IndexA, IndexH of examples/coredata-codegen); a third is not verified
                if not 1 <= len(c) <= 2 or any(x.tag != "compoundIndex" or not len(x) or [k.tag for k in x if k.tag != "index"] or any(k.get("value") is None for k in x) for x in c):
                    raise Unsupported(f"entity {e.get('name')}: only one or two compoundIndex elements are verified")
                indexes += [("compoundIndex" + (str(i) if i else ""), [(k.get("value"), True) for k in x]) for i, x in enumerate(c)]
            elif c.tag == "uniquenessConstraints":
                for u in c:
                    if u.tag != "uniquenessConstraint" or [k.tag for k in u if k.tag != "constraint"]: raise Unsupported("uniqueness constraint layout not verified")
                    uniq.append([k.get("value") for k in u])
            elif c.tag == "userInfo":
                for k in c:
                    if k.tag != "entry": raise Unsupported("user info layout not verified")
                    if k.get("key") is None: raise Unsupported(f"entity {e.get('name')}: userInfo <entry> missing key attribute")
                    info[k.get("key")] = k.get("value")
            else:
                raise Unsupported(f"element <{c.tag}>")
        cls = e.get("representedClassName")
        if module and cls.startswith("."): cls = module + cls   # 4.INIX-608: `.Name` is the class in the current module; momc --module fills it in (without --module it stays)
        ents[e.get("name")] = {"class": cls, "attrs": attrs, "rels": rels, "indexes": indexes, "uniq": uniq, "info": info,
                               "parent": e.get("parentEntity"), "abstract": yes(e, "isAbstract")}
    for c in r.findall("configuration"):
        if set(c.attrib) - {"name"} or [m.tag for m in c if m.tag != "memberEntity"]: raise Unsupported("configuration layout not verified")
        configs[c.get("name")] = [m.get("name") for m in c]
    for c in r.findall("fetchRequest"):
        # only `key == "text"` is verified; the oracle shows the predicate as a tree of expression objects
        pm = re.fullmatch(r'(\w+) == "([^"\\]*)"', c.get("predicateString", ""))
        if set(c.attrib) - {"name", "entity", "predicateString"} or not pm or c.get("entity") not in ents: raise Unsupported(f"fetch request {c.get('name')}: only `key == \"text\"` on a known entity is verified")
        fetches[c.get("name")] = (c.get("entity"), pm.group(1), pm.group(2))
    for n, e in ents.items():
        if e["parent"] and e["parent"] not in ents: raise Unsupported(f"entity {n}: unknown parent {e['parent']}")
    # 4.INIX-608: a model of an old model editor (minimumToolsVersion other than Automatic, or saved by tools older than 12141) compiles indexed attributes and compound
    # indexes another way, not regular across IndexB, IndexC, IndexE, IndexI of examples/coredata-codegen (index named after the attribute, a nil or set entity, a mutable name)
    old = r.get("minimumToolsVersion", "Automatic") != "Automatic" or float(r.get("lastSavedToolsVersion", "0") or 0) < 12141
    if old and any(a["indexed"] for e in ents.values() for a in e["attrs"].values()) or old and any(nm.startswith("compoundIndex") for e in ents.values() for nm, _ in e["indexes"]):
        raise Unsupported(f"indexes in a model of tools version {r.get('lastSavedToolsVersion')} / minimum {r.get('minimumToolsVersion')}: momc writes them in a form that is not verified (older than 12141 or not Automatic)")
    return {"ents": ents, "configs": configs, "fetches": fetches, "version_id": r.get("userDefinedModelVersionIdentifier", "")}


def constant(v): return Obj("NSConstantValueExpression", {"NSConstantValue": Box(v) if isinstance(v, (bool, int, float)) else v, "NSExpressionType": 0})
def self_expr(): return Obj("NSSelfExpression", {"NSExpressionType": 1})
SELF = self_expr()   # NSExpression's evaluated-object expression is one object: every predicate and key path of a .mom shares it


def compare(left, op_class, op_type, right):
    op = Obj("NSComparisonPredicateOperator", {"NSModifier": 0, "NSVariant": op_type, "NSOptions": 0, "NSOperatorType": op_type})
    return Obj("NSComparisonPredicate", {"NSLeftExpression": left, "NSRightExpression": constant(right), "NSPredicateOperator": op})


def date_expr():
    return Obj("NSKeyPathExpression", {"NSSelectorName": "valueForKey:", "NSOperand": SELF, "NSExpressionType": 3,
                                       "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": Fresh("timeIntervalSinceReferenceDate")})])})


def length_expr():
    return Obj("NSKeyPathExpression", {"NSSelectorName": "valueForKey:", "NSOperand": SELF, "NSExpressionType": 3,
                                       "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": "length"})])})


def validation(a):
    """(predicates, warnings) of an attribute's min, max and regular expression; the order is min, max, regex as in the oracle."""
    preds, warns = [], []
    text, date = a["type"] == "String", a["type"] == "Date"
    left = lambda: length_expr() if text else date_expr() if date else SELF
    minute = lambda v: (v // 60) * 60 if date else v   # a Date limit is rounded down to whole minutes (L05, L06, L10 of omo-lab-oracle, 4.INIX-478)
    if a["min"] is not None: preds.append(compare(left(), None, GE, minute(a["min"]))); warns.append(STR_SHORT if text else DATE_EARLY if date else TOO_SMALL)
    if a["max"] is not None: preds.append(compare(left(), None, LE, minute(a["max"]))); warns.append(STR_LONG if text else DATE_LATE if date else TOO_LARGE)
    if a["regex"]:
        op = Obj("NSMatchingPredicateOperator", {"NSModifier": 0, "NSFlags": 0, "NSOperatorType": 6})
        preds.append(Obj("NSComparisonPredicate", {"NSLeftExpression": SELF, "NSRightExpression": constant(a["regex"]), "NSPredicateOperator": op})); warns.append(REGEX)
    return preds, warns


def _decimal_parse(text):
    """Parse and validate a Decimal string against NSDecimal (38-digit mantissa, exponent [-128, 127])."""
    import decimal
    ctx = decimal.Context(prec=38, traps=[decimal.InvalidOperation, decimal.Inexact, decimal.Overflow, decimal.Underflow])
    try:
        d = ctx.create_decimal(text)
    except (decimal.InvalidOperation, decimal.Inexact, decimal.Overflow, decimal.Underflow, ValueError, TypeError) as e:
        raise Unsupported(f"attribute default: invalid or unrepresentable Decimal {text!r}") from e
    if not d.is_finite():
        raise Unsupported(f"attribute default: non-finite Decimal {text!r}")
    if d == 0:
        return decimal.Decimal(0), False, 0, -1
    neg = d < 0
    try:
        norm = ctx.normalize(d)
    except (decimal.InvalidOperation, decimal.Inexact, decimal.Overflow, decimal.Underflow) as e:
        raise Unsupported(f"attribute default: invalid or unrepresentable Decimal {text!r}") from e
    _, digits, exp = norm.as_tuple()
    mantissa = int("".join(str(x) for x in digits)) if digits else 0
    while mantissa and mantissa % 10 == 0:
        mantissa //= 10
        exp += 1
    if not (-128 <= exp <= 127):
        raise Unsupported(f"attribute default: Decimal exponent {exp} outside NSDecimal range [-128, 127]")
    if mantissa.bit_length() > 128:
        raise Unsupported("attribute default: Decimal mantissa overflows 128-bit NSDecimal")
    return norm, neg, mantissa, exp


def _decimal_fields(text):
    """Encode a decimal string into NSDecimalNumberPlaceholder archive fields."""
    _, neg, mantissa, exp = _decimal_parse(text)
    if mantissa == 0:
        return {"NS.mantissa": Raw(bytes(16)), "NS.negative": False, "NS.exponent": -1, "NS.mantissa.bo": 1, "NS.length": 0, "NS.compact": False}
    raw = mantissa.to_bytes(16, "little", signed=False)
    nbytes = max(1, (mantissa.bit_length() + 7) // 8)
    nshorts = (nbytes + 1) // 2
    return {"NS.mantissa": Raw(raw), "NS.negative": bool(neg), "NS.exponent": int(exp), "NS.mantissa.bo": 1, "NS.length": nshorts, "NS.compact": True}


def _parse_uuid_default(d):
    import uuid as _uuid
    try:
        return _uuid.UUID(d).bytes
    except (ValueError, TypeError, AttributeError) as e:
        raise Unsupported(f"attribute default: invalid UUID {d!r}") from e


def _decode_binary_default(d):
    import base64, binascii
    try:
        return base64.b64decode(d, validate=True)
    except (binascii.Error, ValueError) as e:
        raise Unsupported("attribute default: invalid Base64 for Binary attribute") from e


def _parse_date_default(d):
    import math
    try:
        val = float(d)
    except (ValueError, TypeError) as e:
        raise Unsupported(f"attribute default: invalid Date value {d!r}") from e
    if not math.isfinite(val):
        raise Unsupported(f"attribute default: non-finite Date value {d!r}")
    return val


def default_value(a):
    d = a["default"]
    if a.get("date_default") is not None: return Obj("NSDate", {"NS.time": _parse_date_default(a["date_default"])})  # 4.INIX-608: DateDefault of examples/coredata-codegen
    if d is None: return None
    if a["type"] == "Decimal":
        return Obj("NSDecimalNumberPlaceholder", _decimal_fields(d))
    if a["type"] == "Date":
        return Obj("NSDate", {"NS.time": _parse_date_default(d)})
    if a["type"] == "Binary":
        return _decode_binary_default(d)
    if a["type"] == "UUID":
        return Obj("NSUUID", {"NS.uuidbytes": Raw(_parse_uuid_default(d))})
    if a["type"] == "URI":
        return Obj("NSURL", {"NS.relative": d, "NS.base": None})
    if a["type"] == "Boolean": return Box({"YES": True, "NO": False}[d])
    if a["type"] == "Float": return Box(F32(d))
    if a["type"] == "Double": return Box(float(d))
    if a["type"].startswith("Integer"): return Box(int(d))
    return d  # String / Transformable


def attribute_obj(a, entity):
    code, cls = ATTR_TYPE[a["type"]]
    if a["custom"] or a["type"] == "Transformable": cls = a["custom"]
    flags = (241 | (2 if a["optional"] else 0)) | (8 if a["transient"] else 0) | (0x100 if a["spotlight"] else 0) | (0x800 if a["cloud"] else 0)
    preds, warns = validation(a)
    if preds: flags &= ~0x30
    f = {"_P": flags, "NSAttributeType": code, "NSEntity": Cond(entity), "NSPropertyName": a["name"], "NSFlagsKey": (4 if a["external"] else 0) | (16 if a["preserve"] else 0),
         "NSRenamingIdentifier": a["name"]}
    if preds: f["NSValidationPredicates"] = L("NSArray", preds); f["NSValidationWarnings"] = L("NSArray", [Box(w) for w in warns])
    if a.get("info"): f["NSUserInfo"] = D("NSDictionary", sorted(a["info"].items()))
    f["NSAttributeValueClassName"] = cls if not cls or tagged(cls) else RtName(cls) if a["type"] == "Transformable" else Fresh(cls); f["NSValueTransformerName"] = a["transformer"]; f["NSDefaultValue"] = default_value(a)
    if a["optional"]: f["NSIsOptional"] = True
    if a["transient"]: f["NSIsTransient"] = True
    if a["spotlight"]: f["NSIndexedBySpotlight"] = True
    if a["cloud"]: f["NSAllowsCloudEncryption"] = True
    return f


# The members of a configuration are an NSSet of entity objects, which hands them out in the order of their addresses (as the subentities of the .omo, FLATTENED): no
# rule derives it. The sets the oracle has with an order that is not the model's (Structure and Structure 2 agree; N10 of omo-lab-oracle) are pinned; any other set is written in the order of the model file.
CONFIG_SETS = {("Base", "Leaf", "Twig"): ("Leaf", "Base", "Twig"), ("A", "B", "C", "D", "E"): ("A", "D", "B", "E", "C")}


def nsort(names):
    """Foundation name order. At a case tie the lower-case letter comes
    first (Strasse before STRASSE in both Z27 and Z37). Keep ß distinct
    from ss. Canonically equivalent spellings have no verified tie-break."""
    import unicodedata
    names = list(names)
    if len({unicodedata.normalize("NFD", n.lower()) for n in names}) != len({n.lower() for n in names}):
        raise Unsupported("canonically equivalent names: their order is not verified")
    return sorted(names, key=lambda s: (s.lower(), tuple(c.isupper() for c in s), s))


def by_name(cls, pairs, first=()):
    """A dictionary keyed by names, in the order NSMutableDictionary hands the keys out after they were put in sorted (`first`: names put in before the sorted rest,
    the attributes of an entity before its relationships)."""
    d = dict(pairs); rest = nsort(k for k in d if k not in first)
    return D(cls, [(k, d[k]) for k in dict_order(nsort(first) + rest)])


def compile_model(xml_path, module=None):
    m = parse_model(xml_path, module)
    # two passes so that both ends of an inverse pair are the same object
    root = Obj("NSManagedObjectModel"); objs = {n: Obj("NSEntityDescription") for n in m["ents"]}
    shared = {(n, k): Obj("NSRelationshipDescription") for n, e in m["ents"].items() for k in e["rels"]}
    props_of, empty_info = {}, D("NSDictionary")
    for n, e in m["ents"].items():
        props = []
        # a single-element fetch index or indexed="YES" marks the attribute indexed (Xcode 26.0 / 27.0);
        # Xcode 27.1 momc omits NSIsIndexed for a standalone single-element <fetchIndex>.
        single = set() if IS_XCODE_27_1 else {els[0][0] for _, els in e["indexes"] if len(els) == 1}
        for a in e["attrs"].values():
            f = attribute_obj(a, objs[n])
            if a["indexed"] or a["name"] in single: f["NSIsIndexed"] = True
            props.append((a["name"], Obj("NSAttributeDescription", f)))
        for k, r in e["rels"].items():
            if r["dest"] not in objs or (r["dest"], r["inverse"]) not in shared: raise Unsupported(f"relationship {k}: unresolved destination or inverse")
            f = {"_P": (243 if r["optional"] else 241) | (1024 if r["ordered"] else 0), "NSEntity": Cond(objs[n]), "NSDeleteRule": r["rule"], "NSMaxCount": r["max"],
                 "NSPropertyName": k, "NSRenamingIdentifier": k, "NSMinCount": r["min"], "_NSDestinationEntityName": r["dest"],
                 "NSDestinationEntity": Cond(objs[r["dest"]]), "NSInverseRelationship": Cond(shared[(r["dest"], r["inverse"])]), "_NSInverseRelationshipName": r["inverse"]}
            if r["optional"]: f["NSIsOptional"] = True
            if r["ordered"]: f["NSIsOrdered"] = True
            shared[(n, k)].fields.update(f); props.append((k, shared[(n, k)]))
        props_of[n] = props
    for n, e in m["ents"].items():
        own = {a for a in e["attrs"]} | set(e["rels"])
        for _, els in e["indexes"]:
            if [p for p, _ in els if p not in own]: raise Unsupported(f"entity {n}: index on a property the entity does not declare")
        idx = [(f"by{a['name'][0].upper()}{a['name'][1:]}Index", [(a["name"], True)]) for a in e["attrs"].values() if a["indexed"]] + e["indexes"]
        f = {"NSEntityName": n, "NSClassNameForEntity": Fresh(e["class"]) if e["class"] and (not e["class"].isascii() or (e["class"] != n and not tagged(e["class"]))) else e["class"], "NSVersionHashModifier": None, "NSRenamingIdentifier": n, "NSManagedObjectModel": Cond(root),
             "NSSubentities": by_name("NSMutableDictionary", [(c, objs[c]) for c, ce in m["ents"].items() if ce["parent"] == n]), "NSProperties": by_name("NSMutableDictionary", props_of[n], first=e["attrs"]),
             "NSSuperentity": Cond(objs[e["parent"]]) if e["parent"] else None, "NSUserInfo": D("NSDictionary", e["info"].items()) if e["info"] else empty_info}
        if e["abstract"]: f["NSIsAbstract"] = True
        if idx:
            fi = []
            for name, els in idx:
                d = Obj("NSFetchIndexDescription", {"NSIndexName": name, "NSPartialIndexPredicate": None, "NSEntity": Cond(objs[n])})
                d.fields["NSIndexElements"] = L("NSArray", [Obj("NSFetchIndexElementDescription", {"NSPropertyName": p, "NSFetchIndexElementType": 0, "NSFetchIndexDescription": Cond(d), "NSAscending": asc}) for p, asc in els])
                fi.append(d)
            f["NSFetchIndexDescriptions"] = L("NSMutableArray", fi)
            f["NSCompoundIndexes"] = L("NSMutableArray", [L("NSMutableArray", [p for p, _ in els]) for _, els in idx if len(els) > 1])
        if e["uniq"]: f["NSUniqueTuples"] = L("NSMutableArray", [L("NSMutableArray", u) for u in e["uniq"]])
        objs[n].fields.update(f)
    root.fields.update({"NSEntities": D("NSMutableDictionary", [(k, objs[k]) for k in dict_order(dict_order(nsort(objs)))]), "CDMCompilerToolVersion": TOOL_VERSION, "CDMCompilerXcodeVersion": XCODE_VERSION,
                        "NSVersionIdentifiers": L("NSSet", [m["version_id"]])})
    root.fields["NSFetchRequestTemplates"] = None
    if m["fetches"]:
        def request(entity, key, text):
            kp = Obj("NSKeyPathExpression", {"NSOperand": SELF, "NSSelectorName": "valueForKey:", "NSExpressionType": 3,
                                             "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": key})])})
            eq = Obj("NSEqualityPredicateOperator", {"NSModifier": 0, "NSNegate": False, "NSOptions": 0, "NSOperatorType": 4})
            return Obj("NSFetchRequest", {"NSSortDescriptors": None, "NSValuesToFetch": None, "NSPredicate": Obj("NSComparisonPredicate", {"NSRightExpression": constant(text), "NSLeftExpression": kp, "NSPredicateOperator": eq}),
                                          "NSEntity": Cond(objs[entity]), "NSHasFetchRequestFlags": True, "NSFetchRequestFlags": 30, "NSResultType": 0, "NSValuesToGroupBy": None, "NSHavingPredicate": None,
                                          "NSFetchOffset": 0, "NSFetchLimit": 0, "NSBatchSize": 0, "NSRelationshipKeyPathsForPrefetching": None, "NSAllocationType": 0})
        root.fields["NSFetchRequestTemplates"] = by_name("NSMutableDictionary", [(n, request(*v)) for n, v in m["fetches"].items()])
    if m["configs"]:
        root.fields["NSConfigurations"] = by_name("NSMutableDictionary", [(c, L("NSSet", [objs[x] for x in CONFIG_SETS.get(tuple(mem), mem)])) for c, mem in m["configs"].items()])
    f = root.fields; root.fields = {k: f[k] for k in ("NSEntities", "NSConfigurations", "NSFetchRequestTemplates", "NSVersionIdentifiers", "CDMCompilerToolVersion", "CDMCompilerXcodeVersion") if k in f}
    return apple_archive(root, mom=True), m


# ---- momc and non-ASCII names (4.INIX-536, 4.INIX-541) ----
# CoreData looks entities and SQL keys up in an NSKnownKeysDictionary (a trie: CoreData `1880046c8` builds it, `188008544` searches it, `1880053c8` picks the position of a node).
# The keys are the sorted names. The root splits them by their length in bytes; below it a node splits its keys by the byte at the position where they have the most
# different bytes (the first such position; at once the first where all differ). A node holds the smallest and the largest value, and one entry for every value in between that a
# key has: the search value goes to the first group when it is not above the smallest value, to the last group when it is not below the largest, to the group with that value when
# there is one, and otherwise (the table entry is 0) to the first key of the node. The search value is the key's UTF-16 length at the root and its UTF-16 unit at the position
# below, because a non-ASCII string has no C string pointer; the trie holds UTF-8. A lookup that ends in another key returns nil, and
# -[NSSQLEntity _generateInverseRelationshipsAndMore] then dies with a nil object in an array (momc exits 1). Fitted to 81 momc runs (Xcode 26: X, Z, K and M sets of
# gen_omo_lab.py): all 81, with the position rule (4.INIX-541; the first-difference rule of 4.INIX-536 missed K04).
def _trie_finds(keys, k, mode="len", pos=0):
    keys = sorted(keys)
    if len(keys) == 1: return keys[0] == k
    enc = [x.encode() for x in keys]
    if mode == "len": vals, v = [len(e) for e in enc], len(_units(k))
    else:
        u = _units(k)
        if pos >= len(u): return False
        vals, v = [(e + b"\0")[pos] for e in enc], u[pos]
    groups = {}
    for x, val in zip(keys, vals): groups.setdefault(val, []).append(x)
    lo, hi = min(groups), max(groups)
    if v <= lo: sub = groups[lo]
    elif v >= hi: sub = groups[hi]
    elif v in groups: sub = groups[v]
    else: return keys[0] == k
    if len(sub) == 1: return sub[0] == k
    e0, best, bp = [x.encode() for x in sub], 1, 0
    for p in range(len(e0[0])):
        d = len({(e + b"\0")[p] for e in e0})
        if d == len(sub): bp = p; break
        if d > best: best, bp = d, p
    return _trie_finds(sub, k, "chr", bp)


def check_momc_accepts(m):
    """Raise Unsupported when momc fails on the model (4.INIX-536, 4.INIX-541). Only non-ASCII names can: see the comment above. Exact for the 81 models of the oracle."""
    fkey = next((v[1] for v in m["fetches"].values() if not v[1].isascii()), None)   # a fetch request on a non-ASCII property: momc fails (F09; F08 fails through the properties)
    if fkey: raise Unsupported(f"momc fails on this model: a fetch request predicate on the non-ASCII property {fkey!r} (F09 of gen_omo_lab.py, 4.INIX-541)")
    if all(n.isascii() for n in m["ents"]) and all(k.isascii() for e in m["ents"].values() for k in (*e["attrs"], *e["rels"])): return
    sets = [("entity names", list(m["ents"]))]
    for n in m["ents"]:
        attrs, rels = _sql_entity(m, n)
        sets.append((f"the properties of {n}", [*attrs, *(r[0] for r in rels)]))
        if rels: sets.append((f"the SQL keys of {n}", _sql_keys(attrs, rels, False)))
    for what, keys in sets:
        if len(keys) > 1:
            for k in keys:
                if not k.isascii() and not _trie_finds(keys, k):
                    raise Unsupported(f"momc fails on this model: {k!r} is not found in {what} (NSKnownKeysDictionary builds its trie from UTF-8 bytes and searches with UTF-16 units; momc exits 1 with a nil object in -[NSSQLEntity _generateInverseRelationshipsAndMore])")


def compile_xcdatamodeld(src, out, source_dir=None, strict_omo=False, module=None, *, subentity_order=None):
    """`source_dir` is the absolute path momc saw for the .xcdatamodeld (the default is the real path); it decides the key order of VersionInfo.plist.
    The optimised model of the current version is written when its features are verified (omo_bytes); otherwise a note goes to stderr, or with `strict_omo` the
    Unsupported exception is raised."""
    os.makedirs(out, exist_ok=True)
    source_dir = (source_dir or os.path.abspath(src)).rstrip("/")
    written, hashes, models = [], {}, {}
    for d in sorted(os.listdir(src)):
        if d.endswith(".xcdatamodel"):
            data, m = compile_model(os.path.join(src, d, "contents"), module)
            name = d[:-len(".xcdatamodel")]
            p = os.path.join(out, name + ".mom"); written.append(p)
            with open(p, "wb") as f: f.write(data)
            hashes[name] = model_hashes(m); models[name] = m
    cur = os.path.join(src, ".xccurrentversion")
    current = None
    if os.path.exists(cur):
        with open(cur, "rb") as f: current = plistlib.load(f).get("_XCCurrentVersionName")
        current = current[:-len(".xcdatamodel")] if current and current.endswith(".xcdatamodel") else current
    if current is None:
        # 4.INIX-608: no .xccurrentversion, or one without _XCCurrentVersionName (an old model editor wrote `<dict/>`): momc warns "Missing current version
        # declaration", writes every .mom and a VersionInfo.plist without NSManagedObjectModel_CurrentVersionName, and no .omo, also for a single version
        # (EmptyModel, Imports, DateDefault and Older of examples/coredata-codegen, Xcode 26 and 27).
        print(f"{source_dir}:: warning: Missing current version declaration [0]", file=sys.stderr)
        if not all(n.isascii() for m in models.values() for n in m["ents"]) or not all(k.isascii() for m in models.values() for e in m["ents"].values() for k in (*e["attrs"], *e["rels"])):
            raise Unsupported("non-ASCII names in a model without a current version: whether momc accepts it is not verified")
        p = os.path.join(out, "VersionInfo.plist"); written.append(p)
        with open(p, "wb") as f: f.write(version_info(hashes, None, source_dir))
        return written
    if current not in hashes: raise Unsupported(f"current version {current!r} is not one of the model versions")
    p = os.path.join(out, "VersionInfo.plist"); written.append(p)
    with open(p, "wb") as f: f.write(version_info(hashes, current, source_dir))
    check_momc_accepts(models[current])
    p = os.path.join(out, current + ".omo")  # momc writes the optimised model of the current version only
    try: data = omo_bytes(models[current], hashes[current], archive_string, subentity_order=subentity_order)
    except Unsupported as e:
        if strict_omo: raise
        print(f"coredata: no {os.path.basename(p)}: {e}", file=sys.stderr); return written
    with open(p, "wb") as f: f.write(data)
    written.append(p)
    return written


# ---- property and entity version hashes (4.INIX-127, 4.INIX-391) ----
ATTR_CODE = {"Undefined": 0, "Integer 16": 100, "Integer 32": 200, "Integer 64": 300, "Decimal": 400, "Double": 500, "Float": 600, "String": 700, "Boolean": 800,
             "Date": 900, "Binary": 1000, "UUID": 1100, "URI": 1200, "Transformable": 1800}


def property_hash(name, optional=True, transient=False, modifier="", *, attr_type=None, external=False, preserve=False,
                  dest=None, inverse=None, max_count=1, min_count=0, ordered=False):
    """The 32-byte NSPropertyDescription.versionHash, read from the disassembly of Xcode 26.0's CoreData (docs/research/inix-391-coredata-version-hash.md).
    base = SHA-256(name UTF-8, u16 LE flags (1 optional, 2 transient), modifier UTF-8).
    attribute (attr_type is a code of ATTR_CODE) = SHA-256(base, u32 LE type, 0x01 if external binary storage, 0x01 if preserve after deletion).
    relationship = SHA-256(base, destination entity name, inverse name, u32 LE max count, u32 LE min count, u16 LE 1 if ordered); the inverse name is empty
    for a relationship that is its own inverse (C02 of omo-lab-oracle, `friends`; 4.INIX-481)."""
    import hashlib, struct
    base = hashlib.sha256(name.encode() + struct.pack("<H", int(optional) | 2 * int(transient)) + modifier.encode()).digest()
    if attr_type is not None:
        return hashlib.sha256(base + struct.pack("<I", attr_type) + b"\x01" * (int(external) + int(preserve))).digest()
    return hashlib.sha256(base + dest.encode() + inverse.encode() + struct.pack("<II", max_count, min_count) + (struct.pack("<H", 1) if ordered else b"")).digest()


def entity_hash(name, property_hashes, abstract=False, modifier="", unique=(), parent_hash=b""):
    """The 32-byte NSEntityDescription.versionHash, from the entity's property hashes (a dict name -> 32 bytes of NSPropertyDescription.versionHash).
    SHA-256 of: the entity name, one byte 0 or 1 for abstract, the 32-byte entity hash of the parent (sub-entities only), the property hashes in name order
    (a sub-entity lists the inherited ones too), the version hash modifier, and the uniqueness constraints (each the property names joined by `.`, the
    constraints sorted). Found by fitting the hashes that Xcode 26.0 prints for generated models (hashlab.swift) and confirmed in the disassembly of
    `-[NSEntityDescription _newVersionHashInStyle:]` (docs/research/inix-391-coredata-version-hash.md). The model checksum is the Base64 SHA-256 of the entity
    hashes in name order."""
    import hashlib
    body = name.encode() + (b"\x01" if abstract else b"\x00") + parent_hash + b"".join(property_hashes[k] for k in sorted(property_hashes)) + modifier.encode() + b"".join(sorted(".".join(u).encode() for u in unique))
    return hashlib.sha256(body).digest()


def model_hashes(m):
    """Entity name -> 32-byte version hash for a parse_model result. Transient properties are left out of the entity hash (not of the property hash)."""
    ents, out = m["ents"], {}
    def props(n):
        e = ents[n]; own = {}
        for a in e["attrs"].values():
            own[a["name"]] = (a["transient"], property_hash(a["name"], a["optional"], a["transient"], a.get("modifier", ""), attr_type=ATTR_CODE[a["type"]], external=a["external"], preserve=a["preserve"]))
        for k, r in e["rels"].items():
            own[k] = (False, property_hash(k, r["optional"], False, r.get("modifier", ""), dest=r["dest"], inverse="" if (r["dest"], r["inverse"]) == (n, k) else r["inverse"], max_count=r["max"], min_count=r["min"], ordered=r["ordered"]))
        return {**(props(e["parent"]) if e["parent"] else {}), **own}
    def one(n):
        if n not in out:
            e = ents[n]
            out[n] = entity_hash(n, {k: h for k, (t, h) in props(n).items() if not t}, e["abstract"], e.get("modifier", ""), unique=e["uniq"], parent_hash=one(e["parent"]) if e["parent"] else b"")
        return out[n]
    for n in ents: one(n)
    return out


def model_checksum(hashes):
    import base64, hashlib
    return base64.b64encode(hashlib.sha256(b"".join(hashes[k] for k in sorted(hashes))).digest()).decode()


# ---- VersionInfo.plist (4.INIX-391) ----
def _units(s):
    """The UTF-16 code units of s (an astral character is two units), which is what CFString hashes and counts."""
    b = s.encode("utf-16-le", "surrogatepass")
    return list(struct.unpack(f"<{len(b) // 2}H", b))


def cf_string_hash(s):
    """CFStringHash on a 64-bit Mac (what -[NSString hash] returns), over the UTF-16 code units of the string (4.INIX-522: the 16-bit branch of `_CFStrHashCharacters` in the dyld
    cache is the 8-bit one with unichars; normalisation is not applied, so NFC and NFD names hash differently). A string of more than 96 units hashes its first 32, the 32 around the
    middle and its last 32 (CFString.c; checked against Foundation by examples/appletools-wide-fixtures/hashprint.m)."""
    u = _units(s); n, M = len(u), (1 << 64) - 1
    def four(r, lo, hi):
        for i in range(lo, hi, 4): r = (r * 67503105 + u[i + 3] + ((u[i] * 16974593 + u[i + 1] * 66049 + u[i + 2] * 257) & 0xFFFFFFFF)) & M   # the three leading terms are 32 bit sums (w registers)
        return r
    r = n
    if n <= 96:
        r = four(r, 0, n - n % 4)
        for c in u[n - n % 4:]: r = (r * 257 + c) & M
    else:
        r = four(four(four(r, 0, 32), n // 2 - 16, n // 2 + 16), n - 32, n)
    return (r + (r << (n & 31))) & M


# NSMutableDictionary buckets and how many keys they hold: a table grows right after the insertion that takes it past its capacity (measured against
# examples/appletools-wide-fixtures/dictorder.swift: 864 key sets of 1 to 40 keys, and the hashes of momc)
# Rows after 390 come from Apple's published CFBasicHash.c tables (4.INIX-522: checked through 7351/4543 with Y13-Y15; larger pairs from CFBasicHash.c).
DICT_SIZES = [
    (1, 1), (3, 3), (7, 6), (13, 11), (23, 19), (41, 32), (71, 52), (127, 85), (191, 118), (251, 155), (383, 237), (631, 390),
    (1087, 672), (1723, 1065), (2803, 1732), (4523, 2795), (7351, 4543),
    (11959, 7391), (19447, 12019), (31231, 19302), (50683, 31324),
    (81919, 50629), (132607, 81956), (214519, 132580),
]


def dict_order(keys, hash_fn=cf_string_hash):
    """The order in which NSMutableDictionary hands out `keys` after they were inserted in the order given: open addressing with linear probing on
    CFStringHash, growing (and rehashing in table order) as above. It is the order NSPropertyListSerialization writes."""
    si, table, count = 0, [None] * DICT_SIZES[0][0], 0
    def put(t, k):
        i = hash_fn(k) % len(t)
        while t[i] is not None: i = (i + 1) % len(t)
        t[i] = k
    def grow(table, si):
        si += 1
        if si >= len(DICT_SIZES):
            raise Unsupported(f"more than {DICT_SIZES[-1][1]} names in one dictionary: exceeds CFBasicHash table")
        new = [None] * DICT_SIZES[si][0]
        for x in table:
            if x is not None: put(new, x)
        return new, si
    for k in keys:
        if count + 1 > len(table): table, si = grow(table, si)
        put(table, k); count += 1
        if count > DICT_SIZES[si][1]: table, si = grow(table, si)
    return [k for k in table if k is not None]


# NSTaggedPointerString holds ASCII text of up to 7 characters, up to 9 from a 64-character alphabet and up to 11 from a 32-character one (measured on macOS 26,
# examples/appletools-wide-fixtures/taglab.m). The binary plist writer shares two strings only when they are one object, and tagged strings of equal text are.
TAG6 = " -./0123456789ABCDEFGHIJKLMNOPRSTUVWXY_abcdefghijklmnoprstuvwxyz"
TAG5 = " .0134CIMRSTacdefghijklmnoprstux"


def tagged(s):
    # shortcut: control characters and DEL are treated as not tagged, they do not occur in names an Xcode project writes
    if not s or not all(32 <= ord(c) < 127 for c in s): return False
    return len(s) <= 7 or (len(s) <= 9 and all(c in TAG6 for c in s)) or (len(s) <= 11 and all(c in TAG5 for c in s))


# Longer names that are one object in two places anyway, because the same text is a constant string of the operating system's frameworks and Foundation hands out
# that object. The list is what the runner showed (taglab2.m) for the names of gen_vinfo_lab.py; any other long name is assumed to be a fresh string each time.
OS_CONSTANTS = {"Department", "Application", "Organization", "Description", "Preferences"}


class Fresh(str):
    """A string archived as its own object although an equal string is archived elsewhere (a different NSString instance in Apple's code)."""


class Wide(int):
    """An integer that is a different CFNumber type than the plain ones (NSMappingType is encoded as an NSInteger), so the plist writer does not share it with an equal int."""


class F32(float):
    """A Float attribute's default: NSNumber holds a C float, so the plist writer stores four bytes."""


class Str(str):
    """A string that Apple's code holds as a fresh object, so the writer never shares it with an equal one."""


class Sh(str):
    """A string that is one object wherever it occurs (a constant of the framework), so the writer shares it."""


class Cn(str):
    """A class name: one object per class, which is not the object of an equal constant (the archive of a predicate holds NSPredicateOperator twice)."""


class RtName(Fresh, Cn):
    """4.INIX-608: the custom class name of a transformable attribute: its own archive object, but in the property list the one string of the class name of an
    archived class with that name (NSDictionary in Imports of examples/coredata-codegen: momc holds the runtime name of the class, which the archiver also uses)."""


def bplist(root):
    """Binary property list in the byte layout of Apple's writer. `root` is nested: a dict is a list of (key, value) pairs in output order, a tuple is an array,
    a str is a string (shared with other equal strings when it is a tagged pointer string, see `tagged`), bytes are data, an int is an integer and a
    plistlib.UID a keyed archiver UID. Objects are numbered depth first: a container, then its keys, then each value with what is below it. Data and the other
    strings are never shared."""
    objs, seen, uid_seen = [], {}, {}
    def add(v):
        objs.append(v); return len(objs) - 1
    def string(v):
        if isinstance(v, Cn):
            if ("c", v) not in seen: seen[("c", v)] = add(str(v))
            return seen[("c", v)]
        if isinstance(v, str) and (isinstance(v, Sh) or (tagged(v) or v in OS_CONSTANTS) and not isinstance(v, Str)):
            if v not in seen: seen[v] = add(str(v))
            return seen[v]
        return add(v)
    def number(v):
        if isinstance(v, list):
            me = add(None)
            ids = [string(k) for k, _ in v]
            vals = [number(x) for _, x in v]
            objs[me] = ("d", ids, vals)
            return me
        if isinstance(v, tuple):
            me = add(None)
            objs[me] = ("a", [number(x) for x in v], [])
            return me
        if isinstance(v, bool):   # like the UIDs: every occurrence takes a slot, references go to the first equal one (the second mapping of a file has an unused false, run 40258044285)
            i = add(v)
            return seen.setdefault(("b", v), i)
        if isinstance(v, UID):   # every occurrence of an archiver UID takes a slot in the table, but all references point to the first equal one (orphans stay in the file)
            i = add(v)
            return uid_seen.setdefault(v.data, i)
        if isinstance(v, float):
            k = ("f", isinstance(v, F32), struct.pack(">d", v))
            if k not in seen: seen[k] = add(v)
            return seen[k]
        if isinstance(v, int):  # small integers are tagged NSNumbers, one object for equal values
            k = ("w" if isinstance(v, Wide) else "i", int(v))
            if k not in seen: seen[k] = add(int(v))
            return seen[k]
        return string(v) if isinstance(v, str) else add(v)
    number(root)
    ref = 1 if len(objs) < 256 else 2
    def length(tag, n): return bytes([tag | n]) if n < 15 else bytes([tag | 15, 0x10 | (0 if n < 256 else 1)]) + n.to_bytes(1 if n < 256 else 2, "big")
    body, offs = b"bplist00", []
    for o in objs:
        offs.append(len(body))
        if isinstance(o, tuple) and o[0] == "d": body += length(0xD0, len(o[1])) + b"".join(i.to_bytes(ref, "big") for i in o[1] + o[2])
        elif isinstance(o, tuple): body += length(0xA0, len(o[1])) + b"".join(i.to_bytes(ref, "big") for i in o[1])
        elif isinstance(o, bytes): body += length(0x40, len(o)) + o
        elif isinstance(o, bool): body += b"\x09" if o else b"\x08"
        elif isinstance(o, F32): body += b"\x22" + struct.pack(">f", o)
        elif isinstance(o, float): body += b"\x23" + struct.pack(">d", o)
        elif isinstance(o, UID): n = max(1, (o.data.bit_length() + 7) // 8); body += bytes([0x80 | (n - 1)]) + o.data.to_bytes(n, "big")
        elif isinstance(o, int):
            n = 1 if 0 <= o < 256 else 2 if 0 <= o < 65536 else 4 if 0 <= o < 1 << 32 else 8
            body += bytes([0x10 | {1: 0, 2: 1, 4: 2, 8: 3}[n]]) + o.to_bytes(n, "big", signed=o < 0 and n == 8)
        elif o.isascii(): body += length(0x50, len(o)) + o.encode("ascii")
        else: u = o.encode("utf-16-be"); body += length(0x60, len(u) // 2) + u
    osz = 1 if len(body) < 256 else 2 if len(body) < 65536 else 4
    return body + b"".join(x.to_bytes(osz, "big") for x in offs) + bytes(6) + bytes([osz, ref]) + len(objs).to_bytes(8, "big") + bytes(8) + len(body).to_bytes(8, "big")


def crc32c(data):
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8): crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return crc


def apfs_listing_order(names):
    """The order in which a directory of a case-insensitive APFS volume lists `names`: by the 22 bit CRC-32C of the case-folded UTF-32 name, highest first. The
    direction and the details (no terminating NUL) were fitted to 37 momc runs and then held for 62 more (docs/research/inix-391-coredata-version-hash.md); the
    B-tree of the volume is ascending, so momc seems to see the entries in reverse."""
    import unicodedata
    def key(n): return (~crc32c(unicodedata.normalize("NFD", n.lower()).encode("utf-32-le")) & 0x3FFFFF) << 10 | (len(n.encode()) + 1)
    return sorted(names, key=key, reverse=True)


def dict_order_sized(keys, start):
    """dict_order for a dictionary created with initWithCapacity: (it starts in the table `start` of DICT_SIZES instead of the smallest one)."""
    if start >= len(DICT_SIZES):
        raise Unsupported(f"initial capacity index {start} exceeds CFBasicHash table")
    si, table, count = start, [None] * DICT_SIZES[start][0], 0
    def put(t, k):
        i = cf_string_hash(k) % len(t)
        while t[i] is not None: i = (i + 1) % len(t)
        t[i] = k
    def grow(table, si):
        si += 1
        if si >= len(DICT_SIZES):
            raise Unsupported(f"more than {DICT_SIZES[-1][1]} names in one dictionary: exceeds CFBasicHash table")
        new = [None] * DICT_SIZES[si][0]
        for x in table:
            if x is not None: put(new, x)
        return new, si
    for k in keys:
        if count + 1 > len(table): table, si = grow(table, si)
        put(table, k); count += 1
        if count > DICT_SIZES[si][1]: table, si = grow(table, si)
    return [k for k in table if k is not None]


def entity_order(entities):
    """The order of the entities in the hash dictionary of VersionInfo.plist. Momc passes them through four dictionaries: the model's entitiesByName and its
    copy are filled one key after the other and grow (dict_order, starting from the sorted names, which is the order of the model's known keys dictionary,
    4.INIX-402); the two version hash dictionaries are created with `initWithCapacity:` (`-[NSManagedObjectModel entityVersionHashesByName]` does so) and so
    start in the table that holds that many keys. The two steps with a capacity decide the entities that collide: the earlier fit of two growing
    dictionaries was right for 87 of 89 generated model sets, grow, grow, capacity, capacity is right for all 89 and for the 610 hash dictionaries of the
    oracle (grow, capacity, grow, capacity fits as well; the data cannot tell them apart)."""
    n = len(entities)
    start = next((i for i, (_, cap) in enumerate(DICT_SIZES) if cap >= n), len(DICT_SIZES) - 1)
    names = sorted(entities)
    if len({s.lower() for s in names}) < len(names):
        names = nsort(names)
    return dict_order_sized(dict_order_sized(dict_order(dict_order(names)), start), start)


def version_info(versions, current, source_dir):
    """VersionInfo.plist for a .momd. `versions`: version name -> {entity name: 32-byte hash}; `current`: the name of the current version; `source_dir`: the absolute
    path of the .xcdatamodeld, because momc keeps the model versions in a dictionary keyed by their source paths and the order of that dictionary reaches the file."""
    paths = {v: f"{source_dir}/{v}.xcdatamodel" for v in versions}
    listing = apfs_listing_order([v + ".xcdatamodel" for v in versions])
    by_path = {p: v for v, p in paths.items()}
    order = [by_path[p] for p in dict_order([f"{source_dir}/{n}" for n in listing], cf_string_hash)]
    def vname(v):
        # the key is [[path lastPathComponent] stringByDeletingPathExtension] of "<name>.mom": a tagged pointer string (so one shared object) only when
        # "<name>.mom" is too long to be tagged itself and the result is short enough to be
        return v if tagged(v) and not tagged(v + ".mom") else Str(v)
    names = dict_order(order)  # the versions go into the checksum and hash dictionaries in the order of the source path dictionary
    top = {"NSManagedObjectModel_VersionChecksums": [(vname(k), model_checksum(versions[k])) for k in names],
           "NSManagedObjectModel_VersionHashes": [(vname(k), [(e if e in OS_CONSTANTS or tagged(e) else Str(e), versions[k][e]) for e in entity_order(versions[k])]) for k in names],
           "NSManagedObjectModel_CurrentVersionName": Str(current)}
    if current is None: del top["NSManagedObjectModel_CurrentVersionName"]  # 4.INIX-608: no current version declared
    return bplist([(Str(k), top[k]) for k in dict_order(sorted(top))])


def sig(e): return (e["class"], tuple(sorted((k, repr(sorted(a.items()))) for k, a in e["attrs"].items())), tuple(sorted((k, tuple(sorted(r.items()))) for k, r in e["rels"].items())))


def const(v, cls_name=None): return Obj("NSConstantValueExpression", {"NSConstantValue": v, "NSExpressionType": 0})
def var(n): return Obj("NSVariableExpression", {"NSVariable": n, "NSExpressionType": 2})
def fn(operand, sel, args): return Obj("NSFunctionExpression", {"NSOperand": operand, "NSSelectorName": sel, "NSExpressionType": 4, "NSArguments": args})


def key_transform(name):
    kp = Obj("NSKeyPathExpression", {"NSOperand": Obj("NSSelfExpression", {"NSExpressionType": 1}), "NSSelectorName": "valueForKey:", "NSExpressionType": 3,
                                     "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": name})])})
    return L("NSArray", [Obj("NSPropertyTransform", {"NSPropertyName": name, "NSValueExpression": kp, "NSReplaceMissingValueOnly": False, "NSPrerequisiteTransform": None})])


def src_value(name): return fn(var("source"), "valueForKey:", L("NSMutableArray", [const(name)]))


def entity_mapping(name, kind, s, d, hashes=(bytes(32), bytes(32))):
    s_attrs = s["attrs"] if s else {}
    s_rels = s["rels"] if s else {}
    d_attrs = d["attrs"] if d else {}
    d_rels = d["rels"] if d else {}
    added = sorted((set(d_attrs) - set(s_attrs)) | (set(d_rels) - set(s_rels))) if s is not None else sorted(set(d_attrs) | set(d_rels))
    mapped = sorted(set(d_attrs) & set(s_attrs)) + sorted(set(d_rels) & set(s_rels))
    removed = sorted((set(s_attrs) - set(d_attrs)) | (set(s_rels) - set(d_rels)))
    attr = []
    for a in list(d_attrs):
        if a in s_attrs:
            attr.append(Obj("NSPropertyMapping", {"NSValueExpression": src_value(a), "NSUserInfo": None, "NSPropertyTransforms": key_transform(a), "NSDestinationPropertyName": a}))
        else:
            tr = L("NSArray", [Obj("NSPropertyTransform", {"NSPropertyName": a, "NSValueExpression": Obj("NSConstantValueExpression", {"NSExpressionType": 0, "NSConstantValueClassName": None}),
                                                         "NSReplaceMissingValueOnly": False, "NSPrerequisiteTransform": None})])
            attr.append(Obj("NSPropertyMapping", {"NSValueExpression": None, "NSUserInfo": None, "NSPropertyTransforms": tr, "NSDestinationPropertyName": a}))
    rels = [Obj("NSPropertyMapping", {"NSValueExpression": fn(var("manager"), "destinationInstancesForSourceRelationshipNamed:sourceInstances:",
                                                              L("NSMutableArray", [const(k), src_value(k)])),
                                      "NSUserInfo": None, "NSPropertyTransforms": key_transform(k), "NSDestinationPropertyName": k}) for k in d_rels]
    src_name = name if s is not None else ""
    dst_name = name if d is not None else ""
    mtype = {"Add": 2, "Remove": 3, "Copy": 4, "Transform": 5}[kind]
    src = Obj("NSFetchRequestExpression", {"NSMOCExpression": fn(var("manager"), "sourceContext", None), "NSCountOnlyFlag": False, "NSExpressionType": 50,
                                           "NSFRExpression": fn(var("manager"), "fetchRequestForSourceEntityNamed:predicateString:", L("NSArray", [const(src_name), const("TRUEPREDICATE")]))})
    info = D("NSDictionary", [("addedProperties", L("NSMutableSet", added)), ("mappedProperties", L("NSMutableSet", mapped)), ("removedProperties", L("NSMutableSet", removed))])
    return Obj("NSEntityMapping", {"NSDestinationEntityName": dst_name, "NSSourceEntityName": src_name, "NSMappingName": f"IEM_{kind}_{name}",
                                   "NSDestinationEntityVersionHash": hashes[1], "NSUserInfo": info, "NSSourceEntityVersionHash": hashes[0], "NSSourceExpression": src,
                                   "NSRelationshipMappings": L("NSArray", rels), "NSMappingType": mtype, "NSEntityMigrationPolicyClassName": None,
                                   "NSAttributeMappings": L("NSArray", attr)})


def infer_mapping(src_xml, dst_xml, order=None):
    s, d = parse_model(src_xml), parse_model(dst_xml)
    if order is not None:
        names = list(order)
    else:
        names = list(d["ents"]) + [n for n in s["ents"] if n not in d["ents"]]
    hs, hd = model_hashes(s), model_hashes(d)  # the version hashes Core Data stores in the entity mappings (4.INIX-391)
    ems = []
    for n in names:
        se, de = s["ents"].get(n), d["ents"].get(n)
        if se is None and de is None:
            continue
        if se is None:
            kind, hashes = "Add", (None, hd[n])
        elif de is None:
            kind, hashes = "Remove", (hs[n], None)
        else:
            kind, hashes = ("Copy" if sig(se) == sig(de) else "Transform"), (hs[n], hd[n])
        ems.append((n, entity_mapping(n, kind, se, de, hashes)))
    return archive(Obj("NSMappingModel", {"NSEntityMappingsByName": D("NSMutableDictionary", [(m.fields["NSMappingName"], m) for _, m in ems]), "NSEntityMappings": L("NSArray", [m for _, m in ems])}))


# ---- mapc: .xcmappingmodel to compiled mapping model (4.INIX-127, 4.INIX-392) ----
# mapc reads xcmapping.xml, a Core Data XML store of Xcode's XDDevMappingModel (docs/research/inix-392-mapc-property-mappings.md). The model data of the store decides
# what mapc does: with the XML of the two models in `sourceModelData` and `destinationModelData` (what 4.INIX-127 wrote) the models cannot be unarchived, so mapc
# writes no version hashes and the mapping type 0 and refuses every attribute and relationship mapping ("destination entity doesn't have property named ...").
# With keyed archives of XDPMModel (Xcode's legacy model class, what Xcode itself saves) mapc finds the entities, takes their version hashes and honours the
# mapping type and the property mappings. The compiled file is a keyed archive written by NSKeyedArchiver and NSPropertyListSerialization; `apple_archive` writes it
# in their object order, dictionary key order and object sharing.
MAPC_INSERT = {   # key order of NSKeyedArchiver's dictionary per class, fitted to the oracle (several orders fit; these are the simplest): NSExpressionType follows the first member
    "NSFunctionExpression": ["NSSelectorName", "NSExpressionType", "NSOperand", "NSArguments"], "NSKeyPathExpression": ["NSSelectorName", "NSExpressionType", "NSOperand", "NSArguments"],
    "NSFetchRequestExpression": ["NSFRExpression", "NSExpressionType", "NSMOCExpression", "NSCountOnlyFlag"],
    "NSEntityMapping": ["NSMappingName", "NSSourceEntityName", "NSDestinationEntityName", "NSSourceEntityVersionHash", "NSDestinationEntityVersionHash", "NSUserInfo",
                        "NSMappingType", "NSEntityMigrationPolicyClassName", "NSSourceExpression", "NSAttributeMappings", "NSRelationshipMappings"]}
MAPC_TWICE = {"NSMappingModel", "NSEntityMapping", "NSPropertyMapping", "NSVariableExpression", "NSFetchRequestExpression",
              # and of a .mom (the 20 momc files of the repo; the other classes of a .mom hold their name once)
              "NSAttributeDescription", "NSComparisonPredicateOperator", "NSDecimalNumberPlaceholder", "NSEntityDescription", "NSFetchIndexDescription",
              "NSFetchIndexElementDescription", "NSFetchRequest", "NSManagedObjectModel", "NSRelationshipDescription"}


# The order in which momc's NSKeyedArchiver gets the keys of each class of a .mom (fitted to the 20 momc files of the repo: the numbers of the objects below an object,
# and the key order of the dictionary the archive writes, which follows from the insertion order). Keys without a number in the archive (flags, counts) are placed by the dictionary order only.
# Integers that Foundation's NSExpression and NSPredicate classes (and a few of Core Data's) encode as another number type than Core Data's own: the plist writer
# does not share a 0 of NSModifier with the 0 of NSFlagsKey.
WIDE_KEYS = {"NSExpressionType", "NSOperatorType", "NSVariant", "NSModifier", "NSOptions", "NSFlags", "NSFetchIndexElementType", "NSResultType", "NSAllocationType"}
MOM_ORDER = {
    "NSAttributeDescription": ["NSValidationPredicates", "NSRenamingIdentifier", "_P", "NSIsTransient", "NSEntity", "NSAttributeType", "NSIsOptional", "NSPropertyName", "NSValidationWarnings", "NSAttributeValueClassName", "NSIndexedBySpotlight", "NSDefaultValue", "NSIsIndexed", "NSAllowsCloudEncryption", "NSFlagsKey", "NSValueTransformerName", "NSUserInfo"],
    "NSDate": ["NS.time"],
    "NSUUID": ["NS.uuidbytes"],
    "NSURL": ["NS.base", "NS.relative"],
    "NSComparisonPredicate": ["NSLeftExpression", "NSRightExpression", "NSPredicateOperator"],
    "NSComparisonPredicateOperator": ["NSOptions", "NSVariant", "NSModifier", "NSOperatorType"],
    "NSConstantValueExpression": ["NSExpressionType", "NSConstantValue"],
    "NSDecimalNumberPlaceholder": ["NS.length", "NS.mantissa", "NS.negative", "NS.compact", "NS.mantissa.bo", "NS.exponent"],
    "NSEntityDescription": ["NSSubentities", "NSProperties", "NSIsAbstract", "NSEntityName", "NSClassNameForEntity", "NSSuperentity", "NSUserInfo", "NSUniqueTuples", "NSFetchIndexDescriptions", "NSRenamingIdentifier", "NSVersionHashModifier", "NSCompoundIndexes", "NSManagedObjectModel"],
    "NSEqualityPredicateOperator": ["NSOptions", "NSModifier", "NSOperatorType", "NSNegate"],
    "NSFetchIndexDescription": ["NSPartialIndexPredicate", "NSEntity", "NSIndexName", "NSIndexElements"],
    "NSFetchIndexElementDescription": ["NSFetchIndexDescription", "NSPropertyName", "NSAscending", "NSFetchIndexElementType"],
    "NSFetchRequest": ["NSPredicate", "NSValuesToGroupBy", "NSFetchOffset", "NSRelationshipKeyPathsForPrefetching", "NSBatchSize", "NSFetchLimit", "NSValuesToFetch", "NSResultType", "NSHavingPredicate", "NSEntity", "NSAllocationType", "NSSortDescriptors", "NSHasFetchRequestFlags", "NSFetchRequestFlags"],
    "NSKeyPathExpression": ["NSSelectorName", "NSExpressionType", "NSOperand", "NSArguments"],
    "NSKeyPathSpecifierExpression": ["NSKeyPath", "NSExpressionType"],
    "NSManagedObjectModel": ["NSEntities", "NSConfigurations", "NSFetchRequestTemplates", "NSVersionIdentifiers", "CDMCompilerToolVersion", "CDMCompilerXcodeVersion"],
    "NSMatchingPredicateOperator": ["NSModifier", "NSOperatorType", "NSFlags"],
    "NSRelationshipDescription": ["NSPropertyName", "NSDestinationEntity", "NSMaxCount", "NSInverseRelationship", "_P", "NSEntity", "NSIsOptional", "NSIsOrdered", "NSRenamingIdentifier", "_NSDestinationEntityName", "NSDeleteRule", "_NSInverseRelationshipName", "NSMinCount"],
    "NSSelfExpression": ["NSExpressionType"],
}

def apple_archive(root, mom=False):
    """Keyed archive bytes in the layout of NSKeyedArchiver + the binary plist writer: objects numbered in encoding order (a container, then what is below it in
    the order the fields are listed, then its class), equal strings one object, data and booleans never shared, and the keys of every dictionary in the order
    NSMutableDictionary hands them out (dict_order of the keys in encoding order, `$class` last). `mom`: the rules of a .mom (MOM_ORDER, the two number types, conditional
    objects, a tagged class name is the string that is shared with an equal one)."""
    objs, strs, ids, classes = [Sh("$null")], {}, {}, {}

    def cls_uid(name):
        if name not in classes:
            chain = CHAIN.get(name, [name, "NSObject"])
            # the mapping classes of Core Data hold their name twice (the class name and the first entry of the chain are two string objects)
            cn = lambda n: n if mom and tagged(n) else Str(n) if mom and name == "NSRelationshipDescription" and n == "NSPropertyDescription" else Cn(n)
            objs.append(_kv(("$classname", cn(chain[0])), ("$classes", ((Str(chain[0]) if name in MAPC_TWICE else cn(chain[0])),) + tuple(cn(n) for n in chain[1:]))))
            classes[name] = UID(len(objs) - 1)
        return classes[name]

    def keyed(pairs, cls, cname):
        # the insertion order into the dictionary is the encoding order, except where MAPC_INSERT says NSKeyedArchiver put keys in another order (fitted to the oracle files)
        ks = [k for k, _ in pairs]
        if cname in MAPC_INSERT: ks = [k for k in MAPC_INSERT[cname] if k in ks] + [k for k in ks if k not in MAPC_INSERT[cname]]
        d = dict(pairs); d["$class"] = cls
        return [(Sh(k), d[k]) for k in dict_order(ks + ["$class"])]

    done = set()

    def body(v, u):
        if v.kind == "obj":
            fields = v.fields.items()
            if mom and v.cls in MOM_ORDER: fields = sorted(fields, key=lambda kv: MOM_ORDER[v.cls].index(kv[0]))
            first = [kv for kv in fields if mom and v.cls == "NSEntityDescription" and kv[0] == "NSClassNameForEntity" and (isinstance(kv[1], Fresh) or kv[1] != v.fields["NSEntityName"])]   # 4.INIX-522: a class name that is its own object is numbered first (Z05); 4.INIX-608: so is any class name that is not the entity name (CatObject, tagged, of Extra)
            fields = list(fields); done_ = {k: enc(x) for k, x in first}
            pairs = [(k, Wide(e) if mom and k in WIDE_KEYS and isinstance(e, int) and not isinstance(e, bool) else e) for k, e in ((k, done_[k] if k in done_ else enc(x)) for k, x in fields)]
        elif v.kind == "dict":
            ks = [enc(k) for k, _ in v.fields]; vs = [enc(x) for _, x in v.fields]
            pairs = [("NS.keys", tuple(ks)), ("NS.objects", tuple(vs))]
        else: pairs = [("NS.objects", tuple(enc(x) for x in v.fields))]
        objs[u.data] = keyed(pairs, cls_uid(v.cls), v.cls)

    def enc(v):
        cond = isinstance(v, Cond)
        if cond: v = v.v
        if isinstance(v, Box):
            x = Wide(v.v) if mom and isinstance(v.v, int) and not isinstance(v.v, bool) else v.v   # an NSNumber integer is the number type of Foundation's expressions, see WIDE_KEYS
            if (type(x), x) not in strs: objs.append(x); strs[(type(x), x)] = UID(len(objs) - 1)
            return strs[(type(x), x)]
        if isinstance(v, Raw): return v.v
        if v is None: return UID(0)
        if isinstance(v, (bool, int, float)): return v
        if isinstance(v, str) and not isinstance(v, Fresh):
            if v not in strs: objs.append(v); strs[v] = UID(len(objs) - 1)
            return strs[v]
        if isinstance(v, (bytes, Fresh)):   # data, and strings that are an object of their own although an equal one was archived
            objs.append(v); return UID(len(objs) - 1)
        key = "empty NSArray" if v.kind == "list" and v.cls == "NSArray" and not v.fields else id(v)   # every empty NSArray is the one shared object
        if key in ids:
            if not cond and key not in done: done.add(key); body(v, ids[key])
            return ids[key]
        objs.append(None); u = ids[key] = UID(len(objs) - 1)
        if not cond: done.add(key); body(v, u)
        return u

    top = enc(root)
    return bplist(_kv(("$version", 100000), ("$archiver", Sh("NSKeyedArchiver")), ("$top", _kv(("root", top))), ("$objects", tuple(objs))))


def _mapc_source_expression(entity, later=False, predicate="TRUEPREDICATE"):
    """later: an entity mapping after the first one; its predicate and key path strings are objects of their own in Apple's file (run 40258044285)."""
    fresh = Fresh if later else (lambda t: t)
    manager = lambda: var("manager")
    fr = Obj("NSFunctionExpression", {"NSSelectorName": "fetchRequestForSourceEntityNamed:predicateString:", "NSOperand": manager(), "NSExpressionType": 4,
                                      "NSArguments": L("NSArray", [constant(entity if entity else Obj("NSMutableString", {"NS.string": Raw("")})), constant(fresh(predicate))])})
    moc = Obj("NSKeyPathExpression", {"NSSelectorName": "valueForKeyPath:", "NSOperand": manager(), "NSExpressionType": 4,
                                      "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": fresh("sourceContext")})])})
    return Obj("NSFetchRequestExpression", {"NSFRExpression": fr, "NSMOCExpression": moc, "NSCountOnlyFlag": False, "NSExpressionType": 50})


def _mapc_value_expression(key):
    return Obj("NSFunctionExpression", {"NSSelectorName": "valueForKey:", "NSOperand": var("source"), "NSExpressionType": 4, "NSArguments": L("NSMutableArray", [constant(key)])})


MAPC_SELF = self_expr()   # NSExpression's evaluated-object expression is one object: the relationship mappings of all entity mappings of a file share it (run 40258044285)


def _mapc_relationship_expression(mapping_name, key_path):
    kp = Obj("NSKeyPathExpression", {"NSSelectorName": "valueForKey:", "NSOperand": MAPC_SELF, "NSExpressionType": 3,
                                     "NSArguments": L("NSMutableArray", [Obj("NSKeyPathSpecifierExpression", {"NSExpressionType": 10, "NSKeyPath": key_path})])})
    return Obj("NSFunctionExpression", {"NSSelectorName": "destinationInstancesForEntityMappingNamed:sourceInstances:", "NSOperand": var("manager"), "NSExpressionType": 4,
                                        "NSArguments": L("NSMutableArray", [constant(Fresh(mapping_name)), kp])})


def _mapc_entity_mapping(name, source, destination, hashes, mapping_type, attrs, rels, later=False, policy=None, predicate="TRUEPREDICATE"):
    """attrs: (destination attribute name, source key or NSExpression object of its value expression); rels: (destination property name, source mapping name, source key path). Both are written sorted by name."""
    am = [Obj("NSPropertyMapping", {"NSDestinationPropertyName": a, "NSValueExpression": _mapc_value_expression(k) if isinstance(k, str) else k, "NSUserInfo": None, "NSPropertyTransforms": None}) for a, k in sorted(attrs, key=lambda kv: kv[0])]
    rm = [Obj("NSPropertyMapping", {"NSDestinationPropertyName": n, "NSValueExpression": _mapc_relationship_expression(sm, kp), "NSUserInfo": None, "NSPropertyTransforms": None})
          for n, sm, kp in sorted(rels)]
    # encoding order: the destination name follows the source hash (an empty destination name of a Remove mapping is encoded after it, run 40258044285)
    return Obj("NSEntityMapping", {"NSMappingName": name, "NSSourceEntityName": source, "NSSourceEntityVersionHash": hashes[0], "NSDestinationEntityName": destination,
                                   "NSDestinationEntityVersionHash": hashes[1], "NSSourceExpression": _mapc_source_expression(source, later, predicate),
                                   "NSEntityMigrationPolicyClassName": policy, "NSAttributeMappings": L("NSArray", am), "NSRelationshipMappings": L("NSArray", rm), "NSUserInfo": None,
                                   "NSMappingType": Wide(mapping_type)})


def _by_name(ems):
    """The entity mappings in the order NSMutableDictionary hands out their names (inserted in mapping order; a Full1 file with three mappings shows it)."""
    by = {m.fields["NSMappingName"]: m for m in ems}
    return [(k, by[k]) for k in dict_order([m.fields["NSMappingName"] for m in ems])]


def _mapc_model(ems):
    return apple_archive(Obj("NSMappingModel", {"NSEntityMappings": L("NSArray", ems),
                                                "NSEntityMappingsByName": D("NSMutableDictionary", _by_name(ems))}))


# the entity mapping types mapc writes for the type names the oracle covered (docs/research/inix-392-mapc-property-mappings.md): "Transform" gave 4 as well
MAPC_NAMES = {"Copy", "Transform", "Undefined", "Add", "Remove", "Custom"} | {f"NS{n}EntityMappingType" for n in ("Copy", "Transform", "Undefined", "Add", "Remove", "Custom")}
XPM_ATTR_KEYS = {"XD_PAttK_attributeType"}  # keys every attribute carries; XPM_ATTR_OPTIONS appear when the option is set (run 40258044285)
XPM_ATTR_OPTIONS = {"XD_PAttK_defaultValueAsString", "XD_PAttK_minValueString", "XD_PAttK_maxValueString", "XD_PAttK_regularExpressionString", "XD_PAttK_valueTransformerName",
                    "XD_PAttK_allowsExternalBinaryDataStorage"}
XPM_REL_KEYS = {"XD_PRK_deleteRule", "XD_PRK_destination", "XD_PRK_isToMany", "XD_PRK_maxCount", "XD_PRK_minCount", "XD_PRK_ordered"}
XPM_REL_OPTIONS = {"XD_PRK_inverseRelationship"}
XPM_PROP_KEYS = {"XD_PPSK_isIndexed", "XD_PPSK_isOptional", "XD_PPSK_isTransient", "XD_PPSK_userInfo"}
XPM_PROP_OPTIONS = {"XD_PPSK_versionHashModifier", "XD_PPSK_isStoredInTruthFile", "XD_PPSK_isSpotlightIndexed"}
XPM_ENTITY_KEYS = {"XD_PSK_classMapping", "XD_PSK_fetchRequestsArray", "XD_PSK_userInfo", "XD_PSK_isAbstract", "XD_PSK_entityClassName"}
XPM_ENTITY_OPTIONS = {"XD_PSK_versionHashModifier", "XDPMUniquenessConstraints", "XDPMCompoundIndexes"}


def xpm_model(data):
    """The entities of a keyed archive of XDPMModel in the form parse_model returns (only what the version hashes need). Parent entities, inverse relationships,
    attribute options, indexes, uniqueness constraints and hash modifiers are read (4.INIX-480); anything the hashes could depend on and this does not know
    (fetch requests, an entity class name, Spotlight indexing, stereotype keys not seen in the oracle) raises Unsupported."""
    a = plistlib.loads(data); ob = a["$objects"]
    def get(u): return ob[u.data] if isinstance(u, UID) else u
    def val(u):
        v = get(u)
        if isinstance(v, dict) and "NS.keys" in v: return {get(k): val(x) for k, x in zip(v["NS.keys"], v["NS.objects"])}
        if isinstance(v, dict) and "NS.objects" in v: return [val(x) for x in v["NS.objects"]]
        if isinstance(v, dict) and "_name" in v: return ("obj", get(v["_name"]))
        return None if v == "$null" else v
    def stereotypes(o):
        st = get(o["XDBucketForStereotypesstorage"]); out = {}
        for k, s in zip(st["NS.keys"], st["NS.objects"]):
            oa = get(get(s)["XDBucketForOwnedAttributesstorage"])
            out[get(k)] = {get(kk): val(get(x)["_default"]) for kk, x in zip(oa["NS.keys"], oa["NS.objects"])}
        return out
    def keys(what, have, base, options):
        have = {k: v for k, v in have.items() if not (k.endswith("elementID") and v is None)}   # 4.INIX-608: a nil element ID is an unset field, as in Xcode's own saved archives
        if not base <= set(have) or set(have) - base - options: raise Unsupported(f"mapc: {what}: stereotype keys {sorted(set(have) ^ base)} not seen in the oracle")
    model = get(a["$top"]["root"])
    pkg = get(model["_xd_rootPackage"])
    classes = get(pkg["XDBucketForClassesstorage"]); ents = {}
    for k, u in zip(classes["NS.keys"], classes["NS.objects"]):
        e = get(u); name = get(k)
        gens = get(e["XDBucketForGeneralizationsstorage"])["NS.objects"]
        if len(gens) > 1: raise Unsupported(f"mapc: entity {name} has several parent entities")
        parent = get(get(get(gens[0])["_general"])["_name"]) if gens else None
        es = stereotypes(e)["XD_PStereotype"]
        keys(f"entity {name}", es, XPM_ENTITY_KEYS, XPM_ENTITY_OPTIONS)
        if es["XD_PSK_userInfo"] or es["XD_PSK_fetchRequestsArray"] or es["XD_PSK_entityClassName"]: raise Unsupported(f"mapc: entity {name}: user info, fetch requests or class name")
        attrs, rels = {}, {}
        props = get(e["XDBucketForOwnedAttributesstorage"])
        for pk, pu in zip(props["NS.keys"], props["NS.objects"]):
            p = get(pu); pname = get(pk); st = stereotypes(p); kind = get(ob[p["$class"].data]["$classname"])
            ps = st["XD_PPropStereotype"]
            keys(f"property {pname}", ps, XPM_PROP_KEYS, XPM_PROP_OPTIONS)
            if ps.get("XD_PPSK_isStoredInTruthFile"):
                raise Unsupported(f"mapc: property {pname}: truth file storage is not verified")
            mod = ps.get("XD_PPSK_versionHashModifier") or ""
            spotlight = bool(ps.get("XD_PPSK_isSpotlightIndexed"))
            if kind == "XDPMAttribute":
                x = st["XD_PAtt_Stereotype"]
                keys(f"attribute {pname}", x, XPM_ATTR_KEYS, XPM_ATTR_OPTIONS)
                types = {v: k for k, v in ATTR_CODE.items()}
                if x["XD_PAttK_attributeType"] not in types: raise Unsupported(f"mapc: attribute {pname}: type code {x['XD_PAttK_attributeType']}")
                attrs[pname] = {"name": pname, "type": types[x["XD_PAttK_attributeType"]], "optional": ps["XD_PPSK_isOptional"], "transient": ps["XD_PPSK_isTransient"], "indexed": ps["XD_PPSK_isIndexed"],
                                "spotlight": spotlight,
                                "external": bool(x.get("XD_PAttK_allowsExternalBinaryDataStorage")), "preserve": False, "modifier": mod}
            elif kind == "XDPMRelationship":
                x = st["XD_PR_Stereotype"]
                keys(f"relationship {pname}", x, XPM_REL_KEYS, XPM_REL_OPTIONS)
                inv = x.get("XD_PRK_inverseRelationship")
                rels[pname] = {"optional": ps["XD_PPSK_isOptional"], "dest": x["XD_PRK_destination"][1], "inverse": inv[1] if inv else "", "max": x["XD_PRK_maxCount"], "min": x["XD_PRK_minCount"],
                               "ordered": x["XD_PRK_ordered"], "spotlight": spotlight, "modifier": mod}
            else: raise Unsupported(f"mapc: property {pname} of class {kind}")
        ents[name] = {"class": None, "attrs": attrs, "rels": rels, "indexes": [], "uniq": es.get("XDPMUniquenessConstraints") or [], "info": {}, "parent": parent, "abstract": es["XD_PSK_isAbstract"],
                      "modifier": es.get("XD_PSK_versionHashModifier") or ""}
    return {"ents": ents, "configs": {}, "fetches": {}, "version_id": ""}


def _xml_model_bytes(raw):
    """Parse an embedded XML model (contents bytes) using parse_model via a temporary parser."""
    import io
    r = ET.parse(io.BytesIO(raw)).getroot()
    if r.tag != "model":
        raise Unsupported("mapc: embedded XML model root element is not <model>")
    import tempfile
    with tempfile.NamedTemporaryFile(mode="wb", suffix=".xml", delete=True) as tf:
        tf.write(raw)
        tf.flush()
        return parse_model(tf.name)


def _decode_embedded_model(raw):
    if not raw:
        return None
    if raw[:6] == b"bplist":
        return xpm_model(raw)
    if raw.lstrip().startswith(b"<"):
        return _xml_model_bytes(raw)
    raise Unsupported("mapc: embedded model data is neither a bplist archive nor an XML model")


def compile_mapping_model(xcmapping_xml, module=None):
    """mapc over an `xcmapping.xml`. Supports models stored as XDPMModel archives (byte-equal to Apple's mapc),
    XML models (with or without property mappings), mixed XML/archive pairs, non-TRUEPREDICATE filters,
    custom policy classes (including `.Name` with required `module`), and custom value expressions."""
    import base64
    r = ET.parse(xcmapping_xml).getroot()
    objs = {o.get("id"): o for o in r.iter("object")}
    def attrs(o): return {x.get("name"): x.text or "" for x in o.findall("attribute")}
    def rel(o, name): return [t for x in o.findall("relationship") if x.get("name") == name for t in (x.get("idrefs") or "").split()]
    kinds = {o.get("type") for o in objs.values()}
    if not kinds <= {"XDDEVMAPPINGMODEL", "XDDEVENTITYMAPPING", "XDDEVATTRIBUTEMAPPING", "XDDEVRELATIONSHIPMAPPING"}: raise Unsupported(f"objects of type {sorted(kinds)}")
    mm = [o for o in objs.values() if o.get("type") == "XDDEVMAPPINGMODEL"]
    if len(mm) > 1: raise Unsupported("more than one mapping model")
    entity_objs = sorted((o for o in objs.values() if o.get("type") == "XDDEVENTITYMAPPING"), key=lambda o: int(attrs(o).get("mappingnumber", "0")))
    need_xml_models = any(
        rel(o, "attributemappings")
        or rel(o, "relationshipmappings")
        or attrs(o).get("migrationpolicyclassname")
        or (attrs(o).get("sourcefilterpredicatestring") or "TRUEPREDICATE") != "TRUEPREDICATE"
        for o in entity_objs
    )
    models = None
    is_legacy_xml_pair = False
    hs = hd = None
    if mm:
        ma = attrs(mm[0]); src, dst = (base64.b64decode(ma[k]) if k in ma else b"" for k in ("sourcemodeldata", "destinationmodeldata"))
        if src[:6] == b"bplist" and dst[:6] == b"bplist":
            models = (xpm_model(src), xpm_model(dst))
            hs, hd = model_hashes(models[0]), model_hashes(models[1])
        elif src[:6] == b"bplist" or dst[:6] == b"bplist":
            models = (_decode_embedded_model(src), _decode_embedded_model(dst))
            hs = model_hashes(models[0]) if models[0] is not None else {}
            hd = model_hashes(models[1]) if models[1] is not None else {}
        else:
            is_legacy_xml_pair = True
            if need_xml_models:
                sm = _decode_embedded_model(src)
                dm = _decode_embedded_model(dst)
                if sm is not None and dm is not None:
                    models = (sm, dm)
                    hs, hd = model_hashes(models[0]), model_hashes(models[1])
    ems = []
    for o in entity_objs:
        a = attrs(o)
        if set(a) - {"name", "sourcename", "destinationname", "sourcefilterpredicatestring", "mappingtypename", "mappingnumber", "autogenerateexpression", "sourceexpressiondata", "migrationpolicyclassname"}:
            raise Unsupported(f"entity mapping attributes {sorted(set(a) - {'name', 'sourcename', 'destinationname'})} are not covered (user info)")
        for req in ("name", "sourcename", "destinationname"):
            if req not in a: raise Unsupported(f"entity mapping missing required attribute {req!r}")
        predicate = a.get("sourcefilterpredicatestring") or "TRUEPREDICATE"
        if a.get("autogenerateexpression", "1") != "1": raise Unsupported("autoGenerateExpression off is not covered")
        am = [attrs(objs[i]) for i in rel(o, "attributemappings")]; rm = [attrs(objs[i]) for i in rel(o, "relationshipmappings")]
        policy = a.get("migrationpolicyclassname") or None
        if policy and policy.startswith("."):
            if not module:
                raise Unsupported(f"a migration policy class in the current module ({policy!r}) requires --module")
            policy = module + policy
        if models is None or (is_legacy_xml_pair and not am and not rm and not policy and predicate == "TRUEPREDICATE"):
            if models is None and (am or rm):
                # Allow XML-backed property mappings even without embedded bplist models
                parsed_am = []
                for x in am:
                    if set(x) - {"name", "valueexpressiondata"} or "name" not in x or "valueexpressiondata" not in x:
                        raise Unsupported("attribute mapping fields are not covered")
                    parsed_am.append((x["name"], _decode_expression(base64.b64decode(x["valueexpressiondata"]))))
                for x in rm:
                    if set(x) - {"name", "valueexpressiondata", "sourcemappingname", "sourcekeypath", "autogenerateexpression"} or "name" not in x:
                        raise Unsupported("relationship mapping fields are not covered")
                    if x.get("autogenerateexpression", "1") != "1":
                        raise Unsupported("autoGenerateExpression off on a relationship mapping is not covered")
                parsed_rm = [(x["name"], x.get("sourcemappingname") or a["name"], x.get("sourcekeypath") or x["name"]) for x in rm]
                mtype = 1 if policy else (5 if a.get("sourcename") != a.get("destinationname") else 4)
                ems.append(_mapc_entity_mapping(a["name"], a["sourcename"], a["destinationname"], (None, None), mtype, parsed_am, parsed_rm, bool(ems), policy, predicate))
                continue
            ems.append(_mapc_entity_mapping(a["name"], a["sourcename"], a["destinationname"], (None, None), 0, [], [], bool(ems), policy, predicate))
            continue
        # The type does not come from the type name: Add, Remove, Custom, Undefined, Copy, Transform and the NS...EntityMappingType names all gave the same file (runs 40258044285
        # and 40258310784). A migration policy class makes it Custom (1); else a source entity missing from the source model makes it Add (2) and a missing destination Remove (3),
        # neither one Undefined (0); both present, different names Transform (5), equal names Copy (4). A missing side has no version hash.
        if a.get("mappingtypename", "Undefined") not in MAPC_NAMES: raise Unsupported(f"mapping type name {a.get('mappingtypename')!r} is not covered")
        if models[1] is not None and a["destinationname"] and a["destinationname"] not in hd: raise Unsupported("a destination entity that is not in the destination model is not covered")
        hashes = (hs.get(a["sourcename"]), hd.get(a["destinationname"]))
        mtype = 1 if policy else 0 if hashes == (None, None) else 2 if hashes[0] is None else 3 if hashes[1] is None else 5 if a["sourcename"] != a["destinationname"] else 4
        parsed_am = []
        for x in am:
            if set(x) - {"name", "valueexpressiondata"} or "name" not in x or "valueexpressiondata" not in x: raise Unsupported("attribute mapping fields are not covered")
            parsed_am.append((x["name"], _decode_expression(base64.b64decode(x["valueexpressiondata"]))))
        for x in rm:
            if set(x) - {"name", "valueexpressiondata", "sourcemappingname", "sourcekeypath", "autogenerateexpression"} or "name" not in x: raise Unsupported("relationship mapping fields are not covered")
            if x.get("autogenerateexpression", "1") != "1": raise Unsupported("autoGenerateExpression off on a relationship mapping is not covered")
        ems.append(_mapc_entity_mapping(a["name"], a["sourcename"], a["destinationname"], hashes, mtype,
                                        parsed_am, [(x["name"], x.get("sourcemappingname") or a["name"], x.get("sourcekeypath") or x["name"]) for x in rm], bool(ems), policy, predicate))
    if len({m.fields["NSMappingName"] for m in ems}) != len(ems): raise Unsupported("two entity mappings with one name")
    return _mapc_model(ems)


def _decode_expression(data):
    """Decode a stored NSExpression archive. Returns a str key for standard FUNCTION($source, 'valueForKey:', key),
    or an Obj tree for other archived NSExpression forms. Malformed archives raise Unsupported."""
    try:
        a = plistlib.loads(data); ob = a["$objects"]
        def get(u): return ob[u.data] if isinstance(u, UID) else u
        f = get(a["$top"]["root"])
        if isinstance(f, dict) and "NSSelectorName" in f and "NSOperand" in f and "NSArguments" in f:
            args_obj = get(f["NSArguments"])
            args = [get(get(x)["NSConstantValue"]) if isinstance(get(x), dict) and "NSConstantValue" in get(x) else None for x in args_obj["NS.objects"]] if isinstance(args_obj, dict) and "NS.objects" in args_obj else []
            op_obj = get(f["NSOperand"])
            if get(f["NSSelectorName"]) == "valueForKey:" and isinstance(op_obj, dict) and op_obj.get("NSVariable") is not None and get(op_obj["NSVariable"]) == "source" and len(args) == 1 and isinstance(args[0], str):
                return args[0]
        visiting = set()
        memo = {}
        visits = [0]
        MAX_DEPTH = 64
        MAX_VISITS = 4096
        def rebuild(u, depth=0):
            if depth > MAX_DEPTH:
                raise Unsupported("value expression: NSExpression archive exceeds maximum nesting depth")
            visits[0] += 1
            if visits[0] > MAX_VISITS:
                raise Unsupported("value expression: NSExpression archive exceeds maximum node limit")
            uid = u.data if isinstance(u, UID) else None
            if uid is not None:
                if uid in memo:
                    return memo[uid]
                if uid in visiting:
                    raise Unsupported("value expression: cyclic UID reference in NSExpression archive")
                visiting.add(uid)
            try:
                v = get(u)
                if v is None or v == "$null":
                    res = None
                elif isinstance(v, (bool, int, float, str, bytes)):
                    res = v
                elif isinstance(v, dict):
                    cls_info = get(v["$class"])
                    cname = get(cls_info["$classname"]) if isinstance(cls_info, dict) else "NSObject"
                    if "NS.keys" in v:
                        ks, vs = v["NS.keys"], v["NS.objects"]
                        if len(ks) != len(vs):
                            raise Unsupported("value expression: mismatched dictionary keys and values")
                        res = D(cname, [(rebuild(k, depth + 1), rebuild(x, depth + 1)) for k, x in zip(ks, vs)])
                    elif "NS.objects" in v:
                        res = L(cname, [rebuild(x, depth + 1) for x in v["NS.objects"]])
                    else:
                        res = Obj(cname, {k: rebuild(x, depth + 1) for k, x in v.items() if k != "$class"})
                elif isinstance(v, list):
                    raise Unsupported("value expression: inline list in NSExpression archive is not supported")
                else:
                    raise Unsupported(f"value expression: unsupported value type {type(v).__name__} in NSExpression archive")
            finally:
                if uid is not None:
                    visiting.discard(uid)
            if uid is not None:
                memo[uid] = res
            return res
        return rebuild(a["$top"]["root"])
    except (plistlib.InvalidFileException, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise Unsupported("value expression: malformed or unsupported NSExpression archive")


# ---- the optimised model, <version>.omo (4.INIX-402) ----
# `-[NSManagedObjectModel _optimizedEncoding:]` of CoreData writes the file; the layout below is read from its disassembly and from the 94 oracle files
# (docs/research/inix-402-coredata-omo.md). Everything is big endian; every record is aligned to 4 or 8 bytes with zero bytes, and the string tables are
# separated by the word 0xdeadbeef (stored little endian).
OMO_MAGIC = b"momv2$srsraori55717101jhus-[6910aathnnhi86786714[-;uadmiraenv143"  # the 6 byte magic and a 58 byte constant
OMO_DEAD = bytes.fromhex("efbeadde")


def kkd_rows(keys):
    """The rows of `NSKnownKeysMappingStrategy1`, the trie CoreData builds over the keys of a dictionary (`-[NSKnownKeysMappingStrategy1 initForKeys:count:]`,
    helpers `aaac` and `b3c8`): keys of one length share a branch row that is indexed by length; keys of equal length go to the next row down, which is indexed by
    the byte at the position that tells most of them apart. A row is (first word, second word, low+1, index of the first key, high-1, index of the last key, table):
    the table holds the key index (or minus the number of the row below) for every value between the low and the high one that occurs in the middle."""
    ks = [k.encode() for k in keys]
    if not ks: return []
    idx = {k: i for i, k in enumerate(ks)}
    rows = []

    def split(group):
        n, best, best_d = len(group[0]), 0, 1
        for pos in range(n):
            vals = [g[pos] for g in group]  # not sorted: the sort in the disassembly compares the addresses of the elements and so keeps the order
            d = 1 + sum(1 for a, b in zip(vals, vals[1:]) if a != b)
            if d == len(group): return pos, bucket(group, pos)
            if d > best_d: best_d, best = d, pos
        return best, bucket(group, best)

    def bucket(group, pos):
        sub = {}
        for g in group: sub.setdefault(g[pos], []).append(g)
        return [sub[b] for b in sorted(sub)]

    def node(groups, mode, pos):
        first, last = groups[0][0], groups[-1][-1]
        lo, hi = (len(first), max(len(last), 1)) if mode == 0 else (first[pos], max(last[pos], 1))
        row = [1 | (8 if mode else 0) | (pos << 13), 0, lo + 1, 0, hi - 1, 0, [0] * max(0, hi - lo - 1)]
        rows.append(row)

        def child(g):
            if len(g) == 1: return idx[g[0]]
            below = len(rows); p, sub = split(g); node(sub, 1, p)
            return -below & 0xFFFF
        row[3] = child(groups[0])
        row[5] = row[3] if len(groups) == 1 else child(groups[-1])
        for g in groups[1:-1]: row[6][(len(g[0]) if mode == 0 else g[0][pos]) - (lo + 1)] = child(g)
    by_len = {}
    for k in ks: by_len.setdefault(len(k), []).append(k)
    node([by_len[n] for n in sorted(by_len)], 0, 0)
    return [tuple(r) for r in rows]


def _mix32(h):
    """Bob Jenkins' mix of the CoreData hash table (`-[NSSQLEntity ...]` helper `1aa14`) applied to the 32 bit string hash."""
    M = 0xFFFFFFFF
    a = (h - 1) & M; b = ((0x4B616E65 - h) & M) ^ ((a << 8) & M)
    c = ((2 - h - b) & M) ^ (b >> 13)
    a = ((a - b - c) & M) ^ (c >> 12)
    b = ((b - c - a) & M) ^ ((a << 16) & M)
    c = ((c - a - b) & M) ^ (b >> 5)
    a = ((a - b - c) & M) ^ (c >> 3)
    b = ((b - c - a) & M) ^ ((a << 10) & M)
    return ((c - a - b) & M) ^ (b >> 15)


def sql_property_order(names):
    """The order in which the SQL entity of CoreData lists its properties: an open addressing table (linear probing) of power-of-two size, filled with the
    attributes (by name) and then `_pk`, `_ent`, `_opt`; it starts with 4 slots and grows to 4 << flsl((limit - 1) / 3) when it holds `limit` keys, the limit being
    3 << flsl(count / 3). Right for the five sets with 4 to 18 properties in the oracle."""
    keys, used, limit = [], 0, 3
    for k in names:
        if not keys or used == limit:
            limit = 3 << (used // 3).bit_length()
            old, keys = keys or [], [None] * (4 << ((limit - 1) // 3).bit_length())
            for o in old:
                if o is not None: _sql_put(keys, o)
        _sql_put(keys, k); used += 1
    return [k for k in keys if k is not None]


def _sql_put(keys, k):
    i = _mix32(cf_string_hash(k) & 0xFFFFFFFF) & (len(keys) - 1)
    while keys[i] is not None: i = (i + 1) % len(keys)
    keys[i] = k


class _Uniq:
    """A uniqued array of the optimised model (strings, data, ...): index 0 is a placeholder that stands for nil."""
    def __init__(self, first): self.items, self.index = [first], {first: 0}
    def add(self, v):
        if v not in self.index: self.index[v] = len(self.items); self.items.append(v)
    def get(self, v): return self.index.get(v, 0)


class _Out:
    def __init__(self): self.b = bytearray()
    def __len__(self): return len(self.b)
    def pad(self, n): self.b += bytes(-len(self.b) % n)
    def raw(self, x): self.b += x
    def u32(self, v): self.pad(4); self.b += struct.pack(">I", v)
    def u64(self, v): self.pad(8); self.b += struct.pack(">Q", v)
    def shape(self, items, flag=None):
        """`_writePFEncodedArrayShapeIntoData`: 20 zero bytes, the count, and one 64 bit number (with a flag word before it when `flag` is given) per item."""
        self.pad(8); self.raw(bytes(20)); self.raw(struct.pack(">I", len(items)))
        for i in items: self.raw((struct.pack(">Q", flag) if flag is not None else b"") + struct.pack(">Q", i))


def _value_class(a):
    """attributeValueClassName: the class of the value, or the custom class of a transformable attribute."""
    return a["custom"] if a["custom"] or a["type"] == "Transformable" else ATTR_TYPE[a["type"]][1]


def _decimal_string(text):
    norm, _, _, _ = _decimal_parse(text)
    return str(norm)


def _property_flags(a):
    """NSPropertyDescription flags: 2 transient, 4 optional, 0x20 indexed by Spotlight, 0x200 has a maximum, 0x400 has a minimum, 0x800 stored externally,
    0x1000 preserved on deletion, 0x8000 cloud encryption (indexed and syncable do not show)."""
    return (4 * a["optional"] | 2 * a["transient"] | 0x20 * a["spotlight"] | 0x200 * (a["max"] is not None) | 0x400 * (a["min"] is not None) | 0x800 * a["external"]
            | 0x1000 * a["preserve"] | 0x8000 * a["cloud"])


def _put_default(o, a, A2, A3, A4=None):
    """The default value of an attribute record, by attribute type (`-[NSAttributeDescription _writeIntoData:...]`): a zero word, or 1 and the value."""
    d, t = a["default"], a["type"]
    if a.get("date_default") is not None:
        o.u32(1); o.pad(8); o.raw(struct.pack(">d", _parse_date_default(a["date_default"]))); return
    if d is None: o.u32(0); return
    o.u32(1)
    if t in ("Integer 16", "Integer 32"): o.u32(int(d) & 0xFFFFFFFF)
    elif t == "Boolean": o.u32(1 if d in ("YES", "1") else 0)
    elif t == "Integer 64": o.u64(int(d) & 0xFFFFFFFFFFFFFFFF)
    elif t == "Double": o.pad(8); o.raw(struct.pack(">d", float(d)))
    elif t == "Float": o.pad(4); o.raw(struct.pack(">f", float(d)))
    elif t == "Date": o.pad(8); o.raw(struct.pack(">d", _parse_date_default(d)))
    elif t == "Decimal":
        o.u32(A3.get(_decimal_string(d)))
    elif t == "String": o.u32(A2.get(d))
    elif t == "Binary":
        raw = _decode_binary_default(d)
        o.u32(A4.get(raw) if A4 is not None else 0)
    elif t == "UUID":
        o.u32(A4.get(_parse_uuid_default(d)) if A4 is not None else 0)
    elif t == "URI":
        o.u32(A2.get(d))
    else:
        o.u32(A2.get(d))


def _limit_bits(a, v):
    """A minimum or maximum as the 64 bit word of the optimised model: an integer, the length of a string, or the bits of a double."""
    if v is None: return 0
    if a["type"] == "Date": v = (float(v) // 60) * 60   # whole minutes, rounded down (123456.5 gives 123420, -5000 gives -5040; L05, L06 of omo-lab-oracle)
    if a["type"] in ("Double", "Float", "Date"): return struct.unpack(">Q", struct.pack(">d", float(v)))[0]
    if a["type"] == "Decimal": return struct.unpack(">Q", struct.pack(">d", float(int(v))))[0]   # already cut toward zero by the parser
    if a["type"] in ("Integer 16", "Integer 32", "Integer 64", "String"): return int(v) & 0xFFFFFFFFFFFFFFFF
    raise Unsupported(f"omo: minimum or maximum of a {a['type']} attribute")


def _kv(*pairs): return [(Sh(k), v) for k, v in pairs]
def _classes(*names): return _kv(("$classname", Cn(names[0])), ("$classes", tuple(Cn(n) for n in names)))
def _keyed(objects): return bplist(_kv(("$version", 100000), ("$archiver", Sh("NSKeyedArchiver")), ("$top", _kv(("root", UID(1)))), ("$objects", tuple(objects))))


def archive_number(n):
    """NSKeyedArchiver data of an NSNumber (the validation warning codes)."""
    return _keyed([Sh("$null"), n])


def archive_regex(pattern):
    """NSKeyedArchiver data of the predicate `SELF MATCHES pattern`, as the optimised model stores a regular expression validation."""
    return _keyed([Sh("$null"),
                   _kv(("$class", UID(9)), ("NSRightExpression", UID(4)), ("NSLeftExpression", UID(2)), ("NSPredicateOperator", UID(7))),
                   _kv(("NSExpressionType", 1), ("$class", UID(3))), _classes("NSSelfExpression", "NSExpression", "NSObject"),
                   _kv(("NSConstantValue", UID(5)), ("NSExpressionType", 0), ("$class", UID(6))), Str(pattern),
                   _classes("NSConstantValueExpression", "NSExpression", "NSObject"),
                   _kv(("$class", UID(8)), ("NSModifier", 0), ("NSFlags", 0), ("NSOperatorType", 6)),
                   _classes("NSMatchingPredicateOperator", "NSStringPredicateOperator", "NSPredicateOperator", "NSObject"),
                   _classes("NSComparisonPredicate", "NSPredicate", "NSObject")])


def _chain(m, n):
    """The entity and its ancestors, the root first."""
    out = []
    while n: out.insert(0, n); n = m["ents"][n]["parent"]
    return out


def archive_fetch_predicate(key, text):
    """NSKeyedArchiver data of the predicate `key == "text"` of a fetch request template."""
    return _keyed([Sh("$null"),
                   _kv(("$class", UID(17)), ("NSRightExpression", UID(12)), ("NSLeftExpression", UID(2)), ("NSPredicateOperator", UID(15))),
                   _kv(("NSOperand", UID(4)), ("NSSelectorName", UID(3)), ("NSExpressionType", 3), ("NSArguments", UID(6)), ("$class", UID(11))),
                   Str("valueForKey:"), _kv(("NSExpressionType", 1), ("$class", UID(5))), _classes("NSSelfExpression", "NSExpression", "NSObject"),
                   _kv(("NS.objects", (UID(7),)), ("$class", UID(10))), _kv(("$class", UID(9)), ("NSExpressionType", 10), ("NSKeyPath", UID(8))), Str(key),
                   _classes("NSKeyPathSpecifierExpression", "NSExpression", "NSObject"), _classes("NSMutableArray", "NSArray", "NSObject"),
                   _classes("NSKeyPathExpression", "NSFunctionExpression", "NSExpression", "NSObject"),
                   _kv(("NSConstantValue", UID(13)), ("NSExpressionType", 0), ("$class", UID(14))), Str(text), _classes("NSConstantValueExpression", "NSExpression", "NSObject"),
                   _kv(("$class", UID(16)), ("NSModifier", 0), ("NSNegate", False), ("NSOptions", 0), ("NSOperatorType", 4)),
                   _classes("NSEqualityPredicateOperator", "NSPredicateOperator", "NSObject"), _classes("NSComparisonPredicate", "NSPredicate", "NSObject")])


def _properties_of(m, n):
    """(owner, name) of the properties of entity n in the order of `-[NSEntityDescription properties]` in the optimised model: the persistent attributes (the
    ancestors' first, each by name), the transient ones, then the relationships (to-one, to-many, ordered to-many; each by name, the ancestors' first)."""
    ch = [(a, m["ents"][a]) for a in _chain(m, n)]
    rel_key = lambda e, k: (e["rels"][k]["max"] != 1, e["rels"][k]["ordered"])
    rels = [(a, k) for a, e in ch for k in sorted(e["rels"])]
    rels.sort(key=lambda x: rel_key(m["ents"][x[0]], x[1]))   # stable: to-one, then to-many, then ordered; inherited first
    return ([(a, k) for a, e in ch for k in sorted(e["attrs"]) if not e["attrs"][k]["transient"]] + [(a, k) for a, e in ch for k in sorted(e["attrs"]) if e["attrs"][k]["transient"]] + rels)


def _index_list(e):
    """(name, [(property, ascending)]) of an entity: the index of every indexed attribute (`by<Name>Index`), then the fetch indexes."""
    return [(f"by{a['name'][0].upper()}{a['name'][1:]}Index", [(a["name"], True)]) for a in e["attrs"].values() if a["indexed"]] + e["indexes"]


def _sql_entity(m, n):
    """What the SQL entity of `n` is built from (4.INIX-496): (persistent attributes sorted, [(name, to-one?, inverse ordered?, inverse name)] in the order of
    `-[NSEntityDescription properties]`: to-one, to-many, ordered to-many, each by name)."""
    props = _properties_of(m, n)
    attrs = sorted(k for a, k in props if k in m["ents"][a]["attrs"] and not m["ents"][a]["attrs"][k]["transient"])
    rels = []
    for a, k in props:
        if k not in m["ents"][a]["rels"]: continue
        r = m["ents"][a]["rels"][k]; inv = m["ents"][r["dest"]]["rels"][r["inverse"]]
        rels.append((k, r["max"] == 1, bool(inv["ordered"]), r["inverse"]))
    return attrs, rels


# CoreData's `-[NSSQLEntity _generate...]` (macOS 26, read from the dyld cache, 4.INIX-505) walks the entity's properties to give every to-one relationship with an ordered
# inverse its order column. It copies the keys of the entity's open addressing table (`sql_property_order`) in table order into a second table of the old NSDictionary
# kind (a prime number of buckets from the size classes below, slot = hash % buckets, linear probing), and visits the properties in the slot order of that table.
# 4.INIX-522: the bucket table of `188017828` (tables at 0x1883219b0 and 0x188321a58 of the CoreData image) read again: `count < limit + 1` picks the entry. The first version of this table
# read the edge of the 1361 class as 1366; the code compares with 0x555, 1365. The entries after 2207 are read from the same two tables; the models of the oracle reach 4009 keys.
SQL_BUCKETS = [(5, 5), (9, 11), (18, 23), (30, 41), (48, 67), (77, 113), (124, 199), (200, 317), (323, 521), (522, 839), (844, 1361), (1365, 2207), (2208, 3571), (3572, 5779), (5779, 9349), (9350, 15121)]


def _x_hash(s):
    """The string hash of that second table (`188018264` of CoreData in the dyld cache): CFStringHash for up to 23 UTF-16 units, longer names hash their first 8 and their last 16 units
    (oracle: W* probes with names up to 112 characters; the function copies the unichars with -getCharacters:range:, so non-ASCII names hash their UTF-16 units, 4.INIX-522)."""
    u = _units(s); n, M = len(u), 0xFFFFFFFF
    if n <= 23: return cf_string_hash(s) & M
    r = n
    for lo, hi in ((0, 8), (n - 16, n)):
        for i in range(lo, hi, 4): r = (r * 67503105 + u[i + 3] + ((u[i] * 16974593 + u[i + 1] * 66049 + u[i + 2] * 257) & M)) & M
    return (r + (r << (n & 31))) & M


def _fok_order(attrs, rels):
    """The to-one relationships whose inverse is ordered, in the order CoreData creates their order columns `_Z_FOK_` (4.INIX-505): the order of the two tables above, filled with
    the keys that exist before them (`_ent`, `_pk`, `_opt`, the attributes, the foreign keys and the relationships; see `_sql_keys`)."""
    fk = {x[0] for x in rels if x[1] and x[2]}
    if len(fk) < 2: return [x for x in rels if x[0] in fk]
    seq = _sql_keys(attrs, rels, False)
    nb = next((n for t, n in SQL_BUCKETS if len(seq) < t), 0)
    if not nb: raise Unsupported(f"omo: an entity with {len(seq)} columns is beyond the bucket table (9349 keys)")
    x = [None] * nb
    for k in sql_property_order(seq):
        i = _x_hash(k) % nb
        while x[i] is not None: i = (i + 1) % nb
        x[i] = k
    byname = {r[0]: r for r in rels}
    return [byname[k] for k in x if k in fk]


def _sql_keys(attrs, rels, fok=True):
    """The names of the SQL entity in the order its column table is filled (found by oracle probes, 97 + 59 entities with every relationship kind): `_ent`, `_pk`, `_opt`, the
    attributes in the order of a table filled with them sorted, then the relationships in the order of a table filled with their names (properties order): a to-one
    relationship's foreign key `_Z<NAME>` and then its name, a to-many relationship's name; last the order columns `_Z_FOK_<NAME>` of the to-one relationships whose inverse is
    ordered (see `_fok_order`)."""
    ordr = sql_property_order([k for k, _, _, _ in rels]); one = {k: o for k, o, _, _ in rels}
    seq = ["_ent", "_pk", "_opt"] + sql_property_order(attrs)
    for k in ordr: seq += ["_Z" + k.upper(), k] if one[k] else [k]
    return seq + ["_Z_FOK_" + k.upper() for k, o, f, i in _fok_order(attrs, rels)] if fok else seq


def _sql_column_keys(m, n):
    """Each subclass extends the table built for its parent. Inserting all
    attributes at once changes the collision order (H09 and H10). A to-one
    reference to a polymorphic destination needs the entity column too (T04)."""
    keys = []
    for owner in _chain(m, n):
        # Copy the parent table in slot order before inserting local keys.
        keys = sql_property_order(keys) if keys else ["_ent", "_pk", "_opt"]
        entity = m["ents"][owner]
        attrs, rels = _sql_entity(m, owner)
        own = [r for r in rels if r[0] in entity["rels"]]
        keys.extend(_sql_keys([a for a in attrs if a in entity["attrs"]], own)[3:])
        for k, to_one, _, _ in own:
            dest = entity["rels"][k]["dest"]
            if to_one and any(e["parent"] == dest for e in m["ents"].values()):
                keys.append("_Z1_" + k.upper())
    return keys


def _sql_columns(m, n):
    return sql_property_order(_sql_column_keys(m, n))


def _sql_string_sequence(m, n):
    """The order the names are put into the dictionary whose iteration order gives the string table its `_` names: `_ent`, `_pk`, `_opt`, the attributes sorted, the
    relationships in properties order (a to-one relationship's `_Z<NAME>` first), then the order columns in the order of `_fok_order`."""
    attrs, rels = _sql_entity(m, n)
    seq = ["_ent", "_pk", "_opt"] + attrs
    for k, o, f, i in rels: seq += ["_Z" + k.upper(), k] if o else [k]
    return seq + ["_Z_FOK_" + k.upper() for k, o, f, i in _fok_order(attrs, rels)]


class _StaleBuffer:
    """The 4 KB stack buffer of `-[NSManagedObjectModel _optimizedEncoding:]` (CoreData `1881668f0` to `188166958`, 4.INIX-536). Table 2 copies each string into it with
    -getCharacters:, table 3 with -getBytes:maxLength:usedLength:encoding:options:range:remainingRange: (UTF-8) where maxLength is the string's length in UTF-16 units, not its
    byte count; it then stores a NUL at [length] and appends length + 1 bytes. A string with a character that does not fit is therefore converted only as far as it fits, and
    the rest of the appended bytes are what the buffer held before. Strings of 1024 units or more use malloc, whose content is not known: refused."""
    def __init__(s): s.b, s.known = bytearray(4096), 0     # `known`: bytes written so far; bytes beyond it are stack garbage

    def put(s, data):
        if len(data) >= 2048: raise Unsupported("omo: a string of 1024 or more UTF-16 units goes through malloc, its bytes are not known")
        s.b[:len(data)] = data; s.known = max(s.known, len(data))

    def utf8(s, t):
        n = len(_units(t))
        if n == 0: return b"\0"      # the placeholder at index 0: `cbz w20` skips the conversion, the buffer keeps its content (4.INIX-541)
        if n >= 0x400: raise Unsupported("omo: a string of 1024 or more UTF-16 units goes through malloc, its bytes are not known")
        if t.isascii(): prefix = t.encode()
        else:
            prefix, used = b"", 0
            for ch in t:
                e = ch.encode()
                if used + len(e) > n: break
                prefix += e; used += len(e)
        if len(prefix) < n and n > s.known: raise Unsupported(f"omo: the name {t!r} is converted only in part and the rest of its bytes would be stack garbage")
        s.b[:len(prefix)] = prefix; s.b[n] = 0; s.known = max(s.known, n + 1)
        return bytes(s.b[:n + 1])


def omo_bytes(m, hashes, archive_string, *, subentity_order=None):
    """The <version>.omo of a parsed model. `hashes`: entity name -> version hash; `archive_string(s)`: the NSKeyedArchiver data of the string s.
    subentity_order optionally supplies the CFSet iteration order of one
    particular momc run. It must be a permutation of each named subtree."""
    ents = sorted(m["ents"])
    if subentity_order is not None and set(subentity_order) - set(ents):
        raise Unsupported("unknown entity in subentity order")
    A2, A3, A4 = _Uniq(""), _Uniq(""), _Uniq(b"")
    maps, props, maps_of = [list(ents)], [], {}      # key lists of the known keys dictionaries; every property of every entity
    templates = dict_order(nsort(m["fetches"])) if m["fetches"] else []   # the fetch request templates in the order of their dictionary
    if templates:
        maps.append(nsort(templates))
        for t in templates: A3.add(t)
    config_names = dict_order(list(m["configs"]) + ["PF_DEFAULT_CONFIGURATION_NAME"])   # the configurations in the order of their dictionary
    for cn in config_names: A3.add(cn)
    version_data = archive_string(m["version_id"]); A4.add(version_data)
    n_index = n_elem = 0
    children = {n: sorted(c for c in ents if m["ents"][c]["parent"] == n) for n in ents}
    a1 = {}
    for n in ents:
        e = m["ents"][n]; order = _properties_of(m, n)
        A3.add(n); A4.add(hashes[n]); A3.add(e["class"]); A2.add(n)
        if e["info"]: A4.add(archive_dict(e["info"]))
        for name, els in _index_list(e):
            A3.add(name)
            for p, _ in els: A3.add(p)
            n_index += 1; n_elem += len(els)
        pm = len(maps); maps.append([k for _, k in order])
        sm = None
        if children[n]: sm = len(maps); maps.append(children[n])
        am = len(maps); maps.append([k for a, k in order if k in m["ents"][a]["attrs"]])
        rm = len(maps); maps.append([k for a, k in order if k in m["ents"][a]["rels"]])
        maps_of[n] = (pm, sm, am, rm)
        for owner, k in order:
            oe = m["ents"][owner]
            # An inherited property references its owner's row even when
            # the subclass sorts first. Write the proxy in the entity below.
            if owner != n: continue
            a1[(owner, k)] = len(props)
            if k in oe["rels"]:
                r = oe["rels"][k]
                ph = property_hash(k, r["optional"], False, r.get("modifier", ""), dest=r["dest"], inverse="" if (r["dest"], r["inverse"]) == (owner, k) else r["inverse"], max_count=r["max"], min_count=r["min"], ordered=r["ordered"])
                A3.add(k); A4.add(ph); props.append((owner, k, r, ph, None))
                continue
            a = oe["attrs"][k]
            ph = property_hash(k, a["optional"], a["transient"], attr_type=ATTR_CODE[a["type"]], external=a["external"], preserve=a["preserve"])
            A3.add(k); A4.add(ph); vc = _value_class(a)
            if vc: A3.add(vc)
            if a["transformer"]: A2.add(a["transformer"])
            if a["default"] is not None:
                if a["type"] == "Decimal":
                    A3.add(_decimal_string(a["default"]))
                elif a["type"] in ("String", "URI", "Transformable"): A2.add(a["default"])
                elif a["type"] == "Binary":
                    A4.add(_decode_binary_default(a["default"]))
                elif a["type"] == "UUID":
                    A4.add(_parse_uuid_default(a["default"]))
                elif a["type"] == "Date":
                    _parse_date_default(a["default"])
            if a.get("date_default") is not None:
                _parse_date_default(a["date_default"])
            # Attribute userInfo is encoded as NSUserInfo in .mom; the measured .omo attribute property record has no userInfo slot.
            pred = None
            if a["regex"]:
                pred = archive_regex(a["regex"]); A4.add(pred); A4.add(archive_number(REGEX))
            props.append((owner, k, a, ph, pred))
        # the strings of the SQL columns reach the table in the order of a dictionary that holds every column (attributes included); the order they are put in is
        # fitted to the 51 models of omo-lab-oracle (SQL_STRING_ORDER, 4.INIX-492): by kind of column, each kind sorted by name
        sk = _sql_column_keys(m, n)
        for k in dict_order(_sql_string_sequence(m, n)): A3.add(k)
        for k in sk: A3.add(k)
    requests = []
    for t in templates:
        ent, key, text = m["fetches"][t]; A4.add(archive_fetch_predicate(key, text)); requests.append((t, ent, archive_fetch_predicate(key, text)))
    o = _Out(); o.raw(OMO_MAGIC); o.raw(bytes(23 * 4)); o.raw(OMO_DEAD * 4)
    at = {}
    at["A2"] = len(o); o.u32(len(A2.items))
    buf = _StaleBuffer()
    for t in A2.items: o.u32(len(_units(t)) * 2); o.u32(0); u = t.encode("utf-16-le"); buf.put(u); o.raw(u)
    o.raw(OMO_DEAD * 2); at["A3"] = len(o); o.u32(len(A3.items))
    for t in A3.items: b = buf.utf8(t); o.u64(0); o.u32(0); o.u32(len(_units(t))); o.u64(0); o.raw(b)
    o.raw(OMO_DEAD * 2); at["A4"] = len(o); o.u32(len(A4.items))
    for d in A4.items: o.u64(0); o.u64(0); o.u32(len(d)); o.u32(0); o.raw(d)
    o.raw(OMO_DEAD * 2); at["maps"] = len(o); o.u32(len(maps))
    for keys in maps:
        rows = kkd_rows(keys)
        o.pad(8); o.raw(bytes(40)); o.u32(len(keys)); o.u32(len(rows) + 1); o.raw(bytes(8 * (len(rows) + 1)))
        for r in rows:
            o.pad(8); o.raw(struct.pack(">IIHHHH", *r[:6]) + b"".join(struct.pack(">H", x) for x in r[6]))
        for k in keys: o.u64(A3.get(k))
    o.raw(OMO_DEAD * 2); at["props"] = len(o)
    n_attr = sum(1 for p in props if p[1] in m["ents"][p[0]]["attrs"]); n_rel = len(props) - n_attr
    for v in (n_attr, 0, n_rel, 0, 0): o.u32(v)  # attributes, derived attributes, relationships, expressions, fetched properties
    for owner, k, a, ph, pred in props:
        e = m["ents"][owner]; start = len(o); o.pad(4); o.u32(0); size_at = len(o) - 4
        ref = [k2 for a2, k2 in _properties_of(m, owner)].index(k)
        if k in e["rels"]:
            o.u32(4); o.u32(4 * a["optional"] | 0x100 * a["ordered"]); o.u32(0); o.u32(A4.get(ph)); o.u32(ents.index(owner)); o.u32(A3.get(k))
            o.u32(0); o.u32(0); o.u32(0); o.u32(ref)
            o.u32(ents.index(a["dest"])); o.u32(1); o.u32(a1[(a["dest"], a["inverse"])]); o.u32(a["max"]); o.u32(a["min"]); o.u32(a["rule"])
            o.b[size_at:size_at + 4] = struct.pack(">I", len(o) - start)
            continue
        o.u32(2); o.u32(_property_flags(a)); o.u32(0); o.u32(A4.get(ph)); o.u32(ents.index(owner)); o.u32(A3.get(k))
        if pred:
            o.u32(1); o.shape([A4.get(pred)]); o.shape([A4.get(archive_number(REGEX))], flag=1)
        else: o.u32(0)
        if a["min"] is not None or a["max"] is not None:
            o.u32(1); o.u64(0); o.u64(_limit_bits(a, a["min"])); o.u64(_limit_bits(a, a["max"]))
        else: o.u32(0)
        o.u32(0); o.u32(ref)
        o.u32(A2.get(a["transformer"])); o.u32(ATTR_CODE[a["type"]]); o.u32(A3.get(_value_class(a)))
        _put_default(o, a, A2, A3, A4)
        o.u32(1 * (a["max"] is not None) | 2 * (a["min"] is not None) | 4 * a["external"] | 0x10 * a["preserve"] | 0x40 * a["cloud"])
        o.b[size_at:size_at + 4] = struct.pack(">I", len(o) - start)
    o.raw(OMO_DEAD * 2); at["ents"] = len(o); o.u32(len(ents))
    for ei, n in enumerate(ents):
        e = m["ents"][n]; pm, sm, am, rm = maps_of[n]
        order = _properties_of(m, n); names = [k for _, k in order]
        o.pad(4); o.raw(bytes.fromhex("daedfeeb")); size_at = len(o); o.u32(0)
        o.u32(0); o.u32(A4.get(hashes[n])); o.u32(A3.get(e["class"])); o.u32(A3.get(n))
        if e["parent"]: o.raw(b"\1"); o.u32(ents.index(e["parent"]))
        else: o.raw(b"\0")
        root = _chain(m, n)[0]
        o.u32(ents.index(root))
        if children[n]:
            o.raw(b"\1"); o.u32(sm); o.u32(len(children[n]))
            for c in children[n]: o.u64(ents.index(c))
        else: o.raw(b"\0")
        o.u32(pm)
        for k in names: o.u64(0)
        for i, (owner, k) in enumerate(order):
            if owner == n: o.u32(0); o.u32(a1[(owner, k)])
            else: o.u32(1); o.pad(8); o.raw(struct.pack(">II", a1[(owner, k)], i)); o.raw(bytes(28))  # a property of an ancestor is a proxy: its row follows
        o.pad(8)
        for r in _entity_ranges(m, n, order): o.raw(struct.pack(">QQ", *r))
        own_uniq = any(m["ents"][x]["uniq"] for x in _chain(m, n) + _descendants(m, n)); kids_uniq = own_uniq
        o.u32(0xC | 1 * e["abstract"] | 0x20 * any(a["spotlight"] for a in e["attrs"].values()) | 0x100 * any(a["external"] for a in e["attrs"].values())
              | 0x800 * own_uniq | 0x1000 * kids_uniq)
        for _ in range(8): o.u64(0)
        o.u64(A2.get(n)); o.u64(0)
        ix = _index_list(e)
        o.u64(len(ix))
        for name, els in ix:
            o.u64(A3.get(name)); o.u64(0); o.u64(len(els))
            for p, asc in els: o.u64(A3.get(p)); o.u64(0); o.u64(1 if asc else 0); o.u64(0)
        o.u64(len(e["uniq"]))
        for u in e["uniq"]: o.shape([A3.get(k) for k in u])
        o.u32(A4.get(archive_dict(e["info"])) if e["info"] else 0)
        flat = [ents.index(x) for x in _flattened(m, n, subentity_order)]
        o.u32(len(flat)); o.shape(flat); o.u32(ei); o.u32(am); o.u32(rm)
        o.pad(4); o.raw(bytes.fromhex("daedfeeb")); o.b[size_at:size_at + 4] = struct.pack(">I", len(o) - size_at)
    o.raw(OMO_DEAD * 2); at["fetch"] = len(o); o.u32(len(requests))
    for t, ent, pred in requests:
        o.pad(4); o.raw(bytes.fromhex("beefcafe")); size_at = len(o); o.u32(0)
        o.raw(bytes(24)); o.u32(1); o.u32(ents.index(ent)); o.u32(A4.get(pred)); o.raw(bytes(28)); o.u32(0x146)
        o.pad(4); o.raw(bytes.fromhex("beefcafe")); o.b[size_at:size_at + 4] = struct.pack(">I", len(o) - size_at)
    o.raw(OMO_DEAD * 2); at["tail"] = len(o)
    o.u32(7 | 8 * any(m["ents"][n]["uniq"] for n in ents)); o.u32(len(ents)); o.u32(len(templates))
    for i, t in enumerate(templates): o.u64(i)
    o.u32(len(config_names))
    for cn in config_names:
        o.u32(A3.get(cn)); o.shape([ents.index(x) for x in (m["configs"][cn] if cn in m["configs"] else ents)])   # the members in the order of the model file (N11 of omo-lab-oracle, 4.INIX-492)
    o.shape([A4.get(version_data)])
    for _ in ents: o.u64(0)
    for n in ents: o.shape([A3.get(k) for k in _sql_columns(m, n)])
    o.u64(0)
    head = (at["tail"], at["ents"], len(ents), at["props"], len(props), n_attr, 0, n_rel, 0, 0, at["maps"], len(maps), at["A4"], len(A4.items), at["A2"], len(A2.items),
            at["A3"], len(A3.items), at["fetch"], len(requests), len(templates), n_index, n_elem)
    o.b[64:64 + 92] = b"".join(struct.pack(">I", v) for v in head)
    return bytes(o.b)


# The flattened subentities of an entity are collected in a CFSet of entity objects, which hands them out in the order of their addresses; the order cannot be
# derived from the model. The hierarchies the oracle has (name -> parent, then the order for every entity that has descendants):
FLATTENED = {(("Base", None), ("Group", None), ("Leaf", "Base"), ("Twig", "Leaf")): {"Base": ["Base", "Leaf", "Twig"], "Leaf": ["Twig", "Leaf"]}}


if IS_XCODE_27:  # 4.INIX-519: Xcode 27.x's momc hands the same hierarchy out with Leaf before Twig under Leaf (Structure 2.omo; Base is unchanged)
    FLATTENED = {k: {**v, "Leaf": ["Leaf", "Twig"]} for k, v in FLATTENED.items()}


def _flattened(m, n, subentity_order=None):
    """The entity and its descendants in the order Core Data stores them."""
    d = _descendants(m, n)
    if subentity_order is not None and n in subentity_order:
        order = subentity_order[n]
        if not isinstance(order, (list, tuple)) or sorted(order) != sorted([n] + d):
            raise Unsupported(f"invalid subentity order for {n}")
        return order
    if not d: return [n]
    key = tuple(sorted((x, e["parent"]) for x, e in m["ents"].items()))
    if key not in FLATTENED or n not in FLATTENED[key]:
        raise Unsupported(f"omo: the order of the subentities of {n} depends on object addresses; only the hierarchy of the oracle is verified")
    return FLATTENED[key][n]


def _descendants(m, n):
    return [c for c, e in m["ents"].items() if e["parent"] == n] + [d for c, e in m["ents"].items() if e["parent"] == n for d in _descendants(m, c)]


def _entity_ranges(m, n, order):
    """`_propertyRanges`, 18 (location, length) pairs over the property order (a persistent attributes, t transient ones, then relationships: o1 to-one, m
    to-many, om ordered to-many): 0 all properties, 1 the attributes, 2 and 4 the relationships, 3 and 15 the persistent attributes, 5 the transient ones, 6 the
    to-one, 7 the unordered, 8 the ordered and 9 all to-many relationships, 16 the end of the persistent ones; 10 to 14 and 17 are empty at the end."""
    at = [m["ents"][o]["attrs"][k] for o, k in order if k in m["ents"][o]["attrs"]]
    a = sum(1 for x in at if not x["transient"]); t = len(at) - a
    rels = [m["ents"][o]["rels"][k] for o, k in order if k in m["ents"][o]["rels"]]
    o1 = sum(1 for r in rels if r["max"] == 1); om = sum(1 for r in rels if r["max"] != 1 and r["ordered"]); mm = len(rels) - o1 - om; n_ = len(order); b = a + t
    r = [(n_, 0)] * 18
    r[0] = (0, n_); r[1] = (0, b); r[2] = r[4] = (b, len(rels)); r[3] = r[15] = (0, a); r[5] = (a, t); r[6] = (b, o1); r[7] = (b + o1, mm)
    r[8] = (b + o1 + mm, om); r[9] = (b + o1, mm + om); r[16] = (a, 0)
    return r


def archive_dict(info):
    """NSKeyedArchiver data of an NSDictionary of strings (the user info of an entity): the keys in the order of the dictionary (dict_order of the sorted keys),
    then the values in the same order. shortcut: a value equal to a key (a shared string object in the archive) is not verified."""
    ks = dict_order(sorted(info)); n = len(ks)
    if set(ks) & set(info.values()): raise Unsupported("omo: user info with a value equal to a key")
    return _keyed([Sh("$null"), _kv(("NS.keys", tuple(UID(2 + i) for i in range(n))), ("NS.objects", tuple(UID(2 + n + i) for i in range(n))), ("$class", UID(2 + 2 * n))),
                   *[Str(k) for k in ks], *[Str(info[k]) for k in ks], _classes("NSDictionary", "NSObject")])


def archive_string(s):
    """NSKeyedArchiver data of a string, as the optimised model stores the version identifiers."""
    return bplist([(Str("$version"), 100000), (Str("$archiver"), "NSKeyedArchiver"), (Str("$top"), [(Str("root"), UID(1))]), (Str("$objects"), ("$null", s))])


# ---- graph comparison (independent of UID numbering and dictionary order) ----
def graph(data, mask_bytes=False, sort_lists=False):
    a = plistlib.loads(data); o = a["$objects"]

    def dec(u, stack):
        v = o[u.data] if isinstance(u, UID) else u
        if isinstance(u, UID) and isinstance(v, (bool, int, float)): return ("boxed", type(v).__name__, v)  # an NSNumber object, not a primitive stored inline
        if isinstance(v, bytes): return "<hash>" if mask_bytes else v.hex()
        if not isinstance(v, dict): return (type(v).__name__, v) if isinstance(v, (bool, int, float)) else v  # 1, 1.0 and True are different archive values
        if u.data in stack: return ("backref", len(stack) - stack.index(u.data))
        st, cn = stack + [u.data], o[v["$class"].data]["$classname"]
        if "NS.keys" in v: return (cn, tuple(sorted(((dec(k, st), dec(x, st)) for k, x in zip(v["NS.keys"], v["NS.objects"])), key=repr)))
        if "NS.objects" in v:
            items = [dec(x, st) for x in v["NS.objects"]]
            return (cn, tuple(sorted(items, key=repr) if "Set" in cn or sort_lists else items))
        return (cn, tuple(sorted(((k, dec(x, st)) for k, x in v.items() if k != "$class"), key=repr)))
    return dec(a["$top"]["root"], [])


def main(argv):
    try:
        if argv[1] == "compile":
            for p in compile_xcdatamodeld(argv[2], argv[3]): print("wrote", p)
        elif argv[1] == "mapc":
            with open(argv[3], "wb") as f: f.write(compile_mapping_model(os.path.join(argv[2], "xcmapping.xml")))
        elif argv[1] == "infer":
            with open(argv[4], "wb") as f: f.write(infer_mapping(argv[2], argv[3]))
        else:
            raise IndexError
    except (Unsupported, IndexError) as e:
        print(f"coredata: {e or __doc__}", file=sys.stderr); return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
