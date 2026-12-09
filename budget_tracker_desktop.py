"""
Budget Tracker - Desktop Edition (pure Python: Tkinter + SQLite)
-----------------------------------------------------------------
Track income and expenses, set monthly category budgets, see a spending
chart and a daily allowance, and export any month to CSV.

Needs only Python 3.8+ (Tkinter and SQLite ship with it). Run:
    python budget_tracker_desktop.py
"""
import calendar
import csv
import math
import os
import sqlite3
import tkinter as tk
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

# Data lives in the user's home folder, so it survives when the app is
# packaged into a double-clickable .app/.exe (and is never committed to Git).
DATA_DIR = os.path.join(os.path.expanduser("~"), ".budget_tracker")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "budget_desktop.db")

EXPENSE_CATS = ["Food", "Rent", "Transport", "Study", "Bills", "Fun", "Other"]
INCOME_CATS = ["Allowance", "Business", "Other income"]
ICONS = {
    "Food": "🍔", "Rent": "🏠", "Transport": "🚌", "Study": "📚", "Bills": "💡",
    "Fun": "🎮", "Other": "🧩", "Allowance": "🎓", "Business": "💼", "Other income": "💰",
}

# Colours
BG, CARD, INK, MUTED = "#eef0fb", "#ffffff", "#1b2340", "#6b7494"
ACC, ACC_DARK, ACC_SOFT = "#4f46e5", "#4338ca", "#e0defd"
INC, EXP, WARN, LINE = "#12a37a", "#e5484d", "#f0a020", "#e3e6f4"
GRAD_A, GRAD_B = "#4f46e5", "#9333ea"          # hero gradient (indigo -> violet)
PALETTE = ["#4f46e5", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899"]

FONT_FAMILY = "TkDefaultFont"  # replaced with the best available font at start-up


def font(size, bold=False):
    return (FONT_FAMILY, size, "bold") if bold else (FONT_FAMILY, size)


def pick_font_family(root):
    """Choose a clean system font: Segoe UI on Windows, Helvetica Neue on Mac, etc."""
    available = set(tkfont.families(root))
    for name in ("Segoe UI", "Helvetica Neue", "SF Pro Text", "Inter", "Roboto",
                 "Ubuntu", "Noto Sans", "DejaVu Sans", "Arial"):
        if name in available:
            return name
    return "TkDefaultFont"


# ----------------------------------------------------------------- helpers
def inr(n):
    """Format a number as rupees with Indian digit grouping (12,34,567)."""
    n = round(n)
    s = str(abs(n))
    if len(s) > 3:
        head, tail, parts = s[:-3], s[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + "₹" + s


def summarize(rows):
    """Totals for one month's rows -> (income, spent, spent-by-category)."""
    income = sum(r["amount"] for r in rows if r["type"] == "income")
    by_cat = {}
    for r in rows:
        if r["type"] == "expense":
            by_cat[r["category"]] = by_cat.get(r["category"], 0) + r["amount"]
    return income, sum(by_cat.values()), by_cat


def label_for(cat):
    return f"{ICONS.get(cat, '•')}  {cat}"


def lerp_color(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


# ---------------------------------------------------------------- database
class Database:
    def __init__(self, path=DB_PATH):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT NOT NULL CHECK (type IN ('income','expense')),
                amount REAL NOT NULL CHECK (amount > 0),
                category TEXT NOT NULL,
                note TEXT DEFAULT '',
                date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS budgets (
                category TEXT PRIMARY KEY,
                limit_amt REAL NOT NULL
            );""")

    def add(self, kind, amount, category, note, day):
        self.conn.execute(
            "INSERT INTO transactions (type, amount, category, note, date) VALUES (?,?,?,?,?)",
            (kind, amount, category, note, day))
        self.conn.commit()

    def delete(self, tx_id):
        self.conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
        self.conn.commit()

    def month_rows(self, month):
        return self.conn.execute(
            "SELECT * FROM transactions WHERE substr(date,1,7) = ? ORDER BY date DESC, id DESC",
            (month,)).fetchall()

    def limits(self):
        return {r["category"]: r["limit_amt"] for r in self.conn.execute("SELECT * FROM budgets")}

    def set_limits(self, limits):
        for cat, amt in limits.items():
            self.conn.execute(
                "INSERT INTO budgets (category, limit_amt) VALUES (?,?) "
                "ON CONFLICT(category) DO UPDATE SET limit_amt = excluded.limit_amt", (cat, amt))
        self.conn.commit()


# --------------------------------------------------------------------- GUI
class Hero(tk.Canvas):
    """Gradient banner showing the big 'left to spend' number and three stat chips."""
    HEIGHT = 196

    def __init__(self, master):
        super().__init__(master, height=self.HEIGHT, bg=BG, highlightthickness=0)
        self.data = dict(left=0, perday="", inc=0, exp=0, sav=0)
        self.bind("<Configure>", lambda e: self.draw())

    def show(self, **data):
        self.data = data
        self.draw()

    def _corner(self, x, y, sx, sy, r=18):
        """Paint a BG-coloured corner so the gradient banner looks rounded."""
        pts = [x, y, x + sx * r, y]
        cx, cy = x + sx * r, y + sy * r
        for deg in range(90, -1, -10):
            t = math.radians(deg)
            pts += [cx - sx * r * math.cos(t), cy - sy * r * math.sin(t)]
        self.create_polygon(pts, fill=BG, outline=BG)

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.HEIGHT
        if w < 100:
            return
        d = self.data
        for x in range(0, w, 4):
            self.create_rectangle(x, 0, x + 4, h, fill=lerp_color(GRAD_A, GRAD_B, x / w), outline="")
        # soft decorative circles
        self.create_oval(w - 150, -70, w + 50, 130, fill=lerp_color(GRAD_B, "#ffffff", 0.12), outline="")
        self.create_oval(w - 270, 70, w - 150, 190,
                         fill=lerp_color(lerp_color(GRAD_A, GRAD_B, 0.8), "#ffffff", 0.08), outline="")
        for x, y, sx, sy in ((0, 0, 1, 1), (w, 0, -1, 1), (0, h, 1, -1), (w, h, -1, -1)):
            self._corner(x, y, sx, sy)

        self.create_text(30, 22, anchor="nw", text="LEFT TO SPEND THIS MONTH", fill="#d6d3ff", font=font(9, True))
        self.create_text(30, 40, anchor="nw", text=inr(d["left"]),
                         fill="#ffd0d0" if d["left"] < 0 else "#ffffff", font=font(36, True))
        self.create_text(30, 94, anchor="nw", text=d["perday"], fill="#e4e1ff", font=font(11))

        pad, gap, ch = 30, 14, 54
        cw = (w - 2 * pad - 2 * gap) / 3
        y = h - 18 - ch
        chips = (("💰  Income", inr(d["inc"]), INC), ("🛍  Spent", inr(d["exp"]), EXP),
                 ("🏦  Saved", f"{d['sav']}%", INK))
        for i, (title, value, color) in enumerate(chips):
            x = pad + i * (cw + gap)
            round_rect(self, x, y, x + cw, y + ch, 14, fill=CARD, outline=CARD)
            self.create_text(x + 16, y + 10, anchor="nw", text=title, fill=MUTED, font=font(9))
            self.create_text(x + 16, y + 27, anchor="nw", text=value, fill=color, font=font(15, True))


class App(tk.Tk):
    def __init__(self, db):
        super().__init__()
        global FONT_FAMILY
        FONT_FAMILY = pick_font_family(self)
        self.db = db
        self.month = date.today().replace(day=1)
        self.by_cat = {}
        self.title("Budget Tracker")
        self.geometry("900x780")
        self.minsize(820, 700)
        self.configure(bg=BG)
        self._style()
        self._header()
        self.hero = Hero(self)
        self.hero.pack(fill="x", padx=18, pady=(2, 8))
        self._tabs()
        self.refresh()

    # ---- styling
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        self.option_add("*TCombobox*Listbox.font", font(11))
        self.option_add("*TCombobox*Listbox.selectBackground", ACC)
        st.configure(".", background=BG, foreground=INK, font=font(11))
        st.configure("Card.TFrame", background=CARD)
        st.configure("Card.TLabel", background=CARD, foreground=INK, font=font(11))
        st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=font(10))
        st.configure("Bad.TLabel", background=CARD, foreground=EXP, font=font(10, True))
        st.configure("Head.TLabel", background=CARD, foreground=MUTED, font=font(9, True))

        st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
        st.configure("TNotebook.Tab", padding=(20, 10), background="#dfe2f5", foreground=MUTED,
                     font=font(11, True), borderwidth=0)
        st.map("TNotebook.Tab", background=[("selected", CARD)], foreground=[("selected", ACC)])

        st.configure("Accent.TButton", background=ACC, foreground="white", padding=(18, 8),
                     font=font(11, True), borderwidth=0, focusthickness=0)
        st.map("Accent.TButton", background=[("active", ACC_DARK), ("pressed", ACC_DARK)])
        st.configure("Ghost.TButton", background=CARD, foreground=ACC, padding=(14, 7),
                     font=font(10, True), bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, focusthickness=0)
        st.map("Ghost.TButton", background=[("active", ACC_SOFT)])
        st.configure("Danger.TButton", background=CARD, foreground=EXP, padding=(14, 7),
                     font=font(10, True), bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, focusthickness=0)
        st.map("Danger.TButton", background=[("active", "#fde8e8")])

        for widget in ("TEntry", "TCombobox"):
            st.configure(widget, fieldbackground="white", bordercolor=LINE, lightcolor=LINE,
                         darkcolor=LINE, padding=6, foreground=INK)
            st.map(widget, bordercolor=[("focus", ACC)], lightcolor=[("focus", ACC)],
                   darkcolor=[("focus", ACC)])
        st.configure("TCombobox", arrowcolor=ACC, background=CARD)
        st.map("TCombobox", fieldbackground=[("readonly", "white")],
               selectbackground=[("readonly", "white")], selectforeground=[("readonly", INK)])

        st.configure("Treeview", rowheight=36, background=CARD, fieldbackground=CARD,
                     font=font(11), borderwidth=0)
        st.map("Treeview", background=[("selected", ACC_SOFT)], foreground=[("selected", INK)])
        st.configure("Treeview.Heading", background="#f1f2fb", foreground=MUTED, font=font(9, True),
                     relief="flat", padding=(8, 8))
        st.map("Treeview.Heading", background=[("active", "#f1f2fb")])
        for name, color in (("ok", ACC), ("warn", WARN), ("over", EXP)):
            st.configure(f"{name}.Horizontal.TProgressbar", background=color,
                         troughcolor=LINE, borderwidth=0, thickness=12)

    # ---- header with title and month navigation
    def _header(self):
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=18, pady=(16, 10))
        title = tk.Frame(bar, bg=BG)
        title.pack(side="left")
        tk.Label(title, text="💸  Budget Tracker", bg=BG, fg=INK, font=font(20, True)).pack(anchor="w")
        tk.Label(title, text="Know where your money goes", bg=BG, fg=MUTED, font=font(10)).pack(anchor="w")
        ttk.Button(bar, text="⬇  Export CSV", style="Ghost.TButton", command=self.export_csv).pack(side="right")
        nav = tk.Frame(bar, bg=BG)
        nav.pack(side="right", padx=16)
        ttk.Button(nav, text="◀", style="Ghost.TButton", width=3,
                   command=lambda: self.shift_month(-1)).pack(side="left")
        self.month_lbl = tk.Label(nav, bg=BG, fg=INK, width=15, font=font(12, True))
        self.month_lbl.pack(side="left")
        ttk.Button(nav, text="▶", style="Ghost.TButton", width=3,
                   command=lambda: self.shift_month(1)).pack(side="left")

    # ---- tabs
    def _tabs(self):
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True, padx=18, pady=(4, 18))
        self._tab_transactions()
        self._tab_budgets()
        self._tab_chart()
        self.tabs.bind("<<NotebookTabChanged>>", lambda e: self.draw_chart())

    def _tab_transactions(self):
        tab = ttk.Frame(self.tabs, style="Card.TFrame", padding=16)
        self.tabs.add(tab, text="🧾  Transactions")
        form = ttk.Frame(tab, style="Card.TFrame")
        form.pack(fill="x")
        form.columnconfigure(4, weight=1)          # spare space sits on the right, so Add never gets squeezed
        self.kind = tk.StringVar(value="Expense")
        self.amount = tk.StringVar()
        self.cat = tk.StringVar()
        self.day = tk.StringVar(value=date.today().isoformat())
        self.note = tk.StringVar()
        for i, text in enumerate(("TYPE", "AMOUNT (₹)", "CATEGORY", "DATE")):
            ttk.Label(form, text=text, style="Head.TLabel").grid(row=0, column=i, sticky="w", padx=4, pady=(0, 4))
        kind_box = ttk.Combobox(form, textvariable=self.kind, values=["Expense", "Income"],
                                state="readonly", width=9, font=font(11))
        kind_box.grid(row=1, column=0, padx=4)
        kind_box.bind("<<ComboboxSelected>>", lambda e: self._fill_cats())
        self.amount_entry = ttk.Entry(form, textvariable=self.amount, width=11, font=font(11))
        self.amount_entry.grid(row=1, column=1, padx=4)
        self.cat_box = ttk.Combobox(form, textvariable=self.cat, state="readonly", width=16, font=font(11))
        self.cat_box.grid(row=1, column=2, padx=4)
        ttk.Entry(form, textvariable=self.day, width=12, font=font(11)).grid(row=1, column=3, padx=4)
        ttk.Label(form, text="NOTE (OPTIONAL)", style="Head.TLabel").grid(
            row=2, column=0, columnspan=4, sticky="w", padx=4, pady=(12, 4))
        note_entry = ttk.Entry(form, textvariable=self.note, font=font(11))
        note_entry.grid(row=3, column=0, columnspan=4, padx=4, sticky="ew")
        ttk.Button(form, text="＋  Add", style="Accent.TButton", command=self.add_tx).grid(
            row=3, column=4, padx=(12, 4), sticky="e")
        for w in (self.amount_entry, note_entry):
            w.bind("<Return>", lambda e: self.add_tx())
        self._fill_cats()

        wrap = ttk.Frame(tab, style="Card.TFrame")
        wrap.pack(fill="both", expand=True, pady=(16, 0))
        cols = ("date", "category", "note", "amount")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse")
        for col, text, width, anchor, stretch in (
                ("date", "DATE", 110, "w", False), ("category", "CATEGORY", 150, "w", False),
                ("note", "NOTE", 260, "w", True), ("amount", "AMOUNT", 130, "e", False)):
            self.tree.heading(col, text=text, anchor=anchor)
            self.tree.column(col, width=width, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("income", foreground=INC)
        self.tree.tag_configure("expense", foreground=INK)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Delete>", lambda e: self.delete_tx())

        foot = ttk.Frame(tab, style="Card.TFrame")
        foot.pack(fill="x", pady=(10, 0))
        self.count_lbl = ttk.Label(foot, style="Muted.TLabel")
        self.count_lbl.pack(side="left")
        ttk.Button(foot, text="🗑  Delete selected", style="Danger.TButton", command=self.delete_tx).pack(side="right")

    def _tab_budgets(self):
        tab = ttk.Frame(self.tabs, style="Card.TFrame", padding=22)
        self.tabs.add(tab, text="🎯  Budgets")
        tab.columnconfigure(1, weight=1)
        ttk.Label(tab, text="Set a monthly limit for each category. The bar turns amber at 80% and red when you pass it.",
                  style="Muted.TLabel").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 14))
        for col, text in enumerate(("CATEGORY", "PROGRESS", "SPENT", "MONTHLY LIMIT (₹)")):
            ttk.Label(tab, text=text, style="Head.TLabel").grid(row=1, column=col, sticky="w", padx=(0, 12))
        self.limit_vars, self.bars, self.spent_lbls = {}, {}, {}
        for i, c in enumerate(EXPENSE_CATS, start=2):
            ttk.Label(tab, text=label_for(c), style="Card.TLabel", width=14).grid(row=i, column=0, sticky="w", pady=9)
            bar = ttk.Progressbar(tab, maximum=100, style="ok.Horizontal.TProgressbar")
            bar.grid(row=i, column=1, padx=(0, 16), sticky="ew")
            self.bars[c] = bar
            self.spent_lbls[c] = ttk.Label(tab, style="Muted.TLabel", width=26)
            self.spent_lbls[c].grid(row=i, column=2, sticky="w")
            self.limit_vars[c] = tk.StringVar()
            ttk.Entry(tab, textvariable=self.limit_vars[c], width=12, font=font(11)).grid(row=i, column=3, sticky="w")
        ttk.Button(tab, text="💾  Save budgets", style="Accent.TButton", command=self.save_limits).grid(
            row=len(EXPENSE_CATS) + 2, column=3, pady=(20, 0), sticky="e")

    def _tab_chart(self):
        tab = ttk.Frame(self.tabs, style="Card.TFrame", padding=10)
        self.tabs.add(tab, text="📊  Spending chart")
        self.canvas = tk.Canvas(tab, bg=CARD, highlightthickness=0, height=300)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.draw_chart())

    # ---- behaviour
    def _fill_cats(self):
        cats = EXPENSE_CATS if self.kind.get() == "Expense" else INCOME_CATS
        self.cat_box.configure(values=[label_for(c) for c in cats])
        self.cat.set(label_for(cats[0]))

    def _category(self):
        """The chosen category without its icon, e.g. '🍔  Food' -> 'Food'."""
        return self.cat.get().split("  ", 1)[-1]

    def shift_month(self, delta):
        y, m = self.month.year, self.month.month + delta
        y += (m - 1) // 12
        self.month = date(y, (m - 1) % 12 + 1, 1)
        self.refresh()

    def add_tx(self):
        try:
            amount = float(self.amount.get())
            datetime.strptime(self.day.get(), "%Y-%m-%d")
        except ValueError:
            messagebox.showerror("Check your entry", "Enter a numeric amount and a date like 2026-10-29.")
            return
        if amount <= 0:
            messagebox.showerror("Check your entry", "Amount must be greater than zero.")
            return
        self.db.add(self.kind.get().lower(), amount, self._category(), self.note.get().strip()[:60], self.day.get())
        self.month = datetime.strptime(self.day.get(), "%Y-%m-%d").date().replace(day=1)
        self.amount.set("")
        self.note.set("")
        self.refresh()
        self.amount_entry.focus_set()

    def delete_tx(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Delete", "Select a transaction first.")
            return
        if messagebox.askyesno("Delete", "Delete the selected transaction?"):
            self.db.delete(int(sel[0]))
            self.refresh()

    def save_limits(self):
        limits = {}
        for c, var in self.limit_vars.items():
            try:
                limits[c] = max(0.0, float(var.get() or 0))
            except ValueError:
                messagebox.showerror("Check your entry", f"The limit for {c} must be a number.")
                return
        self.db.set_limits(limits)
        self.refresh()

    def export_csv(self):
        key = self.month.strftime("%Y-%m")
        path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=f"budget_{key}.csv",
                                            filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Date", "Type", "Category", "Note", "Amount"])
            for r in self.db.month_rows(key):
                w.writerow([r["date"], r["type"], r["category"], r["note"], r["amount"]])
        messagebox.showinfo("Export", f"Saved to {path}")

    def refresh(self):
        key = self.month.strftime("%Y-%m")
        self.month_lbl.configure(text=self.month.strftime("%B %Y"))
        rows = self.db.month_rows(key)
        income, spent, self.by_cat = summarize(rows)
        left = income - spent

        today = date.today()
        days = calendar.monthrange(self.month.year, self.month.month)[1]
        remaining = days - today.day + 1 if (today.year, today.month) == (self.month.year, self.month.month) else days
        if left > 0:
            perday = f"About {inr(left / remaining)} a day for {remaining} days"
        elif left < 0:
            perday = "You have spent more than you earned this month"
        else:
            perday = "Add income to see your daily allowance"
        saved = max(0, round(left / income * 100)) if income > 0 else 0
        self.hero.show(left=left, perday=perday, inc=income, exp=spent, sav=saved)

        self.tree.delete(*self.tree.get_children())
        for r in rows:
            sign = "+" if r["type"] == "income" else "−"
            self.tree.insert("", "end", iid=str(r["id"]), tags=(r["type"],),
                             values=(r["date"], label_for(r["category"]), r["note"] or "-",
                                     f"{sign}{inr(r['amount'])}"))
        self.count_lbl.configure(text=f"{len(rows)} transaction{'s' if len(rows) != 1 else ''} this month"
                                 if rows else "No transactions yet this month. Add one above.")

        limits = self.db.limits()
        for c in EXPENSE_CATS:
            lim, sp = limits.get(c, 0), self.by_cat.get(c, 0)
            pct = sp / lim * 100 if lim else 0
            self.limit_vars[c].set(str(int(lim)) if lim else "")
            self.bars[c]["value"] = min(100, pct)
            style = "over" if lim and sp > lim else "warn" if lim and pct >= 80 else "ok"
            self.bars[c].configure(style=f"{style}.Horizontal.TProgressbar")
            if lim:
                text = f"{inr(sp)} of {inr(lim)}  ({pct:.0f}%)"
            else:
                text = f"{inr(sp)} spent (no limit)"
            self.spent_lbls[c].configure(text=text + ("  over!" if style == "over" else ""),
                                         style="Bad.TLabel" if style == "over" else "Muted.TLabel")
        self.draw_chart()

    def draw_chart(self):
        cv = self.canvas
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        data = sorted(((c, v) for c, v in self.by_cat.items() if v > 0), key=lambda d: -d[1])
        if not data:
            cv.create_text(w / 2, h / 2 - 14, text="📭", font=font(32))
            cv.create_text(w / 2, h / 2 + 22, text="No expenses in this month yet.", fill=MUTED, font=font(12))
            return
        total = sum(v for _, v in data)
        size = max(140, min(h - 40, int(w * 0.42)))
        x0, y0 = 36, (h - size) / 2
        start = 90
        for c, v in data:
            extent = min(359.99, v / total * 360)
            cv.create_arc(x0, y0, x0 + size, y0 + size, start=start, extent=-extent,
                          fill=PALETTE[EXPENSE_CATS.index(c) % len(PALETTE)], outline=CARD, width=3)
            start -= extent
        pad = size * 0.30
        cv.create_oval(x0 + pad, y0 + pad, x0 + size - pad, y0 + size - pad, fill=CARD, outline=CARD)
        cv.create_text(x0 + size / 2, y0 + size / 2 - 12, text="Spent", fill=MUTED, font=font(10))
        cv.create_text(x0 + size / 2, y0 + size / 2 + 10, text=inr(total), fill=INK, font=font(16, True))

        lx, right = x0 + size + 56, w - 36
        row_h = 46
        ly = max(10, (h - len(data) * row_h) / 2)
        for c, v in data:
            color = PALETTE[EXPENSE_CATS.index(c) % len(PALETTE)]
            round_rect(cv, lx, ly + 8, lx + 16, ly + 24, 5, fill=color, outline=color)
            cv.create_text(lx + 28, ly + 8, anchor="nw", text=label_for(c), fill=INK, font=font(12, True))
            cv.create_text(lx + 28, ly + 29, anchor="nw", text=f"{v / total * 100:.0f}% of spending",
                           fill=MUTED, font=font(9))
            cv.create_text(right, ly + 17, anchor="e", text=inr(v), fill=INK, font=font(12, True))
            ly += row_h


def main():
    app = App(Database())
    app.mainloop()


if __name__ == "__main__":
    main()
