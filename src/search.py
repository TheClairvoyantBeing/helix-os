"""
search.py - KERNEL Phase 5: CLI Search Interface
================================================

Fast, standalone CLI for querying the kernel.db SQLite FTS5 index
built by file_index.py.

Features:
  • FTS5 full-text search with BM25 ranking
  • LIKE fallback for special characters
  • Category, extension, date range filters
  • Color-coded, formatted result cards
  • JSON output for scripting
  • Open results in Windows Explorer
  • Copy file paths to clipboard
  • Index statistics display
  • Interactive REPL with commands
  • Performance monitoring and logging

Search Modes:
  • Command-line: python search.py "query terms"
  • Batch queries: python search.py "query" --json
  • Statistics: python search.py --stats
  • Interactive: python search.py (launches REPL)

PowerShell Alias:
  Add to $PROFILE:
    function kfind { python "$HOME\\KERNEL\\search.py" @args }
    Set-Alias kf kfind

Usage:
  python search.py "pytorch weights"
  python search.py "report" --cat Document --limit 10
  python search.py "budget" --ext pdf xlsx --after 2025-01-01
  python search.py "training" --open 1
  python search.py "notes" --json
  python search.py --stats
  python search.py

Author: KERNEL Team
Version: 2.0.0
"""

import re
import sys
import json
import sqlite3
import argparse
import subprocess
import textwrap
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List, Tuple, Any

from config import Config
from logger import get_logger, setup_global_logger
from utils import human_size
from performance import time_it, PerformanceMetrics

log = get_logger(__name__)

VERSION = "2.0.0"
DEFAULT_DB = "kernel.db"
DEFAULT_LIMIT = 15

# ─── ANSI Color Codes ─────────────────────────────────────────────────────────

_USE_COLOUR = sys.stdout.isatty()

def _colorize(code: str, text: str) -> str:
    """Apply ANSI color code if output is to terminal."""
    return f"\033[{code}m{text}\033[0m" if _USE_COLOUR else text

def bold(text: str) -> str:
    return _colorize("1", text)

def dim(text: str) -> str:
    return _colorize("2", text)

def cyan(text: str) -> str:
    return _colorize("96", text)

def yellow(text: str) -> str:
    return _colorize("93", text)

def green(text: str) -> str:
    return _colorize("92", text)

def blue(text: str) -> str:
    return _colorize("94", text)

def red(text: str) -> str:
    return _colorize("91", text)

def magenta(text: str) -> str:
    return _colorize("95", text)

def gray(text: str) -> str:
    return _colorize("37", text)

# Category color mapping
CATEGORY_COLORS: Dict[str, Any] = {
    "Document": cyan,
    "Academic": blue,
    "Code": green,
    "Data": yellow,
    "Image": magenta,
    "Video": red,
    "Audio": magenta,
    "Archive": dim,
    "Executable": dim,
    "Font": dim,
    "Other": dim,
}

def colorize_category(category: str) -> str:
    """Get colored category string."""
    color_fn = CATEGORY_COLORS.get(category, gray)
    return color_fn(category)

# ─── Database Operations ──────────────────────────────────────────────────────

def open_db(db_path: Path) -> sqlite3.Connection:
    """
    Open SQLite database.
    
    Args:
        db_path: Path to kernel.db
    
    Returns:
        SQLite connection object
    
    Raises:
        SystemExit: If database not found
    """
    if not db_path.exists():
        log.error(f"Index not found: {db_path}")
        print(
            f"\n  {red('Error:')} Index not found: {db_path}\n"
            f"  Build it first: python file_index.py build classified.csv\n"
        )
        sys.exit(1)
    
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    log.debug(f"Opened database: {db_path}")
    return conn

# ─── Query Building ───────────────────────────────────────────────────────────

