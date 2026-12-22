"""Aplikasi desktop Tkinter (Clean Light Modern): editor JSON -> compile -> pratinjau -> Simpan/Export."""
from __future__ import annotations

import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional, Sequence

from ..generator.emitter import GeneratedProject, generate_project, write_project
from ..ir.model import Model, TypeRef
from ..loader.json_loader import load_from_text
from ..loader.validator import ModelValidationError
from ..oal.translator import translate_action
from ..visual.class_diagram import build_class_diagram
from ..visual.export import save_all_diagrams, save_image
from ..visual.layout import DrawList
from ..visual.state_diagram import build_state_diagram
from .panels import (
    PALETTE,
    DiagramCanvasPanel,
    ErrorPanel,
    JavaPreviewPanel,
    JsonEditorPanel,
    StateDiagramPanel,
    get_mono_family,
    get_ui_family,
)


class JsonRulesDialog(tk.Toplevel):
    """Jendela panduan Aturan Format JSON & Sintaks OAL."""

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.title("Aturan Format JSON — xtuml2java")
        self.geometry("820x680")
        self.minsize(680, 520)
        self.configure(bg=PALETTE["bg_app"])
        self.transient(master)

        ui_font = get_ui_family(self)
        mono_font = get_mono_family(self)

        # Header
        header = tk.Frame(self, bg=PALETTE["bg_card"], padx=20, pady=14)
        header.pack(fill="x")
        tk.Label(
            header,
            text="Aturan Format JSON & Sintaks OAL",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_primary"],
            font=(ui_font, 13, "bold"),
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Masukan dapat berupa JSON xtUML atau UML 2.x XMI. Referensi model diperiksa sebelum kode dihasilkan.",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_secondary"],
            font=(ui_font, 9),
            wraplength=760,
            justify="left",
        ).pack(anchor="w", pady=(4, 0))

        tk.Frame(self, height=1, bg=PALETTE["border"]).pack(fill="x")

        # Scrollable body
        container = tk.Frame(self, bg=PALETTE["bg_app"])
        container.pack(fill="both", expand=True)

        canvas = tk.Canvas(container, bg=PALETTE["bg_app"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
        body = tk.Frame(canvas, bg=PALETTE["bg_app"], padx=20, pady=16)

        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        win_id = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Dukungan scroll dengan mouse wheel
        def _on_wheel(event: tk.Event) -> None:
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind_all("<MouseWheel>", _on_wheel)
        self.bind("<Destroy>", lambda _e: canvas.unbind_all("<MouseWheel>"))

        # Helper builder konten
        def add_section(title: str) -> tk.Frame:
            card = tk.Frame(
                body,
                bg=PALETTE["bg_card"],
                highlightthickness=1,
                highlightbackground=PALETTE["border"],
                padx=16,
                pady=14,
            )
            card.pack(fill="x", pady=(0, 12))
            tk.Label(
                card,
                text=title,
                bg=PALETTE["bg_card"],
                fg=PALETTE["accent"],
                font=(ui_font, 11, "bold"),
            ).pack(anchor="w", pady=(0, 8))
            return card

        def add_text(parent: tk.Frame, text: str, bold: bool = False) -> None:
            tk.Label(
                parent,
                text=text,
                bg=PALETTE["bg_card"],
                fg=PALETTE["text_primary"] if bold else PALETTE["text_secondary"],
                font=(ui_font, 9, "bold" if bold else "normal"),
                wraplength=730,
                justify="left",
            ).pack(anchor="w", pady=(0, 4))

        def add_code(parent: tk.Frame, code: str) -> None:
            box = tk.Frame(
                parent,
                bg=PALETTE["bg_subtle"],
                highlightthickness=1,
                highlightbackground=PALETTE["border"],
                padx=12,
                pady=8,
            )
            box.pack(fill="x", pady=(4, 8))
            tk.Label(
                box,
                text=code.strip(),
                bg=PALETTE["bg_subtle"],
                fg=PALETTE["text_primary"],
                font=(mono_font, 9),
                justify="left",
                anchor="w",
            ).pack(anchor="w")

        def add_table(parent: tk.Frame, headers: Sequence[str], rows: Sequence[Sequence[str]], widths: Sequence[int]) -> None:
                    tbl = tk.Frame(parent, bg=PALETTE["border"], padx=1, pady=1)
                    tbl.pack(fill="x", pady=(4, 8))
                    last_col = len(headers) - 1

                    def _bind_wrap(lbl: tk.Label) -> None:
                        lbl.bind(
                            "<Configure>",
                            lambda e, widget=lbl: widget.configure(wraplength=max(50, e.width - 20)),
                        )

                    for col_idx, h in enumerate(headers):
                        hdr_lbl = tk.Label(
                            tbl,
                            text=h,
                            bg=PALETTE["bg_subtle"],
                            fg=PALETTE["text_primary"],
                            font=(ui_font, 9, "bold"),
                            anchor="w",
                            justify="left",
                            padx=10,
                            pady=6,
                        )
                        hdr_lbl.grid(row=0, column=col_idx, sticky="nsew", padx=(0, 1), pady=(0, 1))
                        _bind_wrap(hdr_lbl)

                    for row_idx, row in enumerate(rows, start=1):
                        for col_idx, val in enumerate(row):
                            cell_lbl = tk.Label(
                                tbl,
                                text=val,
                                bg=PALETTE["bg_card"],
                                fg=PALETTE["text_secondary"],
                                font=(mono_font if col_idx == 0 else ui_font, 9),
                                anchor="nw",
                                justify="left",
                                padx=10,
                                pady=5,
                            )
                            cell_lbl.grid(row=row_idx, column=col_idx, sticky="nsew", padx=(0, 1), pady=(0, 1))
                            _bind_wrap(cell_lbl)

                    for col_idx, w in enumerate(widths):
                        tbl.columnconfigure(
                            col_idx,
                            minsize=w * 7,
                            weight=1 if col_idx == last_col else 0,
                        )       
                 # 1. Struktur Utama
        s1 = add_section("1. Struktur Utama JSON")
        add_table(
            s1,
            ["Field", "Tipe", "Wajib", "Keterangan"],
            [
                ["package", "string", "Ya", "Nama package Java hasil compile"],
                ["enums", "array", "Tidak", "Daftar enum yang bisa dipakai sebagai tipe atribut"],
                ["interfaces", "array", "Tidak", "Kontrak message untuk komunikasi antar-komponen"],
                ["classes", "array", "Ya", "Daftar class dalam domain model"],
                ["relationships", "array", "Ya", "Daftar relasi antar class"],
                ["scenario", "array of string", "Tidak", "Baris OAL yang dijalankan saat simulasi (Main)"],
            ],
            [16, 16, 8, 44],
        )

        # 2. Enum
        s2 = add_section("2. Enum")
        add_code(s2, '{ "name": "SlotStatus", "values": ["FREE", "OCCUPIED"] }')
        add_text(s2, "• Dipakai sebagai tipe atribut dengan format enum:SlotStatus.")
        add_text(s2, "• Nilainya ditulis di OAL sebagai SlotStatus::FREE.")

        # 3. Class, Atribut, Operasi, State Machine
        s3 = add_section("3. Class, Atribut, Operasi & State Machine")
        add_table(
            s3,
            ["Field", "Tipe", "Wajib", "Keterangan"],
            [
                ["name", "string", "Ya", "Nama class (PascalCase)"],
                ["key_letters", "string", "Ya", "Singkatan unik, dipakai di OAL (create object instance x of KEY;)"],
                ["is_abstract", "boolean", "Ya", "true = tidak bisa dibuat instance-nya secara langsung"],
                ["attributes", "array", "Ya", "Boleh kosong []"],
                ["operations", "array", "Ya", "Boleh kosong []"],
                ["ports", "array", "Tidak", "Port required/provided untuk interface message"],
                ["state_machine", "object", "Tidak", "Hanya untuk class aktif (punya siklus hidup / state machine)"],
            ],
            [16, 14, 8, 46],
        )

        add_text(s3, "Atribut & Tipe yang Diterima:", bold=True)
        add_code(s3, '{ "name": "capacity", "type": "integer" }')
        add_table(
            s3,
            ["Tipe", "Penulisan", "Contoh"],
            [
                ["Teks", "string", '"type": "string"'],
                ["Bilangan bulat", "integer", '"type": "integer"'],
                ["Boolean", "boolean", '"type": "boolean"'],
                ["Bilangan real", "real", '"type": "real"'],
                ["Tanggal", "date", '"type": "date"'],
                ["Timestamp", "timestamp", '"type": "timestamp"'],
                ["Enum", "enum:NamaEnum", '"type": "enum:SlotStatus"'],
                ["Referensi instance", "inst_ref:KEY", '"type": "inst_ref:VEH"'],
            ],
            [22, 24, 38],
        )
        add_text(s3, "• real dipetakan ke double.")
        add_text(s3, '• date dipetakan ke LocalDate; literal OAL ditulis date("YYYY-MM-DD").')
        add_text(s3, '• timestamp dipetakan ke Instant; literal OAL ditulis timestamp("YYYY-MM-DDTHH:MM:SSZ").')
        add_text(s3, "Catatan: Tipe unique_id, decimal, dan int tidak diterima.")

        add_text(s3, "Operasi:", bold=True)
        add_code(
            s3,
            """{
  "name": "hasStock",
  "params": [ { "name": "qty", "type": "integer" } ],
  "return_type": "boolean",
  "is_abstract": false,
  "body": [ "return (self.stock >= param.qty);" ]
}""",
        )
        add_text(s3, "• return_type: void atau salah satu tipe atribut yang didukung.")
        add_text(s3, "• body adalah array string, satu elemen per baris OAL.")
        add_text(s3, "• Operasi abstrak memakai \"is_abstract\": true dan \"body\": []. Subclass menimpanya dengan nama yang sama.")

        add_text(s3, "State Machine:", bold=True)
        add_code(
            s3,
            """"state_machine": {
  "initial": "Off",
  "states": [ { "name": "Off", "action": ["self.isOn = false;"] } ],
  "events": [ { "name": "Toggle", "params": [] } ],
  "transitions": [ { "source": "Off", "event": "Toggle", "target": "On" } ]
}""",
        )
        add_text(s3, "• initial harus nama state yang ada di states; action dijalankan saat memasuki state.")
        add_text(s3, "• Setiap event, source, dan target pada transitions harus terdaftar di events dan states.")
        add_text(s3, "• Tidak ada guard pada transisi. Pengecekan kondisi ditulis dengan if di dalam action lalu memicu event berbeda.")

        add_text(s3, "Interface, port, dan pengiriman message antar-komponen:", bold=True)
        add_code(s3, '''"interfaces": [{
  "name": "OrderService",
  "messages": [{
    "name": "CancelOrder",
    "params": [{"name": "orderId", "type": "string"}]
  }]
}]

// Di dalam class pengirim:
"ports": [{"name": "orders", "interface": "OrderService", "direction": "required"}]

// Dalam body operasi OAL:
send OrderService::CancelOrder(orderId: param.id);''')
        add_text(s3, "• Setiap interface mendefinisikan messages dan parameter bertipe. Port class harus menunjuk interface yang dikenal dan berarah required atau provided.")
        add_text(s3, "• send hanya diizinkan dari class dengan required port untuk interface tersebut. Pesan dipublikasikan ke antrean MessageBus; binding otomatis ke implementasi provided belum tersedia.")

        # 4. Relasi
        s4 = add_section("4. Relasi")
        add_text(s4, "Semua relasi memiliki rel_id (unik) dan kind. Nilai multiplicity valid: 1, 0..1, 0..*, 1..*.")
        add_code(
            s4,
            """// binary (tepat 2 elemen ends)
{
  "rel_id": "R1", "kind": "binary",
  "ends": [
    { "class_name": "ParkingLot", "multiplicity": "1", "phrase": "contains" },
    { "class_name": "ParkingSlot", "multiplicity": "0..*", "phrase": "is in" }
  ]
}

// associative: sama seperti binary, ditambah "assoc_class": "NamaClassAsosiasi"

// generalization: memakai supertype dan subtypes (minimal 1), tanpa ends
{ "rel_id": "R5", "kind": "generalization", "supertype": "Gate", "subtypes": ["EntryGate", "ExitGate"] }""",
        )

        # 5. Scenario (OAL)
        s5 = add_section("5. Scenario & Sintaks OAL")
        add_code(
            s5,
            """create object instance lot of LOT;
lot.name = "Central";
relate lot to slot across R1;
relate ord to prod across R3 using line;
generate Payment:Authorize() to pay;""",
        )
        add_text(s5, "• Variabel harus dibuat lebih dulu dengan create object instance atau select.")
        add_text(s5, "• Class abstrak tidak bisa diinstansiasi; buat instance dari subclass konkret (misalnya CARD, bukan PAY).")
        add_text(s5, "• Event ke diri sendiri (to self) diproses lebih dulu daripada event dari luar.")
        add_text(s5, "• Event yang tidak punya transisi pada state saat ini diabaikan dengan log [IGNORED].")

        # 6. Yang Divalidasi Compiler
        s6 = add_section("6. Pemeriksaan & Validasi Compiler")
        add_table(
            s6,
            ["Pemeriksaan", "Hasil"],
            [
                ["Tipe atribut tidak dikenal", "ERROR"],
                ["key_letters atau rel_id ganda", "ERROR"],
                ["Class di ends, subtype, atau assoc_class tidak ada", "ERROR"],
                ["Enum dipakai tapi tidak didefinisikan", "ERROR"],
                ["initial, source, target, atau event transisi tidak ada", "ERROR"],
                ["Multiplicity tidak valid (selain 1, 0..1, 0..*, 1..*)", "ERROR"],
                ["Instansiasi class abstrak / variabel belum dibuat", "ERROR"],
                ["Relasi, atribut, atau event tidak ada di OAL", "ERROR / TODO"],
            ],
            [62, 22],
        )

        # 7. Keterbatasan yang Diketahui
        s7 = add_section("7. Keterbatasan yang Diketahui")
        add_text(s7, "• Field JSON yang tidak dikenal (misalnya salah ketik state_machin) diabaikan tanpa peringatan.")
        add_text(s7, "• State yang tidak punya transisi masuk (tidak terjangkau) tidak diberi peringatan.")
        add_text(s7, "• Tipe real dan event dengan parameter belum diuji secara menyeluruh.")
        add_text(s7, "• Nama class, atribut, atau state yang sama dengan keyword Java belum diuji.")

        # Footer action bar
        tk.Frame(self, height=1, bg=PALETTE["border"]).pack(fill="x")
        footer = tk.Frame(self, bg=PALETTE["bg_card"], padx=20, pady=10)
        footer.pack(fill="x")

        ttk.Button(footer, text="Tutup", style="Primary.TButton", command=self.destroy).pack(side="right")


class XtumlApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("xtuml2java — xtUML to Java 17 Model Compiler")
        self.geometry("1420x860")
        self.minsize(1080, 680)
        self.configure(bg=PALETTE["bg_app"])

        self.model: Optional[Model] = None
        self.project: Optional[GeneratedProject] = None
        self.class_dl: Optional[DrawList] = None
        self.state_dls: Dict[str, DrawList] = {}
        self._rules_win: Optional[JsonRulesDialog] = None

        self._configure_styles()
        self._build()

    # ------------------------------------------------------------------ Tema & Styling
    def _configure_styles(self) -> None:
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        ui_font = get_ui_family(self)
        style.configure(".", font=(ui_font, 9), background=PALETTE["bg_app"], foreground=PALETTE["text_primary"])

        style.configure(
            "Primary.TButton",
            font=(ui_font, 9, "bold"),
            background=PALETTE["accent"],
            foreground="#FFFFFF",
            borderwidth=0,
            padding=(14, 7),
        )
        style.map(
            "Primary.TButton",
            background=[("active", PALETTE["accent_hover"]), ("disabled", "#93C5FD")],
            foreground=[("disabled", "#EFF6FF")],
        )

        style.configure(
            "Subtle.TButton",
            font=(ui_font, 9),
            background=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            bordercolor=PALETTE["border"],
            lightcolor=PALETTE["bg_card"],
            darkcolor=PALETTE["bg_card"],
            borderwidth=1,
            padding=(10, 6),
        )
        style.map(
            "Subtle.TButton",
            background=[("active", PALETTE["bg_subtle"]), ("disabled", PALETTE["bg_subtle"])],
            foreground=[("disabled", PALETTE["text_muted"])],
        )

        style.configure("Modern.TNotebook", background=PALETTE["bg_app"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        style.configure(
            "Modern.TNotebook.Tab",
            font=(ui_font, 9, "bold"),
            background=PALETTE["bg_subtle"],
            foreground=PALETTE["text_secondary"],
            padding=(16, 8),
            borderwidth=0,
        )
        style.map(
            "Modern.TNotebook.Tab",
            background=[("selected", PALETTE["bg_card"]), ("active", "#E2E8F0")],
            foreground=[("selected", PALETTE["accent"]), ("active", PALETTE["text_primary"])],
        )

        style.configure(
            "Treeview",
            font=(ui_font, 9),
            background=PALETTE["bg_card"],
            fieldbackground=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            rowheight=28,
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            font=(ui_font, 9, "bold"),
            background=PALETTE["bg_subtle"],
            foreground=PALETTE["text_secondary"],
            borderwidth=0,
            padding=(8, 6),
        )

        style.configure("TPanedwindow", background=PALETTE["bg_app"])
        style.configure("Sash", sashthickness=6, sashrelief="flat", background=PALETTE["bg_app"])

    # ------------------------------------------------------------------ Layout UI
    def _build(self) -> None:
        ui_font = get_ui_family(self)

        topbar = tk.Frame(self, bg=PALETTE["bg_card"], padx=16, pady=10)
        topbar.pack(fill="x")

        brand = tk.Frame(topbar, bg=PALETTE["bg_card"])
        brand.pack(side="left")
        tk.Label(
            brand,
            text="xtuml2java",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_primary"],
            font=(ui_font, 12, "bold"),
        ).pack(side="left")
        tk.Label(
            brand,
            text="  Model Compiler",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_muted"],
            font=(ui_font, 10),
        ).pack(side="left", pady=(2, 0))

        # Action group kanan: Simpan & Export
        right_actions = tk.Frame(topbar, bg=PALETTE["bg_card"])
        right_actions.pack(side="right")

        self.btn_save = ttk.Button(
            right_actions, text="Simpan Java…", style="Subtle.TButton", command=self.save_java, state="disabled"
        )
        self.btn_save.pack(side="left", padx=3)

        self.btn_exp = ttk.Button(
            right_actions, text="Export Diagram Aktif…", style="Subtle.TButton", command=self.export_active, state="disabled"
        )
        self.btn_exp.pack(side="left", padx=3)

        self.btn_exp_all = ttk.Button(
            right_actions, text="Export Semua Diagram…", style="Subtle.TButton", command=self.export_all, state="disabled"
        )
        self.btn_exp_all.pack(side="left", padx=(3, 0))

        # Action group tengah: Buka JSON, Aturan JSON, Compile
        center_actions = tk.Frame(topbar, bg=PALETTE["bg_card"])
        center_actions.pack(side="right", padx=(0, 18))

        ttk.Button(center_actions, text="Buka JSON…", style="Subtle.TButton", command=self.open_json).pack(side="left", padx=3)
        ttk.Button(center_actions, text="Aturan JSON", style="Subtle.TButton", command=self.show_json_rules).pack(side="left", padx=3)
        ttk.Button(center_actions, text="▶  Compile", style="Primary.TButton", command=self.compile).pack(side="left", padx=(10, 0))

        tk.Frame(self, height=1, bg=PALETTE["border"]).pack(fill="x")

        workspace = tk.Frame(self, bg=PALETTE["bg_app"], padx=14, pady=12)
        workspace.pack(fill="both", expand=True)

        pane = ttk.PanedWindow(workspace, orient="horizontal")
        pane.pack(fill="both", expand=True)

        self.editor = JsonEditorPanel(pane)
        pane.add(self.editor, weight=2)

        right_card = tk.Frame(pane, bg=PALETTE["bg_card"], highlightthickness=1, highlightbackground=PALETTE["border"])
        pane.add(right_card, weight=3)

        self.tabs = ttk.Notebook(right_card, style="Modern.TNotebook")
        self.tabs.pack(fill="both", expand=True)

        self.class_panel = DiagramCanvasPanel(self.tabs)
        self.state_panel = StateDiagramPanel(self.tabs)
        self.java_panel = JavaPreviewPanel(self.tabs)
        self.oal_panel = JavaPreviewPanel(
            self.tabs, title="Tampilan gabungan hasil terjemahan OAL", single_file=True
        )
        self.error_panel = ErrorPanel(self.tabs)

        self.tabs.add(self.class_panel, text="  Class Diagram  ")
        self.tabs.add(self.state_panel, text="  State Diagram  ")
        self.tabs.add(self.java_panel, text="  Kode Java  ")
        self.tabs.add(self.oal_panel, text="  Implementasi OAL  ")
        self.tabs.add(self.error_panel, text="  Log & Error  ")

        tk.Frame(self, height=1, bg=PALETTE["border"]).pack(fill="x", side="bottom")
        statusbar = tk.Frame(self, bg=PALETTE["bg_card"], padx=14, pady=6)
        statusbar.pack(fill="x", side="bottom")

        self.badge_var = tk.StringVar(value="SIAP")
        self.badge_lbl = tk.Label(
            statusbar,
            textvariable=self.badge_var,
            bg=PALETTE["accent_soft"],
            fg=PALETTE["accent"],
            font=(ui_font, 8, "bold"),
            padx=8,
            pady=2,
        )
        self.badge_lbl.pack(side="left", padx=(0, 10))

        self.status = tk.StringVar(value="Buka model JSON atau tempel kode JSON lalu tekan Compile (Ctrl+Enter).")
        tk.Label(
            statusbar,
            textvariable=self.status,
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_secondary"],
            font=(ui_font, 9),
        ).pack(side="left")

        tk.Label(
            statusbar,
            text="Shortcut: Ctrl + Enter untuk Compile",
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_muted"],
            font=(ui_font, 8),
        ).pack(side="right")

        self.bind("<Control-Return>", lambda _e: self.compile())

    def _set_status(self, message: str, state: str = "info") -> None:
        self.status.set(message)
        if state == "ok":
            self.badge_var.set("BERHASIL")
            self.badge_lbl.configure(bg=PALETTE["success_soft"], fg=PALETTE["success"])
        elif state == "error":
            self.badge_var.set("ERROR")
            self.badge_lbl.configure(bg=PALETTE["danger_soft"], fg=PALETTE["danger"])
        else:
            self.badge_var.set("SIAP")
            self.badge_lbl.configure(bg=PALETTE["accent_soft"], fg=PALETTE["accent"])

    def _set_actions(self, enabled: bool) -> None:
        st = "normal" if enabled else "disabled"
        for b in (self.btn_save, self.btn_exp, self.btn_exp_all):
            b.configure(state=st)

    # ------------------------------------------------------------------ Aksi
    def show_json_rules(self) -> None:
        if self._rules_win is not None and self._rules_win.winfo_exists():
            self._rules_win.lift()
            self._rules_win.focus_force()
            return
        self._rules_win = JsonRulesDialog(self)

    def open_json(self) -> None:
        path = filedialog.askopenfilename(
            title="Buka model JSON atau UML XMI",
            filetypes=[("Model JSON / UML XMI", "*.json *.xmi *.xml"), ("Semua berkas", "*.*")],
        )
        if not path:
            return
        try:
            self.editor.set_text(Path(path).read_text(encoding="utf-8"))
            self._set_status(f"Berkas dimuat: {path}", "info")
        except OSError as ex:
            messagebox.showerror("Gagal membuka berkas", str(ex))

    def compile(self) -> None:
        """Pipa kompilasi in-memory. Tidak menulis apa pun ke disk."""
        self._set_actions(False)
        self.model = self.project = self.class_dl = None
        try:
            result = load_from_text(self.editor.get_text())
            if not result.ok:
                self._show_failure(result.errors)
                return
            self.model = result.model
            self.project = generate_project(self.model)
            self.class_dl = build_class_diagram(self.model)
            self.state_dls = {
                c.name: build_state_diagram(c.state_machine, c.name)
                for c in self.model.classes
                if c.state_machine is not None
            }
        except Exception as ex:
            self._show_failure([ModelValidationError("$", f"kesalahan internal: {ex}")])
            traceback.print_exc()
            return

        if self.project.todos:
            oal_errors = list(result.errors)
            for todo in self.project.todos:
                if ": " in todo:
                    loc, detail = todo.split(": ", 1)
                else:
                    loc, detail = "oal", todo
                oal_errors.append(ModelValidationError(loc, detail, severity="error"))
            self._show_failure(oal_errors)
            return

        self.class_panel.show(self.class_dl)
        self.state_panel.set_diagrams(
            self.state_dls,
            {c.name: c for c in self.model.classes if c.state_machine is not None},
        )
        self.java_panel.set_files(self.project.files, preferred="Main.java")
        self.oal_panel.set_code(self._build_oal_preview(self.model))
        self.error_panel.show_errors(
            result.errors,
            [],
            f"Compile berhasil: {len(self.project.files)} file Java, {len(self.state_dls)} state diagram.",
        )
        self._set_actions(True)
        self._set_status(
            f"Package '{self.model.package}' siap ({len(self.project.files)} file Java). Klik Simpan/Export untuk menulis ke disk.",
            "ok",
        )
        self.tabs.select(self.class_panel)

    def _show_failure(self, errors: List[ModelValidationError]) -> None:
        self.class_panel.show(None)
        self.state_panel.set_diagrams({})
        self.java_panel.set_files({})
        self.oal_panel.set_code("")
        self.error_panel.show_errors(errors)
        self.tabs.select(self.error_panel)
        n_err = sum(1 for e in errors if e.severity == "error")
        self._set_status(f"Compile gagal dengan {n_err} error. Periksa tab Log & Error.", "error")

    @staticmethod
    def _build_oal_preview(model: Model) -> str:
        """Gabungkan Java hasil terjemahan semua body OAL ke satu tampilan."""
        snippets: Dict[str, str] = {}
        for cls in model.classes:
            for op in cls.operations:
                if op.is_abstract or not op.body:
                    continue
                result = translate_action(
                    model, op.body, cls=cls,
                    params={param.name: param.type for param in op.params},
                    return_type=op.return_type, kind="operation", indent=0,
                )
                snippets[f"{cls.name}.{op.name} (operasi)"] = "\n".join(result.lines)
            if cls.state_machine:
                for state in cls.state_machine.states:
                    if not state.action:
                        continue
                    # State action dapat memakai rcvd_evt.<param>. Kumpulkan
                    # parameter dari event yang transisinya masuk ke state ini,
                    # sama seperti yang dilakukan generator state machine.
                    incoming_events = {
                        transition.event
                        for transition in cls.state_machine.transitions
                        if transition.target == state.name
                    }
                    event_params: Dict[str, TypeRef] = {}
                    for event_name in incoming_events:
                        event = next(
                            (
                                item
                                for item in cls.state_machine.events
                                if item.name == event_name or item.label == event_name
                            ),
                            None,
                        )
                        if event:
                            for param in event.params:
                                event_params[param.name] = param.type
                    result = translate_action(
                        model,
                        state.action,
                        cls=cls,
                        params=event_params,
                        kind="state",
                        indent=0,
                    )
                    snippets[f"{cls.name}.{state.name} (aksi state)"] = "\n".join(result.lines)
        if model.scenario:
            result = translate_action(model, model.scenario, kind="scenario", indent=0)
            snippets["Scenario"] = "\n".join(result.lines)
        if not snippets:
            return "// Model ini belum memiliki body OAL untuk diterjemahkan."
        sections = [
            "// Implementasi Java hasil terjemahan OAL.",
            "// Potongan dikelompokkan menurut konteks asalnya; ini pratinjau gabungan, bukan berkas mandiri untuk javac.",
        ]
        for name, code in snippets.items():
            sections.extend(["", f"// --- {name} ---", code])
        return "\n".join(sections)

    def save_java(self) -> None:
        if not self.project:
            return
        folder = filedialog.askdirectory(title="Pilih folder keluaran (mis. out/)")
        if not folder:
            return
        try:
            written = write_project(self.project, folder)
        except OSError as ex:
            messagebox.showerror("Gagal menyimpan", str(ex))
            return
        self._set_status(f"File {written[0].name} disimpan di {written[0].parent}", "ok")
        messagebox.showinfo(
            "Tersimpan",
            f"File disimpan di:\n{written[0]}\n\n"
            f"Kompilasi: javac {written[0].parent.name}/Main.java\nJalankan: java {self.project.package}.Main",
        )

    def export_active(self) -> None:
        idx = self.tabs.index(self.tabs.select())
        if idx == 1 and self.state_panel.current is not None:
            dl, base = self.state_panel.current, self.state_panel.current_export_name
        elif self.class_dl is not None:
            dl, base = self.class_dl, "class_diagram"
        else:
            return
        path = filedialog.asksaveasfilename(
            title="Export diagram",
            initialfile=base,
            defaultextension=".png",
            filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg")],
        )
        if not path:
            return
        try:
            save_image(dl, path)
            self._set_status(f"Diagram diekspor ke: {path}", "ok")
        except Exception as ex:
            messagebox.showerror("Gagal export", str(ex))

    def export_all(self) -> None:
        if not self.model:
            return
        folder = filedialog.askdirectory(title="Pilih folder untuk semua diagram")
        if not folder:
            return
        fmt = "png" if messagebox.askyesno("Format", "Gunakan PNG?\n(Pilih 'No' untuk JPG)") else "jpg"
        try:
            files = save_all_diagrams(self.model, folder, fmt)
            self._set_status(f"{len(files)} gambar diekspor ke {folder}", "ok")
        except Exception as ex:
            messagebox.showerror("Gagal export", str(ex))


def run_gui() -> int:
    app = XtumlApp()
    app.mainloop()
    return 0
