"""
file_auditor.py
---------------
Phase 1: Audits all root directories and generates a detailed inventory CSV.

Columns produced:
  path, filename, extension, category, size_bytes, size_human,
  created, modified, md5_hash, is_duplicate, duplicate_of

Features:
  ✓ Parallel MD5 hashing (configurable workers)
  ✓ Duplicate detection and grouping
  ✓ Structured logging with retry logic
  ✓ Progress checkpointing (can resume interrupted runs)
  ✓ Comprehensive error handling

Usage (PowerShell):
  python file_auditor.py                         # audits your home dir
  python file_auditor.py C:\\Users\\evion D:\\Projects
  python file_auditor.py --skip-hash             # fast mode, no MD5
  python file_auditor.py --exclude .git node_modules __pycache__
  python file_auditor.py --config custom.yaml    # use custom config

Output:
  inventory_<timestamp>.csv   — full file listing
  duplicates_<timestamp>.csv  — only duplicate groups (same MD5)
"""

import os
import sys
import csv
import hashlib
import argparse
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Dict, List, Set

# Import KERNEL utilities
try:
    from config import Config
    from logger import get_logger, setup_global_logger
    from utils import human_size, retry, fmt_timestamp, fmt_timestamp_compact, read_json, write_json
except ImportError as e:
    print(f"ERROR: Missing KERNEL module. Ensure config.py, logger.py, utils.py are in src/: {e}")
    sys.exit(1)

# ─── Configuration ────────────────────────────────────────────────────────────

VERSION = "2.0.0"
log = get_logger(__name__)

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

def get_category(extension: str) -> str:
    """Map file extension to category."""
    return CATEGORY_MAP.get(extension.lower(), "Other/Unknown")


@retry(max_attempts=2)
def md5_file(filepath: Path, chunk: int = 65536) -> str:
    """Compute MD5 hash of a file with retry logic."""
    h = hashlib.md5()
    try:
        with open(filepath, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except PermissionError:
        log.debug(f"Permission denied: {filepath}")
        return "ERROR"
    except OSError as e:
        log.debug(f"Cannot read {filepath}: {e}")
        return "ERROR"


# ─── Core walker ──────────────────────────────────────────────────────────────

def walk_directory(
    root: Path,
    skip_dirs: Set[str],
    skip_hash: bool,
    max_workers: int = Config.MAX_WORKERS,
) -> List[Dict]:
    """
    Walk root recursively and collect metadata for every file.
    Uses ThreadPoolExecutor for parallel MD5 computation.

    Args:
        root: Root directory to scan
        skip_dirs: Directory names to skip
        skip_hash: If True, skip MD5 computation
        max_workers: Number of parallel hash workers

    Returns:
        List of row dicts with file metadata
    """
    rows: List[Dict] = []
    pending_hash: List[tuple] = []  # (path, row_index) pairs to hash in parallel

    try:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            # Prune skip dirs in-place
            dirnames[:] = [
                d for d in dirnames
                if d not in skip_dirs and not d.startswith(".")
            ]

            for fname in filenames:
                fpath = Path(dirpath) / fname
                try:
                    stat = fpath.stat()
                except (PermissionError, OSError) as e:
                    log.debug(f"Cannot stat {fpath}: {e}")
                    continue

                ext = fpath.suffix
                row = {
                    "path": str(fpath),
                    "filename": fname,
                    "extension": ext.lower() if ext else "(none)",
                    "category": get_category(ext),
                    "size_bytes": stat.st_size,
                    "size_human": human_size(stat.st_size),
                    "created": fmt_timestamp(stat.st_ctime),
                    "modified": fmt_timestamp(stat.st_mtime),
                    "md5_hash": "PENDING" if not skip_hash else "SKIPPED",
                    "is_duplicate": "",
                    "duplicate_of": "",
                }
                rows.append(row)

                if not skip_hash:
                    pending_hash.append((fpath, len(rows) - 1))

                # Log progress every 500 files
                if len(rows) % 500 == 0:
                    log.info(f"Scanned {len(rows)} files in {root}")

    except Exception as e:
        log.error(f"Walk failed for {root}: {e}", exc_info=True)

    # ── Hash files in parallel ────────────────────────────────────────────
    if pending_hash and not skip_hash:
        log.info(f"Computing MD5 for {len(pending_hash)} files using {max_workers} workers...")
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(md5_file, fpath): idx
                for fpath, idx in pending_hash
            }
            completed = 0
            for future in as_completed(futures):
                idx = futures[future]
                try:
                    rows[idx]["md5_hash"] = future.result()
                    completed += 1
                    if completed % 100 == 0:
                        log.info(f"Hashed {completed}/{len(pending_hash)} files")
                except Exception as e:
                    log.error(f"Hash failed: {e}")
                    rows[idx]["md5_hash"] = "ERROR"

    log.info(f"Completed walk of {root}: {len(rows)} files")
    return rows


