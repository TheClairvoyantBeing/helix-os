"""
file_auditor.py
---------------
Walks one or more root directories and generates a detailed inventory CSV.

Columns produced:
  path, filename, extension, category, size_bytes, size_human,
  created, modified, md5_hash, is_duplicate, duplicate_of

Usage (PowerShell):
  python file_auditor.py                         # audits your home dir
  python file_auditor.py C:\\Users\\evion D:\\Projects
  python file_auditor.py --skip-hash             # fast mode, no MD5
  python file_auditor.py --exclude .git node_modules __pycache__

Output:
  inventory_<timestamp>.csv   — full file listing
  duplicates_<timestamp>.csv  — only duplicate groups (same MD5)
"""

import os
import sys
import csv
import hashlib
import argparse
import logging
from pathlib import Path
from datetime import datetime
from collections import defaultdict

# ─── Configuration ────────────────────────────────────────────────────────────

VERSION = "1.0.0"

# Category map: extension -> human category
CATEGORY_MAP = {
    # Documents
    ".pdf":   "Document/PDF",
    ".doc":   "Document/Word",   ".docx": "Document/Word",
    ".xls":   "Document/Excel",  ".xlsx": "Document/Excel",
    ".ppt":   "Document/PowerPoint", ".pptx": "Document/PowerPoint",
    ".txt":   "Document/Text",   ".md": "Document/Markdown",
    ".csv":   "Document/CSV",    ".json": "Document/JSON",
    ".xml":   "Document/XML",    ".yaml": "Document/Config",
    ".yml":   "Document/Config", ".toml": "Document/Config",
    ".ini":   "Document/Config", ".env": "Document/Config",
    # LaTeX / academic
    ".tex":   "Academic/LaTeX",  ".bib": "Academic/LaTeX",
    ".cls":   "Academic/LaTeX",  ".sty": "Academic/LaTeX",
    # Images
    ".jpg":   "Image/Photo",     ".jpeg": "Image/Photo",
    ".png":   "Image/Raster",    ".gif": "Image/Raster",
    ".bmp":   "Image/Raster",    ".webp": "Image/Raster",
    ".tiff":  "Image/Raster",    ".tif": "Image/Raster",
    ".svg":   "Image/Vector",    ".ai": "Image/Vector",
    ".eps":   "Image/Vector",    ".ico": "Image/Icon",
    ".psd":   "Image/Photoshop", ".xcf": "Image/GIMP",
    # Video
    ".mp4":   "Video/MP4",       ".mkv": "Video/MKV",
    ".avi":   "Video/AVI",       ".mov": "Video/QuickTime",
    ".wmv":   "Video/WMV",       ".flv": "Video/Flash",
    ".webm":  "Video/WebM",
    # Audio
    ".mp3":   "Audio/MP3",       ".wav": "Audio/WAV",
    ".flac":  "Audio/FLAC",      ".aac": "Audio/AAC",
    ".ogg":   "Audio/OGG",       ".m4a": "Audio/M4A",
    ".wma":   "Audio/WMA",       ".mka": "Audio/MKA",
    # Code
    ".py":    "Code/Python",     ".ipynb": "Code/Notebook",
    ".js":    "Code/JavaScript", ".ts": "Code/TypeScript",
    ".jsx":   "Code/React",      ".tsx": "Code/React",
    ".html":  "Code/HTML",       ".css": "Code/CSS",
    ".cpp":   "Code/C++",        ".c": "Code/C",
    ".h":     "Code/C/Header",   ".java": "Code/Java",
    ".rs":    "Code/Rust",       ".go": "Code/Go",
    ".sh":    "Code/Shell",      ".bat": "Code/Batch",
    ".ps1":   "Code/PowerShell", ".r": "Code/R",
    ".sql":   "Code/SQL",        ".php": "Code/PHP",
    # Data / ML
    ".csv":   "Data/CSV",        ".parquet": "Data/Parquet",
    ".h5":    "Data/HDF5",       ".npy": "Data/NumPy",
    ".pt":    "Data/PyTorch",    ".pth": "Data/PyTorch",
    ".onnx":  "Data/ONNX",       ".gguf": "Data/LLM-Weight",
    ".bin":   "Data/Binary",     ".safetensors": "Data/SafeTensors",
    # Archives
    ".zip":   "Archive/ZIP",     ".rar": "Archive/RAR",
    ".7z":    "Archive/7zip",    ".tar": "Archive/TAR",
    ".gz":    "Archive/GZIP",    ".bz2": "Archive/BZIP2",
    # Executables / installers
    ".exe":   "Executable/EXE",  ".msi": "Executable/Installer",
    ".dll":   "Executable/DLL",
    # Fonts
    ".ttf":   "Font/TrueType",   ".otf": "Font/OpenType",
    ".woff":  "Font/Web",        ".woff2": "Font/Web",
}

