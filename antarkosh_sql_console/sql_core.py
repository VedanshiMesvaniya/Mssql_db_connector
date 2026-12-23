"""
Antarkosh SQL Console - Shared Core
-----------------------------------
Database connection, query execution, sanitization, and history markdown export.
Independent of UI toolkit (used by both desktop Tkinter and web FastAPI apps).
"""

import re
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import pyodbc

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


def format_duration(duration: float) -> str:
    """Format an elapsed duration in seconds as ms or s."""
    return f"{duration * 1000:.1f} ms" if duration < 1.0 else f"{duration:.2f} s"


def escape_odbc_value(val: str) -> str:
    """Escape special ODBC connection string characters."""
    if not val:
        return ""
    if any(char in val for char in (";", "{", "}", " ", "\t")):
        escaped = val.replace("}", "}}")
        return f"{{{escaped}}}"
    return val


def sanitize_error_message(error_msg: str, password: str = "") -> str:
    """Redact passwords from ODBC error messages."""
    if not error_msg:
        return "An unknown error occurred."
    sanitized = error_msg
    if password and password in sanitized:
        sanitized = sanitized.replace(password, "******")
    sanitized = re.sub(r"(?i)PWD=[^;]+;", "PWD=******;", sanitized)
    sanitized = re.sub(r"(?i)PWD=[^;]+$", "PWD=******", sanitized)
    return sanitized


def get_available_driver() -> str:
    """Return preferred SQL Server ODBC driver installed on the host."""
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
    """Build a pyodbc connection string for Microsoft SQL Server."""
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


def serialize_cell(val: Any) -> str:
    """Convert a database cell value into a safe display string."""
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
    """Test connectivity and fetch SQL Server version string."""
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
    include_df: bool = True,
) -> Dict[str, Any]:
    """Execute SQL statement(s) and return structured result sets and timing."""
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
                rs_dict: Dict[str, Any] = {
                    "columns": columns,
                    "rows": clean_rows,
                    "row_count": len(display_rows),
                    "is_truncated": is_truncated,
                }
                if include_df:
                    rs_dict["df"] = pd.DataFrame(clean_rows, columns=columns)

                result_sets.append(rs_dict)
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


class HistoryEntry:
    """In-memory record of an executed SQL query and its outcome."""

    def __init__(self, query: str, result: Dict[str, Any], server: str, database: str):
        self.id = str(uuid.uuid4())
        self.timestamp = datetime.now()
        self.query = query
        self.result = result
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

    def to_dict(self) -> Dict[str, Any]:
        """Serialize entry metadata and JSON-safe result for API responses."""
        serializable_sets = [
            {
                "columns": rs["columns"],
                "rows": rs["rows"],
                "row_count": rs["row_count"],
                "is_truncated": rs["is_truncated"],
            }
            for rs in self.result.get("result_sets", [])
        ]
        return {
            "id": self.id,
            "timestamp": self.timestamp.strftime("%H:%M:%S"),
            "timestamp_full": self.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            "label": self.label,
            "query": self.query,
            "server": self.server,
            "database": self.database,
            "result": {
                "success": self.result.get("success", False),
                "duration": self.result.get("duration", 0),
                "result_sets": serializable_sets,
                "messages": self.result.get("messages", []),
                "error": self.result.get("error"),
            },
        }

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
        dur_str = format_duration(result.get("duration", 0))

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
                    lines.append(
                        f"> ⚠️ Results truncated — only the first {row_count:,} rows are shown."
                    )
                lines.append("")

                header = "| " + " | ".join(str(c) for c in cols) + " |"
                sep = "| " + " | ".join("---" for _ in cols) + " |"
                lines.append(header)
                lines.append(sep)
                for row in rows:
                    cells = [str(v).replace("|", "\\|").replace("\n", " ") for v in row]
                    lines.append("| " + " | ".join(cells) + " |")
                lines.append("")

        return "\n".join(lines)


def build_history_markdown(entries: List[HistoryEntry]) -> str:
    """Combine selected history entries chronologically into one Markdown document."""
    ordered = sorted(entries, key=lambda e: e.timestamp)
    doc_lines = [
        "# Query History Export",
        "",
        f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  ",
        f"**Entries:** {len(ordered)}",
        "",
        "---",
        "",
    ]

    for idx, entry in enumerate(ordered, start=1):
        doc_lines.append(f"## Entry {idx} of {len(ordered)}")
        doc_lines.append("")
        entry_lines = entry.to_markdown().splitlines()
        if entry_lines and entry_lines[0].startswith("# "):
            entry_lines = entry_lines[1:]
        doc_lines.extend(entry_lines)
        doc_lines.append("")
        if idx < len(ordered):
            doc_lines.append("---")
            doc_lines.append("")

    return "\n".join(doc_lines)
