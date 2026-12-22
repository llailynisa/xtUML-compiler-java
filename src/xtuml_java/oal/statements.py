"""Penerjemah statement OAL -> blok statement Java."""
from __future__ import annotations

import json
import re
from typing import List, Optional, Tuple

from ..ir.model import (
    BOOLEAN,
    VOID,
    Model,
    TypeRef,
    XtClass,
    safe_ident,
    setter_name,
)
from .expressions import (
    OalContext,
    _ordered_arguments,
    _split_args,
    is_assignable,
    translate_expr,
)


def _parse_chain(chain_str: str, ctx: OalContext) -> Tuple[str, TypeRef, List[Tuple[str, XtClass, Optional[str]]]]:
    """Mem-parse rantai navigasi seperti 'veh->R4[ParkingSession]' atau 'self->LINE[R3]'."""
    parts = [p.strip() for p in chain_str.split("->")]
    if len(parts) < 2:
        raise ValueError(f"Rantai relasi tidak valid: {chain_str}")

    root_expr, root_type = translate_expr(parts[0], ctx)
    cur_type = root_type
    hops: List[Tuple[str, XtClass, Optional[str]]] = []

    for seg in parts[1:]:
        m = re.fullmatch(
            r"([A-Za-z_][A-Za-z0-9_]*)(?:\s*\.\s*'([^']+)')?(?:\[([^\]]+)\])?",
            seg,
        )
        if not m:
            raise ValueError(f"Segmen relasi tidak valid: {seg}")
        head_tok, phrase_tok, bracket_tok = m.groups()

        # Support standard KEY[R#.'phrase'] and legacy R#[KEY] navigation forms.
        rel = ctx.model.get_relationship(head_tok)
        qualifier: Optional[str] = bracket_tok
        phrase: Optional[str] = phrase_tok
        if rel is None and bracket_tok:
            m_rel_spec = re.fullmatch(
                r"([A-Za-z_][A-Za-z0-9_]*)(?:\s*\.\s*'([^']+)')?",
                bracket_tok.strip(),
            )
            rel_alt = ctx.model.get_relationship(m_rel_spec.group(1)) if m_rel_spec else None
            if rel_alt is not None:
                rel = rel_alt
                qualifier = head_tok
                phrase = phrase or (m_rel_spec.group(2) if m_rel_spec else None)

        if rel is None:
            raise ValueError(f"Relasi '{head_tok}' tidak ditemukan.")
        if rel is not None and phrase_tok and ctx.model.get_relationship(head_tok) is None:
            raise ValueError(f"Relationship phrase pada '{seg}' harus mengikuti ID relasi.")
        rel_id = rel.rel_id

        cur_cls = ctx.model.class_of_ref(cur_type)
        target_cls: Optional[XtClass] = None

        if rel.kind == "generalization":
            if qualifier:
                target_cls = ctx.model.resolve_class(qualifier.strip())
            if target_cls is None:
                raise ValueError(f"Generalisasi '{rel_id}' memerlukan nama kelas target di dalam [...].")
        else:
            if qualifier:
                q = qualifier.strip().strip("'\"")
                by_cls = ctx.model.resolve_class(q)
                if by_cls is not None and by_cls.name in ctx.model.relationship_classes(rel):
                    target_cls = by_cls
                else:
                    phrase = phrase or q

            if target_cls is None:
                if cur_cls and rel.assoc_class == cur_cls.name:
                    for end in rel.ends:
                        if phrase is None or end.phrase == phrase:
                            target_cls = ctx.model.get_class(end.class_name)
                            break
                elif cur_cls:
                    for idx, end in enumerate(rel.ends):
                        end_cls = ctx.model.get_class(end.class_name)
                        if end_cls and (end_cls.name == cur_cls.name or ctx.model.is_subtype_of(cur_cls, end_cls)):
                            if phrase is None or end.phrase == phrase:
                                other_end = rel.ends[1 - idx]
                                target_cls = ctx.model.get_class(other_end.class_name)
                                break
            if target_cls is None:
                raise ValueError(f"Tidak dapat menentukan kelas target pada navigasi '{seg}'.")

        hops.append((rel_id, target_cls, phrase))
        cur_type = TypeRef("inst_ref", target_cls.name)

    return root_expr, root_type, hops


