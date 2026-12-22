"""Class Diagram: kelas (atribut/operasi), multiplicity, generalisasi, association class, dan kotak «enumeration»."""
from __future__ import annotations

from typing import Dict, List, Set, Tuple

from ..ir.model import Model, Operation, TypeRef, XtClass
from .layout import (CHAR_W, LINE_H, DrawList, Ellipse, Line, Point, Rect, Text, along, clip_to_rect,
                     layered_layout, perp, text_width)

HDR_FILL = "#DCE9FF"
ENUM_FILL = "#FFF1CC"
ASSOC_FILL = "#E6F7E6"
PAD = 12


def type_label(t: TypeRef) -> str:
    if t.kind == "inst_ref":
        return f"inst_ref<{t.target}>"
    if t.kind == "inst_ref_set":
        return f"inst_ref_set<{t.target}>"
    return t.target if t.kind == "enum" and t.target else t.kind


def op_label(op: Operation) -> str:
    params = ", ".join(f"{p.name}: {type_label(p.type)}" for p in op.params)
    ret = "" if op.return_type.kind == "void" else f": {type_label(op.return_type)}"
    return f"+ {op.name}({params}){ret}" + (" {abstract}" if op.is_abstract else "")


class _Box:
    def __init__(self, title: List[Tuple[str, bool]], sections: List[List[str]], fill: str):
        self.title = title            # [(teks, bold)]
        self.sections = sections      # kompartemen berisi baris teks
        self.fill = fill
        lines = [t for t, _ in self.title] + [l for s in sections for l in s]
        self.w = max(145.0, max((text_width(l) for l in lines), default=0) + 2 * PAD)
        self.hdr_h = len(title) * LINE_H + 10
        self.sec_h = [max(len(s), 1) * LINE_H + 8 for s in sections]
        self.h = self.hdr_h + sum(self.sec_h)
        self.x = self.y = 0.0

    @property
    def center(self) -> Point:
        return self.x + self.w / 2, self.y + self.h / 2

    def edge_point(self, toward: Point) -> Point:
        cx, cy = self.center
        return clip_to_rect(cx, cy, self.w, self.h, toward[0], toward[1])

    def draw(self, dl: DrawList) -> None:
        dl.add(Rect(self.x, self.y, self.w, self.h, "#FFFFFF", "#333333"))
        dl.add(Rect(self.x, self.y, self.w, self.hdr_h, self.fill, "#333333"))
        for i, (t, bold) in enumerate(self.title):
            dl.add(Text(self.x + self.w / 2, self.y + 5 + i * LINE_H, t, "n", bold=bold,
                        italic=t.startswith("{")))
        y = self.y + self.hdr_h
        for lines, h in zip(self.sections, self.sec_h):
            for i, l in enumerate(lines):
                dl.add(Text(self.x + PAD, y + 4 + i * LINE_H, l, "nw", italic="{abstract}" in l))
            y += h
            if y < self.y + self.h - 0.5:
                dl.add(Line([(self.x, y), (self.x + self.w, y)]))


def _class_box(model: Model, c: XtClass, fill: str) -> _Box:
    title = []
    if c.is_abstract:
        title.append(("{abstract}", False))
    title.append((f"{c.name} ({c.key_letters})", True))
    attrs = [f"+ {a.name}: {type_label(a.type)}" for a in c.attributes]
    ops = [op_label(o) for o in c.operations]
    sections = [attrs, ops]
    if c.ports:
        sections.append([f"{p.direction} port {p.name}: {p.interface}" for p in c.ports])
    if c.state_machine is not None:
        sections.append([f"[state machine: {len(c.state_machine.states)} state]"])
    return _Box(title, sections, fill)


def _overlaps_any(box: _Box, others: List[_Box], pad: float = 24.0) -> bool:
    for o in others:
        if o is box:
            continue
        if (
            box.x - pad < o.x + o.w
            and box.x + box.w + pad > o.x
            and box.y - pad < o.y + o.h
            and box.y + box.h + pad > o.y
        ):
            return True
    return False


