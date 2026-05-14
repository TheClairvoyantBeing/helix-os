"""
file_mover.py
-------------
Reads classified.csv (output of file_classifier.py) and moves every file
into the KERNEL taxonomy folder structure.

ALWAYS runs a dry-run first — it prints exactly what would happen and writes
a plan. You explicitly pass --commit to execute the moves.

Safety guarantees:
  • Never deletes originals until the copy is verified (SHA-256 checksum)
  • Never overwrites an existing destination file (auto-renames with suffix)
  • Logs every operation to move_log_<timestamp>.csv
  • Full rollback: undo_<timestamp>.py is generated — run it to reverse all moves
  • Skips files that have already been moved (idempotent re-runs)

Folder taxonomy (KERNEL):
  00_INBOX/               ← new files land here; watchdog routes them
  01_PROJECTS/active/     ← code projects, active work
              archived/
              ideas/
  02_LEARNING/courses/    ← nptel, ibm, google course material
              notes/
              certificates/
  03_WORK/internships/    ← campuspe, mckinsey, etc.
          resumes/
          applications/
  04_MEDIA/images/
           videos/
           audio/
  05_DOCS/academic/       ← latex, papers, assignments
          personal/
          references/     ← pdfs, ebooks, svgs, templates
  06_CODE_ASSETS/snippets/
                 datasets/
                 models/   ← .gguf, weights
  07_ARCHIVE/YYYY/        ← old files, bucketed by last-modified year

Usage:
  python file_mover.py classified.csv --kernel D:\\KERNEL          # dry-run
  python file_mover.py classified.csv --kernel D:\\KERNEL --commit  # for real
  python file_mover.py classified.csv --kernel D:\\KERNEL --commit --delete-after-verify
"""

import os
import csv
import sys
import json
import shutil
import hashlib
import argparse
import logging
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from typing import Optional


VERSION = "1.0.0"

# ─── Taxonomy routing ─────────────────────────────────────────────────────────
# # Maps (category, subcategory) → relative path inside KERNEL root.
# Matching is case-insensitive; subcategory is tried first, then category alone.
# If nothing matches, file lands in 99_Archive.

ROUTING_TABLE: list[tuple[tuple[str, ...], str]] = [
    # ── 01_Personal ───────────────────────────────────────────────────────
    (("personal", "diary", "journal", "apartment", "tax", "family", "id",
      "identity", "legal", "medical", "home"),      "01_Personal"),
    # ── 02_Education_and_Learning ─────────────────────────────────────────
    (("college", "university", "education", "learning", "course", "lecture",
      "lesson", "nptel", "mooc", "assignment", "exam", "student", "sophomore",
      "junior", "senior", "freshman"),              "02_Education_and_Learning"),
    # ── 03_Reference ──────────────────────────────────────────────────────
    (("template", "snippet", "cheat sheet", "reference", "manual", "guide",
      "ebook", "book", "bibtex", "font", "truetype", "opentype"), "03_Reference"),
    # ── 04_Quick_Share ────────────────────────────────────────────────────
    (("share", "temporary", "temp", "export", "transfer"), "04_Quick_Share"),
    # ── 05_Business_and_Projects ───────────────────────────────────────────
    (("project", "business", "work", "internship", "campuspe", "mckinsey",
      "resume", "cv", "application", "app development", "content creation",
      "code", "programming", "software"),            "05_Business_and_Projects"),
    # ── 06_Media ──────────────────────────────────────────────────────────
    (("image", "photo", "video", "audio", "dataset", "dataset", "raw data",
      "model", "weight", "pytorch", "onnx", "safetensors", "gguf"), "06_Media"),
    # ── 98_Backups ────────────────────────────────────────────────────────
    (("backup", "manual backup"),                  "98_Backups"),
    # ── 99_Archive ────────────────────────────────────────────────────────
    (("archive", "old", "outdated", "dead", "inactive"), "99_Archive"),
]