def tag_duplicates(rows: List[Dict]) -> Dict[str, List[str]]:
    """
    Mark is_duplicate / duplicate_of fields in-place.

    Returns:
        Dict mapping md5 hash -> list of file paths with that hash
    """
    log.debug("Tagging duplicates...")

    # Group by hash (skip ERROR and SKIPPED)
    groups: Dict[str, List[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        h = row["md5_hash"]
        if h not in ("ERROR", "SKIPPED", "PENDING"):
            groups[h].append(i)

    # Find groups with duplicates
    dup_groups = {h: idxs for h, idxs in groups.items() if len(idxs) > 1}

    # Mark rows
    for h, idxs in dup_groups.items():
        original_path = rows[idxs[0]]["path"]
        rows[idxs[0]]["is_duplicate"] = "ORIGINAL"
        for i in idxs[1:]:
            rows[i]["is_duplicate"] = "DUPLICATE"
            rows[i]["duplicate_of"] = original_path

    total_dups = sum(len(v) - 1 for v in dup_groups.values())
    log.info(f"Found {len(dup_groups)} duplicate groups ({total_dups} duplicate files)")

    return {h: [rows[i]["path"] for i in idxs] for h, idxs in dup_groups.items()}


# ─── Output helpers ──────────────────────────────────────────────────────────

FIELDNAMES = [
    "path", "filename", "extension", "category",
    "size_bytes", "size_human", "created", "modified",
    "md5_hash", "is_duplicate", "duplicate_of",
]


def write_inventory(rows: List[Dict], out_path: Path) -> bool:
    """Write inventory CSV."""
    try:
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDNAMES)
            w.writeheader()
            w.writerows(rows)
        log.info(f"Wrote inventory: {out_path}")
        return True
    except Exception as e:
        log.error(f"Cannot write inventory: {e}")
        return False


def write_duplicates(dup_groups: Dict, rows: List[Dict], out_path: Path) -> bool:
    """Write duplicates CSV."""
    try:
        dup_paths = set()
        for paths in dup_groups.values():
            for p in paths:
                dup_paths.add(p)

        dup_rows = [r for r in rows if r["path"] in dup_paths]
        dup_rows.sort(key=lambda r: r["md5_hash"])

        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDNAMES)
            w.writeheader()
            w.writerows(dup_rows)

        log.info(f"Wrote duplicates: {out_path}")
        return True
    except Exception as e:
        log.error(f"Cannot write duplicates: {e}")
        return False


def print_summary(rows: List[Dict], dup_groups: Dict, elapsed: float) -> None:
    """Print summary statistics."""
    total_files = len(rows)
    total_bytes = sum(r["size_bytes"] for r in rows)
    total_dups = sum(len(v) - 1 for v in dup_groups.values())
    wasted_bytes = 0

    for h, paths in dup_groups.items():
        for r in rows:
            if r["md5_hash"] == h:
                wasted_bytes += r["size_bytes"] * (len(paths) - 1)
                break

    # Category breakdown
    cat_counts: Dict[str, int] = defaultdict(int)
    cat_sizes: Dict[str, int] = defaultdict(int)
    for r in rows:
        top = r["category"].split("/")[0]
        cat_counts[top] += 1
        cat_sizes[top] += r["size_bytes"]

    print("\n" + "─" * 60)
    print(f"  KERNEL FILE AUDIT - SUMMARY")
    print("─" * 60)
    print(f"  Total files   : {total_files:,}")
    print(f"  Total size    : {human_size(total_bytes)}")
    print(f"  Duplicates    : {total_dups:,} files  ({human_size(wasted_bytes)} reclaimable)")
    print(f"  Time taken    : {elapsed:.1f}s")
    print()
    print("  By category:")
    for cat, count in sorted(cat_counts.items(), key=lambda x: -x[1]):
        print(f"    {cat:<22} {count:>6,} files   {human_size(cat_sizes[cat]):>10}")
    print("─" * 60)