def build_class_diagram(model: Model) -> DrawList:
    assoc_names = {r.assoc_class for r in model.relationships if r.kind == "associative" and r.assoc_class}
    boxes: Dict[str, _Box] = {}
    for c in model.classes:
        boxes[c.name] = _class_box(model, c, ASSOC_FILL if c.name in assoc_names else HDR_FILL)

    # Susun kelas utama terlebih dahulu; association class ditempatkan dekat titik tengah relasinya
    primary_sizes = {n: (b.w, b.h) for n, b in boxes.items() if n not in assoc_names}
    edges: List[Tuple[str, str]] = []
    for r in model.relationships:
        if r.kind == "generalization" and r.supertype:
            edges += [(r.supertype, s) for s in r.subtypes]
    for r in model.relationships:
        if r.kind in ("binary", "associative"):
            edges.append((r.ends[0].class_name, r.ends[1].class_name))

    pos = layered_layout(primary_sizes, edges, h_gap=200, v_gap=250)
    for n, (x, y) in pos.items():
        boxes[n].x, boxes[n].y = x, y

    placed: List[_Box] = [boxes[n] for n in pos]
    max_right = max((b.x + b.w for b in placed), default=0.0)

    # Tempatkan tiap association class di sisi kanan area utama sejajar titik tengah relasinya
    for r in model.relationships:
        if r.kind == "associative" and r.assoc_class and r.assoc_class in boxes:
            ac = boxes[r.assoc_class]
            a, b = boxes[r.ends[0].class_name], boxes[r.ends[1].class_name]
            mid_y = (a.center[1] + b.center[1]) / 2
            ac.x = max_right + 110
            ac.y = mid_y - ac.h / 2
            while _overlaps_any(ac, placed, pad=30.0):
                ac.y += 40.0
            placed.append(ac)

    dl = DrawList()
    deferred: List[tuple] = []
    used_label_rects: List[Tuple[float, float, float, float]] = []

    def defer(x: float, y: float, text: str, **kw) -> None:
        deferred.append((x, y, text, kw))
# Ratakan subclass generalisasi agar simetris di tengah bawah superclass
    for r in model.relationships:
        if r.kind == "generalization" and r.supertype in boxes:
            sup = boxes[r.supertype]
            subs = [boxes[s] for s in r.subtypes if s in boxes]
            if len(subs) >= 2:
                gap = 72.0  # jarak antar kotak subclass
                total_w = sum(b.w for b in subs) + gap * (len(subs) - 1)
                start_x = sup.center[0] - total_w / 2
                cur_x = start_x
                for b in subs:
                    b.x = cur_x
                    cur_x += b.w + gap    # ---- relasi (digambar dahulu agar berada di bawah kotak) ----------------------
    for r in model.relationships:
        if r.kind == "generalization":
            sup = boxes.get(r.supertype or "")
            if sup is None:
                continue
            subs = [boxes[s] for s in r.subtypes if s in boxes]
            if not subs:
                continue

            # Jika hanya 1 subclass, tarik garis biasa ke tengah bawah superclass
            if len(subs) == 1:
                sub = subs[0]
                p_sub = sub.edge_point(sup.center)
                p_sup = sup.edge_point(sub.center)
                dl.arrow([p_sub, p_sup], head="hollow")
                mx, my = (p_sub[0] + p_sup[0]) / 2, (p_sub[1] + p_sup[1]) / 2
                defer(mx, my, r.rel_id, bold=True)
                continue

            # Jika >= 2 subclass: 1 segitiga putih di tengah bawah superclass + garis bercabang siku-siku
            sup_x = sup.center[0]
            sup_y = sup.y + sup.h
            sub_top_min = min(sub.y for sub in subs)
            branch_y = (sup_y + sub_top_min) / 2

            # Garis batang vertikal dari cabang ke tengah bawah superclass (dengan 1 segitiga putih)
            dl.arrow([(sup_x, branch_y), (sup_x, sup_y)], head="hollow")

            # Garis horizontal penghubung semua subclass
            xs = [sub.center[0] for sub in subs]
            left_x, right_x = min(xs + [sup_x]), max(xs + [sup_x])
            dl.add(Line([(left_x, branch_y), (right_x, branch_y)]))

            # Garis vertikal dari setiap subclass naik ke garis horizontal
            for sub in subs:
                sx = sub.center[0]
                dl.add(Line([(sx, sub.y), (sx, branch_y)]))

            # Label R5 cukup sekali di tengah garis batang vertikal utama
            defer(sup_x, (sup_y + branch_y) / 2, r.rel_id, bold=True)
            continue
        a, b = boxes[r.ends[0].class_name], boxes[r.ends[1].class_name]
        if a is b:  # relasi refleksif: lengkung persegi di sisi kanan
            x, y = a.x + a.w, a.y + 20
            pts = [(x, y), (x + 45, y), (x + 45, y + 45), (x, y + 45)]
            dl.add(Line(pts))
            defer(x + 45, y + 22.5, r.rel_id, bold=True)
            continue

