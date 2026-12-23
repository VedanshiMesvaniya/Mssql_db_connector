"""
Antarkosh SQL Console - Web Server
----------------------------------
Browser-accessible FastAPI application mirroring the desktop SQL console.
"""

import io
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import anyio
import pandas as pd
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from sql_core import (
    APP_TITLE,
    DEFAULT_MAX_ROWS,
    DEFAULT_PORT,
    SAMPLE_QUERY,
    HistoryEntry,
    build_connection_string,
    build_history_markdown,
    execute_sql_query,
    format_duration,
    get_available_driver,
    test_mssql_connection,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_FILE = STATIC_DIR / "index.html"

app = FastAPI(title=APP_TITLE)

_history_lock = threading.Lock()
_history: List[HistoryEntry] = []


class ConnectionConfig(BaseModel):
    server: str = ""
    port: str = DEFAULT_PORT
    database: str = ""
    username: str = ""
    password: str = ""
    encrypt: bool = True
    trust_server_certificate: bool = True


class ExecuteRequest(ConnectionConfig):
    sql: str = ""
    max_rows: int = Field(default=DEFAULT_MAX_ROWS, ge=1, le=50000)


class ExportCsvRequest(BaseModel):
    columns: List[str]
    rows: List[List[Any]]


class ExportMdRequest(BaseModel):
    history_ids: List[str]


def _build_conn_str(cfg: ConnectionConfig, driver: str) -> str:
    return build_connection_string(
        server=cfg.server,
        port=cfg.port,
        database=cfg.database,
        username=cfg.username,
        password=cfg.password,
        driver=driver,
        trust_server_certificate=cfg.trust_server_certificate,
        encrypt=cfg.encrypt,
    )


@app.get("/")
def serve_index() -> FileResponse:
    """Serve the single-page web SQL console UI."""
    if not INDEX_FILE.exists():
        raise HTTPException(status_code=500, detail="Web UI asset index.html not found.")
    return FileResponse(INDEX_FILE)


@app.get("/api/info")
def get_info() -> Dict[str, Any]:
    """Return host ODBC driver metadata and editor defaults."""
    return {
        "app_title": APP_TITLE,
        "driver_name": get_available_driver(),
        "default_port": DEFAULT_PORT,
        "default_max_rows": DEFAULT_MAX_ROWS,
        "sample_query": SAMPLE_QUERY,
    }


@app.post("/api/test-connection")
async def api_test_connection(cfg: ConnectionConfig) -> Dict[str, Any]:
    """Verify SQL Server connectivity using the supplied credentials."""
    if not cfg.server.strip():
        raise HTTPException(status_code=400, detail="Please specify a Server / Host address.")

    driver = get_available_driver()
    conn_str = _build_conn_str(cfg, driver)
    success, info, err = await anyio.to_thread.run_sync(
        lambda: test_mssql_connection(conn_str, password=cfg.password)
    )
    return {
        "success": success,
        "info": info,
        "error": err,
    }


@app.post("/api/execute")
async def api_execute(req: ExecuteRequest) -> Dict[str, Any]:
    """Execute SQL statement(s) and append the result to in-memory history."""
    query_sql = req.sql.strip()
    if not query_sql:
        raise HTTPException(status_code=400, detail="Please enter a SQL statement to execute.")
    if not req.server.strip():
        raise HTTPException(status_code=400, detail="Please specify a Server / Host address.")

    driver = get_available_driver()
    conn_str = _build_conn_str(req, driver)

    res = await anyio.to_thread.run_sync(
        lambda: execute_sql_query(
            conn_str=conn_str,
            sql=query_sql,
            password=req.password,
            max_rows=req.max_rows,
            include_df=False,
        )
    )

    entry = HistoryEntry(
        query=query_sql,
        result=res,
        server=req.server.strip(),
        database=req.database.strip(),
    )
    with _history_lock:
        _history.insert(0, entry)

    payload = entry.to_dict()
    payload["duration_formatted"] = format_duration(res["duration"])
    return payload


@app.get("/api/history")
def api_get_history() -> Dict[str, Any]:
    """Return all in-memory query history entries (newest first)."""
    with _history_lock:
        items = [e.to_dict() for e in _history]
    return {"entries": items}


@app.delete("/api/history")
def api_clear_history() -> Dict[str, Any]:
    """Clear all in-memory query history entries."""
    with _history_lock:
        _history.clear()
    return {"cleared": True}


@app.post("/api/export-csv")
def api_export_csv(req: ExportCsvRequest) -> Response:
    """Serialize tabular query results to a downloadable UTF-8 CSV file."""
    if not req.columns:
        raise HTTPException(status_code=400, detail="No tabular data available to export.")

    df = pd.DataFrame(req.rows, columns=req.columns)
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    filename = f"query_result_{int(time.time())}.csv"
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export-md")
def api_export_md(req: ExportMdRequest) -> Response:
    """Export selected history entries into a single Markdown file."""
    if not req.history_ids:
        raise HTTPException(status_code=400, detail="Please select one or more history entries first.")

    wanted = set(req.history_ids)
    with _history_lock:
        entries = [e for e in _history if e.id in wanted]

    if not entries:
        raise HTTPException(status_code=404, detail="Selected history entries were not found.")

    markdown = build_history_markdown(entries)
    filename = f"query_history_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    return Response(
        content=markdown.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def run_web_server(
    host: str = os.environ.get("ANTARKOSH_HOST", "0.0.0.0"),
    port: int = int(os.environ.get("ANTARKOSH_PORT", "8000")),
) -> None:
    """Start the Uvicorn HTTP server for the web SQL console."""
    print(f"Starting {APP_TITLE} (Web UI)...")
    print(f"Open in browser: http://localhost:{port}  (or http://<server-ip>:{port})")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    run_web_server()