def build_search_query(
    query: str,
    category: Optional[str],
    extensions: Optional[List[str]],
    after: Optional[str],
    before: Optional[str],
    limit: int,
) -> Tuple[str, Tuple, str, Tuple]:
    """
    Build FTS5 and LIKE fallback SQL queries with filters.
    
    Args:
        query: Search query string
        category: Category filter
        extensions: List of file extensions to filter
        after: Date threshold (YYYY-MM-DD)
        before: Date threshold (YYYY-MM-DD)
        limit: Max results to return
    
    Returns:
        Tuple of (fts_sql, fts_params, like_sql, like_params)
    """
    filter_clauses: List[str] = []
    filter_params: List[Any] = []
    
    # Category filter
    if category:
        filter_clauses.append("f.category LIKE ?")
        filter_params.append(f"%{category}%")
    
    # Extension filter
    if extensions:
        placeholders = ",".join("?" for _ in extensions)
        filter_clauses.append(f"f.extension IN ({placeholders})")
        filter_params.extend(
            ("." + ext.lstrip(".").lower()) for ext in extensions
        )
    
    # Date filters
    if after:
        filter_clauses.append("f.modified >= ?")
        filter_params.append(after)
    
    if before:
        filter_clauses.append("f.modified <= ?")
        filter_params.append(before + " 23:59:59")
    
    where_extra = (
        (" AND " + " AND ".join(filter_clauses))
        if filter_clauses
        else ""
    )
    
    # Sanitize query for FTS5
    safe_query = re.sub(r'["\(\)\*\:\^]', " ", query).strip()
    fts_match = f'"{safe_query}"'
    
    fts_sql = f"""
        SELECT
            f.id, f.path, f.filename, f.extension, f.category, f.subcategory,
            f.tags, f.summary, f.size_human, f.modified,
            bm25(files_fts) AS score
        FROM files_fts
        JOIN files f ON files_fts.rowid = f.id
        WHERE files_fts MATCH ?
        {where_extra}
        ORDER BY score
        LIMIT ?
    """
    
    fts_params = (fts_match, *filter_params, limit)
    
    # LIKE fallback
    like_q = f"%{query}%"
    like_sql = f"""
        SELECT
            id, path, filename, extension, category, subcategory,
            tags, summary, size_human, modified,
            0.0 AS score
        FROM files
        WHERE (
            filename LIKE ? OR
            summary LIKE ? OR
            tags LIKE ? OR
            category LIKE ? OR
            subcategory LIKE ?
        )
        {where_extra.replace('f.', '')}
        ORDER BY filename
        LIMIT ?
    """
    
    like_params = (like_q, like_q, like_q, like_q, like_q, *filter_params, limit)
    
    return fts_sql, fts_params, like_sql, like_params

# ─── Search Execution ─────────────────────────────────────────────────────────