def _parse_relationship_spec(spec: str) -> Tuple[str, Optional[str]]:
    match = re.fullmatch(
        r"([A-Za-z_][A-Za-z0-9_]*)(?:\s*\.\s*'([^']+)')?",
        spec.strip(),
    )
    if not match:
        raise ValueError(f"Relationship specification tidak valid: {spec}")
    return match.group(1), match.group(2)


def _emit_navigation(
    cardinality: str,
    var_name: str,
    chain_str: str,
    where_raw: Optional[str],
    ctx: OalContext,
) -> str:
    root_expr, root_type, hops = _parse_chain(chain_str, ctx)
    is_many = cardinality == "many"
    is_one = cardinality == "one"
    is_collection = root_type.kind == "inst_ref_set"

    cur_expr = root_expr
    final_cls = hops[-1][1]

    for idx, (rel_id, target_cls, phrase) in enumerate(hops):
        is_last = idx == len(hops) - 1
        phrase_lit = f'"{phrase}"' if phrase else "null"
        if not is_collection and is_last and not is_many and not where_raw and not is_one:
            cur_expr = f'Relationships.navigateOne({cur_expr}, "{rel_id}", {target_cls.name}.class, {phrase_lit})'
        elif not is_collection and is_last and is_one and not where_raw:
            cur_expr = f'Ops.one(Relationships.navigate({cur_expr}, "{rel_id}", {target_cls.name}.class, {phrase_lit}))'
        elif is_collection:
            cur_expr = f'Relationships.navigateAll({cur_expr}, "{rel_id}", {target_cls.name}.class, {phrase_lit})'
            is_collection = True
        else:
            cur_expr = f'Relationships.navigate({cur_expr}, "{rel_id}", {target_cls.name}.class, {phrase_lit})'
            is_collection = True

    if where_raw:
        sub_ctx = ctx.copy()
        sub_ctx.selected_type = TypeRef("inst_ref", final_cls.name)
        cond_j, cond_type = translate_expr(where_raw, sub_ctx)
        if cond_type != BOOLEAN:
            raise ValueError("Kondisi where harus bertipe boolean.")
        stream = f"{cur_expr}.stream().filter(selected -> {cond_j})"
        if is_many or is_one:
            cur_expr = f"Ops.one({stream}.collect(java.util.stream.Collectors.toList()))" if is_one else f"{stream}.collect(java.util.stream.Collectors.toList())"
        else:
            cur_expr = f"{stream}.findFirst().orElse(null)"
    elif is_collection and is_one:
        cur_expr = f"Ops.one({cur_expr})"
    elif is_collection and not is_many:
        cur_expr = f"Ops.first({cur_expr})"

    jvar = safe_ident(var_name)
    res_type = TypeRef("inst_ref_set" if is_many else "inst_ref", final_cls.name)

    if var_name in ctx.vars:
        return f"{jvar} = {cur_expr};"
    ctx.vars[var_name] = res_type
    jtype = ctx.model.java_type(res_type)
    return f"{jtype} {jvar} = {cur_expr};"


def _build_event_expr(cls_ref: str, ev_name: str, args_raw: str, ctx: OalContext) -> str:
    event_ref = ev_name.strip().strip("'\"")
    event_declaration = ctx.model.find_event(cls_ref, event_ref)
    if event_declaration is None:
        raise ValueError(f"Event '{cls_ref}:{ev_name}' tidak ditemukan.")
    _, event_def = event_declaration
    raw_parts = _ordered_arguments(
        _split_args(args_raw),
        [param.name for param in event_def.params],
    )
    if not event_def.params:
        return f"new Event({json.dumps(event_def.name)})"
    kv_items: List[str] = []
    for param, raw_value in zip(event_def.params, raw_parts):
        vj, value_type = translate_expr(raw_value, ctx)
        if not is_assignable(ctx.model, param.type, value_type):
            raise ValueError(f"Tipe argumen untuk event '{param.name}' tidak cocok.")
        kv_items.append(f"{json.dumps(param.name)}, {vj}")
    return f"Event.of({json.dumps(event_def.name)}, {', '.join(kv_items)})"


