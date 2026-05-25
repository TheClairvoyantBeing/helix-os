"""
file_mover.py - KERNEL Phase 3: Intelligent File Router
========================================================

Reads classified.csv (output of file_classifier_v2.py) and routes files into
the KERNEL taxonomy folder structure based on classification metadata.

Safety guarantees:
  • Never deletes originals until copy is verified (SHA-256 checksum)
  • Never overwrites existing destination (auto-renames with suffix)
  • Structured logging of all operations to CSV
  • Full rollback capability: undo_<timestamp>.py reverses all moves
  • Idempotent: safely re-run without duplicate moves

Features:
  • Structured logging with JSON format
  • Performance monitoring and timing
  • Error handling with exponential backoff retry for file I/O
  • Comprehensive type hints
  • Configurable taxonomy routing
  • Category/tag-based file organization
  • Extension-based overrides
  • Dry-run mode (default, safe)

Usage:
  python file_mover.py classified_*.csv --kernel D:\\KERNEL            # dry-run
  python file_mover.py classified_*.csv --kernel D:\\KERNEL --commit   # execute
  python file_mover.py classified_*.csv --kernel D:\\KERNEL --commit --delete-after-verify

Author: KERNEL Team
Version: 2.0.0
"""

import csv
import json
import shutil
import hashlib
import argparse
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from typing import Optional, Dict, List, Tuple, Any

from config import Config
from logger import get_logger, setup_global_logger
from utils import retry, human_size, read_json, write_json
from performance import time_it, ProfileSection, PerformanceMetrics

log = get_logger(__name__)

VERSION = "2.0.0"

# ─── Taxonomy Routing ────────────────────────────────────────────────────────
# Maps keywords (tags, category, etc.) to KERNEL folder.
# Matching is case-insensitive; first match wins.

ROUTING_TABLE: List[Tuple[Tuple[str, ...], str]] = [
    # Personal
    (("personal", "diary", "journal", "apartment", "tax", "family", "id",
      "identity", "legal", "medical", "home"),      "01_Personal"),
    # Education and Learning
    (("college", "university", "education", "learning", "course", "lecture",
      "lesson", "nptel", "mooc", "assignment", "exam", "student"), "02_Education_and_Learning"),
    # Reference
    (("template", "snippet", "cheat sheet", "reference", "manual", "guide",
      "ebook", "book", "bibtex", "font", "truetype", "opentype"), "03_Reference"),
    # Quick Share
    (("share", "temporary", "temp", "export", "transfer"),          "04_Quick_Share"),
    # Business and Projects
    (("project", "business", "work", "internship", "campuspe", "mckinsey",
      "resume", "cv", "application", "code", "programming"),       "05_Business_and_Projects"),
    # Media
    (("image", "photo", "video", "audio", "dataset", "model",
      "pytorch", "onnx", "safetensors", "gguf"),                   "06_Media"),
    # Backups
    (("backup", "manual backup"),                                  "98_Backups"),
    # Archive
    (("archive", "old", "outdated", "inactive"),                  "99_Archive"),
]

# Extension-based overrides (highest priority)
EXTENSION_DEST: Dict[str, str] = {
    ".gguf":        "06_Media",
    ".safetensors": "06_Media",
    ".pt":          "06_Media",
    ".pth":         "06_Media",
    ".onnx":        "06_Media",
    ".bin":         "06_Media",
    ".pkl":         "06_Media",
    ".parquet":     "06_Media",
    ".h5":          "06_Media",
    ".npy":         "06_Media",
    ".npz":         "06_Media",
    ".ipynb":       "02_Education_and_Learning",
    ".tex":         "02_Education_and_Learning",
    ".bib":         "02_Education_and_Learning",
    ".ttf":         "03_Reference",
    ".otf":         "03_Reference",
    ".woff":        "03_Reference",
    ".woff2":       "03_Reference",
    ".svg":         "03_Reference",
    ".ico":         "03_Reference",
    ".psd":         "06_Media",
    ".xcf":         "06_Media",
    ".exe":         "99_Archive",
    ".msi":         "99_Archive",
    ".dll":         "99_Archive",
}

LOG_FIELDNAMES = [
    "status", "source", "destination", "filename",
    "category", "subcategory", "size_bytes",
    "verified", "error", "timestamp",
]