@time_it(threshold=1.0)
def run_search(
    conn: sqlite3.Connection,
    query: str,
    category: Optional[str] = None,
    extensions: Optional[List[str]] = None,
    after: Optional[str] = None,
    before: Optional[str] = None,
    limit: int = DEFAULT_LIMIT,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Execute search with FTS5 and LIKE fallback.
    
    Args:
        conn: SQLite connection
        query: Search query
        category: Category filter
        extensions: Extension filter
        after: Date filter (after)
        before: Date filter (before)
        limit: Max results
    
    Returns:
        Tuple of (results list, method used: 'fts' or 'like')
    """
    if not query.strip():
        return [], "none"
    
    fts_sql, fts_params, like_sql, like_params = build_search_query(
        query, category, extensions, after, before, limit
    )
    
    # Try FTS5 first
    try:
        rows = conn.execute(fts_sql, fts_params).fetchall()
        if rows:
            log.debug(f"FTS5 search returned {len(rows)} results")
            return [dict(r) for r in rows], "fts"
    except sqlite3.OperationalError as e:
        log.warning(f"FTS5 query failed: {e}, falling back to LIKE")
    
    # Fallback to LIKE
    try:
        rows = conn.execute(like_sql, like_params).fetchall()
        log.debug(f"LIKE search returned {len(rows)} results")
        return [dict(r) for r in rows], "like"
    except sqlite3.OperationalError as e:
        log.error(f"LIKE query failed: {e}")
        return [], "error"

# ─── Result Rendering ─────────────────────────────────────────────────────────

def render_card_results(
    hits: List[Dict[str, Any]],
    query: str,
    method: str,
    elapsed_ms: float,
) -> None:
    """
    Display results in rich card layout.
    
    Args:
        hits: List of search result records
        query: Original search query
        method: Search method used ('fts', 'like', etc.)
        elapsed_ms: Query execution time in milliseconds
    """
    if not hits:
        print(f"\n  {dim('No results for')} {repr(query)}\n")
        return
    
    header = (
        f"\n  {bold(str(len(hits)))} result{'s' if len(hits) != 1 else ''} "
        f"for {cyan(repr(query))} "
        f"{dim(f'({method}, {elapsed_ms:.0f} ms)')}\n"
    )
    print(header)
    
    for i, h in enumerate(hits, 1):
        fname = h.get("filename") or Path(h["path"]).name
        cat = h.get("category", "") or "Other"
        subcat = h.get("subcategory", "") or ""
        summary = (h.get("summary") or "").strip()
        tags = (h.get("tags") or "").strip()
        size = h.get("size_human", "") or ""
        modified = (h.get("modified", "") or "")[:10]
        path = h.get("path", "")
        
        # Line 1: Index + filename
        print(f"  {bold(cyan(f'{i:>2}.'))}" f"  {bold(fname)}")
        
        # Line 2: Category + metadata
        cat_str = colorize_category(cat)
        sub_str = dim(f" / {subcat}") if subcat else ""
        meta = dim("  ".join(filter(None, [size, modified])))
        print(f"       {cat_str}{sub_str}   {meta}")
        
        # Line 3: Tags
        if tags:
            tag_list = [t.strip() for t in tags.split(",") if t.strip()][:6]
            tag_str = "  ".join(dim(f"#{t}") for t in tag_list)
            print(f"       {tag_str}")
        
        # Line 4: Summary
        if summary:
            wrapped = textwrap.fill(
                summary,
                width=68,
                initial_indent="       ",
                subsequent_indent="       ",
            )
            print(yellow(wrapped))
        
        # Line 5: Path
        short_path = path if len(path) <= 70 else "…" + path[-68:]
        print(f"       {dim(short_path)}\n")


def render_compact_results(
    hits: List[Dict[str, Any]],
    query: str,
    elapsed_ms: float,
) -> None:
    """
    Display results in compact one-line format.
    
    Args:
        hits: List of search result records
        query: Original search query
        elapsed_ms: Query execution time in milliseconds
    """
    print(f"\n  {len(hits)} hit(s) for {repr(query)}  ({elapsed_ms:.0f} ms)\n")
    
    for i, h in enumerate(hits, 1):
        fname = h.get("filename") or Path(h["path"]).name
        cat = (h.get("category") or "")[:12]
        summary = (h.get("summary") or "")[:55]
        print(f"  {i:>2}.  {fname:<35}  {cat:<12}  {summary}")
    
    print()


def render_json_results(hits: List[Dict[str, Any]]) -> None:
    """
    Output results as JSON for scripting.
    
    Args:
        hits: List of search result records
    """
    output: List[Dict[str, Any]] = []
    
    for h in hits:
        output.append({
            "path": h.get("path", ""),
            "filename": h.get("filename", ""),
            "category": h.get("category", ""),
            "subcategory": h.get("subcategory", ""),
            "tags": h.get("tags", ""),
            "summary": h.get("summary", ""),
            "size": h.get("size_human", ""),
            "modified": h.get("modified", ""),
        })
    
    print(json.dumps(output, indent=2, ensure_ascii=False))

# ─── Statistics ────────────────────────────────────────────────────────────────

def show_index_stats(conn: sqlite3.Connection, db_path: Path) -> None:
    """
    Display index statistics and health information.
    
    Args:
        conn: SQLite connection
        db_path: Path to the database file
    """
    stats = conn.execute("""
        SELECT
            COUNT(*) AS files,
            COUNT(DISTINCT category) AS categories,
            COUNT(CASE WHEN summary != '' THEN 1 END) AS with_summary,
            COUNT(CASE WHEN is_duplicate = 'DUPLICATE' THEN 1 END) AS duplicates,
            SUM(size_bytes) AS total_bytes
        FROM files
    """).fetchone()
    
    last_build = conn.execute(
        "SELECT value FROM index_meta WHERE key = 'last_build'"
    ).fetchone()
    built = last_build["value"] if last_build else "unknown"
    
    total_gb = (stats["total_bytes"] or 0) / 1_073_741_824
    
    categories = conn.execute("""
        SELECT category, COUNT(*) AS count
        FROM files
        GROUP BY category
        ORDER BY count DESC
        LIMIT 12
    """).fetchall()
    
    print(f"\n  {bold('KERNEL Index')}  {dim(str(db_path))}")
    print(f"  {dim('─' * 56)}")
    print(f"  Last built    {built}")
    print(f"  Files         {stats['files']:,}")
    print(f"  Total size    {total_gb:.2f} GB")
    print(f"  With summary  {stats['with_summary']:,}")
    print(f"  Duplicates    {stats['duplicates']:,}")
    print(f"  {dim('─' * 56)}")
    
    for row in categories:
        count = row["count"]
        bar = "▪" * min(24, int(count / max(1, stats["files"] / 24)))
        cat_color = colorize_category(row["category"])
        print(f"  {cat_color:<28}  {count:>5,}  {dim(bar)}")
    
    print()

# ─── OS Operations ────────────────────────────────────────────────────────────

def open_in_explorer(path_str: str) -> None:
    """
    Open file location in Windows Explorer.
    
    Args:
        path_str: File path to open
    """
    p = Path(path_str)
    if not p.exists():
        log.warning(f"File not found: {path_str}")
        print(f"  {red('Not found:')} {path_str}")
        return
    
    try:
        subprocess.Popen(["explorer", "/select,", str(p)], shell=True)
        log.info(f"Opened in explorer: {p.name}")
        print(f"  {green('Opened:')} {p.name}")
    except Exception as e:
        log.error(f"Failed to open explorer: {e}")
        print(f"  {red('Error:')} {e}")


def copy_to_clipboard(path_str: str) -> None:
    """
    Copy file path to Windows clipboard.
    
    Args:
        path_str: File path to copy
    """
    try:
        subprocess.run(
            ["clip"],
            input=path_str.encode("utf-16-le"),
            check=True,
            shell=True,
        )
        log.info(f"Copied to clipboard: {path_str}")
        print(f"  {green('Copied to clipboard:')}")
        print(f"  {path_str}")
    except Exception as e:
        log.error(f"Clipboard error: {e}")
        print(f"  {red('Clipboard error:')} {e}")

# ─── Interactive REPL ──────────────────────────────────────────────────────────

REPL_HELP = """
  Interactive Search Commands
  ────────────────────────────────────────────────────────
  <query>              Search (FTS5 + LIKE fallback)
  :cat <Category>      Filter by category
  :ext <ext> [ext…]    Filter by extension(s)
  :after YYYY-MM-DD    Only files modified after
  :before YYYY-MM-DD   Only files modified before
  :clear               Clear all active filters
  :open <N>            Open Nth result in Explorer
  :copy <N>            Copy Nth result path to clipboard
  :compact             Toggle compact / card view
  :json                Toggle JSON output
  :limit <N>           Change result count
  :stats               Show index health
  :help                Show this help
  :q / exit            Quit
"""


def run_repl(conn: sqlite3.Connection) -> None:
    """
    Run interactive search REPL.
    
    Args:
        conn: SQLite connection
    """
    log.info("Launching interactive REPL")
    print(
        f"\n  {bold(cyan('KERNEL Search'))}  "
        f"{dim('v' + VERSION + '  —  type :help for commands')}\n"
    )
    
    last_hits: List[Dict[str, Any]] = []
    filters: Dict[str, Any] = {
        "category": None,
        "extensions": None,
        "after": None,
        "before": None,
    }
    limit = DEFAULT_LIMIT
    compact = False
    as_json = False
    
    while True:
        # Build prompt showing active filters
        active = []
        if filters["category"]:
            active.append(f"cat:{filters['category']}")
        if filters["extensions"]:
            active.append(f"ext:{','.join(filters['extensions'])}")
        if filters["after"]:
            active.append(f">{filters['after']}")
        if filters["before"]:
            active.append(f"<{filters['before']}")
        
        prefix = dim(f"[{' '.join(active)}] ") if active else ""
        
        try:
            raw = input(f"{cyan('›')} {prefix}").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n  {dim('Bye.')}\n")
            break
        
        if not raw:
            continue
        
        # Commands
        if raw in (":q", ":quit", "exit", "quit"):
            print(f"\n  {dim('Bye.')}\n")
            break
        
        if raw == ":help":
            print(REPL_HELP)
            continue
        
        if raw == ":stats":
            show_index_stats(conn, Path(conn.execute("PRAGMA database_list").fetchone()[2]))
            continue
        
        if raw == ":clear":
            filters = {
                "category": None,
                "extensions": None,
                "after": None,
                "before": None,
            }
            print(dim("  Filters cleared."))
            continue
        
        if raw == ":compact":
            compact = not compact
            print(dim(f"  View → {'compact' if compact else 'cards'}"))
            continue
        
        if raw == ":json":
            as_json = not as_json
            print(dim(f"  Output → {'JSON' if as_json else 'cards'}"))
            continue
        
        if raw.startswith(":limit "):
            try:
                limit = int(raw.split()[1])
                print(dim(f"  Limit → {limit}"))
            except (ValueError, IndexError):
                print(red("  Usage: :limit <number>"))
            continue
        
        if raw.startswith(":cat "):
            filters["category"] = raw[5:].strip() or None
            print(dim(f"  Category → {filters['category']}"))
            continue
        
        if raw.startswith(":ext "):
            filters["extensions"] = raw[5:].split() or None
            print(dim(f"  Extensions → {filters['extensions']}"))
            continue
        
        if raw.startswith(":after "):
            filters["after"] = raw[7:].strip()
            print(dim(f"  After → {filters['after']}"))
            continue
        
        if raw.startswith(":before "):
            filters["before"] = raw[8:].strip()
            print(dim(f"  Before → {filters['before']}"))
            continue
        
        if raw.startswith(":open "):
            try:
                idx = int(raw.split()[1]) - 1
                if 0 <= idx < len(last_hits):
                    open_in_explorer(last_hits[idx]["path"])
                else:
                    print(red("  Invalid result index"))
            except (ValueError, IndexError):
                print(red("  Usage: :open <N>"))
            continue
        
        if raw.startswith(":copy "):
            try:
                idx = int(raw.split()[1]) - 1
                if 0 <= idx < len(last_hits):
                    copy_to_clipboard(last_hits[idx]["path"])
                else:
                    print(red("  Invalid result index"))
            except (ValueError, IndexError):
                print(red("  Usage: :copy <N>"))
            continue
        
        # Run search
        t0 = datetime.now()
        hits, method = run_search(conn, raw, limit=limit, **filters)
        elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
        
        last_hits = hits
        
        if as_json:
            render_json_results(hits)
        elif compact:
            render_compact_results(hits, raw, elapsed_ms)
        else:
            render_card_results(hits, raw, method, elapsed_ms)

# ─── CLI ──────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    """Build argument parser."""
    parser = argparse.ArgumentParser(
        prog="search.py",
        description="KERNEL Phase 5: CLI search interface for file index",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python search.py \"transformer attention\"\n"
            "  python search.py \"campuspe report\" --cat Document --limit 5\n"
            "  python search.py \"dataset\" --ext csv xlsx --after 2025-01-01\n"
            "  python search.py \"weights\" --open 1\n"
            "  python search.py \"notes\" --json | python -m json.tool\n"
            "  python search.py --stats\n"
            "  python search.py  # launches interactive REPL\n"
            "\n"
            "PowerShell Alias (add to $PROFILE):\n"
            "  function kfind { python \"$HOME\\\\KERNEL\\\\search.py\" @args }\n"
            "  Set-Alias kf kfind\n"
        ),
    )
    
    parser.add_argument(
        "query",
        nargs="*",
        help="Search terms (omit for interactive REPL)",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB,
        metavar="PATH",
        help=f"Path to kernel.db (default: {DEFAULT_DB})",
    )
    parser.add_argument(
        "--cat",
        metavar="CATEGORY",
        help="Filter by category",
    )
    parser.add_argument(
        "--ext",
        nargs="+",
        metavar="EXT",
        help="Filter by extension(s) (e.g., pdf docx)",
    )
    parser.add_argument(
        "--after",
        metavar="YYYY-MM-DD",
        help="Only files modified after this date",
    )
    parser.add_argument(
        "--before",
        metavar="YYYY-MM-DD",
        help="Only files modified before this date",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Max results (default: {DEFAULT_LIMIT})",
    )
    parser.add_argument(
        "--open",
        type=int,
        metavar="N",
        help="Open Nth result in Windows Explorer",
    )
    parser.add_argument(
        "--copy",
        type=int,
        metavar="N",
        help="Copy Nth result path to clipboard",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="One-line-per-result layout",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="Show index statistics",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Log level (default: INFO)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"search {VERSION}",
    )
    
    return parser


def main() -> int:
    """
    Main entry point.
    
    Returns:
        Exit code (0 for success, 1 for errors)
    """
    parser = build_parser()
    args = parser.parse_args()
    
    # Setup logging
    setup_global_logger(level=args.log_level, format_type="text")
    
    log.info(f"KERNEL Search v{VERSION}")
    log.debug(f"Database: {args.db}")
    
    conn = open_db(Path(args.db))
    
    # Stats mode
    if args.stats:
        log.info("Showing index statistics")
        show_index_stats(conn, Path(args.db))
        conn.close()
        return 0
    
    # No query → REPL mode
    if not args.query:
        run_repl(conn)
        conn.close()
        return 0
    
    # Direct search mode
    query = " ".join(args.query)
    log.info(f"Executing search: {query}")
    
    t0 = datetime.now()
    
    hits, method = run_search(
        conn,
        query,
        category=args.cat,
        extensions=args.ext,
        after=args.after,
        before=args.before,
        limit=args.limit,
    )
    
    elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
    conn.close()
    
    # Render results
    if args.json:
        render_json_results(hits)
    elif args.compact:
        render_compact_results(hits, query, elapsed_ms)
    else:
        render_card_results(hits, query, method, elapsed_ms)
    
    # Post-search actions
    if hits:
        if args.open:
            idx = min(args.open - 1, len(hits) - 1)
            open_in_explorer(hits[idx]["path"])
        
        if args.copy:
            idx = min(args.copy - 1, len(hits) - 1)
            copy_to_clipboard(hits[idx]["path"])
    else:
        print(
            f"  {dim('Tip: try broader terms, or check')} "
            f"{cyan('python search.py --stats')}\n"
        )
    
    # Performance metrics
    metrics = PerformanceMetrics.get_instance()
    if metrics.timings:
        log.debug(f"Performance:\n{metrics.report()}")
    
    log.info("Search completed")
    return 0


if __name__ == "__main__":
    exit(main())
