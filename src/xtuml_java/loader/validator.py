"""Validator skema & semantik model xtUML (JSON) sebelum dipetakan ke IR."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Set

from ..ir.model import (
    IDENT_RE,
    JAVA_KEYWORDS,
    RESERVED_CLASS_NAMES,
    RESERVED_GETTERS,
    RESERVED_OPERATIONS,
    Multiplicity,
    TypeRef,
    getter_name,
)


@dataclass
class ModelValidationError:
    path: str
    message: str
    severity: str = "error"  # "error" | "warning"


def _check_ident(name: Any, path: str, errors: List[ModelValidationError], label: str = "Nama") -> bool:
    if not isinstance(name, str) or not name.strip():
        errors.append(ModelValidationError(path, f"{label} wajib berupa string tidak kosong."))
        return False
    if not IDENT_RE.fullmatch(name):
        errors.append(ModelValidationError(path, f"{label} '{name}' harus berupa identifier valid (huruf/angka/underscore, tidak diawali angka)."))
        return False
    return True


def _check_java_class(name: Any, path: str, errors: List[ModelValidationError]) -> bool:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", name):
        errors.append(ModelValidationError(path, "Nama Java class harus berupa nama class yang valid (boleh fully qualified)."))
        return False
    return True


def validate_raw_model(data: Any) -> List[ModelValidationError]:
    """Memvalidasi dictionary JSON mentah dan mengembalikan daftar ModelValidationError."""
    errors: List[ModelValidationError] = []

    if not isinstance(data, dict):
        return [ModelValidationError("$", "Root JSON harus berupa objek (dictionary).")]

    # 1. Validasi package
    pkg = data.get("package")
    if not isinstance(pkg, str) or not pkg.strip():
        errors.append(ModelValidationError("package", "Field 'package' wajib diisi string."))
    else:
        parts = pkg.split(".")
        for p in parts:
            if not IDENT_RE.fullmatch(p) or p in JAVA_KEYWORDS:
                errors.append(ModelValidationError("package", f"Nama package '{pkg}' mengandung segmen tidak valid '{p}'."))
                break

    # 2. Validasi enums
    enums_raw = data.get("enums", [])
    declared_enums: Set[str] = set()
    if not isinstance(enums_raw, list):
        errors.append(ModelValidationError("enums", "Field 'enums' harus berupa list."))
        enums_raw = []

    for i, e in enumerate(enums_raw):
        epath = f"enums[{i}]"
        if not isinstance(e, dict):
            errors.append(ModelValidationError(epath, "Elemen enum harus berupa objek."))
            continue
        ename = e.get("name")
        if _check_ident(ename, f"{epath}.name", errors, "Nama enum"):
            if ename in RESERVED_CLASS_NAMES:
                errors.append(ModelValidationError(f"{epath}.name", f"Nama enum '{ename}' bentrok dengan kelas runtime/Java."))
            elif ename in declared_enums:
                errors.append(ModelValidationError(f"{epath}.name", f"Duplikat nama enum '{ename}'."))
            else:
                declared_enums.add(ename)

        vals = e.get("values")
        if not isinstance(vals, list) or len(vals) == 0:
            errors.append(ModelValidationError(f"{epath}.values", "Enum wajib memiliki minimal 1 nilai pada 'values'."))
        else:
            seen_vals: Set[str] = set()
            for j, v in enumerate(vals):
                vpath = f"{epath}.values[{j}]"
                if _check_ident(v, vpath, errors, "Nilai enum"):
                    if v in seen_vals:
                        errors.append(ModelValidationError(vpath, f"Duplikat nilai enum '{v}'."))
                    seen_vals.add(v)

    # 3. Kumpulkan identitas kelas terlebih dahulu untuk cross-reference
    classes_raw = data.get("classes", [])
    declared_classes: Set[str] = set()
    declared_keys: Set[str] = set()
    if not isinstance(classes_raw, list) or len(classes_raw) == 0:
        errors.append(ModelValidationError("classes", "Model wajib memiliki minimal 1 kelas pada 'classes'."))
        classes_raw = []

    for i, c in enumerate(classes_raw):
        cpath = f"classes[{i}]"
        if not isinstance(c, dict):
            errors.append(ModelValidationError(cpath, "Elemen class harus berupa objek."))
            continue
        cname = c.get("name")
        if _check_ident(cname, f"{cpath}.name", errors, "Nama class"):
            if cname in RESERVED_CLASS_NAMES or cname in declared_enums:
                errors.append(ModelValidationError(f"{cpath}.name", f"Nama class '{cname}' sudah dipakai atau termasuk reserved name."))
            elif cname in declared_classes:
                errors.append(ModelValidationError(f"{cpath}.name", f"Duplikat nama class '{cname}'."))
            else:
                declared_classes.add(cname)

        kl = c.get("key_letters")
        if kl is not None:
            if _check_ident(kl, f"{cpath}.key_letters", errors, "Key letters"):
                if kl in declared_keys:
                    errors.append(ModelValidationError(f"{cpath}.key_letters", f"Duplikat key_letters '{kl}'."))
                declared_keys.add(kl)

    valid_class_refs = declared_classes | declared_keys

    def _validate_typeref(raw_type: Any, tpath: str, allow_void: bool = False) -> None:
        if not isinstance(raw_type, str) or not raw_type.strip():
            errors.append(ModelValidationError(tpath, "Tipe wajib berupa string."))
            return
        try:
            tr = TypeRef.parse(raw_type)
        except ValueError as ex:
            errors.append(ModelValidationError(tpath, str(ex)))
            return
        if tr.kind == "void" and not allow_void:
            errors.append(ModelValidationError(tpath, "Tipe 'void' hanya diizinkan sebagai return_type operasi."))
        elif tr.kind == "enum" and tr.target not in declared_enums:
            errors.append(ModelValidationError(tpath, f"Referensi enum '{tr.target}' tidak ditemukan di 'enums'."))
        elif tr.kind in ("inst_ref", "inst_ref_set") and tr.target not in valid_class_refs:
            errors.append(ModelValidationError(tpath, f"Referensi class '{tr.target}' tidak ditemukan di 'classes'."))

    interfaces_raw = data.get("interfaces", [])
    declared_interfaces: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if not isinstance(interfaces_raw, list):
        errors.append(ModelValidationError("interfaces", "Field 'interfaces' harus berupa list."))
        interfaces_raw = []
    for i, interface in enumerate(interfaces_raw):
        ipath = f"interfaces[{i}]"
        if not isinstance(interface, dict):
            errors.append(ModelValidationError(ipath, "Interface harus berupa objek."))
            continue
        name = interface.get("name")
        if not _check_ident(name, f"{ipath}.name", errors, "Nama interface"):
            continue
        if name in declared_interfaces:
            errors.append(ModelValidationError(f"{ipath}.name", f"Duplikat interface '{name}'."))
            continue
        messages_raw = interface.get("messages", [])
        if not isinstance(messages_raw, list):
            errors.append(ModelValidationError(f"{ipath}.messages", "Field 'messages' harus berupa list."))
            messages_raw = []
        message_index: Dict[str, Dict[str, Any]] = {}
        for j, message in enumerate(messages_raw):
            mpath = f"{ipath}.messages[{j}]"
            if not isinstance(message, dict):
                errors.append(ModelValidationError(mpath, "Message harus berupa objek."))
                continue
            message_name = message.get("name")
            if not _check_ident(message_name, f"{mpath}.name", errors, "Nama message"):
                continue
            if message_name in message_index:
                errors.append(ModelValidationError(f"{mpath}.name", f"Duplikat message '{message_name}' pada interface '{name}'."))
                continue
            params_raw = message.get("params", [])
            if not isinstance(params_raw, list):
                errors.append(ModelValidationError(f"{mpath}.params", "Field 'params' harus berupa list."))
                params_raw = []
            seen_params: Set[str] = set()
            for k, param in enumerate(params_raw):
                ppath = f"{mpath}.params[{k}]"
                if not isinstance(param, dict):
                    errors.append(ModelValidationError(ppath, "Parameter message harus berupa objek."))
                    continue
                param_name = param.get("name")
                if _check_ident(param_name, f"{ppath}.name", errors, "Nama parameter"):
                    if param_name in seen_params:
                        errors.append(ModelValidationError(f"{ppath}.name", f"Duplikat parameter '{param_name}'."))
                    seen_params.add(param_name)
                _validate_typeref(param.get("type"), f"{ppath}.type", allow_void=False)
            message_index[message_name] = message
        declared_interfaces[name] = message_index

    external_entities_raw = data.get("external_entities", [])
    declared_external_entities: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if not isinstance(external_entities_raw, list):
        errors.append(ModelValidationError("external_entities", "Field 'external_entities' harus berupa list."))
        external_entities_raw = []
    for i, entity in enumerate(external_entities_raw):
        epath = f"external_entities[{i}]"
        if not isinstance(entity, dict):
            errors.append(ModelValidationError(epath, "External entity harus berupa objek."))
            continue
        name = entity.get("name")
        if not _check_ident(name, f"{epath}.name", errors, "Nama external entity"):
            continue
        if name in declared_external_entities:
            errors.append(ModelValidationError(f"{epath}.name", f"Duplikat external entity '{name}'."))
            continue
        _check_java_class(entity.get("java_class"), f"{epath}.java_class", errors)
        bridges_raw = entity.get("bridges", [])
        if not isinstance(bridges_raw, list):
            errors.append(ModelValidationError(f"{epath}.bridges", "Field 'bridges' harus berupa list."))
            bridges_raw = []
        bridge_index: Dict[str, Dict[str, Any]] = {}
        for j, bridge in enumerate(bridges_raw):
            bpath = f"{epath}.bridges[{j}]"
            if not isinstance(bridge, dict):
                errors.append(ModelValidationError(bpath, "Bridge harus berupa objek."))
                continue
            bridge_name = bridge.get("name")
            if not _check_ident(bridge_name, f"{bpath}.name", errors, "Nama bridge"):
                continue
            if bridge_name in bridge_index:
                errors.append(ModelValidationError(f"{bpath}.name", f"Duplikat bridge '{bridge_name}' pada '{name}'."))
                continue
            method_name = bridge.get("java_method", bridge_name)
            _check_ident(method_name, f"{bpath}.java_method", errors, "Nama Java method")
            _validate_typeref(bridge.get("return_type", "void"), f"{bpath}.return_type", allow_void=True)
            params = bridge.get("params", [])
            if not isinstance(params, list):
                errors.append(ModelValidationError(f"{bpath}.params", "Field 'params' harus berupa list."))
                params = []
            seen_params: Set[str] = set()
            for k, param in enumerate(params):
                ppath = f"{bpath}.params[{k}]"
                if not isinstance(param, dict):
                    errors.append(ModelValidationError(ppath, "Parameter bridge harus berupa objek."))
                    continue
                pname = param.get("name")
                if _check_ident(pname, f"{ppath}.name", errors, "Nama parameter"):
                    if pname in seen_params:
                        errors.append(ModelValidationError(f"{ppath}.name", f"Duplikat parameter '{pname}'."))
                    seen_params.add(pname)
                _validate_typeref(param.get("type"), f"{ppath}.type")
            bridge_index[bridge_name] = bridge
        declared_external_entities[name] = bridge_index

    transforms_raw = data.get("transforms", [])
    declared_transforms: Set[tuple[str, str]] = set()
    if not isinstance(transforms_raw, list):
        errors.append(ModelValidationError("transforms", "Field 'transforms' harus berupa list."))
        transforms_raw = []
    for i, transform in enumerate(transforms_raw):
        tpath = f"transforms[{i}]"
        if not isinstance(transform, dict):
            errors.append(ModelValidationError(tpath, "Transform harus berupa objek."))
            continue
        class_name = transform.get("class_name")
        if class_name not in declared_classes:
            errors.append(ModelValidationError(f"{tpath}.class_name", f"Kelas '{class_name}' tidak ditemukan."))
        name = transform.get("name")
        if not _check_ident(name, f"{tpath}.name", errors, "Nama transform"):
            continue
        key = (class_name if isinstance(class_name, str) else "", name)
        if key in declared_transforms:
            errors.append(ModelValidationError(tpath, f"Duplikat transform '{class_name}::{name}'."))
        declared_transforms.add(key)
        _check_java_class(transform.get("java_class"), f"{tpath}.java_class", errors)
        method_name = transform.get("java_method", name)
        _check_ident(method_name, f"{tpath}.java_method", errors, "Nama Java method")
        _validate_typeref(transform.get("return_type", "void"), f"{tpath}.return_type", allow_void=True)
        params = transform.get("params", [])
        if not isinstance(params, list):
            errors.append(ModelValidationError(f"{tpath}.params", "Field 'params' harus berupa list."))
            params = []
        seen_params: Set[str] = set()
        for j, param in enumerate(params):
            ppath = f"{tpath}.params[{j}]"
            if not isinstance(param, dict):
                errors.append(ModelValidationError(ppath, "Parameter transform harus berupa objek."))
                continue
            pname = param.get("name")
            if _check_ident(pname, f"{ppath}.name", errors, "Nama parameter"):
                if pname in seen_params:
                    errors.append(ModelValidationError(f"{ppath}.name", f"Duplikat parameter '{pname}'."))
                seen_params.add(pname)
            _validate_typeref(param.get("type"), f"{ppath}.type")

    # 4. Validasi detail tiap kelas (attributes, operations, state_machine)
    for i, c in enumerate(classes_raw):
        if not isinstance(c, dict):
            continue
        cpath = f"classes[{i}]"

        # Attributes
        attrs = c.get("attributes", [])
        if not isinstance(attrs, list):
            errors.append(ModelValidationError(f"{cpath}.attributes", "Field 'attributes' harus berupa list."))
            attrs = []
        seen_attrs: Set[str] = set()
        for j, a in enumerate(attrs):
            apath = f"{cpath}.attributes[{j}]"
            if not isinstance(a, dict):
                errors.append(ModelValidationError(apath, "Atribut harus berupa objek."))
                continue
            aname = a.get("name")
            if _check_ident(aname, f"{apath}.name", errors, "Nama atribut"):
                if aname in seen_attrs:
                    errors.append(ModelValidationError(f"{apath}.name", f"Duplikat atribut '{aname}'."))
                elif getter_name(aname) in RESERVED_GETTERS:
                    errors.append(ModelValidationError(f"{apath}.name", f"Getter '{getter_name(aname)}' bentrok dengan method bawaan."))
                seen_attrs.add(aname)
            _validate_typeref(a.get("type"), f"{apath}.type", allow_void=False)

        # Operations
        ops = c.get("operations", [])
        if not isinstance(ops, list):
            errors.append(ModelValidationError(f"{cpath}.operations", "Field 'operations' harus berupa list."))
            ops = []
        seen_ops: Set[str] = set()
        for j, op in enumerate(ops):
            opath = f"{cpath}.operations[{j}]"
            if not isinstance(op, dict):
                errors.append(ModelValidationError(opath, "Operasi harus berupa objek."))
                continue
            oname = op.get("name")
            if _check_ident(oname, f"{opath}.name", errors, "Nama operasi"):
                if oname in seen_ops:
                    errors.append(ModelValidationError(f"{opath}.name", f"Duplikat operasi '{oname}'."))
                elif oname in RESERVED_OPERATIONS:
                    errors.append(ModelValidationError(f"{opath}.name", f"Nama operasi '{oname}' bentrok dengan method bawaan."))
                seen_ops.add(oname)

            if "return_type" in op and op["return_type"] is not None:
                _validate_typeref(op["return_type"], f"{opath}.return_type", allow_void=True)

            params = op.get("params", [])
            if not isinstance(params, list):
                errors.append(ModelValidationError(f"{opath}.params", "Field 'params' harus berupa list."))
                params = []
            for k, p in enumerate(params):
                ppath = f"{opath}.params[{k}]"
                if not isinstance(p, dict):
                    errors.append(ModelValidationError(ppath, "Parameter harus berupa objek."))
                    continue
                _check_ident(p.get("name"), f"{ppath}.name", errors, "Nama parameter")
                _validate_typeref(p.get("type"), f"{ppath}.type", allow_void=False)

        ports_raw = c.get("ports", [])
        if not isinstance(ports_raw, list):
            errors.append(ModelValidationError(f"{cpath}.ports", "Field 'ports' harus berupa list."))
            ports_raw = []
        seen_ports: Set[str] = set()
        for j, port in enumerate(ports_raw):
            ppath = f"{cpath}.ports[{j}]"
            if not isinstance(port, dict):
                errors.append(ModelValidationError(ppath, "Port harus berupa objek."))
                continue
            port_name = port.get("name")
            if _check_ident(port_name, f"{ppath}.name", errors, "Nama port"):
                if port_name in seen_ports:
                    errors.append(ModelValidationError(f"{ppath}.name", f"Duplikat port '{port_name}'."))
                seen_ports.add(port_name)
            interface_name = port.get("interface")
            if not isinstance(interface_name, str) or interface_name not in declared_interfaces:
                errors.append(ModelValidationError(f"{ppath}.interface", f"Interface '{interface_name}' tidak ditemukan."))
            if port.get("direction") not in ("required", "provided"):
                errors.append(ModelValidationError(f"{ppath}.direction", "Direction harus 'required' atau 'provided'."))

        # State Machine
        sm = c.get("state_machine")
        if sm is not None:
            smpath = f"{cpath}.state_machine"
            if not isinstance(sm, dict):
                errors.append(ModelValidationError(smpath, "Field 'state_machine' harus berupa objek."))
                continue

            states_raw = sm.get("states", [])
            events_raw = sm.get("events", [])
            trans_raw = sm.get("transitions", [])
            if sm.get("scope", "instance") not in ("instance", "class", "assigner"):
                errors.append(ModelValidationError(f"{smpath}.scope", "Scope state machine harus 'instance', 'class', atau 'assigner'."))
            elif sm.get("scope", "instance") in ("class", "assigner") and c.get("is_abstract", False):
                errors.append(ModelValidationError(f"{smpath}.scope", "State machine class/assigner tidak dapat dimiliki class abstrak."))

            declared_states: Set[str] = set()
            if not isinstance(states_raw, list) or len(states_raw) == 0:
                errors.append(ModelValidationError(f"{smpath}.states", "State machine wajib memiliki minimal 1 state."))
            else:
                for j, st in enumerate(states_raw):
                    stpath = f"{smpath}.states[{j}]"
                    st_name = st.get("name") if isinstance(st, dict) else st
                    if _check_ident(st_name, f"{stpath}.name" if isinstance(st, dict) else stpath, errors, "Nama state"):
                        if st_name in declared_states:
                            errors.append(ModelValidationError(stpath, f"Duplikat state '{st_name}'."))
                        declared_states.add(st_name)

            initial = sm.get("initial")
            if not isinstance(initial, str) or initial not in declared_states:
                errors.append(ModelValidationError(f"{smpath}.initial", f"Initial state '{initial}' tidak ditemukan di daftar states."))

            declared_events: Set[str] = set()
            declared_event_labels: Set[str] = set()
            if not isinstance(events_raw, list):
                errors.append(ModelValidationError(f"{smpath}.events", "Field 'events' harus berupa list."))
            else:
                for j, ev in enumerate(events_raw):
                    evpath = f"{smpath}.events[{j}]"
                    ev_name = ev.get("name") if isinstance(ev, dict) else ev
                    if not isinstance(ev_name, str) or not ev_name.strip():
                        errors.append(ModelValidationError(f"{evpath}.name", "Nama event harus berupa string tidak kosong."))
                    else:
                        if ev_name in declared_events:
                            errors.append(ModelValidationError(evpath, f"Duplikat event '{ev_name}'."))
                        declared_events.add(ev_name)
                    if isinstance(ev, dict):
                        label = ev.get("label")
                        if label is not None and _check_ident(label, f"{evpath}.label", errors, "Event label"):
                            if label in declared_event_labels:
                                errors.append(ModelValidationError(f"{evpath}.label", f"Duplikat event label '{label}'."))
                            declared_event_labels.add(label)
                        for k, p in enumerate(ev.get("params", [])):
                            ppath = f"{evpath}.params[{k}]"
                            if isinstance(p, dict):
                                _check_ident(p.get("name"), f"{ppath}.name", errors, "Nama parameter event")
                                _validate_typeref(p.get("type"), f"{ppath}.type", allow_void=False)

            if not isinstance(trans_raw, list):
                errors.append(ModelValidationError(f"{smpath}.transitions", "Field 'transitions' harus berupa list."))
            else:
                for j, tr in enumerate(trans_raw):
                    trpath = f"{smpath}.transitions[{j}]"
                    if not isinstance(tr, dict):
                        errors.append(ModelValidationError(trpath, "Transisi harus berupa objek."))
                        continue
                    src = tr.get("source") or tr.get("from")
                    dst = tr.get("target") or tr.get("to")
                    evn = tr.get("event")
                    if src not in declared_states:
                        errors.append(ModelValidationError(f"{trpath}.source", f"Source state '{src}' tidak dikenal."))
                    if dst not in declared_states:
                        errors.append(ModelValidationError(f"{trpath}.target", f"Target state '{dst}' tidak dikenal."))
                    if evn not in declared_events and evn not in declared_event_labels:
                        errors.append(ModelValidationError(f"{trpath}.event", f"Event '{evn}' tidak dikenal di state machine ini."))

    # 5. Validasi relationships
    rels_raw = data.get("relationships", [])
    if not isinstance(rels_raw, list):
        errors.append(ModelValidationError("relationships", "Field 'relationships' harus berupa list."))
        rels_raw = []

    seen_rels: Set[str] = set()
    for i, r in enumerate(rels_raw):
        rpath = f"relationships[{i}]"
        if not isinstance(r, dict):
            errors.append(ModelValidationError(rpath, "Relasi harus berupa objek."))
            continue
        rid = r.get("rel_id") or r.get("id")
        if _check_ident(rid, f"{rpath}.rel_id", errors, "ID relasi"):
            if rid in seen_rels:
                errors.append(ModelValidationError(f"{rpath}.rel_id", f"Duplikat ID relasi '{rid}'."))
            seen_rels.add(rid)

        kind = r.get("kind")
        if kind not in ("binary", "associative", "generalization"):
            errors.append(ModelValidationError(f"{rpath}.kind", f"Jenis relasi '{kind}' harus 'binary', 'associative', atau 'generalization'."))
            continue

        if kind in ("binary", "associative"):
            ends = r.get("ends")
            if not isinstance(ends, list) or len(ends) != 2:
                errors.append(ModelValidationError(f"{rpath}.ends", f"Relasi '{kind}' wajib memiliki tepat 2 elemen pada 'ends'."))
            else:
                for j, end in enumerate(ends):
                    epath = f"{rpath}.ends[{j}]"
                    if not isinstance(end, dict):
                        errors.append(ModelValidationError(epath, "Ujung relasi harus berupa objek."))
                        continue
                    cname = end.get("class_name") or end.get("class")
                    if cname not in declared_classes:
                        errors.append(ModelValidationError(f"{epath}.class_name", f"Kelas '{cname}' tidak ditemukan."))
                    try:
                        Multiplicity.parse(end.get("multiplicity", ""))
                    except ValueError as ex:
                        errors.append(ModelValidationError(f"{epath}.multiplicity", str(ex)))

            if kind == "associative":
                ac = r.get("assoc_class")
                if not ac or ac not in declared_classes:
                    errors.append(ModelValidationError(f"{rpath}.assoc_class", f"Association class '{ac}' tidak ditemukan di 'classes'."))

        elif kind == "generalization":
            sup = r.get("supertype")
            subs = r.get("subtypes")
            if sup not in declared_classes:
                errors.append(ModelValidationError(f"{rpath}.supertype", f"Supertype '{sup}' tidak ditemukan di 'classes'."))
            if not isinstance(subs, list) or len(subs) == 0:
                errors.append(ModelValidationError(f"{rpath}.subtypes", "Generalization wajib memiliki minimal 1 subtype."))
            else:
                for j, s in enumerate(subs):
                    if s not in declared_classes:
                        errors.append(ModelValidationError(f"{rpath}.subtypes[{j}]", f"Subtype '{s}' tidak ditemukan di 'classes'."))
                    elif s == sup:
                        errors.append(ModelValidationError(f"{rpath}.subtypes[{j}]", "Subtype tidak boleh sama dengan supertype."))

    return errors
