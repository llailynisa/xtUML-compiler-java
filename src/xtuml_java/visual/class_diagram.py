from __future__ import annotations

import textwrap
from typing import Dict, List, Tuple

from ..ir.model import Model, Operation, TypeRef, XtClass
from .layout import (LINE_H, DrawList, Ellipse, Line, Point, Rect, Text, clip_to_rect,
                     layered_layout, text_width)

HDR_FILL = "#DCE9FF"
ENUM_FILL = "#FFF1CC"
ASSOC_FILL = "#E6F7E6"
PAD = 12
MAX_BOX_WIDTH = 360.0
MAX_LINE_CHARS = 46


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
        self.title = [(line, bold) for text, bold in title for line in _wrap_lines(text)]
        self.sections = [[line for text in section for line in _wrap_lines(text)] for section in sections]
        self.fill = fill
        lines = [t for t, _ in self.title] + [l for s in self.sections for l in s]
        self.w = min(MAX_BOX_WIDTH, max(145.0, max((text_width(l) for l in lines), default=0) + 2 * PAD))
        self.hdr_h = len(self.title) * LINE_H + 10
        self.sec_h = [max(len(s), 1) * LINE_H + 8 for s in self.sections]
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


def _wrap_lines(text: str) -> List[str]:
    """Batasi lebar teks agar satu operasi panjang tidak melebarkan seluruh diagram."""
    if not text:
        return [""]
    return textwrap.wrap(
        text,
        width=MAX_LINE_CHARS,
        break_long_words=True,
        break_on_hyphens=False,
    ) or [""]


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


    primary_sizes = {n: (b.w, b.h) for n, b in boxes.items() if n not in assoc_names}
    edges = _layout_edges(model, list(primary_sizes.keys()))

    pos = layered_layout(primary_sizes, edges, h_gap=160, v_gap=200)
    for n, (x, y) in pos.items():
        boxes[n].x, boxes[n].y = x, y


    for r in model.relationships:
        if r.kind == "generalization" and r.supertype in boxes:
            sup = boxes[r.supertype]
            subs = [boxes[s] for s in r.subtypes if s in boxes]
            if len(subs) >= 2:
                gap = 64.0
                total_w = sum(b.w for b in subs) + gap * (len(subs) - 1)
                cur_x = sup.center[0] - total_w / 2
                target_y = max(b.y for b in subs)
                for b in subs:
                    b.x = cur_x
                    b.y = target_y
                    cur_x += b.w + gap

    row_boxes: List[_Box] = sorted((boxes[n] for n in pos), key=lambda b: (b.y, b.x))
    min_gap = 60.0
    changed = True
    while changed:
        changed = False
        for i in range(len(row_boxes)):
            for j in range(i + 1, len(row_boxes)):
                a, b = row_boxes[i], row_boxes[j]
                y_overlap = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
                if y_overlap > 0:
                    left, right = (a, b) if a.x <= b.x else (b, a)
                    if right.x < left.x + left.w + min_gap:
                        right.x = left.x + left.w + min_gap
                        changed = True

    placed: List[_Box] = [boxes[n] for n in pos]
    max_right = max((b.x + b.w for b in placed), default=0.0)



    for r in model.relationships:
        if r.kind == "associative" and r.assoc_class and r.assoc_class in boxes:
            ac = boxes[r.assoc_class]
            a = boxes.get(r.ends[0].class_name)
            b = boxes.get(r.ends[1].class_name)
            if a is None or b is None:
                continue
            mid_x = (a.center[0] + b.center[0]) / 2
            mid_y = (a.center[1] + b.center[1]) / 2
            candidates = [(mid_x, mid_y)]
            for radius in range(1, 9):
                step_x = (ac.w + 50) * radius
                step_y = (ac.h + 50) * radius
                candidates.extend([
                    (mid_x - step_x, mid_y),
                    (mid_x + step_x, mid_y),
                    (mid_x, mid_y - step_y),
                    (mid_x, mid_y + step_y),
                ])
            for cx, cy in candidates:
                ac.x, ac.y = cx - ac.w / 2, cy - ac.h / 2
                if not _overlaps_any(ac, placed, pad=24.0):
                    break
            else:
                ac.x = max_right + 80
                ac.y = max((item.y + item.h for item in placed), default=0.0) + 60
            placed.append(ac)

    dl = DrawList()
    deferred: List[tuple] = []


    used_label_rects: List[Tuple[float, float, float, float]] = [
        (b.x - 4, b.y - 4, b.x + b.w + 4, b.y + b.h + 4) for b in boxes.values()
    ]

    def defer(x: float, y: float, text: str, **kw) -> None:
        deferred.append((x, y, text, kw))


    parallel_edges: Dict[Tuple[str, str], int] = {}
    for r in model.relationships:
        if r.kind == "generalization":
            sup = boxes.get(r.supertype or "")
            if sup is None:
                continue
            subs = [boxes[s] for s in r.subtypes if s in boxes]
            if not subs:
                continue


            if len(subs) == 1:
                sub = subs[0]
                p_sub = sub.edge_point(sup.center)
                p_sup = sup.edge_point(sub.center)
                dl.arrow([p_sub, p_sup], head="hollow")
                mx, my = (p_sub[0] + p_sup[0]) / 2, (p_sub[1] + p_sup[1]) / 2
                defer(mx, my, r.rel_id, bold=True)
                continue


            sup_x = sup.center[0]
            sup_y = sup.y + sup.h
            sub_top_min = min(sub.y for sub in subs)
            branch_y = (sup_y + sub_top_min) / 2


            dl.arrow([(sup_x, branch_y), (sup_x, sup_y)], head="hollow")


            xs = [sub.center[0] for sub in subs]
            left_x, right_x = min(xs + [sup_x]), max(xs + [sup_x])
            dl.add(Line([(left_x, branch_y), (right_x, branch_y)]))


            for sub in subs:
                sx = sub.center[0]
                dl.add(Line([(sx, sub.y), (sx, branch_y)]))


            defer(sup_x, (sup_y + branch_y) / 2, r.rel_id, bold=True)
            continue

        a, b = boxes[r.ends[0].class_name], boxes[r.ends[1].class_name]
        if a is b:
            x, y = a.x + a.w, a.y + 20
            pts = [(x, y), (x + 45, y), (x + 45, y + 45), (x, y + 45)]
            dl.add(Line(pts))
            defer(x + 45, y + 22.5, r.rel_id, bold=True)
            continue


        edge_key = tuple(sorted((r.ends[0].class_name, r.ends[1].class_name)))
        edge_index = parallel_edges.get(edge_key, 0)
        parallel_edges[edge_key] = edge_index + 1
        offset_idx = 0 if edge_index == 0 else ((edge_index + 1) // 2) * (1 if edge_index % 2 else -1)
        other_boxes = [o for o in boxes.values() if o is not a and o is not b]
        pts = _ortho_path(a, b, offset_idx=offset_idx, obstacles=other_boxes)
        dl.add(Line(pts))


        mid = (
            (pts[1][0] + pts[2][0]) / 2 + offset_idx * 18,
            (pts[1][1] + pts[2][1]) / 2 + offset_idx * 12,
        )


        for end, p, q, sign in ((r.ends[0], pts[0], pts[1], 1), (r.ends[1], pts[-1], pts[-2], -1)):
            seg_len = _dist(p, q)

            ax, ay = _along(p, q, min(16.0, seg_len * 0.35))
            ox, oy = _perp_offset(p, q, str(end.multiplicity), sign, pad=8.0)
            defer(ax + ox, ay + oy, str(end.multiplicity), bold=True)


            if end.phrase:
                bx, by = _along(p, q, min(52.0, seg_len * 0.65))
                px, py = _perp_offset(p, q, end.phrase, sign, pad=10.0)
                defer(bx + px, by + py, end.phrase, italic=True, color="#555555")

        if r.assoc_class and r.assoc_class in boxes:
            ac = boxes[r.assoc_class]
            ac_pt = ac.edge_point(mid)
            elbow = (ac_pt[0] - 35 if ac_pt[0] > mid[0] else ac_pt[0] + 35, mid[1])
            dl.add(Line([ac_pt, elbow, mid], dash=True))
            dl.add(Ellipse(mid[0] - 3.5, mid[1] - 3.5, 7, 7, "#333333", "#333333"))

        defer(mid[0], mid[1], r.rel_id, bold=True)


    for b in boxes.values():
        b.draw(dl)


    for x, y, text, kw in deferred:
        w = text_width(text) + 6
        h = LINE_H + 2
        lx, ly = x, y
        candidates = [(lx, ly)]
        for radius in range(1, 6):
            delta_y = (LINE_H + 4) * radius
            delta_x = (w + 8) * radius
            candidates.extend([
                (lx, ly + delta_y),
                (lx, ly - delta_y),
                (lx + delta_x, ly),
                (lx - delta_x, ly),
            ])
        for candidate_x, candidate_y in candidates:
            rx0, ry0 = candidate_x - w / 2, candidate_y - h / 2
            rx1, ry1 = candidate_x + w / 2, candidate_y + h / 2
            if not any(rx0 < ux1 and rx1 > ux0 and ry0 < uy1 and ry1 > uy0 for ux0, uy0, ux1, uy1 in used_label_rects):
                lx, ly = candidate_x, candidate_y
                break
        used_label_rects.append((lx - w / 2, ly - h / 2, lx + w / 2, ly + h / 2))
        dl.label(lx, ly, text, **kw)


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


def _along(p: Point, q: Point, dist: float) -> Point:
    """Titik sejauh `dist` dari p menuju q."""
    d = _dist(p, q) or 1.0
    t = min(1.0, dist / d)
    return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t


def _perp_offset(p: Point, q: Point, text: str, sign: int, pad: float = 8.0) -> Point:
    """Geser tegak lurus dari garis p->q agar teks pas di samping garis."""
    d = _dist(p, q) or 1.0
    ux, uy = -(q[1] - p[1]) / d, (q[0] - p[0]) / d
    offset = pad + abs(ux) * text_width(text) / 2 + abs(uy) * LINE_H / 2
    return ux * offset * sign, uy * offset * sign


def _layout_edges(model, names):
    """Generalisasi + asosiasi (tanpa siklus), supaya kelas berelasi ditaruh berdekatan."""
    edges, adj = [], {n: [] for n in names}
    children = {n: set() for n in names}

    def reaches(src, dst):
        return src == dst or any(reaches(c, dst) for c in children[src])

    def add(u, v):
        if u in adj and v in adj and v not in children[u] and not reaches(v, u):
            children[u].add(v)
            edges.append((u, v))

    for r in model.relationships:
        if r.kind == "generalization" and r.supertype:
            for s in r.subtypes:
                add(r.supertype, s)
        pairs = ([(r.supertype, s) for s in r.subtypes] if r.kind == "generalization"
                 else [(r.ends[0].class_name, r.ends[1].class_name)])
        for a, b in pairs:
            if a in adj and b in adj:
                adj[a].append(b)
                adj[b].append(a)

    seen = set()
    for root in sorted(names, key=lambda n: -len(adj[n])):
        if root in seen:
            continue
        seen.add(root)
        queue = [root]
        for u in queue:
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    queue.append(v)
                    add(u, v)
    return edges


def _ortho_path(a, b, offset_idx=0, obstacles=()):
    """Jalur siku-siku yang menabrak kotak paling sedikit, lalu yang terpendek."""
    (acx, acy), (bcx, bcy) = a.center, b.center
    s = offset_idx * 18.0

    def hits(pts):
        n = 0
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            for o in (*obstacles, a, b):
                if (min(x1, x2) < o.x + o.w - 1 and max(x1, x2) > o.x + 1
                        and min(y1, y2) < o.y + o.h - 1 and max(y1, y2) > o.y + 1):
                    n += 1
        return n

    def length(pts):
        return sum(abs(x2 - x1) + abs(y2 - y1) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))

    paths = []
    y0 = a.y + a.h if bcy > acy else a.y
    y3 = b.y if bcy > acy else b.y + b.h
    mids = [(y0 + y3) / 2] + [v for o in (*obstacles, a, b) for v in (o.y - 30, o.y + o.h + 30)]
    for m in mids:
        p0y = a.y + a.h if m > acy else a.y
        p3y = b.y + b.h if m > bcy else b.y
        paths.append([(acx + s, p0y), (acx + s, m + s), (bcx + s, m + s), (bcx + s, p3y)])
    x0 = a.x + a.w if bcx > acx else a.x
    x3 = b.x if bcx > acx else b.x + b.w
    mids = [(x0 + x3) / 2] + [v for o in (*obstacles, a, b) for v in (o.x - 30, o.x + o.w + 30)]
    for m in mids:
        p0x = a.x + a.w if m > acx else a.x
        p3x = b.x + b.w if m > bcx else b.x
        paths.append([(p0x, acy + s), (m + s, acy + s), (m + s, bcy + s), (p3x, bcy + s)])
    return min(paths, key=lambda p: (hits(p), length(p)))