"""
search.py  —  KERNEL File Search
---------------------------------
A fast, standalone CLI for querying the kernel.db SQLite FTS5 index built
by file_index.py.  Zero dependencies beyond the Python standard library.

Features
  • FTS5 full-text search across filename, summary, tags, category
  • Instant LIKE fallback if the FTS query contains special characters
  • --cat / --ext / --after / --before filters applied in SQL (fast)
  • Colour-coded, compact result cards in the terminal
  • --json flag for piping into other tools
  • --open N  highlights the Nth result in Windows Explorer
  • --copy N  copies the Nth file path to clipboard (Windows)
  • --stats   shows index health at a glance
  • Alias it as `kfind` in PowerShell (instructions at bottom of file)

Usage
  python search.py "query terms"
  python search.py "pytorch weights" --cat Data --limit 5
  python search.py "report" --ext pdf docx --after 2025-01-01
  python search.py "campuspe internship" --open 1
  python search.py --stats
  python search.py                         # interactive REPL if no query given
"""

import os
import re
import sys
import json
import sqlite3
import argparse
import textwrap
import subprocess
from pathlib import Path
from datetime import datetime


# ─── Config ───────────────────────────────────────────────────────────────────

DEFAULT_DB   = Path(__file__).parent / "kernel.db"
DEFAULT_LIMIT = 15
VERSION       = "1.0.0"

# ─── Terminal colours (auto-disabled when output is piped) ────────────────────

_USE_COLOUR = sys.stdout.isatty()

def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _USE_COLOUR else text

def bold(t):   return _c("1",  t)
def dim(t):    return _c("2",  t)
def cyan(t):   return _c("96", t)
def yellow(t): return _c("93", t)
def green(t):  return _c("92", t)
def blue(t):   return _c("94", t)
def red(t):    return _c("91", t)
def magenta(t):return _c("95", t)
def gray(t):   return _c("37", t)

CAT_COLOUR = {
    "Document":   cyan,   "Academic":   blue,   "Code":     green,
    "Data":       yellow, "Image":      magenta,"Video":    red,
    "Audio":      magenta,"Archive":    dim,    "Executable": dim,
    "Font":       dim,    "Other":      dim,
}

def cat_fmt(cat: str) -> str:
    fn = CAT_COLOUR.get(cat, gray)
    return fn(cat)


# ─── Database helpers ─────────────────────────────────────────────────────────

