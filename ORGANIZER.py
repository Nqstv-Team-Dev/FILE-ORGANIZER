"""
NQSTV File Organizer
─────────────────────────────────────────────────────────────
Scans a parent folder for project subfolders (e.g. QSP-19001 LECLAND).
For each project, creates 5 standard subfolders IN-PLACE:
  BIDS / COST PLAN / DRAWINGS / TAKE-OFF / GENERAL
and re-allocates every loose file / sub-folder into them.
"""

import os, re, shutil, threading, time
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
from pathlib import Path
from datetime import datetime

# ══════════════════════════════════════════════════════════════
#  CLASSIFICATION RULES
# ══════════════════════════════════════════════════════════════

DRAWING_DISCIPLINES = {
    "ARCHITECTURAL": [
        r'\bAR\b', r'\bA-\d{2,3}\b', r'architectural', r'floor.?plan',
        r'\bdoor\b', r'\bwindow\b', r'\bID\b', r'interior.?design',
        r'perspective', r'elevation', r'facade', r'reflected.?ceiling',
        r'\brcp\b', r'finish.?schedule', r'furniture.?plan',
    ],
    "ELECTRICAL": [
        r'\bE-\d', r'\bE\d', r'\bECE\b', r'\bEE\b', r'\bSEC\b',
        r'electrical', r'electronic', r'security', r'cctv',
        r'lightning', r'power', r'lighting', r'panel',
    ],
    "FIRE PROTECTION": [
        r'\bFP\b', r'\bF-\d', r'fire.?protection',
        r'sprinkler', r'suppression', r'alarm', r'detection', r'standpipe',
    ],
    "PLUMBING": [
        r'\bP-\d', r'\bPL\b', r'\bD-\d', r'plumbing',
        r'drainage', r'sanitary', r'water.?supply', r'sewage', r'sewer',
    ],
    "STRUCTURAL": [
        r'\bST\b', r'\bS-\d', r'\bSTRUC\b', r'\bCW\b',
        r'structural', r'civil', r'foundation', r'beam', r'column',
        r'slab', r'footing', r'rebar', r'framing',
    ],
}

TAKEOFF_KW  = [r'take.?off', r'\bMTO\b', r'\bQTO\b', r'\bTO\b']
COSTPLAN_KW = [r'cost.?plan', r'\bCP\b', r'\bBOQ\b', r'\bBOM\b']
BID_KW      = [r'\bbid\b']
PROPOSAL_KW = [r'proposal', r'propos']
BILLING_KW  = [r'billing', r'invoice', r'payment']
GENERAL_KW  = [r'query', r'quotation', r'quote', r'transmittal', r'minutes', r'\bmemo\b']

DRAWING_EXT   = {'.pdf', '.dwg', '.dxf', '.rvt', '.rfa', '.nwd',
                 '.png', '.jpg', '.jpeg', '.tif', '.tiff'}
ARCHIVE_EXT   = {'.zip', '.rar', '.7z'}
COSTPLAN_EXT  = {'.xlsx', '.xls', '.xlsm', '.csv'}

DATE_RE = re.compile(
    r'^\d{2}[-_.]\d{2}[-_.]\d{2,4}$'
    r'|^\d{4}[-_.]\d{2}[-_.]\d{2}$'
    r'|^\[\d{2}[-_.]\d{2}[-_.]\d{2,4}\]$'
    r'|^\d{6,8}$'
)

DRAW_FOLDER_RE       = re.compile(r'drawing|plan|dwg|blueprint|sheet', re.I)
TAKEOFF_FOLDER_RE    = re.compile(r'take.?off|takeoff|\bMTO\b|\bQTO\b', re.I)
SANITARY_FOLDER_RE   = re.compile(r'sanitary|plumbing', re.I)
FIRE_FOLDER_RE       = re.compile(r'fire.?protection|fire|sprinkler', re.I)
SUBMISSION_FOLDER_RE = re.compile(r'submiss|submitted|final|approved', re.I)
QUERY_FOLDER_RE      = re.compile(r'quer|quotat|quote', re.I)
BOQ_FOLDER_RE        = re.compile(r'\bBOQ\b|\bBOM\b|cost.?plan|\bCP\b', re.I)

# Standard output folders created inside each project
STD_FOLDERS = ["BIDS", "COST PLAN", "DRAWINGS", "TAKE-OFF", "GENERAL"]


def mi(text, patterns, flags=re.IGNORECASE):
    return any(re.search(p, text, flags) for p in patterns)


def discipline(name):
    for disc, pats in DRAWING_DISCIPLINES.items():
        if mi(name, pats):
            return disc
    return None


def is_date_folder(n):
    return bool(DATE_RE.match(n.strip('[]')))


def is_std_folder(name):
    return name.upper() in [s.upper() for s in STD_FOLDERS]


# ══════════════════════════════════════════════════════════════
#  CORE ORGANIZER  (single project)
# ══════════════════════════════════════════════════════════════

