"""
NQSTV File Organizer — Redesigned UI
Organizes project files into: BIDS, COST PLAN, DRAWINGS, TAKE-OFF, GENERAL
"""

import os
import re
import shutil
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from pathlib import Path
from datetime import datetime

# ─── Classification Rules ────────────────────────────────────────────────────

DRAWING_DISCIPLINES = {
    "ARCHITECTURAL-INTERIOR DESIGN": [
        r'\bAR\b', r'\bA\b', r'architectural', r'floor.?plan', r'\bdoor', r'\bwindow',
        r'\bID\b', r'interior.?design', r'perspective', r'elevation', r'facade',
        r'reflected.?ceiling', r'rcp', r'finish', r'furniture', r'layout'
    ],
    "ELECTRICAL-ELECTRONICS": [
        r'\bE\b', r'\bECE\b', r'\bEE\b', r'\bSEC\b', r'electrical', r'electronic',
        r'security', r'cctv', r'lightning', r'power', r'lighting', r'panel',
        r'communication', r'data', r'tel'
    ],
    "FIRE PROTECTION": [
        r'\bFP\b', r'\bF\b', r'fire.?protection', r'sprinkler', r'suppression',
        r'alarm', r'detection', r'standpipe'
    ],
    "MECHANICAL": [
        r'\bM\b', r'\bMECH\b', r'mechanical', r'hvac', r'ventilation', r'aircon',
        r'air.?conditioning', r'exhaust', r'supply.?air'
    ],
    "PLUMBING": [
        r'\bP\b', r'\bPL\b', r'\bD\b', r'plumbing', r'drainage', r'sanitary',
        r'water.?supply', r'sewage', r'sewer', r'storm', r'grease.?trap'
    ],
    "STRUCTURAL": [
        r'\bST\b', r'\bS\b', r'\bSTRUC\b', r'\bCW\b', r'structural', r'civil',
        r'foundation', r'beam', r'column', r'slab', r'footing', r'rebar',
        r'reinforcement', r'framing'
    ],
}

TAKEOFF_KEYWORDS = [
    r'take.?off', r'\bTO\b', r'\bMTO\b', r'\bQTO\b', r'material.?take',
    r'quantity.?take', r'take_off', r'takeoff'
]

COSTPLAN_KEYWORDS = [
    r'cost.?plan', r'\bCP\b', r'\bBOQ\b', r'\bBOM\b',
    r'bill.?of.?quantity', r'bill.?of.?material', r'estimate', r'budget'
]

BID_KEYWORDS      = [r'\bbid\b', r'bid.?bulletin', r'bidder', r'evaluation', r'bid_']
PROPOSAL_KEYWORDS = [r'proposal', r'propos']
BILLING_KEYWORDS  = [r'billing', r'invoice', r'payment']

GENERAL_KEYWORDS = [
    r'query', r'quotation', r'quote', r'\.zip$', r'\.rar$', r'\.7z$',
    r'transmittal', r'minutes', r'memo', r'letter', r'correspondence'
]

DATE_FOLDER_PATTERN = re.compile(
    r'^\d{2}[-_.]\d{2}[-_.]\d{2,4}$|'
    r'^\d{4}[-_.]\d{2}[-_.]\d{2}$|'
    r'^\[\d{2}[-_.]\d{2}[-_.]\d{2,4}\]$|'
    r'^\d{6,8}$'
)

DRAWING_FOLDER_NAMES = re.compile(r'drawing|plan|dwg|blueprint|sheet', re.IGNORECASE)
TAKEOFF_FOLDER_NAMES = re.compile(r'take.?off|takeoff|MTO|QTO|\bTO\b', re.IGNORECASE)
SANITARY_FOLDER      = re.compile(r'sanitary|plumbing', re.IGNORECASE)
FIRE_FOLDER          = re.compile(r'fire.?protection|fire|sprinkler', re.IGNORECASE)


def matches_any(text, patterns, flags=re.IGNORECASE):
    return any(re.search(p, text, flags) for p in patterns)


