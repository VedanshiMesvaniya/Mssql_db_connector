"""
Antarkosh SQL Console
----------------------
A modern, standalone Microsoft SQL Server query desktop console.
Built with CustomTkinter, pyodbc, and pandas.
Runs natively with: python app.py

ip:- 192.168.1.51
username:- admin
pwd:- admin
 
database name:- QTS_AIS
User: sa
password : @sql2022@@
 
"""

import os
import re
import sys
import time
import uuid
import threading
import textwrap
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import customtkinter as ctk
import pandas as pd
import pyodbc
from tkinter import ttk, messagebox, filedialog

# -----------------------------------------------------------------------------
# Configuration & Constants
# -----------------------------------------------------------------------------
APP_TITLE = "Antarkosh SQL Console"
DRIVER_NAME = "ODBC Driver 18 for SQL Server"
DEFAULT_PORT = "1433"
DEFAULT_MAX_ROWS = 5000
CONNECTION_TIMEOUT_SECONDS = 15
QUERY_TIMEOUT_SECONDS = 30
SAMPLE_QUERY = "SELECT TOP (100) * FROM dbo.YourTable;"

# Set modern appearance mode & default theme
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------
def escape_odbc_value(val: str) -> str:
    if not val:
        return ""
    if any(char in val for char in (";", "{", "}", " ", "\t")):
        escaped = val.replace("}", "}}")
        return f"{{{escaped}}}"
    return val


def sanitize_error_message(error_msg: str, password: str = "") -> str:
    if not error_msg:
        return "An unknown error occurred."
    sanitized = error_msg
    if password and password in sanitized:
        sanitized = sanitized.replace(password, "******")
    sanitized = re.sub(r"(?i)PWD=[^;]+;", "PWD=******;", sanitized)
    sanitized = re.sub(r"(?i)PWD=[^;]+$", "PWD=******", sanitized)
    return sanitized


def get_available_driver() -> str:
    drivers = pyodbc.drivers()
    if DRIVER_NAME in drivers:
        return DRIVER_NAME
    sql_drivers = [d for d in drivers if "SQL Server" in d]
    if sql_drivers:
        return sql_drivers[0]
    return DRIVER_NAME


def build_connection_string(
    server: str,
    port: str,
    database: str,
    username: str,
    password: str,
    driver: str,
    trust_server_certificate: bool = True,
    encrypt: Optional[bool] = None,
) -> str:
    clean_server = server.strip()
    clean_port = port.strip()

    if clean_port and ("," not in clean_server) and ("\\" not in clean_server):
        server_spec = f"{clean_server},{clean_port}"
    else:
        server_spec = clean_server

    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={server_spec}",
    ]

    if database.strip():
        parts.append(f"DATABASE={database.strip()}")

    if username.strip() or password:
        if any(c in password for c in (";", "{", "}")):
            escaped_pwd = "{" + password.replace("}", "}}") + "}"
        else:
            escaped_pwd = password
        parts.append(f"UID={username.strip()}")
        parts.append(f"PWD={escaped_pwd}")
    else:
        parts.append("Trusted_Connection=yes")

    if trust_server_certificate:
        parts.append("TrustServerCertificate=yes")

    if encrypt is not None:
        parts.append(f"Encrypt={'yes' if encrypt else 'no'}")

    return ";".join(parts) + ";"


def serialize_cell(val: Any) -> Any:
    if val is None:
        return "NULL"
    if isinstance(val, (bytes, bytearray, memoryview)):
        return "0x" + bytes(val).hex()
    if isinstance(val, uuid.UUID):
        return str(val)
    return str(val)


