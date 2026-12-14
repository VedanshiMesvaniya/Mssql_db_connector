# Antarkosh SQL Console

A modern, standalone Microsoft SQL Server desktop query console for developer testing and exploration. Built with Python, CustomTkinter (sleek modern dark theme), pyodbc, and pandas.

## Features

- **No Browser / Web Server Hassle**: Runs as a standard native desktop GUI window. No Streamlit, no browser tabs, no port 8501 conflicts.
- **Isolated & Standalone**: Zero dependencies on the main Antarkosh codebase.
- **Connection Testing**: Test connection with host, port, database, username, and password before querying.
- **TLS/SSL Encryption**: Supports encryption (`Encrypt=yes`) and configurable certificate trust verification (`TrustServerCertificate`).
- **Interactive Query Execution**: Monospace SQL editor (with `F5` keyboard shortcut), execution timer, row count, and scrollable tabular results.
- **Multi-statement & DDL/DML Support**: Handles `SELECT`, `INSERT`, `UPDATE`, `DELETE`, and affected-row reporting cleanly.
- **Safe Memory Management**: Limits UI result loading to 5,000 rows (configurable) to prevent memory overload.
- **CSV Export**: Standard Windows Save-As dialog to export query results directly to CSV.
- **Security-First**: In-memory credential handling, no query string leaking, and automatic masking of secrets in error messages.

---

## Prerequisites

1. **Python 3.11+** (standard Windows installation includes Tkinter)
2. **Microsoft ODBC Driver 18 for SQL Server** (Operating system driver)

---

## Installation (Windows)

1. **Open PowerShell or Command Prompt** in the project directory:
   ```powershell
   cd d:\DOC_LOCALMIND_\Antarkosh_mssql_test_screen
   ```

2. **Activate the virtual environment**:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install required dependencies** (only `pyodbc` and `pandas`):
   ```powershell
   pip install -r antarkosh_sql_console\requirements.txt
   ```

---

## Installing Microsoft ODBC Driver 18 for SQL Server

The ODBC Driver is an operating-system-level driver required for `pyodbc` to communicate with Microsoft SQL Server:

1. **Install via `winget` in PowerShell**:
   ```powershell
   winget install Microsoft.msodbcsql18
   ```
   Or download the official x64 MSI installer from Microsoft:
   [Download ODBC Driver 18 for SQL Server (x64)](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server)

2. **Verify Installed Drivers**:
   Run this in PowerShell:
   ```powershell
   python -c "import pyodbc; print(pyodbc.drivers())"
   ```
   You should see `'ODBC Driver 18 for SQL Server'` in the output list.

---

## Running the Application

Simply run:

```powershell
python antarkosh_sql_console\app.py
```

Or from inside the `antarkosh_sql_console` folder:

```powershell
python app.py
```

The native desktop window will open immediately on your screen!

---

## Quick Start Example

1. **Configure Connection** in the left sidebar:
   - **Server / Host**: `localhost` (or `127.0.0.1` or `MYPC\SQLEXPRESS`)
   - **Port**: `1433` (leave blank if connecting to a named instance like `MYPC\SQLEXPRESS`)
   - **Database Name**: `master` (or your target database)
   - **SQL Server Username**: `sa` (or leave blank for Windows Authentication)
   - **Password**: `YourPassword`
   - **Encrypt Connection**: Checked (default)
   - **Trust Server Certificate**: Check this if your local SQL Server uses a self-signed development certificate.
2. Click **🔌 Test Connection** to verify database connectivity.
3. In the **SQL Query** editor, enter a query:
   ```sql
   SELECT TOP (50)
       name,
       database_id,
       create_date
   FROM sys.databases
   ORDER BY name ASC;
   ```
4. Click **▶ Run Query (F5)**.
5. Inspect the execution time, row count, and scrollable table.
6. Click **📥 Export CSV** to save results to a CSV file.

---

## Troubleshooting Guide

| Issue / Error Message | Likely Cause | Resolution |
| :--- | :--- | :--- |
| **`[08001] SSL Provider: The certificate chain was issued by an authority that is not trusted.`** | SQL Server is using a self-signed TLS/SSL certificate (common in local or dev setups). | Check the **Trust Server Certificate** checkbox in the sidebar. |
| **`[28000] Login failed for user 'sa'` (Error 18456)** | Invalid username/password or SQL Server is set to "Windows Authentication mode only". | 1. Double-check username and password.<br>2. In SQL Server Management Studio (SSMS), right-click Server -> Properties -> Security, and ensure **"SQL Server and Windows Authentication mode"** is enabled. |
| **`[08001] TCP Provider: No connection could be made because the target machine actively refused it.`** | SQL Server service is stopped, or TCP/IP protocol is disabled. | 1. Open **SQL Server Configuration Manager**.<br>2. Under **SQL Server Network Configuration** -> **Protocols for MSSQLSERVER**, verify **TCP/IP** is **Enabled**.<br>3. Restart the SQL Server service. |
| **`[IM002] Data source name not found and no default driver specified`** | ODBC Driver 18 for SQL Server is not installed on Windows. | Download and install Microsoft ODBC Driver 18 for SQL Server via `winget install Microsoft.msodbcsql18`. |
| **Timeout expired / Server does not respond** | Firewall blocking port 1433, or wrong host/port specified. | 1. Add an inbound firewall rule on the server for TCP port 1433.<br>2. For named instances, verify SQL Server Browser service is running or specify the dynamic TCP port directly. |
| **Windows Authentication with domain or local account** | Trying to connect with current Windows credentials. | Leave the **Username** and **Password** fields blank; the app will automatically authenticate using `Trusted_Connection=yes`. |