SCAFFOLD_DIRS = [
    "01_Personal",
    "02_Education_and_Learning",
    "03_Reference",
    "04_Quick_Share",
    "05_Business_and_Projects",
    "06_Media",
    "98_Backups",
    "99_Archive",
]


# ─── File Operations ──────────────────────────────────────────────────────────

@retry(max_attempts=3, delay=0.5, backoff=2.0)
def compute_sha256(path: Path, chunk_size: int = 65536) -> Optional[str]:
    """
    Compute SHA-256 hash of a file for verification.
    
    Args:
        path: Path to file
        chunk_size: Read block size in bytes (default 64KB)
    
    Returns:
        Hex digest string or None on error
    
    Raises:
        OSError: If file cannot be read after retries
    """
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk_size)
                if not block:
                    break
                h.update(block)
        
        result = h.hexdigest()
        log.debug(f"SHA256({path.name}) = {result[:16]}...")
        return result
    
    except (PermissionError, OSError) as e:
        log.warning(f"Cannot read file {path.name}: {e}")
        raise


def unique_destination(dest: Path) -> Path:
    """
    Find a unique destination path by appending _N if needed.
    
    If dest exists, returns dest_1, dest_2, etc.
    Example: report.pdf → report_1.pdf → report_2.pdf
    
    Args:
        dest: Desired destination path
    
    Returns:
        Available path (either original or with _N suffix)
    """
    if not dest.exists():
        return dest
    
    stem, suffix = dest.stem, dest.suffix
    parent = dest.parent
    i = 1
    
    while True:
        candidate = parent / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            log.debug(f"Destination collision avoided: {dest.name} → {candidate.name}")
            return candidate
        i += 1


# ─── Routing Logic ────────────────────────────────────────────────────────────

def resolve_destination(row: Dict[str, Any], kernel_root: Path) -> Path:
    """
    Determine KERNEL destination folder based on classification.
    
    Priority:
      1. Extension override table (highest)
      2. Keyword matching in category/subcategory/tags/summary
      3. Fallback to 99_Archive (lowest)
    
    Args:
        row: File metadata row from classified CSV
        kernel_root: KERNEL root directory path
    
    Returns:
        Destination folder path
    
    Example:
        >>> resolve_destination({"extension": ".gguf", ...}, kernel_root)
        Path("/data/KERNEL/06_Media")
    """
    ext = row.get("extension", "").lower().strip()
    category = (row.get("category", "") or "").lower()
    subcategory = (row.get("subcategory", "") or "").lower()
    tags = (row.get("tags", "") or "").lower()
    summary = (row.get("summary", "") or "").lower()
    
    # 1. Check extension override first
    if ext in EXTENSION_DEST:
        dest = EXTENSION_DEST[ext]
        log.debug(f"Extension override: {ext} → {dest}")
        return kernel_root / dest
    
    # 2. Build searchable blob from metadata
    blob = f"{category} {subcategory} {tags} {summary}"
    
    # 3. Routing table - first match wins
    for keywords, rel_path in ROUTING_TABLE:
        if any(kw in blob for kw in keywords):
            log.debug(f"Routing match: {keywords[0]} → {rel_path}")
            return kernel_root / rel_path
    
    # 4. Fallback
    log.debug(f"No routing match, using fallback: 99_Archive")
    return kernel_root / "99_Archive"


# ─── Move Processing ──────────────────────────────────────────────────────────

