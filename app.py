"""
Antarkosh SQL Console - Root Runner
Allows running `python app.py` directly from the workspace root.
Defaults to the browser Web UI when running headless (or with `--web`),
and supports `--desktop` for the native CustomTkinter window.
"""
import argparse
import os
import sys

# Ensure antarkosh_sql_console directory is in sys.path
console_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "antarkosh_sql_console")
if console_dir not in sys.path:
    sys.path.insert(0, console_dir)


def _has_graphical_display() -> bool:
    if sys.platform.startswith("win") or sys.platform == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def main():
    parser = argparse.ArgumentParser(description="Antarkosh SQL Console")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--web", action="store_true", help="Launch browser Web UI (FastAPI)")
    mode_group.add_argument("--desktop", action="store_true", help="Launch native Tkinter desktop UI")
    parser.add_argument("--host", default=os.environ.get("ANTARKOSH_HOST", "0.0.0.0"), help="Web server host")
    parser.add_argument("--port", type=int, default=int(os.environ.get("ANTARKOSH_PORT", "8000")), help="Web server port")
    args = parser.parse_args()

    use_desktop = args.desktop or (not args.web and _has_graphical_display())
    if use_desktop:
        from app import main as desktop_main
        desktop_main()
    else:
        from web_app import run_web_server
        run_web_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