def classify_drawing_discipline(name):
    for disc, patterns in DRAWING_DISCIPLINES.items():
        if matches_any(name, patterns):
            return disc
    return None


def is_date_folder(name):
    return bool(DATE_FOLDER_PATTERN.match(name.strip('[]')))


# ─── Core Organizer ──────────────────────────────────────────────────────────

class FileOrganizer:
    def __init__(self, source_dir, dest_dir, staff_name,
                 include_proposals=False, include_billings=False,
                 dry_run=False, log_callback=None):
        self.source   = Path(source_dir)
        self.dest     = Path(dest_dir)
        self.staff    = staff_name
        self.inc_prop = include_proposals
        self.inc_bill = include_billings
        self.dry_run  = dry_run
        self.log      = log_callback or print
        self.ops      = []
        self.skipped  = []

    def _copy(self, src: Path, dst: Path):
        if self.dry_run:
            self.log(("DRY", src.name, str(dst.relative_to(self.dest))))
            self.ops.append(("DRY-COPY", src, dst))
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            stem, suf = dst.stem, dst.suffix
            dst = dst.parent / f"{stem}_dup{suf}"
        shutil.copy2(src, dst)
        self.log(("OK", src.name, str(dst.relative_to(self.dest))))
        self.ops.append(("COPY", src, dst))

    def _dest_path(self, *parts):
        return self.dest.joinpath(*parts)

    def _takeoff_dest(self):
        return self._dest_path("TAKE-OFF", self.staff)

    def _classify_file(self, file: Path, parent_chain: list):
        fname      = file.stem.lower()
        ext        = file.suffix.lower()
        date_parts = [p for p in parent_chain if is_date_folder(p)]

        if self.inc_prop and matches_any(file.name, PROPOSAL_KEYWORDS):
            return "PROPOSALS", Path()
        if self.inc_bill and matches_any(file.name, BILLING_KEYWORDS):
            return "BILLINGS", Path()
        if matches_any(file.name, BID_KEYWORDS):
            return "BIDS", Path()
        if matches_any(file.name, COSTPLAN_KEYWORDS):
            sub = "SUBMITTED" if re.search(r'final|submitted|approved|summary', fname) else "DRAFTS"
            return "COST PLAN", Path(sub)
        if matches_any(file.name, TAKEOFF_KEYWORDS):
            disc = classify_drawing_discipline(file.name)
            return "TAKE-OFF", Path(disc) if disc else Path()

        disc = classify_drawing_discipline(file.name)
        if disc:
            date_sub = Path(*date_parts) if date_parts else Path()
            return "DRAWINGS", Path(disc) / date_sub

        parent_str = " ".join(parent_chain)
        disc = classify_drawing_discipline(parent_str)
        if disc:
            date_sub = Path(*date_parts) if date_parts else Path()
            return "DRAWINGS", Path(disc) / date_sub

        if matches_any(file.name, GENERAL_KEYWORDS) or ext in ('.zip', '.rar', '.7z'):
            return "GENERAL", Path()
        if ext in ('.pdf', '.dwg', '.dxf', '.rvt', '.rfa', '.nwd'):
            base = Path("DRAWINGS-MISC")
            return "GENERAL", base / Path(*parent_chain) if parent_chain else base

        return "GENERAL", Path("OTHERS")

    def _walk_and_classify(self):
        results = []

        def recurse(folder, chain):
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'):
                    continue
                if item.is_dir():
                    name = item.name
                    nc   = chain + [name]
                    if TAKEOFF_FOLDER_NAMES.search(name):
                        recurse_as_takeoff(item, nc)
                    elif DRAWING_FOLDER_NAMES.search(name):
                        recurse_as_drawings(item, nc)
                    elif SANITARY_FOLDER.search(name):
                        recurse_as_disc(item, nc, "PLUMBING")
                    elif FIRE_FOLDER.search(name):
                        recurse_as_disc(item, nc, "FIRE PROTECTION")
                    else:
                        recurse(item, nc)
                else:
                    cat, sub = self._classify_file(item, chain)
                    results.append((item, cat, sub, chain))

        def recurse_as_takeoff(folder, chain):
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'): continue
                if item.is_dir():
                    recurse_as_takeoff(item, chain + [item.name])
                else:
                    disc = classify_drawing_discipline(item.name) or \
                           classify_drawing_discipline(" ".join(chain))
                    sub  = Path(disc) if disc else Path()
                    dp   = [p for p in chain if is_date_folder(p)]
                    if dp: sub = sub / Path(*dp)
                    results.append((item, "TAKE-OFF", sub, chain))

        def recurse_as_drawings(folder, chain):
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'): continue
                if item.is_dir():
                    recurse_as_drawings(item, chain + [item.name])
                else:
                    disc = classify_drawing_discipline(item.name) or \
                           classify_drawing_discipline(" ".join(chain)) or "MISC"
                    dp   = [p for p in chain if is_date_folder(p)]
                    sub  = Path(disc) / (Path(*dp) if dp else Path())
                    results.append((item, "DRAWINGS", sub, chain))

        def recurse_as_disc(folder, chain, disc):
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'): continue
                if item.is_dir():
                    recurse_as_disc(item, chain + [item.name], disc)
                else:
                    dp  = [p for p in chain if is_date_folder(p)]
                    sub = Path(disc) / (Path(*dp) if dp else Path())
                    results.append((item, "DRAWINGS", sub, chain))

        recurse(self.source, [])
        return results

    def run(self):
        self.log(("HEAD", f"Source : {self.source}", ""))
        self.log(("HEAD", f"Dest   : {self.dest}", ""))
        self.log(("HEAD", f"Staff  : {self.staff}", ""))
        self.log(("HEAD", f"Mode   : {'DRY RUN' if self.dry_run else 'LIVE'}", ""))

        results = self._walk_and_classify()
        self.log(("INFO", f"Found {len(results)} file(s) to process.", ""))

        for file, cat, sub, chain in results:
            if cat == "TAKE-OFF":
                base = self._takeoff_dest() / sub
            elif cat in ("PROPOSALS", "BILLINGS"):
                base = self._dest_path(cat)
            else:
                base = self._dest_path(cat) / sub
            self._copy(file, base / file.name)

        self.log(("DONE", f"Done — {len(self.ops)} operation(s).", ""))
        return self.ops