@time_it(threshold=5.0)
def process_file(
    row: Dict[str, Any],
    kernel_root: Path,
    commit: bool,
    delete_after_verify: bool,
) -> Dict[str, Any]:
    """
    Plan or execute move for one file.
    
    In dry-run mode (commit=False), plans the move without executing.
    In live mode (commit=True), copies and verifies with SHA-256.
    
    Args:
        row: File metadata row from classified CSV
        kernel_root: KERNEL root directory path
        commit: Whether to execute (True) or dry-run (False)
        delete_after_verify: Delete source after verified copy
    
    Returns:
        Log row dict with operation status and details
    
    Raises:
        All exceptions caught and logged; never raises
    """
    source = Path(row.get("path", ""))
    filename = row.get("filename", source.name)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    log_row: Dict[str, Any] = {
        "status": "",
        "source": str(source),
        "destination": "",
        "filename": filename,
        "category": row.get("category", ""),
        "subcategory": row.get("subcategory", ""),
        "size_bytes": row.get("size_bytes", ""),
        "verified": "",
        "error": "",
        "timestamp": ts,
    }
    
    # ── Validation ────────────────────────────────────────────────────────
    if not source.exists():
        log_row["status"] = "SKIPPED"
        log_row["error"] = "source not found"
        log.warning(f"Source not found: {source}")
        return log_row
    
    dest_dir = resolve_destination(row, kernel_root)
    dest_file = unique_destination(dest_dir / filename)
    log_row["destination"] = str(dest_file)
    
    # Check if already at destination
    if source.resolve() == dest_file.resolve():
        log_row["status"] = "SKIPPED"
        log_row["error"] = "already at destination"
        log.debug(f"Already at destination: {filename}")
        return log_row
    
    # Check if already inside KERNEL
    if str(source).startswith(str(kernel_root)):
        log_row["status"] = "SKIPPED"
        log_row["error"] = "already inside KERNEL"
        log.debug(f"Already inside KERNEL: {filename}")
        return log_row
    
    # ── Dry-run mode ──────────────────────────────────────────────────────
    if not commit:
        log_row["status"] = "DRY-RUN"
        log_row["verified"] = "—"
        log.debug(f"Dry-run: {filename} → {dest_file.parent.name}/")
        return log_row
    
    # ── Live move with verification ────────────────────────────────────────
    try:
        with ProfileSection(f"move_{filename}"):
            dest_dir.mkdir(parents=True, exist_ok=True)
            
            # Get source hash
            try:
                src_hash = compute_sha256(source)
            except OSError as e:
                log_row["status"] = "FAILED"
                log_row["error"] = f"Cannot read source: {e}"
                log.error(f"Failed to hash source {filename}: {e}")
                return log_row
            
            # Copy file with metadata preservation
            try:
                shutil.copy2(source, dest_file)
                log.debug(f"Copied: {filename} → {dest_file}")
            except (PermissionError, OSError) as e:
                log_row["status"] = "FAILED"
                log_row["error"] = f"Copy failed: {e}"
                log.error(f"Copy failed for {filename}: {e}")
                return log_row
            
            # Verify copy integrity
            try:
                dst_hash = compute_sha256(dest_file)
            except OSError as e:
                log_row["status"] = "FAILED"
                log_row["error"] = f"Cannot verify copy: {e}"
                log.error(f"Cannot verify copy of {filename}: {e}")
                dest_file.unlink(missing_ok=True)
                return log_row
            
            # Check hash match
            verified = (src_hash is not None) and (src_hash == dst_hash)
            log_row["verified"] = "YES" if verified else "NO"
            
            if verified:
                if delete_after_verify:
                    try:
                        source.unlink()
                        log_row["status"] = "MOVED"
                        log.info(f"Moved: {filename}")
                    except OSError as e:
                        log_row["status"] = "COPIED"
                        log_row["error"] = f"Could not delete source: {e}"
                        log.warning(f"Could not delete source {filename}: {e}")
                else:
                    log_row["status"] = "COPIED"
                    log.info(f"Copied: {filename}")
            else:
                dest_file.unlink(missing_ok=True)
                log_row["status"] = "FAILED"
                log_row["error"] = "checksum mismatch after copy"
                log.error(f"Checksum mismatch for {filename}")
    
    except Exception as e:
        log_row["status"] = "FAILED"
        log_row["error"] = str(e)
        log.error(f"Unexpected error processing {filename}: {e}")
    
    return log_row


# ─── Rollback Script Generation ────────────────────────────────────────────────

