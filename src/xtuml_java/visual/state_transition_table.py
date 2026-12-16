"""Render state transition matrix as a DrawList for preview and image export."""
from __future__ import annotations

from typing import Optional

from ..ir.model import StateMachine
from .layout import DrawList, Line, Rect, Text, text_width

CELL_PAD_X = 14.0
CELL_H = 38.0
MIN_COL_W = 100.0


def build_state_transition_table(sm: Optional[StateMachine], class_name: str = "") -> DrawList:
    dl = DrawList()
    if sm is None or not sm.states:
        dl.add(Text(0, 0, f"State Transition Table: {class_name} (kosong)", anchor="nw", italic=True))
        return dl.normalize(margin=20)

    headers = ["State \\ Event", *(event.name for event in sm.events)]
    state_width = max(MIN_COL_W, text_width(headers[0]) + CELL_PAD_X * 2)
    event_widths = [
        max(MIN_COL_W, text_width(event.name) + CELL_PAD_X * 2, *(text_width(
            next((tr.target for tr in sm.transitions if tr.source == state.name and tr.event == event.name), "CH")
        ) + CELL_PAD_X * 2 for state in sm.states))
        for event in sm.events
    ]
    widths = [state_width, *event_widths]
    table_x, table_y = 20.0, 54.0
    title = f"State Transition Table — {class_name}" if class_name else "State Transition Table"
    dl.add(Text(table_x, 16, title, anchor="nw", bold=True))

    x_positions = [table_x]
    for width in widths:
        x_positions.append(x_positions[-1] + width)
    rows = len(sm.states) + 1
    table_w, table_h = sum(widths), rows * CELL_H
    dl.add(Rect(table_x, table_y, table_w, table_h, fill="#FFFFFF", outline="#64748B"))
    dl.add(Rect(table_x, table_y, table_w, CELL_H, fill="#E8EEF7", outline="#64748B"))
    for row in range(1, rows):
        y = table_y + row * CELL_H
        dl.add(Line([(table_x, y), (table_x + table_w, y)], color="#94A3B8"))
    for x in x_positions[1:-1]:
        dl.add(Line([(x, table_y), (x, table_y + table_h)], color="#94A3B8"))

    for col, label in enumerate(headers):
        cx = x_positions[col] + widths[col] / 2
        dl.add(Text(cx, table_y + CELL_H / 2, label, anchor="center", bold=True))
    for row, state in enumerate(sm.states, start=1):
        cy = table_y + row * CELL_H + CELL_H / 2
        dl.add(Text(x_positions[0] + widths[0] / 2, cy, state.name, anchor="center", bold=True))
        for col, event in enumerate(sm.events, start=1):
            target = next((tr.target for tr in sm.transitions if tr.source == state.name and tr.event == event.name), "CH")
            dl.add(Text(x_positions[col] + widths[col] / 2, cy, target, anchor="center"))
    return dl.normalize(margin=20)