class ProjectOrganizer:
    """
    Organizes one project folder in-place.
    Creates STD_FOLDERS inside `project_path` and moves items into them.
    Items already inside a STD_FOLDER are skipped.
    """

    def __init__(self, project_path, staff,
                 inc_proposals=False, inc_billings=False,
                 dry_run=True, log=None):
        self.root     = Path(project_path)
        self.staff    = staff
        self.inc_prop = inc_proposals
        self.inc_bill = inc_billings
        self.dry_run  = dry_run
        self.log      = log or (lambda *a: None)
        self.ops      = []
        self.undo_stack = []  # Track operations for undo

    # ── helpers ───────────────────────────────────────────────

    def _std(self, *parts):
        return self.root.joinpath(*parts)

    def _takeoff_base(self):
        return self._std("TAKE-OFF", self.staff)

    def _rel(self, p):
        try:    return str(p.relative_to(self.root))
        except: return str(p)

    def _move(self, src, dst):
        if self.dry_run:
            self.log(("DRY", src.name, self._rel(dst)))
            self.ops.append(("DRY", src, dst))
            return
        dst = Path(dst)
        # Create FULL directory structure, not just parent
        dst_dir = dst.parent
        dst_dir.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst = dst.parent / f"{dst.stem}_dup{dst.suffix}"
        shutil.move(str(src), str(dst))
        self.log(("OK", src.name, self._rel(dst)))
        self.ops.append(("MOVE", src, dst))
        self.undo_stack.append(("MOVE", src, dst))  # Track for undo

    def _move_tree(self, src, dst_parent):
        src        = Path(src)
        dst_parent = Path(dst_parent)
        dst        = dst_parent / src.name
        if self.dry_run:
            self.log(("DRY", f"[folder] {src.name}", self._rel(dst)))
            self.ops.append(("DRY-TREE", src, dst))
            return
        # Create FULL directory structure
        dst_parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            # merge contents
            for item in src.iterdir():
                target = dst / item.name
                if not target.exists():
                    shutil.move(str(item), str(target))
            try: src.rmdir()
            except: pass
        else:
            shutil.move(str(src), str(dst))
        self.log(("OK", f"[folder] {src.name}", self._rel(dst)))
        self.ops.append(("MOVE-TREE", src, dst))
        self.undo_stack.append(("MOVE-TREE", src, dst))  # Track for undo

    # ── classify a single FILE ────────────────────────────────

    def _classify_file(self, f, chain):
        name   = f.name
        fname  = f.stem.lower()
        ext    = f.suffix.lower()
        dparts = [p for p in chain if is_date_folder(p)]
        cstr   = " ".join(chain)

        # Proposals and Billings (optional)
        if self.inc_prop and mi(name, PROPOSAL_KW):
            return "PROPOSALS", Path()
        if self.inc_bill and mi(name, BILLING_KW):
            return "BILLINGS", Path()
        
        # BID - only files with "Bid" in name
        if mi(name, BID_KW):
            return "BIDS", Path()
        
        # COST PLAN - CP, BOQ, BOM, or cost plan in name, OR any spreadsheet not yet classified
        if mi(name, COSTPLAN_KW):
            sub = "SUBMITTED" if re.search(r'final|submitted|approved|summary', fname) else "DRAFTS"
            return "COST PLAN", Path(sub)
        if ext in COSTPLAN_EXT and not discipline(name) and not mi(name, TAKEOFF_KW):
            return "COST PLAN", Path("DRAFTS")
        
        # TAKE-OFF - MTO, QTO, TO, or takeoff in name
        if mi(name, TAKEOFF_KW):
            disc = discipline(name)
            return "TAKE-OFF", Path(disc) if disc else Path()
        
        # DRAWINGS - by discipline, preserve date folders in path
        disc = discipline(name) or discipline(cstr)
        if disc:
            dp = Path(*dparts) if dparts else Path()
            return "DRAWINGS", Path(disc) / dp
        
        # ARCHIVE and GENERAL keywords
        if ext in ARCHIVE_EXT or mi(name, GENERAL_KW):
            return "GENERAL", Path()
        
        # Unknown drawings go to GENERAL/DRAWINGS-MISC with preserved folder structure
        if ext in DRAWING_EXT:
            base = Path("DRAWINGS-MISC")
            return "GENERAL", (base / Path(*chain)) if chain else base
        
        # Everything else to GENERAL
        return "GENERAL", Path("OTHERS")

    # ── process a top-level FOLDER ────────────────────────────

    def _process_folder(self, folder, chain):
        """
        Returns list of action tuples:
          ("FILE",  file,   cat, sub, chain)
          ("TREE",  folder, cat, sub, chain)
        """
        name = folder.name
        nc   = chain + [name]

        # Whole-folder shortcuts
        if SUBMISSION_FOLDER_RE.search(name):
            return [("TREE", folder, "COST PLAN", Path("SUBMITTED"), chain)]
        if BOQ_FOLDER_RE.search(name):
            return [("TREE", folder, "COST PLAN", Path("DRAFTS"), chain)]
        if QUERY_FOLDER_RE.search(name):
            return [("TREE", folder, "GENERAL", Path(), chain)]
        if TAKEOFF_FOLDER_RE.search(name):
            # Don't move marked-up drawings inside take-off folders
            results = []
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'): continue
                if item.is_dir():
                    results.extend(self._process_folder(item, nc))
                else:
                    cat, sub = self._classify_file(item, nc)
                    # Skip drawings from take-off folders (they're marked up)
                    if cat == "DRAWINGS" or item.suffix.lower() in DRAWING_EXT:
                        continue
                    results.append(("FILE", item, cat, sub, nc))
            return results

        disc_hint = discipline(name)
        if disc_hint:
            dp = Path(*[p for p in nc if is_date_folder(p)]) \
                 if any(is_date_folder(p) for p in nc) else Path()
            return [("TREE", folder, "DRAWINGS", Path(disc_hint) / dp, chain)]

        if SANITARY_FOLDER_RE.search(name):
            dp = Path(*[p for p in nc if is_date_folder(p)]) \
                 if any(is_date_folder(p) for p in nc) else Path()
            return [("TREE", folder, "DRAWINGS", Path("PLUMBING") / dp, chain)]
        if FIRE_FOLDER_RE.search(name):
            dp = Path(*[p for p in nc if is_date_folder(p)]) \
                 if any(is_date_folder(p) for p in nc) else Path()
            return [("TREE", folder, "DRAWINGS", Path("FIRE PROTECTION") / dp, chain)]
        if DRAW_FOLDER_RE.search(name):
            return self._recurse_as_drawings(folder, nc)

        # Date folder — keep intact, recurse contents
        if is_date_folder(name):
            results = []
            for item in sorted(folder.iterdir()):
                if item.name.startswith('.'): continue
                if item.is_dir():
                    results.extend(self._process_folder(item, nc))
                else:
                    cat, sub = self._classify_file(item, nc)
                    results.append(("FILE", item, cat, sub, nc))
            return results

        # Default: recurse
        results = []
        for item in sorted(folder.iterdir()):
            if item.name.startswith('.'): continue
            if item.is_dir():
                results.extend(self._process_folder(item, nc))
            else:
                cat, sub = self._classify_file(item, nc)
                results.append(("FILE", item, cat, sub, nc))
        return results

    def _recurse_as_drawings(self, folder, chain):
        results = []
        for item in sorted(folder.iterdir()):
            if item.name.startswith('.'): continue
            if item.is_dir():
                results.extend(
                    self._recurse_as_drawings(item, chain + [item.name]))
            else:
                disc = (discipline(item.name)
                        or discipline(" ".join(chain))
                        or "MISC")
                dp  = [p for p in chain if is_date_folder(p)]
                sub = Path(disc) / (Path(*dp) if dp else Path())
                results.append(("FILE", item, "DRAWINGS", sub, chain))
        return results

    # ── main run ──────────────────────────────────────────────

    def run(self):
        self.log(("HEAD", f"Project : {self.root.name}", ""))
        self.log(("HEAD", f"Staff   : {self.staff}", ""))
        self.log(("HEAD", f"Mode    : {'DRY RUN' if self.dry_run else 'LIVE'}", ""))

        plan = []
        for item in sorted(self.root.iterdir()):
            if item.name.startswith('.'): continue
            if item.name.upper() in ("PROPOSALS", "BILLINGS"): continue

            if item.is_dir():
                # If it's a std folder that already contains properly named
                # sub-structure (e.g. DRAWINGS/ARCHITECTURAL-*), skip it.
                # But if it's a std folder name used as an unorganized dump
                # (no discipline sub-folders inside), recurse into it.
                if is_std_folder(item.name):
                    has_proper_sub = any(
                        (item / d).exists()
                        for d in list(DRAWING_DISCIPLINES.keys()) +
                                 ["DRAFTS", "SUBMITTED"]
                    )
                    if has_proper_sub:
                        self.log(("INFO", f"Skip (organised): {item.name}", ""))
                        continue
                    # else: fall through and process contents
                plan.extend(self._process_folder(item, []))
            else:
                cat, sub = self._classify_file(item, [])
                plan.append(("FILE", item, cat, sub, []))

        self.log(("INFO", f"Items to process: {len(plan)}", ""))

        for entry in plan:
            kind = entry[0]
            if kind in ("FILE",):
                _, f, cat, sub, chain = entry
                # Build base path - ensure sub directory is always included
                if cat == "TAKE-OFF":
                    base = self._takeoff_base() / sub if sub.parts else self._takeoff_base()
                elif cat not in ("PROPOSALS", "BILLINGS"):
                    base = self._std(cat) / sub if sub.parts else self._std(cat)
                else:
                    base = self._std(cat)
                self._move(f, base / f.name)

            elif kind == "TREE":
                _, folder, cat, sub, chain = entry
                if cat == "TAKE-OFF":
                    base = self._takeoff_base() / sub if sub.parts else self._takeoff_base()
                else:
                    base = self._std(cat) / sub if sub.parts else self._std(cat)
                self._move_tree(folder, base)

        if not self.dry_run:
            self._cleanup_empty()

        self.log(("DONE", f"Done — {len(self.ops)} operation(s).", ""))
        return self.ops

    def _cleanup_empty(self):
        for d in sorted(self.root.rglob('*'), reverse=True):
            if d.is_dir() and not is_std_folder(d.name):
                try: d.rmdir()
                except: pass


