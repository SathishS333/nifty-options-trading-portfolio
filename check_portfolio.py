"""
Portfolio pre-upload checker.

Run this from INSIDE your nifty-options-trading-portfolio folder, after you've
copied all 5 project folders in, and BEFORE you commit/push to GitHub.

How to run (in the VS Code terminal, with your portfolio folder open):
    python check_portfolio.py

It does not change or delete anything. It only reads files and prints a report.
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

EXPECTED_PROJECTS = [
    "project1-iron-condor-backtest",
    "project2-volatility-regime-study",
    "project3-greeks-engine",
    "project4-montecarlo-risk-simulator",
    "project5-live-paper-trading",
]

OUTPUT_EXTENSIONS = (".csv", ".xlsx", ".xls")
JUNK_NAMES = (
    "__pycache__", ".ipynb_checkpoints", "desktop.ini", "thumbs.db",
    ".pyc", ".tmp", ".bak", ".pkl",
)

# Things that must NEVER appear, checked case-insensitively against file content.
SECRET_PATTERNS = [
    (re.compile(r'CREDENTIALS_FOLDER\s*=\s*r?"([^"]*)"'), "CREDENTIALS_FOLDER constant"),
    (re.compile(r'(?<![A-Za-z_])api_secret\s*=\s*["\']([^"\']{6,})["\']', re.IGNORECASE), "api_secret literal value"),
    (re.compile(r'(?<![A-Za-z_])access_token\s*=\s*["\']([^"\']{10,})["\']', re.IGNORECASE), "access_token literal value"),
]
# A credentials-folder value is OK only if it's the placeholder.
PLACEHOLDER = "PUT_YOUR_PRIVATE_CREDENTIALS_FOLDER_HERE"
# These captured "values" are just field-name constants, not real secrets - ignore them.
HARMLESS_VALUES = {"api_key", "api_secret", "access_token", "token_generated_at"}

# Windows personal-profile paths that would leak a real username.
USERPATH_RE = re.compile(r'[A-Za-z]:\\Users\\[^\\"\']+', re.IGNORECASE)


def human(n):
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def check_project(name, path, problems, notes):
    if not os.path.isdir(path):
        problems.append(f"[{name}] MISSING entirely - folder not found.")
        return

    entries = os.listdir(path)
    py_files = [e for e in entries if e.lower().endswith(".py")]
    has_outputs_dir = "outputs" in [e for e in entries if os.path.isdir(os.path.join(path, e))]
    has_readme = any(e.lower() == "readme.md" for e in entries)

    if not py_files:
        problems.append(f"[{name}] No .py script found directly inside this folder.")
    else:
        notes.append(f"[{name}] Script(s) found: {', '.join(py_files)}")

    if not has_readme:
        problems.append(f"[{name}] No README.md yet (add it before pushing).")

    if not has_outputs_dir:
        problems.append(f"[{name}] No 'outputs' subfolder found.")
    else:
        out_dir = os.path.join(path, "outputs")
        out_files = os.listdir(out_dir)
        good = [f for f in out_files if f.lower().endswith(OUTPUT_EXTENSIONS)]
        if not good:
            problems.append(f"[{name}] 'outputs' folder has no .csv/.xlsx file in it.")
        for f in good:
            full = os.path.join(out_dir, f)
            size = os.path.getsize(full)
            if size == 0:
                problems.append(f"[{name}] outputs/{f} is EMPTY (0 bytes) - something went wrong copying it.")
            else:
                notes.append(f"[{name}] outputs/{f} ({human(size)}) looks OK.")

    # Junk files anywhere under this project
    for dirpath, dirnames, filenames in os.walk(path):
        for d in list(dirnames):
            if d in JUNK_NAMES:
                problems.append(f"[{name}] Junk folder found: {os.path.relpath(os.path.join(dirpath, d), path)} (safe to delete)")
        for f in filenames:
            low = f.lower()
            if any(low.endswith(j) or low == j for j in JUNK_NAMES):
                problems.append(f"[{name}] Junk file found: {os.path.relpath(os.path.join(dirpath, f), path)} (safe to delete)")

    # Secret / path scan inside every .py file in this project
    for dirpath, dirnames, filenames in os.walk(path):
        for f in filenames:
            if not f.lower().endswith(".py"):
                continue
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, path)
            try:
                text = open(full, "r", encoding="utf-8", errors="ignore").read()
            except Exception as exc:
                problems.append(f"[{name}] Could not read {rel}: {exc}")
                continue

            for pattern, label in SECRET_PATTERNS:
                for m in pattern.finditer(text):
                    value = m.group(1)
                    if value.lower() in HARMLESS_VALUES:
                        continue
                    if "CREDENTIALS_FOLDER" in label:
                        if value != PLACEHOLDER:
                            problems.append(
                                f"[{name}] {rel}: CREDENTIALS_FOLDER is set to a real-looking path "
                                f"('{value}'), not the placeholder. FIX THIS BEFORE PUSHING."
                            )
                    else:
                        problems.append(f"[{name}] {rel}: looks like a real {label} is hardcoded in the file. FIX THIS.")

            for m in USERPATH_RE.finditer(text):
                problems.append(f"[{name}] {rel}: contains a personal Windows path ({m.group(0)}) - may reveal your username.")


def main():
    problems = []
    notes = []

    print("Checking:", ROOT)
    print()

    found_dirs = [e for e in os.listdir(ROOT) if os.path.isdir(os.path.join(ROOT, e)) and e != ".git"]
    unexpected = [d for d in found_dirs if d not in EXPECTED_PROJECTS]

    for proj in EXPECTED_PROJECTS:
        check_project(proj, os.path.join(ROOT, proj), problems, notes)

    if unexpected:
        notes.append("Other folders present (not part of the 5 expected projects): " + ", ".join(unexpected))

    if not any(e.lower() == "readme.md" for e in os.listdir(ROOT)):
        problems.append("[top-level] No README.md in the main portfolio folder.")

    print("=== Details ===")
    for n in notes:
        print(" OK  ", n)
    print()

    print("=== Problems to fix before pushing ===")
    if problems:
        for p in problems:
            print(" !!  ", p)
    else:
        print(" None found. Looks ready.")

    print()
    print(f"Summary: {len(notes)} checks passed, {len(problems)} problem(s) found.")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()