# ─── Design Tokens ───────────────────────────────────────────────────────────

BG        = "#111318"
SURFACE   = "#1c1f2b"
CARD      = "#252837"
BORDER    = "#2e3145"
ACCENT    = "#4b7bec"
ACCENT_HV = "#3d6bda"
SUCCESS   = "#2ecc71"
WARNING   = "#f39c12"
DANGER    = "#e74c3c"
INFO_BG   = "#1a2744"
SUCCESS_BG= "#0d2e1e"
WARNING_BG= "#2e1f00"
DANGER_BG = "#2e0e0e"
TEXT      = "#e8eaf0"
SUBTEXT   = "#8b8fa8"
HINT      = "#555870"
FONT_MONO = ("Consolas", 9)
FONT_UI   = ("Segoe UI", 10)
FONT_SM   = ("Segoe UI", 9)
FONT_H    = ("Segoe UI Semibold", 10)
FONT_TITLE= ("Segoe UI Semibold", 13)

CAT_COLORS = {
    "DRAWINGS":   (INFO_BG,    "#4b7bec"),
    "TAKE-OFF":   (SUCCESS_BG, "#2ecc71"),
    "COST PLAN":  (WARNING_BG, "#f39c12"),
    "BIDS":       (DANGER_BG,  "#e74c3c"),
    "GENERAL":    (CARD,       SUBTEXT),
    "PROPOSALS":  (CARD,       SUBTEXT),
    "BILLINGS":   (CARD,       SUBTEXT),
    "HEAD":       (BG,         SUBTEXT),
    "INFO":       (BG,         SUBTEXT),
    "DONE":       (BG,         SUCCESS),
    "OK":         (BG,         SUCCESS),
    "DRY":        (BG,         "#4b7bec"),
}