# Hitung titik jalur siku-siku (orthogonal)
        pts = _ortho_path(a, b, offset_idx=0)
        dl.add(Line(pts))

        pa, pb = pts[0], pts[-1]
        # Titik tengah berada di segmen tengah (pts[1] -> pts[2])
        mid = ((pts[1][0] + pts[2][0]) / 2, (pts[1][1] + pts[2][1]) / 2)

        # Label multiplicity di ujung masing-masing kotak
        for end, p, q, sign in ((r.ends[0], pts[0], pts[1], 1), (r.ends[1], pts[-1], pts[-2], -1)):
            ax, ay = along(p, q, 20)
            ox, oy = _side(p, q, str(end.multiplicity), sign)
            defer(ax + ox, ay + oy, str(end.multiplicity), bold=True)
            if end.phrase:
                bx, by = along(p, q, min(65, max(36, _dist(p, q) * 0.6)))
                px, py = _side(p, q, end.phrase, sign)
                defer(bx + px, by + py, end.phrase, italic=True, color="#555555")

        if r.assoc_class and r.assoc_class in boxes:
            ac = boxes[r.assoc_class]
            ac_pt = ac.edge_point(mid)
            elbow = (ac_pt[0] - 35 if ac_pt[0] > mid[0] else ac_pt[0] + 35, mid[1])
            dl.add(Line([ac_pt, elbow, mid], dash=True))
            dl.add(Ellipse(mid[0] - 3.5, mid[1] - 3.5, 7, 7, "#333333", "#333333"))

        defer(mid[0], mid[1], r.rel_id, bold=True)
        
    # ---- kotak kelas -----------------------------------------------------------------
    for b in boxes.values():
        b.draw(dl)

    # ---- label dengan pencegahan tumpang tindih ringan -------------------------------
    for x, y, text, kw in deferred:
        w = text_width(text) + 6
        h = LINE_H + 2
        lx, ly = x, y
        for _ in range(8):
            rx0, ry0, rx1, ry1 = lx - w / 2, ly - h / 2, lx + w / 2, ly + h / 2
            if not any(rx0 < ux1 and rx1 > ux0 and ry0 < uy1 and ry1 > uy0 for ux0, uy0, ux1, uy1 in used_label_rects):
                break
            ly += LINE_H + 2
        used_label_rects.append((lx - w / 2, ly - h / 2, lx + w / 2, ly + h / 2))
        dl.label(lx, ly, text, **kw)

    # ---- enumeration: baris di bawah diagram ---------------------------------------------
    if model.enums:
        top = max((b.y + b.h for b in boxes.values()), default=0) + 80
        x = 0.0
        for e in model.enums:
            eb = _Box([("«enumeration»", False), (e.name, True)], [list(e.values)], ENUM_FILL)
            eb.x, eb.y = x, top
            eb.draw(dl)
            x += eb.w + 60

    return dl.normalize(margin=32)


def _dist(p: Point, q: Point) -> float:
    return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5


def _side(p: Point, q: Point, text: str, sign: int) -> Point:
    """Offset tegak lurus garis p->q sehingga teks berada di samping garis (tidak menimpanya)."""
    ux, uy = perp(p, q, 1.0)
    dist = 9 + abs(ux) * text_width(text) / 2 + abs(uy) * LINE_H / 2
    return ux * dist * sign, uy * dist * sign

def _ortho_path(a: _Box, b: _Box, offset_idx: int = 0) -> List[Point]:
    """Menghasilkan jalur garis siku-siku (orthogonal) antar dua kotak."""
    acx, acy = a.center
    bcx, bcy = b.center
    dx, dy = bcx - acx, bcy - acy
    shift = offset_idx * 18.0  # supaya beberapa garis yang sejajar tidak menumpuk

    # Jika jarak vertikal lebih dominan (atas <-> bawah)
    if abs(dy) >= abs(dx):
        if dy > 0:  # b di bawah a
            p0 = (acx + shift, a.y + a.h)
            p3 = (bcx + shift, b.y)
        else:       # b di atas a
            p0 = (acx + shift, a.y)
            p3 = (bcx + shift, b.y + b.h)
        mid_y = (p0[1] + p3[1]) / 2 + shift
        return [p0, (p0[0], mid_y), (p3[0], mid_y), p3]

    # Jika jarak horizontal lebih dominan (kiri <-> kanan)
    else:
        if dx > 0:  # b di kanan a
            p0 = (a.x + a.w, acy + shift)
            p3 = (b.x, bcy + shift)
        else:       # b di kiri a
            p0 = (a.x, acy + shift)
            p3 = (b.x + b.w, bcy + shift)
        mid_x = (p0[0] + p3[0]) / 2 + shift
        return [p0, (mid_x, p0[1]), (mid_x, p3[1]), p3]