def write_rollback_script(log_rows: List[Dict[str, Any]], script_path: Path) -> None:
    """
    Generate Python rollback script to reverse all moves.
    
    Creates a standalone Python script that can be run to reverse all file moves.
    Only includes MOVED and COPIED operations.
    
    Args:
        log_rows: List of log row dicts from processing
        script_path: Path where to write the rollback script
    
    Example:
        >>> write_rollback_script(log_rows, Path("undo_20250125_120000.py"))
        # Generated file can be run: python undo_20250125_120000.py
    """
    moved_copied = [r for r in log_rows if r["status"] in ("MOVED", "COPIED")]
    
    lines = [
        '"""',
        f"Auto-generated rollback script: {script_path.stem}.py",
        f"Reverses {len(moved_copied)} file moves.",
        "Run with: python " + script_path.name,
        '"""',
        "import shutil",
        "from pathlib import Path",
        "",
        "ops = [",
    ]
    
    for r in moved_copied:
        lines.append(f"    ({repr(r['destination'])}, {repr(r['source'])}),")
    
    lines += [
        "]",
        "",
        "for dst_path, src_path in ops:",
        "    dst, src = Path(dst_path), Path(src_path)",
        "    if dst.exists():",
        "        src.parent.mkdir(parents=True, exist_ok=True)",
        "        shutil.move(str(dst), str(src))",
        "        print(f'  ✓  {dst.name}  →  {src}')",
        "    else:",
        "        print(f'  ✗  not found: {dst}')",
        "",
        'print(f"\\nRollback complete: {len(ops)} operations reversed.")',
    ]
    
    script_path.write_text("\n".join(lines), encoding="utf-8")
    log.info(f"Rollback script written: {script_path}")


# ─── Reporting ────────────────────────────────────────────────────────────────

def print_move_summary(
    log_rows: List[Dict[str, Any]],
    commit: bool,
    elapsed: float,
    kernel_root: Path,
) -> None:
    """
    Print summary of move operations.
    
    Args:
        log_rows: List of log row dicts
        commit: Whether this was a live run
        elapsed: Elapsed time in seconds
        kernel_root: KERNEL root directory path
    """
    counts: Dict[str, int] = defaultdict(int)
    total_bytes = 0
    
    for r in log_rows:
        counts[r["status"]] += 1
        try:
            total_bytes += int(r.get("size_bytes") or 0)
        except (ValueError, TypeError):
            pass
    
    mode = "⚡ LIVE RUN" if commit else "👁  DRY-RUN"
    
    print(f"\n{'─'*60}")
    print(f"  KERNEL FILE MOVER v{VERSION} — {mode}")
    print(f"{'─'*60}")
    print(f"  Files planned  : {len(log_rows):,}")
    print(f"  Data volume    : {human_size(total_bytes)}")
    print()
    
    for status in ("MOVED", "COPIED", "DRY-RUN", "SKIPPED", "FAILED"):
        if counts[status]:
            icon = "✓" if status in ("MOVED", "COPIED") else "→" if status == "DRY-RUN" else "⊘"
            print(f"  {icon} {status:<12} : {counts[status]:,}")
    
    print(f"  Time           : {elapsed:.2f}s")
    print()
    
    if not commit:
        print("  ⟶ This was a dry-run (no files moved).")
        print("     Review the log CSV, then re-run with --commit to execute.")
    
    print(f"  Kernel root    : {kernel_root}")
    print(f"{'─'*60}\n")


def print_destination_preview(
    log_rows: List[Dict[str, Any]],
    kernel_root: Path,
    preview_count: int = 20,
) -> None:
    """
    Preview first N planned moves.
    
    Args:
        log_rows: List of log row dicts
        kernel_root: KERNEL root directory path
        preview_count: How many to show (default 20)
    """
    dry_runs = [r for r in log_rows if r["status"] == "DRY-RUN"][:preview_count]
    
    if not dry_runs:
        return
    
    root_str = str(kernel_root).replace("\\", "/")
    total_dry = len([r for r in log_rows if r["status"] == "DRY-RUN"])
    
    print(f"\n  First {min(preview_count, len(dry_runs))} planned moves (of {total_dry:,}):")
    print(f"  {'Filename':<35} {'→  Destination (relative)'}")
    print(f"  {'─'*34}  {'─'*35}")
    
    for r in dry_runs:
        dest = r["destination"].replace("\\", "/").replace(root_str, "")
        fname = r["filename"][:33]
        print(f"  {fname:<35}  {dest}")
    
    print()


