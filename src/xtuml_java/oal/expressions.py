"""Penerjemah ekspresi OAL -> ekspresi Java."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date as _date, datetime as _datetime
from typing import Dict, List, Optional, Set, Tuple

from ..ir.model import (
    BOOLEAN,
    DATE,
    ExternalBridge,
    INTEGER,
    Parameter,
    REAL,
    STRING,
    TIMESTAMP,
    TransformOperation,
    VOID,
    Model,
    TypeRef,
    XtClass,
    getter_name,
    safe_ident,
)


@dataclass
class OalContext:
    model: Model
    cls: Optional[XtClass] = None
    return_type: TypeRef = VOID
    vars: Dict[str, TypeRef] = field(default_factory=dict)
    param_names: Set[str] = field(default_factory=set)
    selected_type: Optional[TypeRef] = None
    has_rcvd_evt: bool = False
    event_params: Dict[str, TypeRef] = field(default_factory=dict)
    # Target yang melekat pada event instance OAL yang dibuat dengan
    # ``create event instance ... to <target>``.
    event_targets: Dict[str, str] = field(default_factory=dict)

    def copy(self) -> "OalContext":
        return OalContext(
            model=self.model,
            cls=self.cls,
            return_type=self.return_type,
            vars=dict(self.vars),
            param_names=set(self.param_names),
            selected_type=self.selected_type,
            has_rcvd_evt=self.has_rcvd_evt,
            event_params=dict(self.event_params),
            event_targets=dict(self.event_targets),
        )


def is_assignable(model: Model, expected: TypeRef, actual: TypeRef) -> bool:
    if expected == actual:
        return True
    if actual.kind == "null":
        return expected.kind in ("string", "date", "timestamp", "enum", "inst_ref", "inst_ref_set", "event_ref")
    if expected.kind == "real" and actual.kind == "integer":
        return True
    if expected.kind == "inst_ref" and actual.kind == "inst_ref":
        target = model.resolve_class(expected.target or "")
        source = model.resolve_class(actual.target or "")
        return target is not None and source is not None and model.is_subtype_of(source, target)
    return False


def _is_numeric(type_ref: TypeRef) -> bool:
    return type_ref.kind in ("integer", "real")


def _are_comparable(model: Model, left: TypeRef, right: TypeRef) -> bool:
    if left.kind == "void" or right.kind == "void":
        return False
    return (
        is_assignable(model, left, right)
        or is_assignable(model, right, left)
        or (_is_numeric(left) and _is_numeric(right))
    )


def _split_top_level(expr: str, operators: Tuple[str, ...]) -> Optional[Tuple[str, str, str]]:
    """Memecah ekspresi pada operator di level kurung 0 (dari kanan ke kiri untuk asosiatif kiri)."""
    depth = 0
    in_str = False
    escape = False
    i = len(expr) - 1
    while i >= 0:
        ch = expr[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            i -= 1
            continue
        if ch == '"':
            in_str = True
            i -= 1
            continue
        if ch == ")":
            depth += 1
            i -= 1
            continue
        if ch == "(":
            depth -= 1
            i -= 1
            continue
        if depth == 0:
            for op in operators:
                plen = len(op)
                start = i - plen + 1
                found = expr[start : i + 1] if start >= 0 else ""
                if start >= 0 and (found.lower() == op.lower() if op.isalpha() else found == op):
                    if op.isalpha():
                        before_ok = start == 0 or not (expr[start - 1].isalnum() or expr[start - 1] == "_")
                        after_ok = (i + 1 == len(expr)) or not (expr[i + 1].isalnum() or expr[i + 1] == "_")
                        if not (before_ok and after_ok):
                            continue
                    if op in ("<", ">") and i + 1 < len(expr) and expr[i + 1] == "=":
                        continue
                    if op in ("+", "-"):
                        previous = start - 1
                        while previous >= 0 and expr[previous].isspace():
                            previous -= 1
                        if previous < 0 or expr[previous] in "(+-*/%<>=!&|":
                            continue
                    left = expr[:start].strip()
                    right = expr[i + 1 :].strip()
                    if left and right:
                        return left, op, right
        i -= 1
    return None


def _strip_outer_parens(expr: str) -> str:
    expr = expr.strip()
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        in_str = False
        escape = False
        balanced = True
        for idx, ch in enumerate(expr):
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and idx != len(expr) - 1:
                    balanced = False
                    break
        if balanced and depth == 0:
            expr = expr[1:-1].strip()
        else:
            break
    return expr


def _split_args(arg_str: str) -> List[str]:
    if not arg_str.strip():
        return []
    parts: List[str] = []
    depth = 0
    in_str = False
    escape = False
    start = 0
    for i, ch in enumerate(arg_str):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(arg_str[start:i].strip())
            start = i + 1
    parts.append(arg_str[start:].strip())
    return parts


def _split_named_arg(argument: str) -> Optional[Tuple[str, str]]:
    depth = 0
    in_string = False
    escape = False
    for i, char in enumerate(argument):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == ":" and depth == 0:
            if (i > 0 and argument[i - 1] == ":") or (i + 1 < len(argument) and argument[i + 1] == ":"):
                continue
            name, value = argument[:i].strip(), argument[i + 1 :].strip()
            if name and value:
                return name, value
    return None


def _ordered_arguments(raw_args: List[str], parameter_names: List[str]) -> List[str]:
    if not raw_args and not parameter_names:
        return []

    indexes = {name: index for index, name in enumerate(parameter_names)}
    values: Dict[int, str] = {}
    next_positional = 0
    for raw_arg in raw_args:
        named = _split_named_arg(raw_arg)
        if named:
            name, value = named
            if name not in indexes:
                raise ValueError(f"Parameter bernama '{name}' tidak ditemukan.")
            index = indexes[name]
        else:
            while next_positional in values:
                next_positional += 1
            if next_positional >= len(parameter_names):
                raise ValueError("Jumlah argumen melebihi jumlah parameter.")
            index = next_positional
            value = raw_arg.strip()
            next_positional += 1

        if index in values:
            raise ValueError(f"Parameter '{parameter_names[index]}' diisi lebih dari sekali.")
        values[index] = value

    missing = [name for index, name in enumerate(parameter_names) if index not in values]
    if missing:
        raise ValueError(f"Argumen untuk parameter berikut belum diberikan: {', '.join(missing)}.")
    return [values[index] for index in range(len(parameter_names))]


def _translate_declared_call(
    java_class: str,
    java_method: str,
    params: List[Parameter],
    return_type: TypeRef,
    args_raw: str,
    ctx: OalContext,
) -> Tuple[str, TypeRef]:
    raw_ordered = _ordered_arguments(
        _split_args(args_raw),
        [param.name for param in params],
    )
    args_java: List[str] = []
    for param, raw_value in zip(params, raw_ordered):
        value_java, value_type = translate_expr(raw_value, ctx)
        if not is_assignable(ctx.model, param.type, value_type):
            raise ValueError(f"Tipe argumen untuk '{param.name}' tidak cocok.")
        args_java.append(value_java)
    return f"{java_class}.{java_method}({', '.join(args_java)})", return_type


def translate_expr(expr: str, ctx: OalContext) -> Tuple[str, TypeRef]:
    """Menerjemahkan ekspresi OAL menjadi (kode_java, inferensi_TypeRef)."""
    e = _strip_outer_parens(expr)
    if not e:
        return "", VOID

    # 1. Logical OR
    split = _split_top_level(e, ("or", "||"))
    if split:
        l_code, _, r_code = split
        lj, left_type = translate_expr(l_code, ctx)
        rj, right_type = translate_expr(r_code, ctx)
        if left_type != BOOLEAN or right_type != BOOLEAN:
            raise ValueError("Operator logika memerlukan operand boolean.")
        return f"({lj} || {rj})", BOOLEAN

    # 2. Logical AND
    split = _split_top_level(e, ("and", "&&"))
    if split:
        l_code, _, r_code = split
        lj, left_type = translate_expr(l_code, ctx)
        rj, right_type = translate_expr(r_code, ctx)
        if left_type != BOOLEAN or right_type != BOOLEAN:
            raise ValueError("Operator logika memerlukan operand boolean.")
        return f"({lj} && {rj})", BOOLEAN

    # 3. Unary NOT
    m_not = re.fullmatch(r"(?:not\b\s*|!\s*)(.+)", e, re.IGNORECASE)
    if m_not:
        inner_j, inner_type = translate_expr(m_not.group(1), ctx)
        if inner_type != BOOLEAN:
            raise ValueError("Operator not memerlukan operand boolean.")
        return f"(!{inner_j})", BOOLEAN

    # 4. Equality (==, !=)
    split = _split_top_level(e, ("==", "!="))
    if split:
        l_code, op, r_code = split
        lj, lt = translate_expr(l_code, ctx)
        rj, rt = translate_expr(r_code, ctx)
        if not _are_comparable(ctx.model, lt, rt):
            raise ValueError(f"Tipe {lt} dan {rt} tidak dapat dibandingkan.")
        if lt.kind == "null" or rt.kind == "null":
            return f"({lj} {op} {rj})", BOOLEAN
        if lt.kind in ("date", "timestamp") or rt.kind in ("date", "timestamp"):
            comparison = f"java.util.Objects.equals({lj}, {rj})"
            return (comparison if op == "==" else f"!{comparison}"), BOOLEAN
        if lt.kind == "string" or rt.kind == "string":
            eq_call = f"Ops.eq({lj}, {rj})"
            return (eq_call if op == "==" else f"!{eq_call}"), BOOLEAN
        return f"({lj} {op} {rj})", BOOLEAN

    # 5. Relational (<, >, <=, >=)
    split = _split_top_level(e, ("<=", ">=", "<", ">"))
    if split:
        l_code, op, r_code = split
        lj, lt = translate_expr(l_code, ctx)
        rj, rt = translate_expr(r_code, ctx)
        if lt.kind in ("date", "timestamp") and lt.kind == rt.kind:
            return f"({lj}.compareTo({rj}) {op} 0)", BOOLEAN
        if not (_is_numeric(lt) and _is_numeric(rt)):
            raise ValueError(f"Operator '{op}' memerlukan operand numerik.")
        return f"({lj} {op} {rj})", BOOLEAN

    # 6. Additive (+, -)
    split = _split_top_level(e, ("+", "-"))
    if split:
        l_code, op, r_code = split
        lj, lt = translate_expr(l_code, ctx)
        rj, rt = translate_expr(r_code, ctx)
        if op == "+" and (lt.kind == "string" or rt.kind == "string"):
            if lt.kind != "string" or rt.kind != "string":
                raise ValueError("Operator '+' memerlukan dua operand string atau dua operand numerik.")
            return f"({lj} + {rj})", STRING
        if not (_is_numeric(lt) and _is_numeric(rt)):
            raise ValueError(f"Operator '{op}' memerlukan operand numerik.")
        res_t = REAL if (lt.kind == "real" or rt.kind == "real") else INTEGER
        return f"({lj} {op} {rj})", res_t

    # 7. Multiplicative (*, /, %)
    split = _split_top_level(e, ("*", "/", "%"))
    if split:
        l_code, op, r_code = split
        lj, lt = translate_expr(l_code, ctx)
        rj, rt = translate_expr(r_code, ctx)
        if not (_is_numeric(lt) and _is_numeric(rt)):
            raise ValueError(f"Operator '{op}' memerlukan operand numerik.")
        res_t = REAL if (lt.kind == "real" or rt.kind == "real") else INTEGER
        return f"({lj} {op} {rj})", res_t

    # 8. Unary numeric signs
    m_sign = re.fullmatch(r"([+-])\s*(.+)", e)
    if m_sign:
        op, operand = m_sign.groups()
        operand_j, operand_t = translate_expr(operand, ctx)
        if operand_t.kind not in ("integer", "real"):
            raise ValueError(f"Operator unary '{op}' memerlukan operand numerik.")
        return f"({op}{operand_j})", operand_t

    # 9. Built-in unary OAL functions: empty, not_empty, cardinality
    m_builtin = re.fullmatch(r"(empty|not_empty|cardinality)\s*(?:\((.+)\)|\s+([A-Za-z_][A-Za-z0-9_.]*))", e, re.IGNORECASE)
    if m_builtin:
        fn, arg_paren, arg_space = m_builtin.groups()
        raw_arg = arg_paren if arg_paren is not None else arg_space
        aj, arg_type = translate_expr(raw_arg, ctx)
        if arg_type.kind not in ("inst_ref", "inst_ref_set", "null"):
            raise ValueError(
                f"Fungsi '{fn}' memerlukan referensi instance atau kumpulan instance, bukan {arg_type}."
            )
        fn = fn.lower()
        java_fn = {"empty": "Ops.empty", "not_empty": "Ops.notEmpty", "cardinality": "Ops.cardinality"}[fn]
        ret_t = INTEGER if fn == "cardinality" else BOOLEAN
        return f"{java_fn}({aj})", ret_t

    # 10. Bridge call to a declared external entity
    m_bridge = re.fullmatch(
        r"bridge\s+([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)(?:\((.*)\))?",
        e,
        re.IGNORECASE,
    )
    if m_bridge:
        entity_name, bridge_name, args_raw = m_bridge.groups()
        entity = ctx.model.get_external_entity(entity_name)
        bridge: Optional[ExternalBridge] = next(
            (item for item in entity.bridges if item.name == bridge_name),
            None,
        ) if entity else None
        if entity is None or bridge is None:
            raise ValueError(f"Bridge '{entity_name}::{bridge_name}' tidak dideklarasikan.")
        return _translate_declared_call(
            entity.java_class, bridge.java_method, bridge.params, bridge.return_type,
            args_raw or "", ctx,
        )

    # 11. Transform call to a declared class transform
    m_transform = re.fullmatch(
        r"transform\s+([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)(?:\((.*)\))?",
        e,
        re.IGNORECASE,
    )
    if m_transform:
        class_ref, transform_name, args_raw = m_transform.groups()
        transform_class = ctx.model.resolve_class(class_ref)
        transform: Optional[TransformOperation] = (
            ctx.model.get_transform(transform_class.name, transform_name)
            if transform_class else None
        )
        if transform is None:
            raise ValueError(f"Transform '{class_ref}::{transform_name}' tidak dideklarasikan.")
        return _translate_declared_call(
            transform.java_class, transform.java_method, transform.params, transform.return_type,
            args_raw or "", ctx,
        )

    # 12. Enum literal: EnumName::VALUE -> EnumName.VALUE
    m_enum = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)::([A-Za-z_][A-Za-z0-9_]*)", e)
    if m_enum:
        ename, val = m_enum.groups()
        if ctx.model.get_enum(ename):
            return f"{ename}.{val}", TypeRef("enum", ename)
        raise ValueError(f"Enum '{ename}' tidak ditemukan.")

    # 13. String literal
    if len(e) >= 2 and e.startswith('"') and e.endswith('"'):
        return e, STRING

    # 14. Date literal
    m_date = re.fullmatch(r'date\s*\(\s*"([^"]+)"\s*\)', e, re.IGNORECASE)
    if m_date:
        value = m_date.group(1)
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError
            _date.fromisoformat(value)
        except ValueError as ex:
            raise ValueError(f"Literal date harus berupa tanggal ISO valid (YYYY-MM-DD): {value!r}.") from ex
        return f'LocalDate.parse("{value}")', DATE

    # 15. Timestamp literal
    m_timestamp = re.fullmatch(r'timestamp\s*\(\s*"([^"]+)"\s*\)', e, re.IGNORECASE)
    if m_timestamp:
        value = m_timestamp.group(1)
        try:
            if not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})",
                value,
            ):
                raise ValueError
            parsed = _datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.utcoffset() is None:
                raise ValueError
        except ValueError as ex:
            raise ValueError(
                f"Literal timestamp harus berupa timestamp ISO-8601 dengan zona waktu: {value!r}."
            ) from ex
        return f'Instant.parse("{value}")', TIMESTAMP

    # 16. Boolean / null / numeric literals
    if e.lower() in ("true", "false"):
        return f"Ops.bool({e.lower()})", BOOLEAN
    if e.lower() == "null":
        return "null", TypeRef("null")
    if re.fullmatch(r"-?\d+", e):
        return e, INTEGER
    if re.fullmatch(r"\d+\.\d+|\d+\.", e):
        return (e if "." in e and not e.endswith(".") else e + "0"), REAL
    if re.fullmatch(r"\.\d+", e):
        return "0" + e, REAL

    # 17. Method call pada objek: target.op(p1: val1, ...) atau target.op(val1)
    m_call = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\((.*)\)", e)
    if m_call:
        target_name, op_name, args_raw = m_call.groups()
        target_java, target_type = _resolve_target(target_name, ctx)
        target_cls = ctx.model.class_of_ref(target_type)
        op_def = ctx.model.find_operation(target_cls, op_name) if target_cls else None

        raw_parts = _split_args(args_raw)
        if op_def:
            raw_ordered = _ordered_arguments(raw_parts, [p.name for p in op_def.params])
            ordered_args = []
            for param, arg in zip(op_def.params, raw_ordered):
                arg_java, arg_type = translate_expr(arg, ctx)
                if not is_assignable(ctx.model, param.type, arg_type):
                    raise ValueError(f"Tipe argumen untuk '{param.name}' tidak cocok.")
                ordered_args.append(arg_java)
            ret_t = op_def.return_type
            return f"{target_java}.{op_name}({', '.join(ordered_args)})", ret_t
        else:
            args_j = []
            for p in raw_parts:
                named = _split_named_arg(p)
                val_part = named[1] if named else p
                vj, _ = translate_expr(val_part, ctx)
                args_j.append(vj)
            ret_t = op_def.return_type if op_def else VOID
            return f"{target_java}.{op_name}({', '.join(args_j)})", ret_t

    # 18. Member access: self.attr, selected.attr, rcvd_evt.param, param.name, var.attr
    m_member = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)", e)
    if m_member:
        obj_name, member = m_member.groups()
        special_name = obj_name.lower()
        if special_name == "rcvd_evt":
            if not ctx.has_rcvd_evt:
                raise ValueError("rcvd_evt hanya tersedia di dalam state action.")
            ptype = ctx.event_params.get(member, VOID)
            jtype = ctx.model.java_type(ptype, boxed=True) if ptype != VOID else "Object"
            return f"(({jtype}) rcvd_evt.get(\"{member}\"))", ptype

        if special_name == "param":
            if ctx.has_rcvd_evt or not ctx.param_names:
                raise ValueError("param.<nama> hanya tersedia di dalam operasi yang memiliki parameter.")
            if member not in ctx.param_names:
                raise ValueError(f"Parameter '{member}' tidak ditemukan pada operasi ini.")
            return _resolve_target(member, ctx)

        target_java, target_type = _resolve_target(obj_name, ctx)
        target_cls = ctx.model.class_of_ref(target_type)
        if target_cls is None:
            raise ValueError(f"Tidak dapat mengakses atribut '{member}' pada '{obj_name}'.")
        attr = ctx.model.find_attribute(target_cls, member)
        if attr is None:
            raise ValueError(f"Atribut '{member}' tidak ditemukan pada kelas '{target_cls.name}'.")
        return f"{target_java}.{getter_name(member)}()", attr.type

    # 19. Simple identifier: self, selected, sender, atau variabel lokal/parameter
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", e):
        return _resolve_target(e, ctx)

    raise ValueError(f"Ekspresi OAL tidak dikenali: {expr}")


def _resolve_target(name: str, ctx: OalContext) -> Tuple[str, TypeRef]:
    special_name = name.lower()
    if special_name == "self":
        if ctx.cls is None:
            raise ValueError("'self' tidak tersedia di konteks ini.")
        return "this", TypeRef("inst_ref", ctx.cls.name)
    if special_name == "selected":
        if ctx.selected_type is None:
            raise ValueError("'selected' hanya tersedia di dalam klausa where.")
        return "selected", ctx.selected_type
    if special_name == "sender":
        if not ctx.has_rcvd_evt:
            raise ValueError("'sender' hanya tersedia di dalam state action.")
        return "Runtime.sender()", TypeRef("inst_ref", "XtumlObject")
    if name in ctx.vars:
        return safe_ident(name), ctx.vars[name]
    raise ValueError(f"Variabel '{name}' belum dideklarasikan.")