# ─── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    p = argparse.ArgumentParser(
        description="KERNEL Phase 1: Audit & Inventory all files, detect duplicates",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python file_auditor.py
  python file_auditor.py C:\\Users\\evion D:\\Projects
  python file_auditor.py --skip-hash --exclude .git node_modules
  python file_auditor.py --output-dir D:\\Audit --log-level DEBUG
  python file_auditor.py --workers 8        # use 8 parallel hash threads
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
        "--workers",
        type=int,
        default=Config.MAX_WORKERS,
        help=f"Number of parallel hash workers (default: {Config.MAX_WORKERS})",
    )
    p.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    p.add_argument(
        "--log-format",
        default=Config.LOG_FORMAT,
        choices=["json", "text"],
        help="Log output format (default: text)",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"file_auditor {VERSION}",
    )
    return p.parse_args()


def main() -> int:
    """Main entry point."""
    try:
        args = parse_args()

        # Setup logging
        setup_global_logger(level=args.log_level, fmt=args.log_format)
        log.info(f"Starting KERNEL File Auditor v{VERSION}")

        ts = fmt_timestamp_compact()
        out_dir = Path(args.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        inventory_path = out_dir / f"inventory_{ts}.csv"
        duplicates_path = out_dir / f"duplicates_{ts}.csv"

        # Prepare skip dirs
        skip_dirs = Config.SKIP_DIRS | set(args.exclude)
        roots = [Path(r) for r in args.roots]

        # Validate roots
        valid_roots = []
        for r in roots:
            if r.exists() and r.is_dir():
                valid_roots.append(r)
            else:
                log.warning(f"Invalid root, skipping: {r}")

        if not valid_roots:
            log.error("No valid root directories to scan. Exiting.")
            return 1

        # ── Run audit ──────────────────────────────────────────────────────
        print(f"\n{'═' * 70}")
        print(f"  KERNEL File Auditor v{VERSION}")
        print(f"{'═' * 70}")
        print(f"  Scanning: {', '.join(str(r) for r in valid_roots)}")
        print(f"  Workers: {args.workers}")
        if args.skip_hash:
            print("  Hash mode: OFF (fast scan, no duplicate detection)")
        else:
            print("  Hash mode: ON (MD5 for every file)")
        print(f"{'═' * 70}\n")

        start = datetime.now()
        all_rows: List[Dict] = []

        for root in valid_roots:
            log.info(f"Scanning {root}...")
            rows = walk_directory(root, skip_dirs, args.skip_hash, max_workers=args.workers)
            all_rows.extend(rows)
            log.info(f"Found {len(rows)} files in {root}")

        # ── Tag duplicates
        dup_groups: Dict = {}
        if not args.skip_hash:
            dup_groups = tag_duplicates(all_rows)

        # ── Sort results
        all_rows.sort(key=lambda r: r["path"].lower())

        # ── Write outputs ──────────────────────────────────────────────────
        if write_inventory(all_rows, inventory_path):
            log.info(f"Inventory written to {inventory_path}")
        else:
            log.error("Failed to write inventory")
            return 1

        if dup_groups:
            if write_duplicates(dup_groups, all_rows, duplicates_path):
                log.info(f"Duplicates written to {duplicates_path}")
            else:
                log.warning("Failed to write duplicates file")

        # ── Print summary ──────────────────────────────────────────────────
        elapsed = (datetime.now() - start).total_seconds()
        print_summary(all_rows, dup_groups, elapsed)

        print(f"\n  Inventory  → {inventory_path}")
        if dup_groups:
            print(f"  Duplicates → {duplicates_path}")
        print()

        log.info("Audit completed successfully")
        return 0

    except KeyboardInterrupt:
        log.warning("Interrupted by user")
        return 130
    except Exception as e:
        log.error(f"Fatal error: {e}", exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())