# ══════════════════════════════════════════════════════════════
#  DESIGN TOKENS
# ══════════════════════════════════════════════════════════════

BG         = "#0e1015"
SURFACE    = "#161921"
CARD       = "#1e2130"
CARD2      = "#252840"
BORDER     = "#2a2e45"
ACCENT     = "#4c7cf3"
ACCENT_HV  = "#3a68d8"
ACCENT_DIM = "#243a6e"
SUCCESS    = "#27ae60"
SUCCESS_BG = "#0a1f12"
WARNING    = "#e67e22"
WARNING_BG = "#2a1800"
DANGER     = "#c0392b"
DANGER_BG  = "#200c0c"
INFO_BG    = "#0d1a38"
TEXT       = "#dde0ee"
SUBTEXT    = "#7a7e9a"
HINT       = "#454868"
SEL_BG     = "#1a2c60"

FONT_MONO  = ("Consolas", 9)
FONT_UI    = ("Segoe UI", 10)
FONT_SM    = ("Segoe UI", 9)
FONT_H     = ("Segoe UI Semibold", 10)

CAT_STYLE = {
    "DRAWINGS":  (INFO_BG,    ACCENT),
    "TAKE-OFF":  (SUCCESS_BG, SUCCESS),
    "COST PLAN": (WARNING_BG, WARNING),
    "BIDS":      (DANGER_BG,  DANGER),
    "GENERAL":   (CARD2,      SUBTEXT),
    "PROPOSALS": (CARD2,      SUBTEXT),
    "BILLINGS":  (CARD2,      SUBTEXT),
    "HEAD":      (BG,         SUBTEXT),
    "INFO":      (BG,         HINT),
    "DONE":      (BG,         SUCCESS),
    "OK":        (BG,         SUCCESS),
    "DRY":       (BG,         ACCENT),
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


# ══════════════════════════════════════════════════════════════
#  GUI
# ══════════════════════════════════════════════════════════════

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NQSTV File Organizer")
        self.configure(bg=BG)
        self.geometry("1400x650")
        self.minsize(1100, 550)
        self._project_vars  = {}
        self._project_paths = []
        self._staff_rows    = []
        self._sel_staff     = tk.IntVar(value=0)
        self._file_count    = 0
        self.last_ops       = []  # Store last operation for undo
        self._build()
        self._refresh_dry_badge()

    # ── TOP BAR ───────────────────────────────────────────────

    def _build(self):
        self._topbar()
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True)
        self._left_panel(main)
        tk.Frame(main, bg=BORDER, width=1).pack(side="left", fill="y")
        self._right_panel(main)
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        self._statusbar()

    def _topbar(self):
        bar = tk.Frame(self, bg=SURFACE)
        bar.pack(fill="x")
        lf = tk.Frame(bar, bg=SURFACE)
        lf.pack(side="left", padx=18, pady=10)
        tk.Label(lf, text="NQSTV", font=("Segoe UI Black", 14),
                 bg=SURFACE, fg=ACCENT).pack(side="left")
        tk.Label(lf, text="  File Organizer",
                 font=("Segoe UI", 12), bg=SURFACE, fg=TEXT).pack(side="left")
        rf = tk.Frame(bar, bg=SURFACE)
        rf.pack(side="right", padx=18, pady=10)
        self.dry_badge = tk.Label(rf, font=("Segoe UI Semibold", 8),
                                  padx=8, pady=3)
        self.dry_badge.pack(side="right", padx=(8, 0))
        tk.Label(rf, text=f"v2.0  ·  {datetime.now():%Y}",
                 font=FONT_SM, bg=SURFACE, fg=HINT).pack(side="right")

    # ── LEFT PANEL ────────────────────────────────────────────

    def _left_panel(self, parent):
        panel = tk.Frame(parent, bg=BG, width=480)
        panel.pack(side="left", fill="y")
        panel.pack_propagate(False)
        # Add scrollbar for left panel
        canvas = tk.Canvas(panel, bg=BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(panel, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        # Mouse wheel scroll
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        # Create padding frame inside inner
        pad_frame = tk.Frame(inner, bg=BG)
        pad_frame.pack(fill="both", expand=True, padx=16, pady=14)

        # Folder picker
        self._lbl(pad_frame, "PARENT FOLDER")
        src_row = tk.Frame(pad_frame, bg=BG)
        src_row.pack(fill="x", pady=(1, 6))
        self.src_var = tk.StringVar()
        self._entry(src_row, self.src_var).pack(side="left", fill="x",
                                                expand=True, padx=(0, 6))
        self._btn(src_row, "…", self._browse).pack(side="left")

        # Project list
        self._lbl(pad_frame, "PROJECTS FOUND")
        proj_outer = tk.Frame(pad_frame, bg=BORDER, pady=1, padx=1)
        proj_outer.pack(fill="x", pady=(1, 1))
        pc = tk.Canvas(proj_outer, bg=CARD,
                       highlightthickness=0, height=100)
        psb = tk.Scrollbar(proj_outer, orient="vertical",
                           command=pc.yview, bg=CARD)
        pc.configure(yscrollcommand=psb.set)
        psb.pack(side="right", fill="y")
        pc.pack(side="left", fill="both", expand=True)
        self.proj_frame = tk.Frame(pc, bg=CARD)
        pw = pc.create_window((0, 0), window=self.proj_frame, anchor="nw")
        self.proj_frame.bind(
            "<Configure>",
            lambda e: (pc.configure(scrollregion=pc.bbox("all")),
                       pc.itemconfig(pw, width=pc.winfo_width())))
        pc.bind("<Configure>",
                lambda e: pc.itemconfig(pw, width=e.width))
        tk.Label(self.proj_frame,
                 text="No projects found.\nSelect a parent folder above.",
                 font=FONT_SM, bg=CARD, fg=HINT,
                 justify="center", pady=20).pack()

        btns = tk.Frame(pad_frame, bg=BG)
        btns.pack(fill="x", pady=(2, 6))
        self._btn(btns, "Select All",  self._sel_all,  small=True).pack(side="left", padx=(0, 4))
        self._btn(btns, "Select None", self._sel_none, small=True).pack(side="left")

        # Staff
        self._lbl(pad_frame, "ASSIGN TO STAFF (TAKE-OFF)")
        self._staff_widget(pad_frame)

        # Options
        tk.Frame(pad_frame, bg=BORDER, height=1).pack(fill="x", pady=6)
        self._lbl(pad_frame, "OPTIONS")
        self.opt_prop = tk.BooleanVar()
        self.opt_bill = tk.BooleanVar()
        self.opt_dry  = tk.BooleanVar(value=True)
        for txt, var in [("Include Proposals", self.opt_prop),
                         ("Include Billings",  self.opt_bill),
                         ("Dry Run (preview)", self.opt_dry)]:
            self._toggle_row(pad_frame, txt, var)
        self.opt_dry.trace_add("write", lambda *_: self._refresh_dry_badge())

        # Run
        tk.Frame(pad_frame, bg=BORDER, height=1).pack(fill="x", pady=6)
        btn_frame = tk.Frame(pad_frame, bg=BG)
        btn_frame.pack(fill="x", pady=(2, 0))
        self.run_btn = tk.Button(
            btn_frame, text="▶  Run Organizer", command=self._run,
            bg=ACCENT, fg="white", font=("Segoe UI Semibold", 10),
            relief="flat", cursor="hand2", pady=8,
            activebackground=ACCENT_HV, activeforeground="white")
        self.run_btn.pack(side="left", fill="both", expand=True, padx=(0, 4))
        self.run_btn.bind("<Enter>",
                          lambda e: self.run_btn.config(bg=ACCENT_HV))
        self.run_btn.bind("<Leave>",
                          lambda e: self.run_btn.config(bg=ACCENT))
        self.undo_btn = tk.Button(
            btn_frame, text="↶  Undo", command=self._undo,
            bg=CARD, fg=SUBTEXT, font=("Segoe UI Semibold", 10),
            relief="flat", cursor="hand2", pady=8, state="disabled")
        self.undo_btn.pack(side="left", fill="both", expand=False, padx=(0, 0))
        self.undo_btn.bind("<Enter>",
                           lambda e: self.undo_btn.config(bg=ACCENT, fg="white") if self.undo_btn["state"] != "disabled" else None)
        self.undo_btn.bind("<Leave>",
                           lambda e: self.undo_btn.config(bg=CARD, fg=SUBTEXT) if self.undo_btn["state"] != "disabled" else None)
        log_btn = tk.Frame(pad_frame, bg=BG)
        log_btn.pack(fill="x", pady=(4, 0))
        self._btn(log_btn, "🗑  Clear Log", self._clear_log,
                  bg=CARD, fg=SUBTEXT).pack(fill="x")

    def _staff_widget(self, parent):
        outer = tk.Frame(parent, bg=BORDER, pady=1, padx=1)
        outer.pack(fill="x", pady=(1, 4))
        c  = tk.Canvas(outer, bg=CARD, highlightthickness=0, height=90)
        sb = tk.Scrollbar(outer, orient="vertical", command=c.yview, bg=CARD)
        c.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        c.pack(side="left", fill="both", expand=True)
        self.staff_inner = tk.Frame(c, bg=CARD)
        win = c.create_window((0, 0), window=self.staff_inner, anchor="nw")
        self.staff_inner.bind(
            "<Configure>",
            lambda e: (c.configure(scrollregion=c.bbox("all")),
                       c.itemconfig(win, width=c.winfo_width())))
        c.bind("<Configure>",
               lambda e: c.itemconfig(win, width=e.width))
        for i, (sid, name) in enumerate(STAFF_LIST):
            self._add_staff_row(i, sid, name)
        add_f = tk.Frame(parent, bg=BG)
        add_f.pack(fill="x", pady=(0, 8))
        self.new_staff_e = tk.Entry(
            add_f, bg=CARD, fg=HINT, font=FONT_UI,
            insertbackground=TEXT, relief="flat",
            highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=ACCENT)
        self.new_staff_e.insert(0, "Add new staff…")
        self.new_staff_e.pack(side="left", fill="x", expand=True,
                              ipady=5, ipadx=6, padx=(0, 6))
        self.new_staff_e.bind(
            "<FocusIn>",
            lambda e: (self.new_staff_e.delete(0, "end"),
                       self.new_staff_e.config(fg=TEXT))
            if self.new_staff_e.get() == "Add new staff…" else None)
        self._btn(add_f, "+ Add", self._add_staff, small=True).pack(side="left")

    def _add_staff_row(self, idx, sid, name):
        initials = "".join(w[0] for w in name.split()[:2]).upper()
        row = tk.Frame(self.staff_inner, bg=CARD, cursor="hand2")
        row.pack(fill="x")
        av = tk.Label(row, text=initials, font=("Segoe UI Semibold", 8),
                      bg=BORDER, fg=SUBTEXT, width=3, pady=3)
        av.pack(side="left", padx=(6, 6), pady=3)
        nl = tk.Label(row, text=name, font=FONT_UI, bg=CARD, fg=TEXT, anchor="w")
        nl.pack(side="left", fill="x", expand=True)
        il = tk.Label(row, text=sid, font=("Consolas", 8), bg=CARD, fg=HINT)
        il.pack(side="right", padx=6)
        tk.Frame(self.staff_inner, bg=BORDER, height=1).pack(fill="x")
        widgets = (row, av, nl, il)
        self._staff_rows.append((widgets, sid, name))
        def sel(i=idx):
            self._sel_staff.set(i)
            self._refresh_staff_hl()
        for w in widgets:
            w.bind("<Button-1>", lambda e, i=idx: sel(i))
        if idx == 0:
            self._refresh_staff_hl()

    def _refresh_staff_hl(self):
        sel = self._sel_staff.get()
        for i, ((row, av, nl, il), sid, name) in enumerate(self._staff_rows):
            if i == sel:
                for w in (row, nl, il): w.config(bg=SEL_BG)
                av.config(bg=ACCENT, fg="white")
                nl.config(fg=ACCENT, font=("Segoe UI Semibold", 10), bg=SEL_BG)
                il.config(fg=ACCENT, bg=SEL_BG)
            else:
                for w in (row, nl, il): w.config(bg=CARD)
                av.config(bg=BORDER, fg=SUBTEXT)
                nl.config(fg=TEXT, font=FONT_UI, bg=CARD)
                il.config(fg=HINT, bg=CARD)

    # ── RIGHT PANEL ───────────────────────────────────────────

    def _right_panel(self, parent):
        panel = tk.Frame(parent, bg=BG)
        panel.pack(side="left", fill="both", expand=True)
        hdr = tk.Frame(panel, bg=SURFACE)
        hdr.pack(fill="x")
        tk.Label(hdr, text="ACTIVITY LOG",
                 font=("Segoe UI Semibold", 9),
                 bg=SURFACE, fg=SUBTEXT).pack(side="left", padx=14, pady=8)
        for cat, (bg, fg) in [
            ("DRAWINGS",  (INFO_BG,    ACCENT)),
            ("TAKE-OFF",  (SUCCESS_BG, SUCCESS)),
            ("COST PLAN", (WARNING_BG, WARNING)),
            ("BIDS",      (DANGER_BG,  DANGER)),
            ("GENERAL",   (CARD2,      SUBTEXT)),
        ]:
            tk.Label(hdr, text=f"  {cat}  ", font=("Segoe UI", 8),
                     bg=bg, fg=fg).pack(side="left", padx=2)
        tk.Frame(panel, bg=BORDER, height=1).pack(fill="x")
        self.log_box = scrolledtext.ScrolledText(
            panel, bg=CARD, fg=TEXT, font=FONT_MONO,
            relief="flat", wrap="none", state="disabled",
            insertbackground=TEXT, padx=10, pady=8,
            selectbackground=ACCENT, selectforeground="white")
        self.log_box.pack(fill="both", expand=True)
        for cat, (bg, fg) in CAT_STYLE.items():
            self.log_box.tag_config(f"bg_{cat}", background=bg)
            self.log_box.tag_config(f"fg_{cat}", foreground=fg,
                                    font=("Segoe UI", 8))
        self.log_box.tag_config("fname", foreground=TEXT, font=FONT_MONO)
        self.log_box.tag_config("dest",  foreground=HINT, font=("Consolas", 8))
        self.log_box.tag_config("ts",    foreground=HINT, font=("Consolas", 8))
        self._write_log("INFO",
                        "Ready. Select a parent folder and click Run.", "")

    # ── STATUS BAR ────────────────────────────────────────────

    def _statusbar(self):
        bar = tk.Frame(self, bg=SURFACE)
        bar.pack(fill="x")
        self.st_msg = tk.Label(bar, text="Ready.", font=FONT_SM,
                               bg=SURFACE, fg=SUBTEXT, anchor="w")
        self.st_msg.pack(side="left", padx=12, pady=5)
        self.st_count = tk.Label(bar, text="Files: 0", font=FONT_SM,
                                 bg=SURFACE, fg=HINT)
        self.st_count.pack(side="right", padx=12, pady=5)

    # ── WIDGET HELPERS ────────────────────────────────────────

    def _lbl(self, parent, text):
        tk.Label(parent, text=text, font=FONT_H,
                 bg=BG, fg=SUBTEXT).pack(anchor="w", pady=(6, 2))

    def _entry(self, parent, var):
        return tk.Entry(parent, textvariable=var,
                        bg=CARD, fg=TEXT, insertbackground=TEXT,
                        font=("Consolas", 9), relief="flat",
                        highlightthickness=1, highlightbackground=BORDER,
                        highlightcolor=ACCENT)

    def _btn(self, parent, text, cmd, small=False, bg=None, fg=None):
        bg  = bg  or CARD
        fg  = fg  or TEXT
        fnt = FONT_SM if small else FONT_UI
        b   = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                        font=fnt, relief="flat", cursor="hand2",
                        padx=8 if small else 10, pady=3 if small else 6,
                        activebackground=ACCENT, activeforeground="white")
        b.bind("<Enter>", lambda e: b.config(bg=ACCENT, fg="white"))
        b.bind("<Leave>", lambda e: b.config(bg=bg, fg=fg))
        return b

    def _toggle_row(self, parent, text, var):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=1)
        tk.Label(row, text=text, font=FONT_UI,
                 bg=BG, fg=TEXT).pack(side="left")
        tk.Checkbutton(row, variable=var, bg=BG, selectcolor=CARD,
                       fg=TEXT, activebackground=BG,
                       activeforeground=ACCENT).pack(side="right")

    # ── BROWSE / SCAN ─────────────────────────────────────────

    def _browse(self):
        d = filedialog.askdirectory(title="Select parent folder (containing project folders)")
        if d:
            self.src_var.set(d)
            self._scan_projects(Path(d))

    def _scan_projects(self, parent):
        for w in self.proj_frame.winfo_children():
            w.destroy()
        self._project_vars.clear()
        self._project_paths.clear()

        projects = sorted(
            [p for p in parent.iterdir()
             if p.is_dir() and not p.name.startswith('.')],
            key=lambda p: p.name)

        if not projects:
            tk.Label(self.proj_frame,
                     text="No subfolders found.",
                     font=FONT_SM, bg=CARD, fg=HINT,
                     pady=20).pack()
            return

        for proj in projects:
            var = tk.BooleanVar(value=True)
            self._project_vars[proj] = var
            self._project_paths.append(proj)
            row = tk.Frame(self.proj_frame, bg=CARD, cursor="hand2")
            row.pack(fill="x")
            cb = tk.Checkbutton(row, variable=var, bg=CARD,
                                selectcolor=CARD2,
                                activebackground=CARD,
                                activeforeground=ACCENT)
            cb.pack(side="left", padx=(6, 0))
            has_std = any((proj / s).exists() for s in STD_FOLDERS)
            bc  = WARNING if has_std else HINT
            btx = "partial" if has_std else "new"
            tk.Label(row, text=btx, font=("Segoe UI", 7),
                     bg=CARD, fg=bc).pack(side="right", padx=6)
            tk.Label(row, text=proj.name, font=FONT_UI,
                     bg=CARD, fg=TEXT, anchor="w").pack(
                side="left", fill="x", expand=True, padx=4, pady=4)
            tk.Frame(self.proj_frame, bg=BORDER, height=1).pack(fill="x")

        self.st_msg.config(text=f"Found {len(projects)} project(s).")

    def _sel_all(self):
        for v in self._project_vars.values(): v.set(True)

    def _sel_none(self):
        for v in self._project_vars.values(): v.set(False)

    # ── STAFF ─────────────────────────────────────────────────

    def _add_staff(self):
        name = self.new_staff_e.get().strip()
        if name and name != "Add new staff…":
            idx = len(STAFF_LIST)
            STAFF_LIST.append((f"CUST-{idx:03d}", name))
            self._add_staff_row(idx, f"CUST-{idx:03d}", name)
            self.new_staff_e.delete(0, "end")
            self.new_staff_e.insert(0, "Add new staff…")
            self.new_staff_e.config(fg=HINT)

    def _get_staff(self):
        idx = self._sel_staff.get()
        if 0 <= idx < len(self._staff_rows):
            _, sid, name = self._staff_rows[idx]
            return f"{sid} {name}"
        return None

    # ── DRY BADGE ─────────────────────────────────────────────

    def _refresh_dry_badge(self):
        if self.opt_dry.get():
            self.dry_badge.config(text="  DRY RUN  ",
                                  bg=WARNING_BG, fg=WARNING)
        else:
            self.dry_badge.config(text="  LIVE MODE  ",
                                  bg=DANGER_BG, fg=DANGER)

    # ── LOG ───────────────────────────────────────────────────

    def _write_log(self, cat, filename, dest):
        def _w():
            self.log_box.configure(state="normal")
            ts = datetime.now().strftime("%H:%M:%S")
            label = cat.ljust(10)
            if cat in ("HEAD", "INFO", "DONE"):
                self.log_box.insert("end", f"  {ts}  ", "ts")
                self.log_box.insert("end", f"  {filename}\n", f"fg_{cat}")
            else:
                self.log_box.insert("end", f"  {ts}  ", "ts")
                self.log_box.insert("end", f" {label} ",
                                    (f"bg_{cat}", f"fg_{cat}"))
                self.log_box.insert("end", f"  {filename}", "fname")
                if dest:
                    self.log_box.insert("end", f"  →  {dest}", "dest")
                self.log_box.insert("end", "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _w)

    def _log_cb(self, msg):
        if isinstance(msg, tuple) and len(msg) == 3:
            cat, fn, dest = msg
        else:
            cat, fn, dest = "INFO", str(msg), ""
        self._write_log(cat, fn, dest)
        if cat in ("OK", "DRY"):
            self._file_count += 1
            self.after(0, lambda c=self._file_count:
                       self.st_count.config(text=f"Files: {c}"))

    def _clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self._file_count = 0
        self.st_count.config(text="Files: 0")
    #hi bogart
    # ── RUN ───────────────────────────────────────────────────

    def _run(self):
        selected = [p for p, v in self._project_vars.items() if v.get()]
        if not selected:
            messagebox.showerror("Nothing selected",
                                 "Please select at least one project.")
            return
        staff = self._get_staff()
        if not staff:
            messagebox.showerror("No staff", "Please select a staff member.")
            return

        dry  = self.opt_dry.get()
        mode = "DRY RUN" if dry else "LIVE"
        self._file_count = 0
        self.run_btn.config(state="disabled", text="Running…")
        self.undo_btn.config(state="disabled")
        self.st_msg.config(
            text=f"[{mode}] Processing {len(selected)} project(s)…")

        def _worker():
            total = 0
            all_ops = []
            for proj in selected:
                self._write_log(
                    "HEAD", f"━━━  {proj.name}  ━━━", "")
                org = ProjectOrganizer(
                    project_path  = proj,
                    staff         = staff,
                    inc_proposals = self.opt_prop.get(),
                    inc_billings  = self.opt_bill.get(),
                    dry_run       = dry,
                    log           = self._log_cb)
                ops = org.run()
                all_ops.extend(ops)
                total += len(ops)
                time.sleep(0.04)

            self.last_ops = all_ops
            summary = (f"[{mode}] Finished — "
                       f"{len(selected)} project(s), "
                       f"{total} operation(s).")
            self.after(0, lambda: self.st_msg.config(text=summary))
            self.after(0, lambda: self.run_btn.config(
                state="normal", text="▶  Run Organizer"))
            if not dry and total > 0:
                self.after(0, lambda: self.undo_btn.config(state="normal"))
            if not dry:
                self.after(0, lambda: (
                    messagebox.showinfo("Done", summary),
                    self._scan_projects(Path(self.src_var.get()))))

        threading.Thread(target=_worker, daemon=True).start()

    def _undo(self):
        if not self.last_ops:
            messagebox.showinfo("Nothing to undo", "No recent operations to undo.")
            return
        
        if messagebox.askyesno("Confirm Undo", 
                               f"This will undo {len(self.last_ops)} operation(s). Continue?"):
            self.undo_btn.config(state="disabled", text="Undoing…")
            
            def _undo_worker():
                count = 0
                for op_type, src, dst in reversed(self.last_ops):
                    try:
                        if op_type in ("MOVE", "MOVE-TREE"):
                            dst_path = Path(dst)
                            src_path = Path(src)
                            if dst_path.exists():
                                shutil.move(str(dst_path), str(src_path))
                                count += 1
                    except Exception as e:
                        self._write_log("INFO", f"Could not undo: {str(e)}", "")
                
                self.after(0, lambda: (
                    self.undo_btn.config(state="disabled", text="↶  Undo"),
                    self._write_log("INFO", f"Undo completed: {count} operation(s) reversed.", ""),
                    messagebox.showinfo("Undo Complete", f"Successfully undone {count} operation(s).")
                ))
                self.last_ops = []
            
            threading.Thread(target=_undo_worker, daemon=True).start()


# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = App()
    app.mainloop()