STAFF_LIST = [
    ("2017-001", "CES"),
    ("2020-002", "LYNNE"),
    ("2021-003", "MONIQUE"),
    ("2022-005", "PJ"),
    ("2022-006", "NIKKI"),
    ("2023-007", "RUSELLE"),
    ("2023-008", "LJ"),
    ("2023-011", "JUNE REY"),
    ("2023-014", "JHUN"),
    ("2026-022", "CHESTER"),
]


# ─── Reusable Widgets ────────────────────────────────────────────────────────

class FlatEntry(tk.Frame):
    """Single-line path field with a browse button."""
    def __init__(self, parent, var, browse_cmd, **kwargs):
        super().__init__(parent, bg=BG, **kwargs)
        self.entry = tk.Entry(
            self, textvariable=var, bg=CARD, fg=TEXT,
            insertbackground=TEXT, font=("Consolas", 9),
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=ACCENT
        )
        self.entry.pack(side="left", fill="x", expand=True,
                        ipady=6, ipadx=8, padx=(0, 6))
        btn = tk.Button(
            self, text="…", command=browse_cmd,
            bg=CARD, fg=TEXT, font=FONT_SM, relief="flat",
            bd=0, cursor="hand2", padx=10, pady=5,
            activebackground=ACCENT, activeforeground="white"
        )
        btn.pack(side="left")
        btn.bind("<Enter>", lambda e: btn.config(bg=ACCENT))
        btn.bind("<Leave>", lambda e: btn.config(bg=CARD))


class SectionLabel(tk.Label):
    def __init__(self, parent, text, **kwargs):
        super().__init__(parent, text=text, font=FONT_H,
                         bg=BG, fg=SUBTEXT, **kwargs)


class ToggleSwitch(tk.Frame):
    """Pill toggle with label."""
    def __init__(self, parent, text, var, **kwargs):
        super().__init__(parent, bg=SURFACE, **kwargs)
        self.var = var
        tk.Label(self, text=text, font=FONT_UI,
                 bg=SURFACE, fg=TEXT).pack(side="left", padx=(10, 0), pady=6)
        self.knob = tk.Canvas(self, width=38, height=20,
                              bg=SURFACE, highlightthickness=0, cursor="hand2")
        self.knob.pack(side="right", padx=10)
        self.knob.bind("<Button-1>", self._toggle)
        self._draw()

    def _draw(self):
        self.knob.delete("all")
        on  = self.var.get()
        bg  = ACCENT if on else BORDER
        self.knob.create_oval(1, 1, 19, 19, fill=bg, outline="")
        self.knob.create_oval(20, 1, 38, 19, fill=bg, outline="")
        self.knob.create_rectangle(10, 1, 29, 19, fill=bg, outline="")
        cx = 28 if on else 10
        self.knob.create_oval(cx - 7, 3, cx + 7, 17, fill="white", outline="")

    def _toggle(self, _=None):
        self.var.set(not self.var.get())
        self._draw()