# Directories to always skip
DEFAULT_SKIP_DIRS = {
    ".git", ".svn", ".hg",
    "node_modules", "__pycache__", ".mypy_cache",
    ".tox", "venv", ".venv", "env", ".env",
    "$Recycle.Bin", "System Volume Information",
    "Windows", "Program Files", "Program Files (x86)",
    "AppData",
}

# ─── Helpers ──────────────────────────────────────────────────────────────────

def human_size(n_bytes: int) -> str:
    """Convert bytes to a readable string."""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n_bytes < 1024:
            return f"{n_bytes:.1f} {unit}"
        n_bytes /= 1024
    return f"{n_bytes:.1f} PB"


def md5_of(filepath: Path, chunk: int = 65536) -> str:
    """Return MD5 hex digest, or 'ERROR' on failure."""
    h = hashlib.md5()
    try:
        with open(filepath, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except (PermissionError, OSError):
        return "ERROR"


def get_category(extension: str) -> str:
    return CATEGORY_MAP.get(extension.lower(), "Other/Unknown")


def fmt_ts(ts: float) -> str:
    """Format a unix timestamp to ISO-like string."""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


# ─── Core walker ──────────────────────────────────────────────────────────────

def walk_directory(
    root: Path,
    skip_dirs: set[str],
    skip_hash: bool,
    progress_every: int = 100,
) -> list[dict]:
    """
    Walk root recursively and collect metadata for every file.
    Returns a list of row dicts.
    """
    rows = []
    file_count = 0

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        # Prune skip dirs in-place so os.walk doesn't descend into them
        dirnames[:] = [
            d for d in dirnames
            if d not in skip_dirs and not d.startswith(".")
        ]

        for fname in filenames:
            fpath = Path(dirpath) / fname
            try:
                stat = fpath.stat()
            except (PermissionError, OSError) as e:
                logging.warning(f"Cannot stat {fpath}: {e}")
                continue

            ext = fpath.suffix
            md5 = "SKIPPED" if skip_hash else md5_of(fpath)

            rows.append({
                "path":        str(fpath),
                "filename":    fname,
                "extension":   ext.lower() if ext else "(none)",
                "category":    get_category(ext),
                "size_bytes":  stat.st_size,
                "size_human":  human_size(stat.st_size),
                "created":     fmt_ts(stat.st_ctime),
                "modified":    fmt_ts(stat.st_mtime),
                "md5_hash":    md5,
                "is_duplicate": "",    # filled in post-walk
                "duplicate_of": "",    # filled in post-walk
            })

            file_count += 1
            print(f"  ... scanned {file_count} files", end="\r", flush=True)

    return rows


def tag_duplicates(rows: list[dict]) -> dict[str, list[str]]:
    """
    Mark is_duplicate / duplicate_of fields in-place.
    Returns a dict: md5 -> [paths] for groups with >1 file.
    """
    # Group by hash (skip files with hash ERROR or SKIPPED)
    groups: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        h = row["md5_hash"]
        if h not in ("ERROR", "SKIPPED"):
            groups[h].append(i)

    dup_groups = {h: idxs for h, idxs in groups.items() if len(idxs) > 1}

    for h, idxs in dup_groups.items():
        # First occurrence is the "original"; rest are duplicates
        original_path = rows[idxs[0]]["path"]
        rows[idxs[0]]["is_duplicate"] = "ORIGINAL"
        for i in idxs[1:]:
            rows[i]["is_duplicate"] = "DUPLICATE"
            rows[i]["duplicate_of"]  = original_path

    return {h: [rows[i]["path"] for i in idxs] for h, idxs in dup_groups.items()}


# ─── Output writers ───────────────────────────────────────────────────────────

FIELDNAMES = [
    "path", "filename", "extension", "category",
    "size_bytes", "size_human", "created", "modified",
    "md5_hash", "is_duplicate", "duplicate_of",
]


def write_inventory(rows: list[dict], out_path: Path) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(rows)


def write_duplicates(dup_groups: dict, rows: list[dict], out_path: Path) -> None:
    """Write only the duplicate rows, grouped by MD5."""
    dup_paths = set()
    for paths in dup_groups.values():
        for p in paths:
            dup_paths.add(p)

    dup_rows = [r for r in rows if r["path"] in dup_paths]

    # Sort by md5 so duplicates are grouped visually
    dup_rows.sort(key=lambda r: r["md5_hash"])

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(dup_rows)


def print_summary(rows: list[dict], dup_groups: dict, elapsed: float) -> None:
    total_files  = len(rows)
    total_bytes  = sum(r["size_bytes"] for r in rows)
    total_dups   = sum(len(v) - 1 for v in dup_groups.values())
    wasted_bytes = 0
    for h, paths in dup_groups.items():
        # Find the size for this hash from the first matching row
        for r in rows:
            if r["md5_hash"] == h:
                wasted_bytes += r["size_bytes"] * (len(paths) - 1)
                break

    # Category breakdown
    cat_counts: dict[str, int] = defaultdict(int)
    cat_sizes:  dict[str, int] = defaultdict(int)
    for r in rows:
        top = r["category"].split("/")[0]
        cat_counts[top] += 1
        cat_sizes[top]  += r["size_bytes"]

    print("\n" + "-" * 52)
    print(f"  KERNEL FILE AUDIT - SUMMARY")
    print("-" * 52)
    print(f"  Total files   : {total_files:,}")
    print(f"  Total size    : {human_size(total_bytes)}")
    print(f"  Duplicates    : {total_dups:,} files  ({human_size(wasted_bytes)} reclaimable)")
    print(f"  Time taken    : {elapsed:.1f}s")
    print()
    print("  By category:")
    for cat, count in sorted(cat_counts.items(), key=lambda x: -x[1]):
        print(f"    {cat:<22} {count:>6,} files   {human_size(cat_sizes[cat]):>10}")
    print("-" * 52)


# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="KERNEL File Auditor — inventory every file, detect duplicates",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python file_auditor.py
  python file_auditor.py C:\\Users\\evion D:\\Projects
  python file_auditor.py --skip-hash --exclude .git node_modules
  python file_auditor.py --output-dir D:\\Audit
        """,
    )
    p.add_argument(
        "roots",
        nargs="*",
        default=[str(Path.home())],
        help="Root directories to scan (default: your home folder)",
    )
    p.add_argument(
        "--skip-hash",
        action="store_true",
        help="Skip MD5 computation (much faster, no duplicate detection)",
    )
    p.add_argument(
        "--exclude",
        nargs="*",
        default=[],
        metavar="DIR",
        help="Extra directory names to skip (added to built-in list)",
    )
    p.add_argument(
        "--output-dir",
        default=".",
        metavar="PATH",
        help="Where to write output CSVs (default: current directory)",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"file_auditor {VERSION}",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")

    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    inventory_path   = out_dir / f"inventory_{ts}.csv"
    duplicates_path  = out_dir / f"duplicates_{ts}.csv"

    skip_dirs = DEFAULT_SKIP_DIRS | set(args.exclude)
    roots     = [Path(r) for r in args.roots]

    # ── Validate roots
    for r in roots:
        if not r.exists():
            print(f"[!] Root not found, skipping: {r}")
    roots = [r for r in roots if r.exists()]
    if not roots:
        print("[!] No valid root directories. Exiting.")
        sys.exit(1)

    # ── Walk
    print(f"\nKERNEL File Auditor v{VERSION}")
    print(f"Scanning: {', '.join(str(r) for r in roots)}")
    if args.skip_hash:
        print("Hash mode: OFF (fast scan, no duplicate detection)")
    else:
        print("Hash mode: ON  (MD5 for every file — may take a while for large drives)")
    print()

    start = datetime.now()
    all_rows: list[dict] = []

    for root in roots:
        print(f"-> {root}")
        rows = walk_directory(root, skip_dirs, args.skip_hash)
        all_rows.extend(rows)
        print(f"  {len(rows):,} files found")

    # ── Tag duplicates
    dup_groups: dict = {}
    if not args.skip_hash:
        print("\nTagging duplicates...")
        dup_groups = tag_duplicates(all_rows)

    # ── Sort by path for clean CSV
    all_rows.sort(key=lambda r: r["path"].lower())

    # ── Write outputs
    print(f"\nWriting {inventory_path.name} ...")
    write_inventory(all_rows, inventory_path)

    if dup_groups:
        print(f"Writing {duplicates_path.name} ...")
        write_duplicates(dup_groups, all_rows, duplicates_path)

    elapsed = (datetime.now() - start).total_seconds()
    print_summary(all_rows, dup_groups, elapsed)

    print(f"\n  Inventory  -> {inventory_path}")
    if dup_groups:
        print(f"  Duplicates -> {duplicates_path}")
    print()


if __name__ == "__main__":
    main()