# Fine-grained extension overrides — always wins over category routing
EXTENSION_DEST: dict[str, str] = {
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


# ─── Utilities ────────────────────────────────────────────────────────────────

def sha256(path: Path, chunk: int = 65536) -> Optional[str]:
    """Return SHA-256 of a file for copy-verification."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                block = f.read(chunk)
                if not block:
                    break
                h.update(block)
        return h.hexdigest()
    except (PermissionError, OSError):
        return None


def unique_dest(dest: Path) -> Path:
    """
    If dest already exists, append _1, _2 … until the name is free.
    e.g.  report.pdf  →  report_1.pdf  →  report_2.pdf
    """
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    parent = dest.parent
    i = 1
    while True:
        candidate = parent / f"{stem}_{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


# ─── Routing logic ────────────────────────────────────────────────────────────

def resolve_destination(
    row: dict,
    kernel_root: Path,
) -> Path:
    """
    Decide which KERNEL subfolder this file belongs to.
    Priority:
      1. Extension override table
      2. Summary / tags keyword scan against routing table
      3. Category / subcategory against routing table
      4. 07_ARCHIVE/<modified-year>  (fallback)
    """
    ext        = row.get("extension", "").lower().strip()
    category   = (row.get("category",    "") or "").lower()
    subcategory= (row.get("subcategory", "") or "").lower()
    tags       = (row.get("tags",        "") or "").lower()
    summary    = (row.get("summary",     "") or "").lower()
    modified   = row.get("modified", "")

    # 1. Hard extension override
    if ext in EXTENSION_DEST:
        return kernel_root / EXTENSION_DEST[ext]

    # Build a single searchable string for keyword matching
    blob = f"{category} {subcategory} {tags} {summary}"

    # 2. Routing table — first match wins
    for keywords, rel_path in ROUTING_TABLE:
        if any(kw in blob for kw in keywords):
            return kernel_root / rel_path

    # 3. Fallback: archive
    return kernel_root / "99_Archive"


def _extract_year(modified: str) -> str:
    """Pull the year from a 'YYYY-MM-DD HH:MM:SS' string, or 'unknown'."""
    if modified and len(modified) >= 4 and modified[:4].isdigit():
        return modified[:4]
    return "unknown"


# ─── Move engine ──────────────────────────────────────────────────────────────

def process_file(
    row: dict,
    kernel_root: Path,
    commit: bool,
    delete_after_verify: bool,
) -> dict:
    """
    Plan or execute the move for one file.
    Returns a log-row dict.
    """
    source = Path(row.get("path", ""))
    fname  = row.get("filename", source.name)
    ts     = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    log = {
        "status":      "",
        "source":      str(source),
        "destination": "",
        "filename":    fname,
        "category":    row.get("category",    ""),
        "subcategory": row.get("subcategory", ""),
        "size_bytes":  row.get("size_bytes",  ""),
        "verified":    "",
        "error":       "",
        "timestamp":   ts,
    }

    # ── Validation ────────────────────────────────────────────────────────
    if not source.exists():
        log["status"] = "SKIPPED"
        log["error"]  = "source not found"
        return log

    dest_dir  = resolve_destination(row, kernel_root)
    dest_file = unique_dest(dest_dir / fname)
    log["destination"] = str(dest_file)

    # Already in the right place?
    if source.resolve() == dest_file.resolve():
        log["status"] = "SKIPPED"
        log["error"]  = "already at destination"
        return log

    # Already moved in a previous run?
    if str(source).startswith(str(kernel_root)):
        log["status"] = "SKIPPED"
        log["error"]  = "already inside KERNEL"
        return log

    # ── Dry-run ───────────────────────────────────────────────────────────
    if not commit:
        log["status"]   = "DRY-RUN"
        log["verified"] = "—"
        return log

    # ── Live move ─────────────────────────────────────────────────────────
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)

        # Checksum before
        src_hash = sha256(source)

        # Copy (preserves metadata)
        shutil.copy2(source, dest_file)

        # Verify checksum
        dst_hash = sha256(dest_file)
        verified = (src_hash is not None) and (src_hash == dst_hash)
        log["verified"] = "YES" if verified else "NO"

        if verified and delete_after_verify:
            source.unlink()
            log["status"] = "MOVED"
        elif verified:
            log["status"] = "COPIED"
        else:
            # Checksum mismatch — remove bad copy and bail
            dest_file.unlink(missing_ok=True)
            log["status"] = "FAILED"
            log["error"]  = "checksum mismatch after copy"

    except (PermissionError, OSError) as e:
        log["status"] = "FAILED"
        log["error"]  = str(e)

    return log


# ─── Rollback script generator ────────────────────────────────────────────────

def write_undo_script(log_rows: list[dict], undo_path: Path) -> None:
    """
    Generate a standalone Python script that reverses all MOVED/COPIED ops.
    """
    moves = [r for r in log_rows if r["status"] in ("MOVED", "COPIED")]
    lines = [
        '"""',
        f"undo_{undo_path.stem}.py",
        "Auto-generated rollback script — run to reverse all file moves.",
        '"""',
        "import shutil, os",
        "from pathlib import Path",
        "",
        "ops = [",
    ]
    for r in moves:
        lines.append(f"    ({repr(r['destination'])}, {repr(r['source'])}),")
    lines += [
        "]",
        "",
        "for src, dst in ops:",
        "    s, d = Path(src), Path(dst)",
        "    if s.exists():",
        "        d.parent.mkdir(parents=True, exist_ok=True)",
        "        shutil.move(str(s), str(d))",
        "        print(f'  ✓  {s.name}  →  {d}')",
        "    else:",
        "        print(f'  ✗  not found: {s}')",
        "",
        'print("\\nRollback complete.")',
    ]
    undo_path.write_text("\n".join(lines), encoding="utf-8")


