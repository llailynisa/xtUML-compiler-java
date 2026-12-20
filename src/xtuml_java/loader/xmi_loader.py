"""Importer for the common UML 2.x XMI class-model subset."""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from .json_loader import LoadResult, load_from_text
from .validator import ModelValidationError

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def _xmi_type(element: ET.Element) -> str:
    value = next((v for k, v in element.attrib.items() if _local(k) == "type" and "xmi" in k.lower()), "")
    return value.rsplit(":", 1)[-1]


def _kind(element: ET.Element) -> str:
    return _xmi_type(element) or _local(element.tag)


def _id(element: ET.Element) -> str:
    return next((v for k, v in element.attrib.items() if _local(k) == "id" and "xmi" in k.lower()), element.get("id", ""))


def _ref(value: str) -> str:
    return value.rsplit("#", 1)[-1]


def _children(element: ET.Element, name: str) -> List[ET.Element]:
    return [child for child in list(element) if _local(child.tag) == name]


def _value(element: ET.Element, name: str, default: str = "") -> str:
    child = next(iter(_children(element, name)), None)
    return child.get("value", default) if child is not None else default


def _safe_package(name: str) -> str:
    parts = [re.sub(r"[^A-Za-z0-9_]", "_", part).strip("_") for part in name.split(".")]
    parts = [part or "model" for part in parts]
    if parts[0][0].isdigit():
        parts[0] = "m_" + parts[0]
    return ".".join(part.lower() for part in parts)


def _multiplicity(property_element: ET.Element) -> str:
    lower = _value(property_element, "lowerValue", "1") or "1"
    upper = _value(property_element, "upperValue", "1") or "1"
    upper = "*" if upper in ("-1", "*") else upper
    return lower if lower == upper else f"{lower}..{upper}"


def _property_type(property_element: ET.Element, types: Dict[str, str], enums: set[str]) -> str:
    raw = _ref(property_element.get("type", ""))
    type_name = types.get(raw, raw.rsplit("#", 1)[-1].rsplit("/", 1)[-1])
    primitive = {
        "String": "string", "string": "string",
        "Integer": "integer", "int": "integer", "integer": "integer",
        "Boolean": "boolean", "bool": "boolean", "boolean": "boolean",
        "Real": "real", "Double": "real", "Float": "real", "real": "real",
        "Date": "date", "LocalDate": "date", "date": "date",
        "DateTime": "timestamp", "Instant": "timestamp", "timestamp": "timestamp",
    }.get(type_name)
    if primitive:
        return primitive
    if type_name in enums:
        return f"enum:{type_name}"
    if type_name:
        return f"inst_ref:{type_name}"
    return "string"


def _parameters(operation: ET.Element, types: Dict[str, str], enums: set[str]) -> tuple[list[dict], Optional[str]]:
    params: List[dict] = []
    return_type: Optional[str] = None
    for param in _children(operation, "ownedParameter"):
        direction = param.get("direction", "in")
        if direction == "return":
            return_type = _property_type(param, types, enums)
        elif direction in ("in", "inout"):
            params.append({
                "name": param.get("name") or f"arg{len(params) + 1}",
                "type": _property_type(param, types, enums),
            })
    return params, return_type


def _default_return(type_name: str, enums_by_name: Dict[str, List[str]]) -> Optional[str]:
    if type_name == "void":
        return None
    if type_name == "boolean":
        return "false"
    if type_name == "integer":
        return "0"
    if type_name == "real":
        return "0.0"
    if type_name == "string":
        return '""'
    if type_name.startswith("enum:"):
        enum_name = type_name.split(":", 1)[1]
        literals = enums_by_name.get(enum_name, [])
        return f"{enum_name}::{literals[0]}" if literals else "null"
    return "null"