def open_db(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        _die(
            f"Index not found: {db_path}\n"
            f"  Build it first:  python file_index.py build classified.csv"
        )
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _die(msg: str) -> None:
    print(f"\n  {red('Error:')} {msg}\n", file=sys.stderr)
    sys.exit(1)


# ─── Query builder ────────────────────────────────────────────────────────────

def build_query(
    query:      str,
    category:   str | None,
    extensions: list[str] | None,
    after:      str | None,
    before:     str | None,
    limit:      int,
) -> tuple[str, tuple, str, tuple]:
    """
    Returns (fts_sql, fts_params, like_sql, like_params).
    The caller tries FTS first; falls back to LIKE on OperationalError.
    """
    # Shared WHERE additions for filters
    filter_clauses = []
    filter_params  = []

    if category:
        filter_clauses.append("f.category LIKE ?")
        filter_params.append(f"%{category}%")

    if extensions:
        placeholders = ",".join("?" for _ in extensions)
        filter_clauses.append(f"f.extension IN ({placeholders})")
        filter_params.extend(
            ("." + e.lstrip(".").lower()) for e in extensions
        )

    if after:
        filter_clauses.append("f.modified >= ?")
        filter_params.append(after)

    if before:
        filter_clauses.append("f.modified <= ?")
        filter_params.append(before + " 23:59:59")

    where_extra = (" AND " + " AND ".join(filter_clauses)) if filter_clauses else ""

    # ── FTS5 query ────────────────────────────────────────────────────────
    # Wrap in quotes for phrase matching; strip chars FTS5 chokes on
    safe = re.sub(r'["\(\)\*\:\^]', " ", query).strip()
    fts_match = f'"{safe}"'

    fts_sql = f"""
        SELECT
            f.id,
            f.path,
            f.filename,
            f.extension,
            f.category,
            f.subcategory,
            f.tags,
            f.summary,
            f.size_human,
            f.modified,
            bm25(files_fts)  AS score
        FROM files_fts
        JOIN files f ON files_fts.rowid = f.id
        WHERE files_fts MATCH ?
        {where_extra}
        ORDER BY score          -- lower BM25 = better match
        LIMIT ?
    """
    fts_params = (fts_match, *filter_params, limit)

    # ── LIKE fallback ─────────────────────────────────────────────────────
    like_q = f"%{query}%"
    like_sql = f"""
        SELECT
            id, path, filename, extension, category, subcategory,
            tags, summary, size_human, modified,
            0.0 AS score
        FROM files
        WHERE (
            filename  LIKE ? OR
            summary   LIKE ? OR
            tags      LIKE ? OR
            category  LIKE ? OR
            subcategory LIKE ?
        )
        {where_extra.replace('f.', '')}
        ORDER BY filename
        LIMIT ?
    """
    like_params = (like_q, like_q, like_q, like_q, like_q, *filter_params, limit)

    return fts_sql, fts_params, like_sql, like_params


# ─── Search runner ────────────────────────────────────────────────────────────

def run_search(
    conn:       sqlite3.Connection,
    query:      str,
    category:   str | None = None,
    extensions: list[str] | None = None,
    after:      str | None = None,
    before:     str | None = None,
    limit:      int = DEFAULT_LIMIT,
) -> tuple[list[dict], str]:
    """
    Returns (hits, method) where method is 'fts' or 'like'.
    """
    if not query.strip():
        return [], "none"

    fts_sql, fts_p, like_sql, like_p = build_query(
        query, category, extensions, after, before, limit
    )

    # Try FTS5 first
    try:
        rows = conn.execute(fts_sql, fts_p).fetchall()
        if rows:
            return [dict(r) for r in rows], "fts"
    except sqlite3.OperationalError:
        pass

    # LIKE fallback
    rows = conn.execute(like_sql, like_p).fetchall()
    return [dict(r) for r in rows], "like"


# ─── Result renderers ─────────────────────────────────────────────────────────

def render_cards(
    hits:       list[dict],
    query:      str,
    method:     str,
    elapsed_ms: float,
) -> None:
    """Rich terminal card layout."""

    header = (
        f"\n  {bold(str(len(hits)))} result{'s' if len(hits) != 1 else ''}"
        f"  for {cyan(repr(query))}"
        f"  {dim(f'({method}, {elapsed_ms:.0f} ms)')}\n"
    )
    print(header)

    for i, h in enumerate(hits, 1):
        fname    = h.get("filename") or Path(h["path"]).name
        cat      = h.get("category",    "") or "Other"
        subcat   = h.get("subcategory", "") or ""
        summary  = (h.get("summary")    or "").strip()
        tags_raw = (h.get("tags")       or "").strip()
        size     = h.get("size_human",  "") or ""
        modified = (h.get("modified",   "") or "")[:10]
        path     = h.get("path",        "")

        # ── Row 1: index + filename ───────────────────────────────────────
        print(f"  {bold(cyan(f'{i:>2}.'))}"
              f"  {bold(fname)}")

        # ── Row 2: category / subcategory + meta ──────────────────────────
        cat_str  = cat_fmt(cat)
        sub_str  = dim(f" / {subcat}") if subcat else ""
        meta     = dim("  ".join(filter(None, [size, modified])))
        print(f"       {cat_str}{sub_str}   {meta}")

        # ── Row 3: tags ───────────────────────────────────────────────────
        if tags_raw:
            tags = [t.strip() for t in tags_raw.split(",") if t.strip()][:6]
            tag_line = "  ".join(dim(f"#{t}") for t in tags)
            print(f"       {tag_line}")

        # ── Row 4: summary ────────────────────────────────────────────────
        if summary:
            wrapped = textwrap.fill(
                summary, width=68,
                initial_indent="       ",
                subsequent_indent="       ",
            )
            print(yellow(wrapped))

        # ── Row 5: path ───────────────────────────────────────────────────
        short = path if len(path) <= 70 else "…" + path[-68:]
        print(f"       {dim(short)}\n")


def render_compact(hits: list[dict], query: str, elapsed_ms: float) -> None:
    """One-line-per-result for narrow terminals."""
    print(f"\n  {len(hits)} hit(s) for {repr(query)}  ({elapsed_ms:.0f} ms)\n")
    for i, h in enumerate(hits, 1):
        fname = h.get("filename") or Path(h["path"]).name
        cat   = (h.get("category") or "")[:12]
        smry  = (h.get("summary")  or "")[:55]
        print(f"  {i:>2}.  {fname:<35}  {cat:<12}  {smry}")
    print()


def render_json(hits: list[dict]) -> None:
    out = []
    for h in hits:
        out.append({
            "path":        h.get("path",        ""),
            "filename":    h.get("filename",     ""),
            "category":    h.get("category",     ""),
            "subcategory": h.get("subcategory",  ""),
            "tags":        h.get("tags",         ""),
            "summary":     h.get("summary",      ""),
            "size":        h.get("size_human",   ""),
            "modified":    h.get("modified",     ""),
        })
    print(json.dumps(out, indent=2, ensure_ascii=False))


# ─── Stats ────────────────────────────────────────────────────────────────────

def show_stats(conn: sqlite3.Connection, db_path: Path) -> None:
    totals = conn.execute("""
        SELECT
            COUNT(*)                                           AS files,
            COUNT(DISTINCT category)                           AS cats,
            COUNT(CASE WHEN summary != '' THEN 1 END)          AS with_summary,
            COUNT(CASE WHEN is_duplicate = 'DUPLICATE' THEN 1 END) AS dups,
            SUM(size_bytes)                                    AS total_bytes
        FROM files
    """).fetchone()

    last_build = conn.execute(
        "SELECT value FROM index_meta WHERE key = 'last_build'"
    ).fetchone()
    built = last_build["value"] if last_build else "unknown"

    gb = (totals["total_bytes"] or 0) / 1_073_741_824

    cats = conn.execute("""
        SELECT category, COUNT(*) AS n
        FROM files
        GROUP BY category
        ORDER BY n DESC
        LIMIT 12
    """).fetchall()

    print(f"\n  {bold('KERNEL index')}  {dim(str(db_path))}")
    print(f"  {dim('─' * 48)}")
    print(f"  Last built    {built}")
    print(f"  Files         {totals['files']:,}")
    print(f"  Total size    {gb:.2f} GB")
    print(f"  With summary  {totals['with_summary']:,}")
    print(f"  Duplicates    {totals['dups']:,}")
    print(f"  {dim('─' * 48)}")
    for row in cats:
        bar = "▪" * min(24, int(row["n"] / max(1, totals["files"] / 24)))
        print(f"  {cat_fmt(row['category']):<28}  "
              f"{row['n']:>5,}  {dim(bar)}")
    print()


# ─── OS actions ───────────────────────────────────────────────────────────────

def open_in_explorer(path_str: str) -> None:
    p = Path(path_str)
    if not p.exists():
        print(f"  {red('Not found:')} {path_str}")
        return
    subprocess.Popen(["explorer", "/select,", str(p)], shell=True)
    print(f"  {green('Opened:')} {p.name}")


def copy_to_clipboard(path_str: str) -> None:
    try:
        subprocess.run(
            ["clip"],
            input=path_str.encode("utf-16-le"),
            check=True,
            shell=True,
        )
        print(f"  {green('Copied to clipboard:')} {path_str}")
    except Exception as e:
        print(f"  {red('Clipboard error:')} {e}")


# ─── REPL ─────────────────────────────────────────────────────────────────────

REPL_HELP = """
  Commands
  ────────────────────────────────────────────────
  <query>              search (FTS5 + LIKE fallback)
  :cat <Category>      filter by category
  :ext <ext> [ext…]    filter by extension(s)
  :after YYYY-MM-DD    only files modified after
  :before YYYY-MM-DD   only files modified before
  :clear               clear all active filters
  :open <n>            open nth result in Explorer
  :copy <n>            copy nth result path to clipboard
  :compact             toggle compact / card view
  :json                toggle JSON output
  :limit <n>           change result count
  :stats               show index health
  :help                show this help
  :q  /  exit          quit
"""

def repl(conn: sqlite3.Connection) -> None:
    print(f"\n  {bold(cyan('KERNEL Search'))}  "
          f"{dim('v' + VERSION + '  —  type :help for commands')}\n")

    last_hits: list[dict] = []
    filters = dict(category=None, extensions=None, after=None, before=None)
    limit   = DEFAULT_LIMIT
    compact = False
    as_json = False

    while True:
        # Build prompt prefix showing active filters
        active = [f"cat:{filters['category']}"] if filters["category"] else []
        if filters["extensions"]:
            active.append("ext:" + ",".join(filters["extensions"]))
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

        # ── Commands ──────────────────────────────────────────────────────
        if raw in (":q", ":quit", "exit", "quit"):
            print(f"\n  {dim('Bye.')}\n"); break

        if raw == ":help":
            print(REPL_HELP); continue

        if raw == ":stats":
            show_stats(conn, Path(conn.execute("PRAGMA database_list").fetchone()[2]))
            continue

        if raw == ":clear":
            filters = dict(category=None, extensions=None, after=None, before=None)
            print(dim("  Filters cleared.")); continue

        if raw == ":compact":
            compact = not compact
            print(dim(f"  View → {'compact' if compact else 'cards'}")); continue

        if raw == ":json":
            as_json = not as_json
            print(dim(f"  Output → {'JSON' if as_json else 'cards'}")); continue

        if raw.startswith(":limit "):
            try:
                limit = int(raw.split()[1])
                print(dim(f"  Limit → {limit}"))
            except ValueError:
                print(red("  Usage: :limit <number>"))
            continue

        if raw.startswith(":cat "):
            filters["category"] = raw[5:].strip() or None
            print(dim(f"  Category → {filters['category']}")); continue

        if raw.startswith(":ext "):
            filters["extensions"] = raw[5:].split() or None
            print(dim(f"  Extensions → {filters['extensions']}")); continue

        if raw.startswith(":after "):
            filters["after"] = raw[7:].strip(); continue

        if raw.startswith(":before "):
            filters["before"] = raw[8:].strip(); continue

        if raw.startswith(":open "):
            try:
                idx = int(raw.split()[1]) - 1
                open_in_explorer(last_hits[idx]["path"])
            except (ValueError, IndexError):
                print(red("  Usage: :open <n>"))
            continue

        if raw.startswith(":copy "):
            try:
                idx = int(raw.split()[1]) - 1
                copy_to_clipboard(last_hits[idx]["path"])
            except (ValueError, IndexError):
                print(red("  Usage: :copy <n>"))
            continue

        # ── Run search ────────────────────────────────────────────────────
        t0   = datetime.now()
        hits, method = run_search(conn, raw, limit=limit, **filters)
        ms   = (datetime.now() - t0).total_seconds() * 1000

        last_hits = hits

        if as_json:
            render_json(hits)
        elif compact:
            render_compact(hits, raw, ms)
        else:
            if not hits:
                print(f"\n  {dim('No results for')} {repr(raw)}\n")
            else:
                render_cards(hits, raw, method, ms)


# ─── Argument parser ──────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="search",
        description="KERNEL — search your file index",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""
        Examples:
          python search.py "transformer attention"
          python search.py "campuspe report" --cat Document --limit 5
          python search.py "dataset" --ext csv xlsx --after 2025-01-01
          python search.py "llm weights" --open 1
          python search.py "notes" --json | python -m json.tool
          python search.py --stats
          python search.py              # launches interactive REPL

        PowerShell alias (add to $PROFILE):
          function kfind { python "$HOME\\KERNEL\\search.py" @args }
          Set-Alias kf kfind
        """),
    )
    p.add_argument("query",   nargs="*",   help="Search terms (omit for interactive REPL)")
    p.add_argument("--db",    default=str(DEFAULT_DB), metavar="PATH", help="Path to kernel.db")
    p.add_argument("--cat",   metavar="CATEGORY",      help="Filter by category")
    p.add_argument("--ext",   nargs="+",  metavar="EXT", help="Filter by extension(s), e.g. pdf docx")
    p.add_argument("--after", metavar="YYYY-MM-DD",    help="Only files modified after this date")
    p.add_argument("--before",metavar="YYYY-MM-DD",    help="Only files modified before this date")
    p.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help=f"Max results (default {DEFAULT_LIMIT})")
    p.add_argument("--open",  type=int, metavar="N",   help="Open Nth result in Explorer")
    p.add_argument("--copy",  type=int, metavar="N",   help="Copy Nth result path to clipboard")
    p.add_argument("--compact",action="store_true",    help="One-line-per-result layout")
    p.add_argument("--json",  action="store_true",     help="Output results as JSON")
    p.add_argument("--stats", action="store_true",     help="Show index statistics")
    p.add_argument("--version",action="version",       version=f"search {VERSION}")
    return p


# ─── Entry point ──────────────────────────────────────────────────────────────

def main() -> None:
    parser = build_parser()
    args   = parser.parse_args()
    conn   = open_db(Path(args.db))

    # Stats shortcut
    if args.stats:
        show_stats(conn, Path(args.db))
        conn.close()
        return

    # No query → REPL
    if not args.query:
        repl(conn)
        conn.close()
        return

    # Direct search
    query = " ".join(args.query)
    t0    = datetime.now()

    hits, method = run_search(
        conn,
        query,
        category   = args.cat,
        extensions = args.ext,
        after      = args.after,
        before     = args.before,
        limit      = args.limit,
    )

    ms = (datetime.now() - t0).total_seconds() * 1000
    conn.close()

    if args.json:
        render_json(hits)
        return

    if args.compact:
        render_compact(hits, query, ms)
    else:
        render_cards(hits, query, method, ms)

    # Post-search OS actions
    if hits:
        if args.open:
            idx = min(args.open - 1, len(hits) - 1)
            open_in_explorer(hits[idx]["path"])
        if args.copy:
            idx = min(args.copy - 1, len(hits) - 1)
            copy_to_clipboard(hits[idx]["path"])

    if not hits:
        print(f"  {dim('Tip: try broader terms, or check')} "
              f"{cyan('python search.py --stats')}\n")


if __name__ == "__main__":
    main()