def test_mssql_connection(
    conn_str: str, password: str = ""
) -> Tuple[bool, Optional[str], Optional[str]]:
    try:
        with pyodbc.connect(conn_str, timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
                cur.execute("SELECT @@VERSION;")
                row = cur.fetchone()
                version_info = row[0].split("\n")[0] if row else "Connected"
                return True, version_info, None
    except Exception as e:
        clean_msg = sanitize_error_message(str(e), password)
        return False, None, clean_msg


def execute_sql_query(
    conn_str: str,
    sql: str,
    password: str = "",
    max_rows: int = DEFAULT_MAX_ROWS,
) -> Dict[str, Any]:
    conn = None
    cursor = None
    start_time = time.perf_counter()

    try:
        conn = pyodbc.connect(conn_str, timeout=CONNECTION_TIMEOUT_SECONDS)
        conn.timeout = QUERY_TIMEOUT_SECONDS
        cursor = conn.cursor()

        cursor.execute(sql)
        duration_seconds = time.perf_counter() - start_time

        result_sets: List[Dict[str, Any]] = []
        messages: List[str] = []

        while True:
            if cursor.description is not None:
                columns = [col[0] for col in cursor.description]
                fetched_rows = cursor.fetchmany(max_rows + 1)
                is_truncated = len(fetched_rows) > max_rows
                display_rows = fetched_rows[:max_rows] if is_truncated else fetched_rows

                clean_rows = [
                    [serialize_cell(cell) for cell in row]
                    for row in display_rows
                ]
                df = pd.DataFrame(clean_rows, columns=columns)

                result_sets.append({
                    "columns": columns,
                    "rows": clean_rows,
                    "df": df,
                    "row_count": len(display_rows),
                    "is_truncated": is_truncated,
                })
            else:
                rowcount = cursor.rowcount
                if rowcount != -1:
                    messages.append(f"Statement executed. Affected rows: {rowcount}")

            try:
                has_more = cursor.nextset()
            except Exception:
                has_more = False

            if not has_more:
                break

        try:
            conn.commit()
        except Exception:
            pass

        return {
            "success": True,
            "duration": duration_seconds,
            "result_sets": result_sets,
            "messages": messages,
            "error": None,
        }

    except Exception as e:
        duration_seconds = time.perf_counter() - start_time
        clean_err = sanitize_error_message(str(e), password)
        return {
            "success": False,
            "duration": duration_seconds,
            "result_sets": [],
            "messages": [],
            "error": clean_err,
        }
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


# -----------------------------------------------------------------------------
# History Entry (in-memory, lost on shutdown)
# -----------------------------------------------------------------------------
class HistoryEntry:
    def __init__(self, query: str, result: Dict[str, Any], server: str, database: str):
        self.id = str(uuid.uuid4())
        self.timestamp = datetime.now()
        self.query = query
        self.result = result          # full result dict from execute_sql_query
        self.server = server
        self.database = database

    @property
    def label(self) -> str:
        """Short one-line label shown in the history list."""
        ts = self.timestamp.strftime("%H:%M:%S")
        q_short = self.query.strip().replace("\n", " ")
        q_short = q_short[:55] + "…" if len(q_short) > 55 else q_short
        status = "✅" if self.result.get("success") else "❌"
        return f"{status}  {ts}  {q_short}"

    def to_markdown(self) -> str:
        """Render this history entry as a Markdown document."""
        ts = self.timestamp.strftime("%Y-%m-%d %H:%M:%S")
        lines = [
            f"# SQL Query – {ts}",
            "",
            f"**Server:** `{self.server}`  ",
            f"**Database:** `{self.database}`  ",
            f"**Executed:** {ts}",
            "",
            "---",
            "",
            "## Query",
            "",
            "```sql",
            self.query.strip(),
            "```",
            "",
            "---",
            "",
            "## Result",
            "",
        ]

        result = self.result
        duration = result.get("duration", 0)
        dur_str = f"{duration * 1000:.1f} ms" if duration < 1.0 else f"{duration:.2f} s"

        if not result.get("success"):
            lines += [
                f"> ❌ **Execution Failed** — Time: {dur_str}",
                "",
                "```",
                result.get("error", "Unknown error"),
                "```",
            ]
            return "\n".join(lines)

        result_sets = result.get("result_sets", [])
        messages = result.get("messages", [])

        lines.append(f"**Status:** ✅ Success  &nbsp;&nbsp; **Time:** {dur_str}")
        lines.append("")

        if messages:
            for msg in messages:
                lines.append(f"- {msg}")
            lines.append("")

        if not result_sets:
            lines.append("_Statement executed successfully — 0 rows returned._")
        else:
            for idx, rs in enumerate(result_sets):
                if len(result_sets) > 1:
                    lines.append(f"### Result Set {idx + 1}")
                    lines.append("")

                cols = rs["columns"]
                rows = rs["rows"]
                row_count = rs["row_count"]
                is_trunc = rs["is_truncated"]

                lines.append(f"**Rows:** {row_count:,}   **Columns:** {len(cols)}")
                if is_trunc:
                    lines.append(f"> ⚠️ Results truncated — only the first {row_count:,} rows are shown.")
                lines.append("")

                # Markdown table
                header = "| " + " | ".join(str(c) for c in cols) + " |"
                sep = "| " + " | ".join("---" for _ in cols) + " |"
                lines.append(header)
                lines.append(sep)
                for row in rows:
                    # Escape pipe chars inside cells
                    cells = [str(v).replace("|", "\\|").replace("\n", " ") for v in row]
                    lines.append("| " + " | ".join(cells) + " |")
                lines.append("")

        return "\n".join(lines)


# -----------------------------------------------------------------------------
# Modern Desktop UI Application
# -----------------------------------------------------------------------------
class ModernAntarkoshApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry("1500x850")
        self.minsize(1100, 650)

        self.driver_name = get_available_driver()
        self.current_df: Optional[pd.DataFrame] = None

        # In-memory query history (cleared on shutdown)
        self._history: List[HistoryEntry] = []

        # Build UI
        self._configure_treeview_style()
        self._build_layout()

    # -------------------------------------------------------------------------
    # Treeview dark-theme styling
    # -------------------------------------------------------------------------
    def _configure_treeview_style(self):
        style = ttk.Style(self)
        style.theme_use("default")

        bg_color = "#161b22"
        fg_color = "#f0f6fc"
        header_bg = "#21262d"
        header_fg = "#ffffff"
        select_bg = "#1f6feb"

        style.configure(
            "Modern.Treeview",
            background=bg_color,
            foreground=fg_color,
            fieldbackground=bg_color,
            rowheight=34,
            font=("Segoe UI", 11),
            borderwidth=0,
        )
        style.configure(
            "Modern.Treeview.Heading",
            background=header_bg,
            foreground=header_fg,
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            padding=8,
        )
        style.map(
            "Modern.Treeview",
            background=[("selected", select_bg)],
            foreground=[("selected", "#ffffff")],
        )
        style.map(
            "Modern.Treeview.Heading",
            background=[("active", "#30363d")],
            foreground=[("active", "#58a6ff")],
        )

        # History list box styling
        style.configure(
            "History.Treeview",
            background="#18181b",
            foreground="#c9d1d9",
            fieldbackground="#18181b",
            rowheight=30,
            font=("Segoe UI", 10),
            borderwidth=0,
        )
        style.configure(
            "History.Treeview.Heading",
            background="#21262d",
            foreground="#8b949e",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
        )
        style.map(
            "History.Treeview",
            background=[("selected", "#1f6feb")],
            foreground=[("selected", "#ffffff")],
        )

    # -------------------------------------------------------------------------
    # Layout
    # -------------------------------------------------------------------------
    def _build_layout(self):
        # 3 Columns: [Left Sidebar 300] | [Main area, flex] | [History panel 290]
        self.grid_columnconfigure(0, weight=0, minsize=300)
        self.grid_columnconfigure(1, weight=1)
        self.grid_columnconfigure(2, weight=0, minsize=290)
        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_main_area()
        self._build_history_panel()

    # =========================================================================
    # LEFT SIDEBAR  — Connection Settings
    # =========================================================================
    def _build_sidebar(self):
        sidebar = ctk.CTkFrame(self, corner_radius=0, width=300, fg_color="#18181b")
        sidebar.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        sidebar.grid_propagate(False)

        # Brand
        brand_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        brand_frame.pack(fill="x", padx=16, pady=(18, 12))

        ctk.CTkLabel(
            brand_frame,
            text="🗄️ Antarkosh",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color="#f8fafc",
        ).pack(anchor="w")

        ctk.CTkLabel(
            brand_frame,
            text="Standalone SQL Console",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94a3b8",
        ).pack(anchor="w", pady=(1, 0))

        ctk.CTkLabel(
            sidebar,
            text=f"Driver: {self.driver_name}",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#64748b",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkFrame(sidebar, height=1, fg_color="#27272a").pack(fill="x", padx=16, pady=(0, 12))

        # Scrollable form
        form_frame = ctk.CTkScrollableFrame(sidebar, fg_color="transparent")
        form_frame.pack(fill="both", expand=True, padx=8, pady=0)

        def _field(label, placeholder, default="", show=None):
            ctk.CTkLabel(form_frame, text=label,
                         font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                         anchor="w").pack(fill="x", padx=8, pady=(2, 2))
            kw = dict(height=36, corner_radius=6,
                      font=ctk.CTkFont(family="Segoe UI", size=13),
                      placeholder_text=placeholder)
            if show:
                kw["show"] = show
            e = ctk.CTkEntry(form_frame, **kw)
            if default:
                e.insert(0, default)
            e.pack(fill="x", padx=8, pady=(0, 8))
            return e

        self.entry_server = _field("Server / Host", "192.168.1.51 or localhost", "192.168.1.51")
        self.entry_port   = _field("Port (1433, blank for named instance)", "1433", DEFAULT_PORT)
        self.entry_db     = _field("Database Name", "QTS_AIS or master", "QTS_AIS")
        self.entry_user   = _field("SQL Server Username", "sa", "sa")
        self.entry_pwd    = _field("Password", "••••••••", "@sql2022@@", show="*")

        self.switch_encrypt = ctk.CTkSwitch(
            form_frame, text="Encrypt Connection (TLS)",
            font=ctk.CTkFont(size=12), onvalue=True, offvalue=False)
        self.switch_encrypt.select()
        self.switch_encrypt.pack(anchor="w", padx=8, pady=(4, 6))

        self.switch_trust_cert = ctk.CTkSwitch(
            form_frame, text="Trust Server Certificate",
            font=ctk.CTkFont(size=12), onvalue=True, offvalue=False,
            command=self._on_trust_cert_toggle)
        self.switch_trust_cert.select()
        self.switch_trust_cert.pack(anchor="w", padx=8, pady=(2, 6))

        self.lbl_cert_warn = ctk.CTkLabel(
            form_frame,
            text="⚠️ Trusting self-signed LAN certificates enabled",
            font=ctk.CTkFont(size=10),
            text_color="#f59e0b",
            anchor="w",
            wraplength=260,
        )
        self.lbl_cert_warn.pack(fill="x", padx=8, pady=(0, 10))

        ctk.CTkButton(
            form_frame,
            text="🔌 Test Connection",
            height=36, corner_radius=6,
            fg_color="#2563eb", hover_color="#1d4ed8",
            font=ctk.CTkFont(size=12, weight="bold"),
            command=self.on_test_connection,
        ).pack(fill="x", padx=8, pady=(6, 10))

        ctk.CTkLabel(form_frame, text="Connection Status",
                     font=ctk.CTkFont(size=11, weight="bold"),
                     anchor="w").pack(fill="x", padx=8, pady=(2, 2))

        self.status_box = ctk.CTkTextbox(
            form_frame, height=85, corner_radius=6,
            fg_color="#121214", border_width=1, border_color="#27272a",
            font=ctk.CTkFont(family="Segoe UI", size=11), wrap="word")
        self.status_box.pack(fill="x", padx=8, pady=(0, 12))
        self.status_box.insert("1.0", "Ready.\nClick 'Test Connection' to verify server reachability.")
        self.status_box.configure(state="disabled")

    # =========================================================================
    # MAIN AREA  — SQL Editor + Results
    # =========================================================================
    def _build_main_area(self):
        content = ctk.CTkFrame(self, corner_radius=0, fg_color="#09090b")
        content.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
        content.grid_rowconfigure(1, weight=0)
        content.grid_rowconfigure(3, weight=1)
        content.grid_columnconfigure(0, weight=1)

        # Top bar
        top_bar = ctk.CTkFrame(content, height=48, corner_radius=0, fg_color="#121214")
        top_bar.grid(row=0, column=0, sticky="ew")

        ctk.CTkLabel(
            top_bar, text="SQL Query Editor",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color="#fafafa").pack(side="left", padx=16, pady=10)

        self.target_lbl = ctk.CTkLabel(
            top_bar, text="Target: 192.168.1.51 • DB: QTS_AIS",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#a1a1aa")
        self.target_lbl.pack(side="right", padx=16, pady=10)

        # Query editor card
        query_card = ctk.CTkFrame(content, corner_radius=8, fg_color="#18181b",
                                   border_width=1, border_color="#27272a")
        query_card.grid(row=1, column=0, sticky="ew", padx=14, pady=(12, 8))

        self.sql_editor = ctk.CTkTextbox(
            query_card, height=135, corner_radius=6,
            fg_color="#0d1117", border_width=1, border_color="#30363d",
            font=ctk.CTkFont(family="Consolas", size=14),
            text_color="#ffffff", wrap="none")
        self.sql_editor.pack(fill="x", padx=12, pady=(10, 8))
        self.sql_editor.insert("1.0", SAMPLE_QUERY)

        # Toolbar
        toolbar = ctk.CTkFrame(query_card, fg_color="transparent")
        toolbar.pack(fill="x", padx=12, pady=(0, 10))

        self.btn_run = ctk.CTkButton(
            toolbar, text="▶ Run Query (Ctrl+Enter)",
            width=185, height=36, corner_radius=6,
            fg_color="#238636", hover_color="#2ea043",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.on_run_query)
        self.btn_run.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            toolbar, text="🗑️ Clear", width=85, height=36, corner_radius=6,
            fg_color="transparent", border_width=1, border_color="#30363d",
            hover_color="#21262d", text_color="#e4e4e7",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.on_clear_editor).pack(side="left", padx=(0, 16))

        ctk.CTkLabel(toolbar, text="Max Rows:",
                     font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                     text_color="#c9d1d9").pack(side="left", padx=(0, 6))

        self.max_rows_var = ctk.StringVar(value="5000")
        ctk.CTkOptionMenu(
            toolbar, variable=self.max_rows_var,
            values=["500", "1000", "5000", "10000"],
            width=90, height=34, corner_radius=6,
            fg_color="#21262d", button_color="#30363d",
            font=ctk.CTkFont(family="Segoe UI", size=12),
        ).pack(side="left", padx=(0, 16))

        self.btn_export = ctk.CTkButton(
            toolbar, text="📥 Export CSV",
            width=125, height=36, corner_radius=6,
            fg_color="#1f6feb", hover_color="#388bfd",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.on_export_csv, state="disabled")
        self.btn_export.pack(side="left")

        # Keyboard shortcuts
        def _on_ctrl_enter(event=None):
            self.on_run_query()
            return "break"

        self.bind("<Control-Return>", _on_ctrl_enter)
        self.bind("<Control-KP_Enter>", _on_ctrl_enter)
        self.bind("<F5>", lambda e: self.on_run_query())
        self.sql_editor.bind("<Control-Return>", _on_ctrl_enter)
        self.sql_editor.bind("<Control-KP_Enter>", _on_ctrl_enter)
        if hasattr(self.sql_editor, "_textbox"):
            self.sql_editor._textbox.bind("<Control-Return>", _on_ctrl_enter)
            self.sql_editor._textbox.bind("<Control-KP_Enter>", _on_ctrl_enter)

        # Metrics bar
        metrics_bar = ctk.CTkFrame(content, fg_color="transparent")
        metrics_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(4, 4))

        ctk.CTkLabel(metrics_bar, text="Results",
                     font=ctk.CTkFont(size=14, weight="bold"),
                     text_color="#fafafa").pack(side="left")

        self.chip_status = ctk.CTkLabel(
            metrics_bar, text="Ready",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#38bdf8")
        self.chip_status.pack(side="right", padx=(8, 0))

        self.chip_metrics = ctk.CTkLabel(
            metrics_bar, text="",
            font=ctk.CTkFont(size=11), text_color="#94a3b8")
        self.chip_metrics.pack(side="right", padx=(8, 0))

        self.lbl_notice = ctk.CTkLabel(
            content, text="",
            font=ctk.CTkFont(size=11), text_color="#f59e0b", anchor="w")
        self.lbl_notice.grid(row=2, column=0, sticky="w", padx=85, pady=(4, 4))

        # Table card
        table_card = ctk.CTkFrame(content, corner_radius=8, fg_color="#18181b",
                                   border_width=1, border_color="#27272a")
        table_card.grid(row=3, column=0, sticky="nsew", padx=14, pady=(0, 14))
        table_card.grid_rowconfigure(0, weight=1)
        table_card.grid_columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(table_card, style="Modern.Treeview", selectmode="extended")
        vsb = ttk.Scrollbar(table_card, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(table_card, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(2, 0), pady=(2, 0))
        vsb.grid(row=0, column=1, sticky="ns", pady=(2, 0))
        hsb.grid(row=1, column=0, sticky="ew", padx=(2, 0))

    # =========================================================================
    # RIGHT PANEL  — Query History
    # =========================================================================
    def _build_history_panel(self):
        panel = ctk.CTkFrame(self, corner_radius=0, width=290, fg_color="#111113")
        panel.grid(row=0, column=2, sticky="nsew", padx=0, pady=0)
        panel.grid_propagate(False)

        # Header
        hdr = ctk.CTkFrame(panel, height=48, corner_radius=0, fg_color="#18181b")
        hdr.pack(fill="x")
        hdr.pack_propagate(False)

        ctk.CTkLabel(
            hdr, text="📋  Query History",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#f8fafc",
        ).pack(side="left", padx=12, pady=12)

        # Clear all button (top-right of header)
        ctk.CTkButton(
            hdr, text="Clear",
            width=52, height=26, corner_radius=4,
            fg_color="transparent", border_width=1, border_color="#3f3f46",
            text_color="#71717a", hover_color="#27272a",
            font=ctk.CTkFont(size=10),
            command=self._on_clear_history,
        ).pack(side="right", padx=8, pady=10)

        ctk.CTkFrame(panel, height=1, fg_color="#27272a").pack(fill="x")

        # Hint label
        ctk.CTkLabel(
            panel,
            text="Select entries → Save MD",
            font=ctk.CTkFont(size=10),
            text_color="#52525b",
        ).pack(anchor="w", padx=12, pady=(6, 2))

        # History listbox (Treeview for multi-select + scrollbar)
        list_frame = ctk.CTkFrame(panel, fg_color="transparent")
        list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        self.hist_tree = ttk.Treeview(
            list_frame,
            style="History.Treeview",
            selectmode="extended",
            show="tree",          # hide column headings; single tree column
        )
        h_vsb = ttk.Scrollbar(list_frame, orient="vertical", command=self.hist_tree.yview)
        self.hist_tree.configure(yscrollcommand=h_vsb.set)
        self.hist_tree.pack(side="left", fill="both", expand=True)
        h_vsb.pack(side="right", fill="y")

        # Double-click → load query back into editor
        self.hist_tree.bind("<Double-Button-1>", self._on_history_double_click)

        # Bottom action bar
        btn_bar = ctk.CTkFrame(panel, fg_color="#18181b", corner_radius=0)
        btn_bar.pack(fill="x", padx=0, pady=0)

        ctk.CTkFrame(panel, height=1, fg_color="#27272a").pack(fill="x")

        self.btn_save_md = ctk.CTkButton(
            btn_bar,
            text="💾 Save Selected as MD",
            height=36, corner_radius=0,
            fg_color="#7c3aed", hover_color="#6d28d9",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.on_save_history_md,
        )
        self.btn_save_md.pack(fill="x", padx=0, pady=0)

        # Selection count label
        self.lbl_hist_count = ctk.CTkLabel(
            btn_bar, text="0 selected",
            font=ctk.CTkFont(size=10), text_color="#52525b")
        self.lbl_hist_count.pack(pady=(4, 6))

        self.hist_tree.bind("<<TreeviewSelect>>", self._on_hist_selection_changed)

    # =========================================================================
    # History helpers
    # =========================================================================
    def _add_history(self, entry: HistoryEntry):
        """Prepend a new entry to the history panel (most-recent on top)."""
        self._history.insert(0, entry)
        # Insert at the top of the treeview
        self.hist_tree.insert(
            "", 0,
            iid=entry.id,
            text=entry.label,
            tags=("ok" if entry.result.get("success") else "err",),
        )
        # Colour tags
        self.hist_tree.tag_configure("ok",  foreground="#4ade80")
        self.hist_tree.tag_configure("err", foreground="#f87171")

    def _on_history_double_click(self, event):
        """Load the double-clicked history query back into the SQL editor."""
        sel = self.hist_tree.selection()
        if not sel:
            return
        entry = self._find_entry(sel[0])
        if entry:
            self.sql_editor.delete("1.0", "end")
            self.sql_editor.insert("1.0", entry.query)

    def _find_entry(self, entry_id: str) -> Optional[HistoryEntry]:
        for e in self._history:
            if e.id == entry_id:
                return e
        return None

    def _on_hist_selection_changed(self, event=None):
        n = len(self.hist_tree.selection())
        self.lbl_hist_count.configure(text=f"{n} selected")

    def _on_clear_history(self):
        if not self._history:
            return
        if messagebox.askyesno("Clear History", "Remove all history entries?"):
            self._history.clear()
            self.hist_tree.delete(*self.hist_tree.get_children())
            self.lbl_hist_count.configure(text="0 selected")

    # =========================================================================
    # Save selected history entries as individual MD files
    # =========================================================================
    def on_save_history_md(self):
        selected_ids = list(self.hist_tree.selection())
        if not selected_ids:
            messagebox.showinfo("Save MD", "Please select one or more history entries first.")
            return

        entries = [self._find_entry(eid) for eid in selected_ids]
        entries = [e for e in entries if e is not None]

        # Sort oldest → newest so the MD reads chronologically
        entries.sort(key=lambda e: e.timestamp)

        # Always save ALL selected entries into ONE single MD file
        ts_now = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"query_history_{ts_now}.md"

        filepath = filedialog.asksaveasfilename(
            defaultextension=".md",
            filetypes=[("Markdown Files", "*.md"), ("All Files", "*.*")],
            title="Save Selected History as Markdown",
            initialfile=default_name,
        )
        if not filepath:
            return

        # Build combined document
        doc_lines = [
            f"# Query History Export",
            f"",
            f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  ",
            f"**Entries:** {len(entries)}",
            f"",
            f"---",
            f"",
        ]

        for idx, e in enumerate(entries, start=1):
            # Section divider between entries
            doc_lines.append(f"## Entry {idx} of {len(entries)}")
            doc_lines.append("")
            # Inline the per-entry markdown but skip its top-level H1
            # (to keep the combined doc's heading hierarchy clean)
            entry_md = e.to_markdown()
            # Strip the first "# SQL Query – …" heading line from individual entries
            entry_lines = entry_md.splitlines()
            if entry_lines and entry_lines[0].startswith("# "):
                entry_lines = entry_lines[1:]
            doc_lines.extend(entry_lines)
            doc_lines.append("")
            if idx < len(entries):
                doc_lines.append("---")
                doc_lines.append("")

        combined = "\n".join(doc_lines)

        try:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(combined)
            messagebox.showinfo(
                "Saved",
                f"Saved {len(entries)} entr{'y' if len(entries)==1 else 'ies'} to:\n{filepath}"
            )
        except Exception as ex:
            messagebox.showerror("Save Failed", str(ex))

    # =========================================================================
    # Actions & Handlers
    # =========================================================================
    def _on_trust_cert_toggle(self):
        if self.switch_trust_cert.get():
            self.lbl_cert_warn.pack(fill="x", padx=8, pady=(0, 10))
        else:
            self.lbl_cert_warn.pack_forget()

    def _set_status(self, text: str, is_error: bool = False):
        self.status_box.configure(state="normal")
        self.status_box.delete("1.0", "end")
        self.status_box.insert("1.0", text)
        self.status_box.configure(
            text_color="#f87171" if is_error else "#4ade80",
            state="disabled",
        )

    def on_clear_editor(self):
        self.sql_editor.delete("1.0", "end")
        self._clear_results()
        self.chip_status.configure(text="Cleared", text_color="#94a3b8")
        self.chip_metrics.configure(text="")

    def _clear_results(self):
        self.tree.delete(*self.tree.get_children())
        self.tree["columns"] = []
        self.current_df = None
        self.btn_export.configure(state="disabled")
        self.lbl_notice.configure(text="")

    def on_test_connection(self):
        server   = self.entry_server.get().strip()
        port     = self.entry_port.get().strip()
        database = self.entry_db.get().strip()
        username = self.entry_user.get().strip()
        password = self.entry_pwd.get()
        encrypt  = bool(self.switch_encrypt.get())
        trust_cert = bool(self.switch_trust_cert.get())

        if not server:
            messagebox.showwarning("Missing Host", "Please specify a Server / Host address.")
            return

        self.btn_test_conn if hasattr(self, "btn_test_conn") else None
        self._set_status("Connecting to SQL Server...", is_error=False)
        self.target_lbl.configure(text=f"Target: {server} • DB: {database or '(default)'}")

        def worker():
            conn_str = build_connection_string(
                server=server, port=port, database=database,
                username=username, password=password, driver=self.driver_name,
                trust_server_certificate=trust_cert,
            )
            success, info, err = test_mssql_connection(conn_str, password=password)

            def update_ui():
                if success:
                    status_text = (
                        f"Connected successfully!\n"
                        f"Server: {server}\n"
                        f"Database: {database or '(default)'}\n"
                        f"{info or ''}"
                    )
                    self._set_status(status_text, is_error=False)
                else:
                    hint = ""
                    if "certificate" in (err or "").lower():
                        hint = "\n\n💡 Solution: Keep 'Trust Server Certificate' switch ON for local/LAN self-signed certificates."
                    self._set_status(f"Connection Failed:\n{err}{hint}", is_error=True)

            self.after(0, update_ui)

        threading.Thread(target=worker, daemon=True).start()

    def on_run_query(self):
        query_sql = self.sql_editor.get("1.0", "end").strip()
        if not query_sql:
            messagebox.showwarning("Empty Query", "Please enter a SQL statement to execute.")
            return

        server   = self.entry_server.get().strip()
        port     = self.entry_port.get().strip()
        database = self.entry_db.get().strip()
        username = self.entry_user.get().strip()
        password = self.entry_pwd.get()
        encrypt  = bool(self.switch_encrypt.get())
        trust_cert = bool(self.switch_trust_cert.get())

        try:
            max_rows = int(self.max_rows_var.get())
        except ValueError:
            max_rows = DEFAULT_MAX_ROWS

        self.btn_run.configure(state="disabled", text="Executing...")
        self.chip_status.configure(text="Executing query...", text_color="#f59e0b")
        self.chip_metrics.configure(text="")
        self._clear_results()

        def worker():
            conn_str = build_connection_string(
                server=server, port=port, database=database,
                username=username, password=password, driver=self.driver_name,
                trust_server_certificate=trust_cert,
            )
            res = execute_sql_query(
                conn_str=conn_str, sql=query_sql,
                password=password, max_rows=max_rows,
            )

            def update_ui():
                self.btn_run.configure(state="normal", text="▶ Run Query (Ctrl+Enter)")
                self._display_query_results(res)
                # ---- Add to history ----
                entry = HistoryEntry(
                    query=query_sql, result=res,
                    server=server, database=database)
                self._add_history(entry)

            self.after(0, update_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _display_query_results(self, res: Dict[str, Any]):
        duration = res["duration"]
        duration_str = f"{duration * 1000:.1f} ms" if duration < 1.0 else f"{duration:.2f} s"

        if not res["success"]:
            self.chip_status.configure(text="Execution Failed", text_color="#f87171")
            self.chip_metrics.configure(text=f"Time: {duration_str}")
            messagebox.showerror("SQL Execution Error", res["error"])
            return

        result_sets = res.get("result_sets", [])
        messages = res.get("messages", [])

        if not result_sets:
            msg_text = "; ".join(messages) if messages else "Statement executed successfully (0 rows returned)."
            self.chip_status.configure(text="Success", text_color="#4ade80")
            self.chip_metrics.configure(text=f"{msg_text} • Time: {duration_str}")
            return

        primary_set = result_sets[0]
        columns   = primary_set["columns"]
        rows      = primary_set["rows"]
        row_count = primary_set["row_count"]
        is_truncated = primary_set["is_truncated"]
        self.current_df = primary_set["df"]

        self.tree["columns"] = columns
        self.tree["show"]    = "headings"

        for col in columns:
            self.tree.heading(col, text=f"  {col}  ")
            col_width = max(len(col) * 16, 140)
            self.tree.column(col, width=col_width, minwidth=100, anchor="w")

        self.tree.tag_configure("oddrow",  background="#161b22", foreground="#f0f6fc")
        self.tree.tag_configure("evenrow", background="#21262d", foreground="#f0f6fc")

        for i, row in enumerate(rows):
            tag = "evenrow" if i % 2 == 0 else "oddrow"
            self.tree.insert("", "end", values=row, tags=(tag,))

        self.chip_status.configure(text="Success", text_color="#4ade80")
        self.chip_metrics.configure(
            text=f"Time: {duration_str}  •  Rows: {row_count:,}  •  Cols: {len(columns)}")

        if is_truncated:
            self.lbl_notice.configure(
                text=f"⚠️ Displayed {row_count:,} rows (limit reached). Adjust 'Max Rows' if needed.")
        else:
            self.lbl_notice.configure(text="")

        self.btn_export.configure(state="normal")

    def on_export_csv(self):
        if self.current_df is None or self.current_df.empty:
            messagebox.showinfo("Export CSV", "No tabular data available to export.")
            return

        filepath = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")],
            title="Save Results as CSV",
            initialfile=f"query_result_{int(time.time())}.csv",
        )
        if not filepath:
            return

        try:
            self.current_df.to_csv(filepath, index=False, encoding="utf-8")
            messagebox.showinfo("Export Successful", f"Saved {len(self.current_df):,} rows to:\n{filepath}")
        except Exception as e:
            messagebox.showerror("Export Failed", f"Could not save CSV file:\n{str(e)}")


# -----------------------------------------------------------------------------
# Application Entry Point
# -----------------------------------------------------------------------------
def main():
    app = ModernAntarkoshApp()
    app.mainloop()


if __name__ == "__main__":
    main()