def load_from_xmi_text(text: str) -> LoadResult:
    """Parse UML 2.x XMI into the project's validated JSON/IR model."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as ex:
        return LoadResult(errors=[ModelValidationError("XMI", f"XML tidak valid: {ex}")])

    elements = list(root.iter())
    model_element = next((e for e in elements if _xmi_type(e) == "Model" or _local(e.tag) == "Model"), None)
    if model_element is None:
        return LoadResult(errors=[ModelValidationError("XMI", "Elemen UML Model tidak ditemukan pada dokumen." )])

    model_name = model_element.get("name") or "XmiModel"
    warnings: List[ModelValidationError] = []
    recognized = {"PrimitiveType", "DataType", "Enumeration", "Class", "Association", "AssociationClass"}
    typed_elements = [e for e in elements if _kind(e) in recognized]
    id_to_name = {
        _id(e): e.get("name", "")
        for e in typed_elements
        if _id(e) and e.get("name")
    }
    types = dict(id_to_name)

    class_elements = [e for e in typed_elements if _kind(e) in ("Class", "AssociationClass")]
    enum_elements = [e for e in typed_elements if _kind(e) == "Enumeration"]
    enum_names = {e.get("name", "") for e in enum_elements}
    enums = [
        {"name": e.get("name", ""), "values": [lit.get("name", "") for lit in _children(e, "ownedLiteral")]}
        for e in enum_elements
    ]
    enums_by_name = {enum["name"]: enum["values"] for enum in enums}

    id_to_class = {
        _id(e): e.get("name", "")
        for e in class_elements
    }
    classes: List[dict] = []
    property_by_id: Dict[str, ET.Element] = {}
    for cls in class_elements:
        attributes: List[dict] = []
        operations: List[dict] = []
        class_is_abstract = cls.get("isAbstract", "false").lower() == "true"
        for prop in _children(cls, "ownedAttribute"):
            prop_id = _id(prop)
            if prop_id:
                property_by_id[prop_id] = prop
            # Association member ends are parsed as relationship ends below.
            if prop.get("association"):
                continue
            attributes.append({
                "name": prop.get("name", ""),
                "type": _property_type(prop, types, enum_names),
            })
        for operation in _children(cls, "ownedOperation"):
            params, return_type = _parameters(operation, types, enum_names)
            is_abstract = operation.get("isAbstract", "false").lower() == "true"
            class_is_abstract = class_is_abstract or is_abstract
            body: List[str] = []
            if not is_abstract:
                body.append("// TODO: implement imported UML operation body.")
                fallback = _default_return(return_type or "void", enums_by_name)
                if fallback is not None:
                    body.append(f"return {fallback};")
                warnings.append(ModelValidationError(
                    f"XMI.operation.{cls.get('name', '')}.{operation.get('name', '')}",
                    "Signature operasi diimpor; body belum tersedia sehingga implementasi Java memakai stub.",
                    severity="warning",
                ))
            operations.append({
                "name": operation.get("name", ""),
                "params": params,
                "return_type": return_type or "void",
                "is_abstract": is_abstract,
                "body": body,
            })
        classes.append({
            "name": cls.get("name", ""),
            "key_letters": re.sub(r"[^A-Za-z0-9_]", "", "".join(re.findall(r"[A-Z]", cls.get("name", "")))) or cls.get("name", "")[:3].upper(),
            "is_abstract": class_is_abstract,
            "attributes": attributes,
            "operations": operations,
        })

    relationships: List[dict] = []
    rel_no = 0
    for association in [e for e in typed_elements if _kind(e) in ("Association", "AssociationClass")]:
        member_ids = [_ref(value) for value in (association.get("memberEnd") or "").split()]
        ends = [property_by_id[mid] for mid in member_ids if mid in property_by_id]
        if not ends:
            ends = _children(association, "ownedEnd")
        if len(ends) != 2:
            warnings.append(ModelValidationError("XMI.association", f"Association '{association.get('name', '')}' dilewati karena tidak memiliki tepat dua member end."))
            continue
        rel_ends = []
        valid = True
        for end in ends:
            type_id = _ref(end.get("type", ""))
            class_name = id_to_class.get(type_id, types.get(type_id, ""))
            if not class_name:
                valid = False
                break
            rel_ends.append({
                "class_name": class_name,
                "multiplicity": _multiplicity(end),
                "phrase": end.get("name", ""),
            })
        if not valid:
            warnings.append(ModelValidationError("XMI.association", f"Association '{association.get('name', '')}' dilewati karena tipe end bukan class yang dikenal."))
            continue
        rel_no += 1
        is_assoc_class = _kind(association) == "AssociationClass"
        relation = {"rel_id": f"R{rel_no}", "kind": "associative" if is_assoc_class else "binary", "ends": rel_ends}
        if is_assoc_class:
            relation["assoc_class"] = association.get("name", "")
        relationships.append(relation)

    generalizations: Dict[str, List[str]] = {}
    for cls in class_elements:
        subtype = cls.get("name", "")
        for generalization in _children(cls, "generalization"):
            supertype = id_to_class.get(_ref(generalization.get("general", "")))
            if supertype:
                generalizations.setdefault(supertype, []).append(subtype)
    for supertype, subtypes in generalizations.items():
        rel_no += 1
        relationships.append({"rel_id": f"R{rel_no}", "kind": "generalization", "supertype": supertype, "subtypes": subtypes})

    if not classes:
        return LoadResult(errors=[ModelValidationError("XMI", "Tidak ada UML Class yang dapat diimpor.")])

    # This importer handles structural class models. State machines and activities
    # need profile-specific parsing, so report them rather than silently dropping them.
    if any(_kind(e) == "StateMachine" for e in elements):
        warnings.append(ModelValidationError("XMI.stateMachine", "State machine pada XMI belum dipetakan; impor saat ini mencakup struktur class." , severity="warning"))
    if any(_kind(e) in ("OpaqueBehavior", "Activity") for e in elements):
        warnings.append(ModelValidationError("XMI.behavior", "Action/body dari XMI belum dipetakan ke OAL." , severity="warning"))

    data: Dict[str, Any] = {
        "package": _safe_package(model_name),
        "enums": enums,
        "classes": classes,
        "relationships": relationships,
    }
    loaded = load_from_text(json.dumps(data))
    if not loaded.ok:
        return loaded
    loaded.errors.extend(warnings)
    return loaded