def translate_single_statement(stmt: str, ctx: OalContext) -> str:
    """Menerjemahkan satu statement OAL (tanpa blok if/for) ke satu baris statement Java."""
    s = stmt.strip()
    if s.endswith(";"):
        s = s[:-1].strip()

    # 1a. create event instance <ev_var> of <ClassOrKey>:<Event>[(p1: v1, ...)]
    m_create_ev = re.fullmatch(
        r"create\s+event\s+instance\s+([A-Za-z_][A-Za-z0-9_]*)\s+of\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*((?:'[^']+'|\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_]*))(?:\s*\((.*)\))?(?:\s+to\s+([A-Za-z_][A-Za-z0-9_]*))?",
        s, re.IGNORECASE,
    )
    if m_create_ev:
        vname, cls_ref, ev_name, args_raw, target_var = m_create_ev.groups()
        ev_expr = _build_event_expr(cls_ref, ev_name, args_raw or "", ctx)
        jvar = safe_ident(vname)
        event_declaration = ctx.model.find_event(cls_ref, ev_name.strip().strip("'\""))
        if event_declaration is None:
            raise ValueError(f"Event '{cls_ref}:{ev_name}' tidak ditemukan.")
        tref = TypeRef("event_ref", f"{event_declaration[0].name}:{event_declaration[1].name}")
        if vname in ctx.vars:
            if target_var:
                translate_expr(target_var, ctx)
                ctx.event_targets[vname] = target_var
            return f"{jvar} = {ev_expr};"
        ctx.vars[vname] = tref
        if target_var:
            translate_expr(target_var, ctx)
            ctx.event_targets[vname] = target_var
        return f"Event {jvar} = {ev_expr};"

    # 1b. create object instance <var> of <KEY_LETTERS_OR_CLASS>
    m_create = re.fullmatch(r"create\s+object\s+instance\s+([A-Za-z_][A-Za-z0-9_]*)\s+of\s+([A-Za-z_][A-Za-z0-9_]*)", s, re.IGNORECASE)
    if m_create:
        vname, cls_ref = m_create.groups()
        target_cls = ctx.model.resolve_class(cls_ref)
        if target_cls is None:
            raise ValueError(f"Kelas '{cls_ref}' tidak ditemukan.")
        if target_cls.is_abstract:
            raise ValueError(f"Tidak dapat membuat instance dari kelas abstrak '{target_cls.name}'.")
        jvar = safe_ident(vname)
        tref = TypeRef("inst_ref", target_cls.name)
        if vname in ctx.vars:
            return f"{jvar} = new {target_cls.name}();"
        ctx.vars[vname] = tref
        return f"{target_cls.name} {jvar} = new {target_cls.name}();"

    # 2. delete object instance <var>
    m_del = re.fullmatch(r"delete\s+object\s+instance\s+([A-Za-z_][A-Za-z0-9_]*)", s, re.IGNORECASE)
    if m_del:
        vname = m_del.group(1)
        vj, _ = translate_expr(vname, ctx)
        return f"Store.delete({vj});"

    # 3. relate <x> to <y> across <R#> [using <assoc>]
    m_rel = re.fullmatch(
        r"relate\s+([A-Za-z_][A-Za-z0-9_]*)\s+to\s+([A-Za-z_][A-Za-z0-9_]*)\s+across\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*'[^']+')?)(?:\s+using\s+([A-Za-z_][A-Za-z0-9_]*))?",
        s, re.IGNORECASE,
    )
    if m_rel:
        x_var, y_var, rel_spec, assoc_var = m_rel.groups()
        rel_id, phrase = _parse_relationship_spec(rel_spec)
        if ctx.model.get_relationship(rel_id) is None:
            raise ValueError(f"Relasi '{rel_id}' tidak ditemukan.")
        if phrase and phrase not in {
            end.phrase for end in ctx.model.get_relationship(rel_id).ends
        }:
            raise ValueError(f"Relationship phrase '{phrase}' tidak dikenal pada '{rel_id}'.")
        xj, _ = translate_expr(x_var, ctx)
        yj, _ = translate_expr(y_var, ctx)
        if assoc_var:
            aj, _ = translate_expr(assoc_var, ctx)
            if phrase:
                return f"Relationships.relate({json.dumps(rel_id)}, {xj}, {yj}, {json.dumps(phrase)}, {aj});"
            return f"Relationships.relate({json.dumps(rel_id)}, {xj}, {yj}, {aj});"
        if phrase:
            return f"Relationships.relate({json.dumps(rel_id)}, {xj}, {yj}, {json.dumps(phrase)});"
        return f"Relationships.relate({json.dumps(rel_id)}, {xj}, {yj});"

    # 4. unrelate <x> from <y> across <R#> [using <assoc>]
    m_unrel = re.fullmatch(
        r"unrelate\s+([A-Za-z_][A-Za-z0-9_]*)\s+from\s+([A-Za-z_][A-Za-z0-9_]*)\s+across\s+([A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*'[^']+')?)(?:\s+using\s+([A-Za-z_][A-Za-z0-9_]*))?",
        s, re.IGNORECASE,
    )
    if m_unrel:
        x_var, y_var, rel_spec, assoc_var = m_unrel.groups()
        rel_id, phrase = _parse_relationship_spec(rel_spec)
        if ctx.model.get_relationship(rel_id) is None:
            raise ValueError(f"Relasi '{rel_id}' tidak ditemukan.")
        if phrase and phrase not in {
            end.phrase for end in ctx.model.get_relationship(rel_id).ends
        }:
            raise ValueError(f"Relationship phrase '{phrase}' tidak dikenal pada '{rel_id}'.")
        xj, _ = translate_expr(x_var, ctx)
        yj, _ = translate_expr(y_var, ctx)
        if assoc_var:
            aj, _ = translate_expr(assoc_var, ctx)
            if phrase:
                return f"Relationships.unrelate({json.dumps(rel_id)}, {xj}, {yj}, {json.dumps(phrase)}, {aj});"
            return f"Relationships.unrelate({json.dumps(rel_id)}, {xj}, {yj}, {aj});"
        if phrase:
            return f"Relationships.unrelate({json.dumps(rel_id)}, {xj}, {yj}, {json.dumps(phrase)});"
        return f"Relationships.unrelate({json.dumps(rel_id)}, {xj}, {yj});"

    # 5. select any|many <var> from instances of <CLS> [where (<cond>)]
    m_sel_inst = re.fullmatch(
        r"select\s+(one|any|many)\s+([A-Za-z_][A-Za-z0-9_]*)\s+from\s+instances\s+of\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+where\s+(.+))?",
        s, re.IGNORECASE,
    )
    if m_sel_inst:
        card, vname, cls_ref, where_raw = m_sel_inst.groups()
        card = card.lower()
        target_cls = ctx.model.resolve_class(cls_ref)
        if target_cls is None:
            raise ValueError(f"Kelas '{cls_ref}' tidak ditemukan.")
        if where_raw:
            sub_ctx = ctx.copy()
            sub_ctx.selected_type = TypeRef("inst_ref", target_cls.name)
            cond_j, cond_type = translate_expr(where_raw, sub_ctx)
            if cond_type != BOOLEAN:
                raise ValueError("Kondisi where harus bertipe boolean.")
            pred = f"selected -> {cond_j}"
        else:
            pred = "null"
        fn = "Store.selectMany" if card == "many" else ("Store.selectOne" if card == "one" else "Store.selectAny")
        res_type = TypeRef("inst_ref_set" if card == "many" else "inst_ref", target_cls.name)
        jvar = safe_ident(vname)
        call = f"{fn}({target_cls.name}.class, {pred})"
        if vname in ctx.vars:
            return f"{jvar} = {call};"
        ctx.vars[vname] = res_type
        return f"{ctx.model.java_type(res_type)} {jvar} = {call};"

    # 6. select one|any|many <var> related by <chain> [where (<cond>)]
    m_sel_rel = re.fullmatch(
        r"select\s+(one|any|many)\s+([A-Za-z_][A-Za-z0-9_]*)\s+related\s+by\s+(.+?)(?:\s+where\s+(.+))?",
        s, re.IGNORECASE,
    )
    if m_sel_rel:
        card, vname, chain_str, where_raw = m_sel_rel.groups()
        card = card.lower()
        return _emit_navigation(card, vname, chain_str.strip(), where_raw, ctx)

    # 7a. generate <ClassOrKey>:<Event>[(p1: v1, ...)] to <target> [for <delay>]
    m_gen = re.fullmatch(
        r"generate\s+([A-Za-z_][A-Za-z0-9_]*)\s*:\s*((?:'[^']+'|\"[^\"]+\"|[A-Za-z_][A-Za-z0-9_]*))(?:\s*\((.*)\))?\s+to\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(class|assigner|creator))?(?:\s+for\s+(.+))?",
        s, re.IGNORECASE,
    )
    if m_gen:
        cls_ref, ev_name, args_raw, target_var, target_kind, delay_raw = m_gen.groups()
        ev_expr = _build_event_expr(cls_ref, ev_name, args_raw or "", ctx)
        if target_kind:
            target_cls = ctx.model.resolve_class(target_var)
            if target_cls is None:
                raise ValueError(f"Kelas tujuan event '{target_var}' tidak ditemukan.")
            event_declaration = ctx.model.find_event(cls_ref, ev_name.strip().strip("'\""))
            if event_declaration is None or event_declaration[0].name != target_cls.name:
                raise ValueError("Tujuan khusus event harus sesuai dengan kelas deklarasi event.")
            if target_kind.lower() in ("class", "assigner"):
                if target_cls.state_machine is None or target_cls.state_machine.scope not in ("class", "assigner"):
                    raise ValueError(f"Kelas '{target_cls.name}' tidak memiliki state machine class/assigner.")
                target_j = f"{target_cls.name}.CLASS_STATE"
            else:
                if target_cls.is_abstract:
                    raise ValueError(f"Creation event tidak dapat membuat kelas abstrak '{target_cls.name}'.")
                if target_cls.state_machine is None or target_cls.state_machine.scope != "instance":
                    raise ValueError(f"Creation event memerlukan state machine instance pada '{target_cls.name}'.")
                target_j = f"new {target_cls.name}()"
        else:
            target_j, _ = translate_expr(target_var, ctx)
        if delay_raw:
            delay_j, delay_t = translate_expr(delay_raw, ctx)
            if delay_t.kind not in ("integer", "real"):
                raise ValueError("Durasi 'for' pada generate harus bertipe numerik.")
            return f"Runtime.generateDelayed({target_j}, {ev_expr}, {delay_j});"
        return f"Runtime.generate({target_j}, {ev_expr});"

    # 7b. generate <event_var> to <target> [for <delay>]
    m_gen_var_without_target = re.fullmatch(
        r"generate\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+for\s+(.+))?",
        s, re.IGNORECASE,
    )
    if m_gen_var_without_target:
        ev_var, delay_raw = m_gen_var_without_target.groups()
        ev_j, ev_t = translate_expr(ev_var, ctx)
        if ev_t.kind != "event_ref":
            raise ValueError(f"Variabel '{ev_var}' bukan referensi event (event_ref).")
        target_var = ctx.event_targets.get(ev_var)
        if target_var is None:
            raise ValueError(f"Event '{ev_var}' tidak memiliki target generate.")
        target_j, _ = translate_expr(target_var, ctx)
        if delay_raw:
            delay_j, delay_t = translate_expr(delay_raw, ctx)
            if delay_t.kind not in ("integer", "real"):
                raise ValueError("Durasi 'for' pada generate harus bertipe numerik.")
            return f"Runtime.generateDelayed({target_j}, {ev_j}, {delay_j});"
        return f"Runtime.generate({target_j}, {ev_j});"

    # 7c. generate <event_var> to <target> [for <delay>]
    m_gen_var = re.fullmatch(
        r"generate\s+([A-Za-z_][A-Za-z0-9_]*)\s+to\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(class|assigner|creator))?(?:\s+for\s+(.+))?",
        s, re.IGNORECASE,
    )
    if m_gen_var:
        ev_var, target_var, target_kind, delay_raw = m_gen_var.groups()
        ev_j, ev_t = translate_expr(ev_var, ctx)
        if ev_t.kind != "event_ref":
            raise ValueError(f"Variabel '{ev_var}' bukan referensi event (event_ref).")
        if target_kind:
            target_cls = ctx.model.resolve_class(target_var)
            if target_cls is None:
                raise ValueError(f"Kelas tujuan event '{target_var}' tidak ditemukan.")
            if not ev_t.target or ":" not in ev_t.target:
                raise ValueError(f"Event '{ev_var}' tidak memiliki deklarasi kelas.")
            event_owner, _ = ev_t.target.split(":", 1)
            if event_owner != target_cls.name:
                raise ValueError("Tujuan khusus event harus sesuai dengan kelas deklarasi event.")
            if target_kind.lower() in ("class", "assigner"):
                if target_cls.state_machine is None or target_cls.state_machine.scope not in ("class", "assigner"):
                    raise ValueError(f"Kelas '{target_cls.name}' tidak memiliki state machine class/assigner.")
                target_j = f"{target_cls.name}.CLASS_STATE"
            else:
                if target_cls.is_abstract:
                    raise ValueError(f"Creation event tidak dapat membuat kelas abstrak '{target_cls.name}'.")
                if target_cls.state_machine is None or target_cls.state_machine.scope != "instance":
                    raise ValueError(f"Creation event memerlukan state machine instance pada '{target_cls.name}'.")
                target_j = f"new {target_cls.name}()"
        else:
            target_j, _ = translate_expr(target_var, ctx)
        if delay_raw:
            delay_j, delay_t = translate_expr(delay_raw, ctx)
            if delay_t.kind not in ("integer", "real"):
                raise ValueError("Durasi 'for' pada generate harus bertipe numerik.")
            return f"Runtime.generateDelayed({target_j}, {ev_j}, {delay_j});"
        return f"Runtime.generate({target_j}, {ev_j});"

    # 7d. send <Interface>::<Message>(parameter: value, ...)
    m_send = re.fullmatch(
        r"send\s+([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)(?:\((.*)\))?",
        s,
        re.IGNORECASE,
    )
    if m_send:
        interface_name, message_name, args_raw = m_send.groups()
        interface = ctx.model.get_interface(interface_name)
        if interface is None:
            raise ValueError(f"Interface '{interface_name}' tidak ditemukan.")
        message = next((m for m in interface.messages if m.name == message_name), None)
        if message is None:
            raise ValueError(f"Message '{message_name}' tidak ditemukan pada interface '{interface_name}'.")
        if ctx.cls is None or not any(
            port.interface == interface.name and port.direction == "required" for port in ctx.cls.ports
        ):
            raise ValueError(f"Class pengirim tidak memiliki required port untuk interface '{interface.name}'.")
        raw_args = _split_args(args_raw or "")
        ordered = _ordered_arguments(raw_args, [param.name for param in message.params])
        key_values: List[str] = []
        for param, arg in zip(message.params, ordered):
            arg_java, arg_type = translate_expr(arg, ctx)
            if not is_assignable(ctx.model, param.type, arg_type):
                raise ValueError(f"Tipe argumen untuk message '{message.name}.{param.name}' tidak cocok.")
            key_values.extend([f'"{param.name}"', arg_java])
        event_expr = f'Event.of("{message.name}"{", " if key_values else ""}{", ".join(key_values)})'
        return f'MessageBus.send("{interface.name}", {event_expr});'

    # 8. return [<expr>]
    if s.lower() == "return":
        if ctx.return_type != VOID:
            raise ValueError("Operasi ini harus mengembalikan nilai.")
        return "return;"
    m_ret = re.fullmatch(r"return\s+(.+)", s, re.IGNORECASE)
    if m_ret:
        if ctx.return_type == VOID:
            raise ValueError("Operasi void tidak boleh mengembalikan nilai.")
        rj, value_type = translate_expr(m_ret.group(1), ctx)
        if not is_assignable(ctx.model, ctx.return_type, value_type):
            raise ValueError("Tipe nilai return tidak cocok dengan return_type operasi.")
        return f"return {rj};"

    # 9. Attribute assignment: <obj>.<attr> = <expr>
    m_attr_assign = re.fullmatch(
        r"(?:assign\s+)?([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)",
        s,
        re.IGNORECASE,
    )
    if m_attr_assign:
        obj_name, attr_name, rhs = m_attr_assign.groups()
        target_j, target_type = translate_expr(obj_name, ctx)
        target_cls = ctx.model.class_of_ref(target_type)
        if target_cls is None:
            raise ValueError(f"Target '{obj_name}' bukan instance class.")
        attr = ctx.model.find_attribute(target_cls, attr_name)
        if attr is None:
            raise ValueError(f"Atribut '{attr_name}' tidak ditemukan di '{target_cls.name}'.")
        rhs_j, rhs_t = translate_expr(rhs, ctx)
        if not is_assignable(ctx.model, attr.type, rhs_t):
            raise ValueError(f"Tipe nilai tidak cocok dengan atribut '{attr_name}'.")
        return f"{target_j}.{setter_name(attr_name)}({rhs_j});"

    # 10. Local variable assignment: [assign] <var> = <expr>
    m_var_assign = re.fullmatch(r"(?:assign\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)", s, re.IGNORECASE)
    if m_var_assign:
        vname, rhs = m_var_assign.groups()
        rhs_j, rhs_t = translate_expr(rhs, ctx)
        jvar = safe_ident(vname)
        if vname in ctx.vars:
            if not is_assignable(ctx.model, ctx.vars[vname], rhs_t):
                raise ValueError(f"Tipe nilai tidak cocok dengan variabel '{vname}'.")
            return f"{jvar} = {rhs_j};"
        if rhs_t in (VOID, TypeRef("null")):
            raise ValueError(f"Tidak dapat menginferensi tipe variabel '{vname}'.")
        ctx.vars[vname] = rhs_t
        return f"{ctx.model.java_type(rhs_t)} {jvar} = {rhs_j};"

    # 11. Invoke an object operation explicitly
    m_invoke = re.fullmatch(r"invoke\s+(.+)", s, re.IGNORECASE)
    if m_invoke:
        call = m_invoke.group(1).strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\(.*\)", call):
            raise ValueError("Sintaks invoke harus berupa pemanggilan object.operation(...).")
        call_j, _ = translate_expr(call, ctx)
        return f"{call_j};"

    m_external_call = re.fullmatch(r"(?:bridge|transform)\s+.+", s, re.IGNORECASE)
    if m_external_call:
        call_j, _ = translate_expr(s, ctx)
        return f"{call_j};"

    # 12. Operation invocation statement: <obj>.<op>(...)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\(.*\)", s):
        call_j, _ = translate_expr(s, ctx)
        return f"{call_j};"

    raise ValueError(f"Statement OAL tidak dikenali: {stmt}")