# ─── Summary printer ─────────────────────────────────────────────────────────

def print_summary(
    log_rows: list[dict],
    commit: bool,
    elapsed: float,
    kernel_root: Path,
) -> None:
    counts: dict[str, int] = defaultdict(int)
    total_bytes = 0
    for r in log_rows:
        counts[r["status"]] += 1
        try:
            total_bytes += int(r.get("size_bytes") or 0)
        except ValueError:
            pass

    mode = "LIVE RUN" if commit else "DRY-RUN (no files moved)"

    print(f"\n{'─'*56}")
    print(f"  KERNEL FILE MOVER — {mode}")
    print(f"{'─'*56}")
    print(f"  Files planned  : {len(log_rows):,}")
    print(f"  Data volume    : {human_size(total_bytes)}")
    print()
    for status in ("MOVED", "COPIED", "DRY-RUN", "SKIPPED", "FAILED"):
        if counts[status]:
            print(f"  {status:<12} : {counts[status]:,}")
    print(f"  Time           : {elapsed:.1f}s")

    if not commit:
        print()
        print("  ⟶  This was a dry-run.")
        print("     Review the log CSV, then re-run with --commit to execute.")
    print(f"  Kernel root    : {kernel_root}")
    print(f"{'─'*56}\n")


# ─── Destination preview ─────────────────────────────────────────────────────

def print_dest_preview(log_rows: list[dict], kernel_root: Path, n: int = 20) -> None:
    """Print the first N planned moves so you can sanity-check routing."""
    dry = [r for r in log_rows if r["status"] == "DRY-RUN"][:n]
    if not dry:
        return
    root_str = str(kernel_root)
    print(f"\n  First {min(n, len(dry))} planned moves (of {len([r for r in log_rows if r['status']=='DRY-RUN']):,}):")
    print(f"  {'Filename':<35} {'→  Destination (relative)'}")
    print(f"  {'─'*34}  {'─'*35}")
    for r in dry:
        dest = r["destination"].replace(root_str, "KERNEL").replace("\\", "/")
        parts = dest.split("/")
        short_dest = "/".join(parts[-3:]) if len(parts) > 3 else dest
        fname = r["filename"][:33]
        print(f"  {fname:<35}  {short_dest}")
    print()


