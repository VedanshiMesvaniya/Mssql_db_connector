"""
Antarkosh SQL Console - Root Runner
Allows running `python app.py` directly from the workspace root.
"""
import sys
import os

# Ensure antarkosh_sql_console directory is in sys.path
console_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "antarkosh_sql_console")
if console_dir not in sys.path:
    sys.path.insert(0, console_dir)

from app import main

if __name__ == "__main__":
    main()