# ─── Main App ────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NQSTV File Organizer")
        self.configure(bg=BG)
        self.geometry("1040x680")
        self.minsize(820, 560)
        self.resizable(True, True)
        self._stats = {"files": 0, "cats": set()}
        self._build()

    # ── Build UI ─────────────────────────────────────────────────────────────

    def _build(self):
        self._topbar()
        pane = tk.Frame(self, bg=BG)
        pane.pack(fill="both", expand=True)
        self._sidebar(pane)
        self._logpanel(pane)
        self._statusbar()

    def _topbar(self):
        bar = tk.Frame(self, bg=SURFACE, pady=0)
        bar.pack(fill="x")

        # left: logo
        left = tk.Frame(bar, bg=SURFACE)
        left.pack(side="left", padx=18, pady=10)
        tk.Label(left, text="NQSTV", font=("Segoe UI Black", 15),
                 bg=SURFACE, fg=ACCENT).pack(side="left")
        tk.Label(left, text="  File Organizer", font=("Segoe UI", 13),
                 bg=SURFACE, fg=TEXT).pack(side="left")

        # right: version + dry badge
        right = tk.Frame(bar, bg=SURFACE)
        right.pack(side="right", padx=18)
        self.dry_badge = tk.Label(
            right, text="  DRY RUN  ", font=FONT_SM,
            bg=WARNING_BG, fg=WARNING, padx=6, pady=2
        )
        self.dry_badge.pack(side="right", padx=(8, 0))
        tk.Label(right, text=f"v1.0  ·  {datetime.now():%Y}",
                 font=FONT_SM, bg=SURFACE, fg=HINT).pack(side="right")

        # separator
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

    def _sidebar(self, parent):
        side = tk.Frame(parent, bg=BG, width=300)
        side.pack(side="left", fill="y", padx=(16, 0), pady=16)
        side.pack_propagate(False)

        # Source
        SectionLabel(side, "SOURCE FOLDER").pack(anchor="w", pady=(0, 4))
        self.src_var = tk.StringVar()
        FlatEntry(side, self.src_var, self._browse_src).pack(fill="x", pady=(0, 12))

        # Destination
        SectionLabel(side, "DESTINATION FOLDER").pack(anchor="w", pady=(0, 4))
        self.dst_var = tk.StringVar()
        FlatEntry(side, self.dst_var, self._browse_dst).pack(fill="x", pady=(0, 12))

        # Staff
        SectionLabel(side, "ASSIGN TO STAFF").pack(anchor="w", pady=(0, 6))
        self._staff_list(side)

        # Separator
        tk.Frame(side, bg=BORDER, height=1).pack(fill="x", pady=12)

        # Options
        SectionLabel(side, "OPTIONS").pack(anchor="w", pady=(0, 6))
        self.opt_prop = tk.BooleanVar()
        self.opt_bill = tk.BooleanVar()
        self.opt_dry  = tk.BooleanVar(value=True)
        for text, var in [
            ("Include Proposals", self.opt_prop),
            ("Include Billings",  self.opt_bill),
            ("Dry Run (preview)", self.opt_dry),
        ]:
            t = ToggleSwitch(side, text, var)
            t.pack(fill="x", pady=2)
        self.opt_dry.trace_add("write", self._update_dry_badge)

        # Separator
        tk.Frame(side, bg=BORDER, height=1).pack(fill="x", pady=12)

        # Run
        self.run_btn = tk.Button(
            side, text="▶  Run Organizer", command=self._run,
            bg=ACCENT, fg="white", font=("Segoe UI Semibold", 11),
            relief="flat", bd=0, cursor="hand2", pady=10,
            activebackground=ACCENT_HV, activeforeground="white"
        )
        self.run_btn.pack(fill="x", pady=(0, 4))
        self.run_btn.bind("<Enter>", lambda e: self.run_btn.config(bg=ACCENT_HV))
        self.run_btn.bind("<Leave>", lambda e: self.run_btn.config(bg=ACCENT))

        clear_btn = tk.Button(
            side, text="🗑  Clear Log", command=self._clear_log,
            bg=CARD, fg=SUBTEXT, font=FONT_SM,
            relief="flat", bd=0, cursor="hand2", pady=6,
            activebackground=BORDER, activeforeground=TEXT
        )
        clear_btn.pack(fill="x")

    def _staff_list(self, parent):
        outer = tk.Frame(parent, bg=BORDER, pady=1, padx=1)
        outer.pack(fill="x", pady=(0, 6))

        canvas = tk.Canvas(outer, bg=CARD, highlightthickness=0, height=160)
        sb     = tk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        self.staff_frame = tk.Frame(canvas, bg=CARD)
        win = canvas.create_window((0, 0), window=self.staff_frame, anchor="nw")

        def _resize(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfig(win, width=canvas.winfo_width())
        self.staff_frame.bind("<Configure>", _resize)
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win, width=e.width))

        self._staff_rows = []
        self._selected_staff_idx = tk.IntVar(value=0)
        for i, (sid, name) in enumerate(STAFF_LIST):
            self._add_staff_row(i, sid, name)

        # Add custom staff
        add_frame = tk.Frame(parent, bg=BG)
        add_frame.pack(fill="x", pady=(0, 4))
        self.custom_entry = tk.Entry(
            add_frame, bg=CARD, fg=TEXT, insertbackground=TEXT,
            font=FONT_UI, relief="flat", bd=0,
            highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=ACCENT
        )
        self.custom_entry.pack(side="left", fill="x", expand=True,
                               ipady=5, ipadx=6, padx=(0, 6))
        self.custom_entry.insert(0, "New staff name…")
        self.custom_entry.config(fg=HINT)
        self.custom_entry.bind("<FocusIn>",
            lambda e: (self.custom_entry.delete(0, "end"),
                       self.custom_entry.config(fg=TEXT))
            if self.custom_entry.get() == "New staff name…" else None)

        add_btn = tk.Button(
            add_frame, text="+ Add", command=self._add_staff,
            bg=CARD, fg=TEXT, font=FONT_SM, relief="flat",
            bd=0, cursor="hand2", padx=10, pady=5,
            activebackground=ACCENT, activeforeground="white"
        )
        add_btn.pack(side="left")
        add_btn.bind("<Enter>", lambda e: add_btn.config(bg=ACCENT, fg="white"))
        add_btn.bind("<Leave>", lambda e: add_btn.config(bg=CARD, fg=TEXT))

    def _add_staff_row(self, idx, sid, name):
        initials = "".join(w[0] for w in name.split()[:2]).upper()
        row = tk.Frame(self.staff_frame, bg=CARD, cursor="hand2")
        row.pack(fill="x")

        avatar = tk.Label(row, text=initials, font=("Segoe UI Semibold", 9),
                          bg=BORDER, fg=SUBTEXT, width=3, pady=4)
        avatar.pack(side="left", padx=(8, 8), pady=4)

        name_lbl = tk.Label(row, text=name, font=FONT_UI, bg=CARD, fg=TEXT, anchor="w")
        name_lbl.pack(side="left", fill="x", expand=True)

        id_lbl = tk.Label(row, text=sid, font=FONT_SM, bg=CARD, fg=HINT)
        id_lbl.pack(side="right", padx=8)

        sep = tk.Frame(self.staff_frame, bg=BORDER, height=1)
        sep.pack(fill="x")

        widgets = [row, avatar, name_lbl, id_lbl]
        self._staff_rows.append((widgets, sid, name))

        def select(i=idx):
            self._selected_staff_idx.set(i)
            self._refresh_staff_highlight()
        for w in [row, avatar, name_lbl, id_lbl]:
            w.bind("<Button-1>", lambda e, i=idx: select(i))

        if idx == 0:
            self._refresh_staff_highlight()

    def _refresh_staff_highlight(self):
        sel = self._selected_staff_idx.get()
        for i, (widgets, sid, name) in enumerate(self._staff_rows):
            row, avatar, name_lbl, id_lbl = widgets
            if i == sel:
                for w in [row, name_lbl, id_lbl]:
                    w.config(bg=INFO_BG)
                avatar.config(bg=ACCENT, fg="white")
                name_lbl.config(fg=ACCENT, font=("Segoe UI Semibold", 10))
                id_lbl.config(fg=ACCENT, bg=INFO_BG)
            else:
                for w in [row, name_lbl, id_lbl]:
                    w.config(bg=CARD)
                avatar.config(bg=BORDER, fg=SUBTEXT)
                name_lbl.config(fg=TEXT, font=FONT_UI)
                id_lbl.config(fg=HINT, bg=CARD)
        # update status bar
        if hasattr(self, 'status_staff'):
            _, name = self._get_selected_staff()
            self.status_staff.config(text=f"Staff: {name}")

    def _logpanel(self, parent):
        panel = tk.Frame(parent, bg=BG)
        panel.pack(side="left", fill="both", expand=True,
                   padx=16, pady=16)

        # Header bar
        hdr = tk.Frame(panel, bg=SURFACE)
        hdr.pack(fill="x")
        tk.Label(hdr, text="ACTIVITY LOG", font=("Segoe UI Semibold", 9),
                 bg=SURFACE, fg=SUBTEXT).pack(side="left", padx=12, pady=8)

        # Category legend
        for cat, (bg, fg) in [
            ("DRAWINGS", (INFO_BG, "#4b7bec")),
            ("TAKE-OFF",  (SUCCESS_BG, SUCCESS)),
            ("COST PLAN", (WARNING_BG, WARNING)),
            ("BIDS",      (DANGER_BG, DANGER)),
            ("GENERAL",   (CARD, SUBTEXT)),
        ]:
            tk.Label(hdr, text=f" {cat} ", font=("Segoe UI", 8),
                     bg=bg, fg=fg, padx=4, pady=2).pack(side="left", padx=3)

        tk.Frame(panel, bg=BORDER, height=1).pack(fill="x")

        # Log area with columns
        log_outer = tk.Frame(panel, bg=CARD)
        log_outer.pack(fill="both", expand=True)

        self.log_box = scrolledtext.ScrolledText(
            log_outer, bg=CARD, fg=TEXT, font=FONT_MONO,
            relief="flat", wrap="none", state="disabled",
            insertbackground=TEXT, padx=10, pady=8,
            selectbackground=ACCENT, selectforeground="white"
        )
        self.log_box.pack(fill="both", expand=True)

        # Configure tags
        for cat, (bg, fg) in CAT_COLORS.items():
            self.log_box.tag_config(f"cat_{cat}", background=bg, foreground=fg,
                                    font=("Segoe UI", 8))
        self.log_box.tag_config("filename", foreground=TEXT, font=FONT_MONO)
        self.log_box.tag_config("dest",     foreground=HINT, font=("Consolas", 8))
        self.log_box.tag_config("time",     foreground=HINT, font=("Consolas", 8))

        self._log_welcome()

    def _log_welcome(self):
        self._log_raw(
            "INFO",
            "Ready. Select a source folder and click Run Organizer.",
            ""
        )

    def _statusbar(self):
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        bar = tk.Frame(self, bg=SURFACE, pady=0)
        bar.pack(fill="x")

        self.status_msg = tk.Label(
            bar, text="Ready.", font=FONT_SM,
            bg=SURFACE, fg=SUBTEXT, anchor="w"
        )
        self.status_msg.pack(side="left", padx=12, pady=6)

        right = tk.Frame(bar, bg=SURFACE)
        right.pack(side="right", padx=12)

        self.status_staff = tk.Label(right, text="Staff: —",
                                     font=FONT_SM, bg=SURFACE, fg=HINT)
        self.status_staff.pack(side="right", padx=12)

        self.status_cats = tk.Label(right, text="Categories: 0",
                                    font=FONT_SM, bg=SURFACE, fg=HINT)
        self.status_cats.pack(side="right", padx=12)

        self.status_files = tk.Label(right, text="Files: 0",
                                     font=FONT_SM, bg=SURFACE, fg=HINT)
        self.status_files.pack(side="right", padx=12)

    # ── Actions ───────────────────────────────────────────────────────────────

    def _browse_src(self):
        d = filedialog.askdirectory(title="Select source folder")
        if d:
            self.src_var.set(d)
            if not self.dst_var.get():
                self.dst_var.set(str(Path(d).parent / "ORGANIZED"))

    def _browse_dst(self):
        d = filedialog.askdirectory(title="Select destination folder")
        if d:
            self.dst_var.set(d)

    def _add_staff(self):
        name = self.custom_entry.get().strip()
        if name and name != "New staff name…":
            idx = len(STAFF_LIST)
            STAFF_LIST.append((f"CUSTOM-{idx:03d}", name))
            self._add_staff_row(idx, f"CUSTOM-{idx:03d}", name)
            self.custom_entry.delete(0, "end")
            self.custom_entry.insert(0, "New staff name…")
            self.custom_entry.config(fg=HINT)

    def _get_selected_staff(self):
        idx = self._selected_staff_idx.get()
        if 0 <= idx < len(self._staff_rows):
            _, sid, name = self._staff_rows[idx]
            return sid, name
        return None, None

    def _update_dry_badge(self, *_):
        if self.opt_dry.get():
            self.dry_badge.config(text="  DRY RUN  ", bg=WARNING_BG, fg=WARNING)
        else:
            self.dry_badge.config(text="  LIVE MODE  ", bg=DANGER_BG, fg=DANGER)

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self._stats = {"files": 0, "cats": set()}
        self._update_stats()

    # ── Logging ───────────────────────────────────────────────────────────────

    def _log_raw(self, cat, filename, dest):
        """Thread-safe. cat is one of CAT_COLORS keys or HEAD/INFO/DONE/OK/DRY."""
        def _write():
            self.log_box.configure(state="normal")
            ts = datetime.now().strftime("%H:%M:%S")

            if cat in ("HEAD", "INFO", "DONE"):
                self.log_box.insert("end", f"  {ts}  ", "time")
                tag = f"cat_{cat}"
                self.log_box.insert("end", f"  {filename}\n", tag)
            else:
                # pad category label
                label = cat.ljust(10)
                self.log_box.insert("end", f"  {ts}  ", "time")
                self.log_box.insert("end", f" {label} ", f"cat_{cat}")
                self.log_box.insert("end", f"  {filename}", "filename")
                if dest:
                    self.log_box.insert("end", f"  →  {dest}", "dest")
                self.log_box.insert("end", "\n")

            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _write)

    def _log_callback(self, msg):
        """Receives tuples from FileOrganizer."""
        if isinstance(msg, tuple) and len(msg) == 3:
            cat, filename, dest = msg
        else:
            cat, filename, dest = "INFO", str(msg), ""

        self.after(0, lambda: self._log_raw(cat, filename, dest))

        # update stats
        if cat in CAT_COLORS and cat not in ("HEAD", "INFO", "DONE"):
            self._stats["files"] += 1
            self._stats["cats"].add(cat)
            self.after(0, self._update_stats)

    def _update_stats(self):
        self.status_files.config(text=f"Files: {self._stats['files']}")
        self.status_cats.config(text=f"Categories: {len(self._stats['cats'])}")

    # ── Run ───────────────────────────────────────────────────────────────────

    def _run(self):
        src = self.src_var.get().strip()
        dst = self.dst_var.get().strip()
        _, staff = self._get_selected_staff()

        if not src or not os.path.isdir(src):
            messagebox.showerror("Error", "Please select a valid source folder.")
            return
        if not dst:
            messagebox.showerror("Error", "Please select a destination folder.")
            return
        if not staff:
            messagebox.showerror("Error", "Please select a staff member.")
            return

        dry = self.opt_dry.get()
        mode = "DRY RUN" if dry else "LIVE"
        self.status_msg.config(text=f"[{mode}] Organizing → {dst} …")
        self._stats = {"files": 0, "cats": set()}
        self.run_btn.config(state="disabled", text="Running…")

        # update status staff
        self.status_staff.config(text=f"Staff: {staff}")

        def _worker():
            try:
                org = FileOrganizer(
                    source_dir        = src,
                    dest_dir          = dst,
                    staff_name        = staff,
                    include_proposals = self.opt_prop.get(),
                    include_billings  = self.opt_bill.get(),
                    dry_run           = dry,
                    log_callback      = self._log_callback
                )
                ops = org.run()
                summary = f"[{mode}] Complete — {len(ops)} file(s) processed."
                self.after(0, lambda: self.status_msg.config(text=summary))
                self.after(0, lambda: self.run_btn.config(
                    state="normal", text="▶  Run Organizer"))
                if not dry:
                    self.after(0, lambda: messagebox.showinfo("Done", summary))
            except Exception as ex:
                self._log_callback(("DONE", f"ERROR: {ex}", ""))
                self.after(0, lambda: self.status_msg.config(text=f"Error: {ex}"))
                self.after(0, lambda: self.run_btn.config(
                    state="normal", text="▶  Run Organizer"))

        threading.Thread(target=_worker, daemon=True).start()


# ─── Entry Point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = App()
    app.mainloop()