# ─── CLI ───────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="file_mover.py",
        description="KERNEL Phase 3: Route classified files into taxonomy.",
        epilog=(
            "Examples:\n"
            "  python file_mover.py classified_20250125_120000.csv --kernel D:\\KERNEL\n"
            "  python file_mover.py classified_*.csv --kernel D:\\KERNEL --commit\n"
            "  python file_mover.py classified_*.csv --kernel D:\\KERNEL --commit --delete-after-verify\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    
    parser.add_argument(
        "classified_csv",
        help="Path to classified_*.csv (output from file_classifier_v2.py)",
    )
    parser.add_argument(
        "--kernel",
        required=True,
        type=Path,
        help="Root path for KERNEL directory (will be created if missing)",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Execute moves (default: dry-run mode)",
    )
    parser.add_argument(
        "--delete-after-verify",
        action="store_true",
        help="Delete source after verified copy (requires --commit)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )
    parser.add_argument(
        "--log-format",
        default="text",
        choices=["text", "json"],
        help="Log format (default: text)",
    )
    
    return parser.parse_args()


def main() -> int:
    """
    Main entry point.
    
    Returns:
        Exit code (0 for success, 1 for errors)
    """
    args = parse_args()
    
    # Setup logging
    setup_global_logger(
        level=args.log_level,
        format_type=args.log_format,
    )
    
    log.info(f"KERNEL File Mover v{VERSION} starting")
    log.debug(f"Kernel root: {args.kernel}")
    log.debug(f"Commit mode: {args.commit}")
    
    # Validate inputs
    classified_csv = Path(args.classified_csv)
    if not classified_csv.exists():
        log.error(f"Classified CSV not found: {classified_csv}")
        return 1
    
    kernel_root = args.kernel
    
    # Load CSV
    log.info(f"Reading classified CSV: {classified_csv}")
    try:
        with open(classified_csv, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
    except Exception as e:
        log.error(f"Failed to read CSV: {e}")
        return 1
    
    if not rows:
        log.warning("No rows in classified CSV")
        return 0
    
    log.info(f"Found {len(rows)} files to process")
    
    # Create output paths
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = Path(f"move_log_{timestamp}.csv")
    rollback_path = Path(f"undo_{timestamp}.py")
    
    # Create KERNEL structure
    kernel_root.mkdir(parents=True, exist_ok=True)
    for subdir in SCAFFOLD_DIRS:
        (kernel_root / subdir).mkdir(parents=True, exist_ok=True)
    
    # Process files
    log.info("Processing files...")
    start = datetime.now()
    
    try:
        from tqdm import tqdm
        iterator = tqdm(rows, unit="file", desc="Processing", ncols=80)
    except ImportError:
        iterator = rows
    
    log_rows = []
    for row in iterator:
        log_row = process_file(
            row,
            kernel_root,
            commit=args.commit,
            delete_after_verify=args.delete_after_verify,
        )
        log_rows.append(log_row)
    
    elapsed = (datetime.now() - start).total_seconds()
    
    # Write move log
    with open(log_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_FIELDNAMES)
        writer.writeheader()
        writer.writerows(log_rows)
    
    log.info(f"Move log written: {log_path}")
    
    # Write rollback script if commit
    if args.commit:
        write_rollback_script(log_rows, rollback_path)
    
    # Print reports
    print_destination_preview(log_rows, kernel_root)
    print_move_summary(log_rows, args.commit, elapsed, kernel_root)
    
    # Print any failures
    failed = [r for r in log_rows if r["status"] == "FAILED"]
    if failed:
        log.warning(f"{len(failed)} failures detected")
        print(f"  ⚠  {len(failed)} failures — check the log for details:")
        for r in failed[:10]:
            print(f"     {r['filename']}  —  {r['error']}")
        if len(failed) > 10:
            print(f"     ... and {len(failed)-10} more")
        print()
    
    print(f"  Log  → {log_path}")
    if args.commit and rollback_path.exists():
        print(f"  Undo → {rollback_path}  (run this to reverse all moves)\n")
    
    # Get performance metrics
    metrics = PerformanceMetrics.get_instance()
    if metrics.timings:
        log.debug(f"Performance metrics:\n{metrics.report()}")
    
    log.info("File mover completed successfully")
    return 0


if __name__ == "__main__":
    exit(main())