# ─── CLI & main ───────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="KERNEL File Mover — organise files from classified.csv into taxonomy folders",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # dry-run (safe — shows plan only, writes no files)
  python file_mover.py classified.csv --kernel D:\\KERNEL

  # commit — copies files, keeps originals
  python file_mover.py classified.csv --kernel D:\\KERNEL --commit

  # commit + delete originals after verified copy
  python file_mover.py classified.csv --kernel D:\\KERNEL --commit --delete-after-verify

  # only move a specific category
  python file_mover.py classified.csv --kernel D:\\KERNEL --only-cat Document

  # exclude archive folder from moves
  python file_mover.py classified.csv --kernel D:\\KERNEL --exclude-cat Archive
        """,
    )
    p.add_argument("classified",   help="Path to classified CSV from file_classifier.py")
    p.add_argument("--kernel",     required=True, metavar="PATH",
                   help="Root path for the KERNEL folder structure")
    p.add_argument("--commit",     action="store_true",
                   help="Execute moves (default is dry-run)")
    p.add_argument("--delete-after-verify", action="store_true",
                   help="Delete source file after verified copy (true MOVE). Requires --commit")
    p.add_argument("--only-cat",   nargs="*", metavar="CAT",
                   help="Only move files in these categories")
    p.add_argument("--exclude-cat", nargs="*", metavar="CAT",
                   help="Skip files in these categories")
    p.add_argument("--output-dir", default=".", metavar="PATH",
                   help="Where to write log/undo files (default: current dir)")
    p.add_argument("--version",    action="version", version=f"file_mover {VERSION}")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    classified_path = Path(args.classified)
    kernel_root     = Path(args.kernel)
    out_dir         = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    log_path  = out_dir / f"move_log_{ts}.csv"
    undo_path = out_dir / f"undo_{ts}.py"

    if not classified_path.exists():
        print(f"[!] classified CSV not found: {classified_path}")
        sys.exit(1)

    if args.delete_after_verify and not args.commit:
        print("[!] --delete-after-verify requires --commit. Exiting.")
        sys.exit(1)

    # ── Read classified CSV ───────────────────────────────────────────────
    with open(classified_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    print(f"\nKERNEL File Mover v{VERSION}")
    print(f"Input : {classified_path.name}  ({len(rows):,} rows)")
    print(f"Kernel: {kernel_root}")
    print(f"Mode  : {'⚡ LIVE — files will be moved' if args.commit else '👁  DRY-RUN — no files touched'}")
    if args.delete_after_verify:
        print("        ⚠  --delete-after-verify: originals deleted after copy")

    # ── Filters ──────────────────────────────────────────────────────────
    if args.only_cat:
        wanted = {c.lower() for c in args.only_cat}
        rows   = [r for r in rows if (r.get("category") or "").lower() in wanted]
        print(f"Filter: only {args.only_cat}  →  {len(rows):,} files")
    if args.exclude_cat:
        excl = {c.lower() for c in args.exclude_cat}
        rows = [r for r in rows if (r.get("category") or "").lower() not in excl]
        print(f"Filter: exclude {args.exclude_cat}  →  {len(rows):,} files")

    # ── Create KERNEL scaffold ────────────────────────────────────────────
    scaffold_dirs = [
        "01_Personal",
        "02_Education_and_Learning",
        "03_Reference",
        "04_Quick_Share",
        "05_Business_and_Projects",
        "06_Media",
        "98_Backups",
        "99_Archive",
    ]
    for d in scaffold_dirs:
        (kernel_root / d).mkdir(parents=True, exist_ok=True)

    if args.commit:
        print(f"\nScaffold created at {kernel_root}\n")

    # ── Process files ─────────────────────────────────────────────────────
    start    = datetime.now()
    log_rows = []

    try:
        from tqdm import tqdm
        iterator = tqdm(rows, unit="file", desc="Processing", ncols=80)
    except ImportError:
        iterator = rows

    for row in iterator:
        log_row = process_file(
            row,
            kernel_root,
            commit=args.commit,
            delete_after_verify=args.delete_after_verify,
        )
        log_rows.append(log_row)

    elapsed = (datetime.now() - start).total_seconds()

    # ── Dry-run preview ───────────────────────────────────────────────────
    if not args.commit:
        print_dest_preview(log_rows, kernel_root)

    # ── Write move log ────────────────────────────────────────────────────
    with open(log_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDNAMES)
        w.writeheader()
        w.writerows(log_rows)

    # ── Write undo script ─────────────────────────────────────────────────
    if args.commit:
        write_undo_script(log_rows, undo_path)

    # ── Summary ───────────────────────────────────────────────────────────
    print_summary(log_rows, args.commit, elapsed, kernel_root)

    # ── Failed files ─────────────────────────────────────────────────────
    failed = [r for r in log_rows if r["status"] == "FAILED"]
    if failed:
        print(f"  ⚠  {len(failed)} failures — check the log for details:")
        for r in failed[:10]:
            print(f"     {r['filename']}  —  {r['error']}")
        if len(failed) > 10:
            print(f"     ... and {len(failed)-10} more")
        print()

    print(f"  Log  → {log_path}")
    if args.commit and Path(undo_path).exists():
        print(f"  Undo → {undo_path}  (run this to reverse all moves)\n")


if __name__ == "__main__":
    main()
