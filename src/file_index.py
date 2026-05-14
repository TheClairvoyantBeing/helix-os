"""
file_index.py
-------------
Builds a SQLite FTS5 full-text search index from classified.csv and
exposes a fast CLI search tool.  Optionally adds semantic (meaning-based)
search via ChromaDB + nomic-embed-text running locally on Ollama.

Two modes in one file:
  build   — ingest classified.csv into kernel.db
  search  — query the index from the terminal

FTS5 lets you search across: filename, summary, tags, category,
subcategory, and extension.  Results are ranked by BM25 relevance.

Semantic layer (optional):
  ChromaDB stores nomic-embed-text embeddings for every document that has
  a summary.  Queries are embedded on the fly and the nearest neighbours
  are merged with the FTS5 results and re-ranked.

Usage:
  pip install chromadb requests tqdm

  # build (or rebuild) the index
  python file_index.py build classified.csv

  # build with semantic layer (needs Ollama + nomic-embed-text)
  python file_index.py build classified.csv --semantic

  # keyword search
  python file_index.py search "transformer attention notes"

  # semantic search only
  python file_index.py search "neural network training" --mode semantic

  # merged keyword + semantic
  python file_index.py search "pdf about llm fine tuning" --mode hybrid

  # filter by category
  python file_index.py search "budget" --cat Document

  # open result in Explorer
  python file_index.py search "campuspe report" --open 1

  # interactive REPL
  python file_index.py repl
"""

import os
import sys
import csv
import json
import sqlite3
import argparse
import logging
import subprocess
import textwrap
from pathlib import Path
from datetime import datetime
from typing import Optional

import requests
from tqdm import tqdm

# ── Optional semantic imports ─────────────────────────────────────────────────
try:
    import chromadb
    from chromadb.config import Settings
    HAS_CHROMA = True
except ImportError:
    HAS_CHROMA = False


VERSION       = "1.0.0"
DB_FILE       = "kernel.db"
CHROMA_DIR    = "kernel_chroma"
EMBED_MODEL   = "nomic-embed-text"
OLLAMA_URL    = "http://localhost:11434/api/embeddings"
EMBED_TIMEOUT = 30
BATCH_SIZE    = 64          # rows per ChromaDB upsert batch
MAX_RESULTS   = 20          # default search result count


# ─── Database setup ───────────────────────────────────────────────────────────

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = NORMAL;
PRAGMA foreign_keys = ON;

-- Main files table (structured data)
CREATE TABLE IF NOT EXISTS files (
    id            INTEGER PRIMARY KEY,
    path          TEXT UNIQUE NOT NULL,
    filename      TEXT,
    extension     TEXT,
    category      TEXT,
    subcategory   TEXT,
    size_bytes    INTEGER,
    size_human    TEXT,
    created       TEXT,
    modified      TEXT,
    md5_hash      TEXT,
    is_duplicate  TEXT,
    duplicate_of  TEXT,
    tags          TEXT,
    summary       TEXT,
    classifier    TEXT,
    indexed_at    TEXT
);

-- FTS5 virtual table — content= mirrors the files table
CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
    filename,
    extension,
    category,
    subcategory,
    tags,
    summary,
    content = 'files',
    content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 1'
);

-- Triggers to keep FTS in sync with files table
CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON files BEGIN
    INSERT INTO files_fts(rowid, filename, extension, category, subcategory, tags, summary)
    VALUES (new.id, new.filename, new.extension, new.category, new.subcategory, new.tags, new.summary);
END;

CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, filename, extension, category, subcategory, tags, summary)
    VALUES ('delete', old.id, old.filename, old.extension, old.category, old.subcategory, old.tags, old.summary);
END;

CREATE TRIGGER IF NOT EXISTS files_au AFTER UPDATE ON files BEGIN
    INSERT INTO files_fts(files_fts, rowid, filename, extension, category, subcategory, tags, summary)
    VALUES ('delete', old.id, old.filename, old.extension, old.category, old.subcategory, old.tags, old.summary);
    INSERT INTO files_fts(rowid, filename, extension, category, subcategory, tags, summary)
    VALUES (new.id, new.filename, new.extension, new.category, new.subcategory, new.tags, new.summary);
END;

-- Stats table (one row, updated on each build)
CREATE TABLE IF NOT EXISTS index_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

STATS_SQL = """
SELECT
    COUNT(*)                                          AS total_files,
    COUNT(DISTINCT category)                          AS categories,
    COUNT(CASE WHEN summary != '' THEN 1 END)         AS has_summary,
    COUNT(CASE WHEN is_duplicate = 'DUPLICATE' THEN 1 END) AS duplicates,
    SUM(size_bytes)                                   AS total_bytes
FROM files;
"""


def open_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


# ─── Ingestion ────────────────────────────────────────────────────────────────

def ingest_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    """
    Load classified.csv into the files table.
    Uses INSERT OR REPLACE so re-runs are safe (idempotent).
    Returns number of rows inserted/updated.
    """
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows   = list(reader)

    now = datetime.now().isoformat(sep=" ", timespec="seconds")

    insert_sql = """
    INSERT OR REPLACE INTO files (
        path, filename, extension, category, subcategory,
        size_bytes, size_human, created, modified,
        md5_hash, is_duplicate, duplicate_of,
        tags, summary, classifier, indexed_at
    ) VALUES (
        :path, :filename, :extension, :category, :subcategory,
        :size_bytes, :size_human, :created, :modified,
        :md5_hash, :is_duplicate, :duplicate_of,
        :tags, :summary, :classifier, :indexed_at
    )
    """

    records = []
    for r in rows:
        try:
            size = int(r.get("size_bytes") or 0)
        except ValueError:
            size = 0

        records.append({
            "path":          r.get("path",          ""),
            "filename":      r.get("filename",      Path(r.get("path", "")).name),
            "extension":     (r.get("extension",    "") or "").lower().strip(),
            "category":      r.get("category",      "Other"),
            "subcategory":   r.get("subcategory",   ""),
            "size_bytes":    size,
            "size_human":    r.get("size_human",    ""),
            "created":       r.get("created",       ""),
            "modified":      r.get("modified",      ""),
            "md5_hash":      r.get("md5_hash",      ""),
            "is_duplicate":  r.get("is_duplicate",  ""),
            "duplicate_of":  r.get("duplicate_of",  ""),
            "tags":          r.get("tags",          ""),
            "summary":       r.get("summary",       ""),
            "classifier":    r.get("classifier",    ""),
            "indexed_at":    now,
        })

    # Batch insert in chunks to show progress on large libraries
    chunk = 500
    with tqdm(total=len(records), unit="file", desc="Indexing", ncols=72) as bar:
        for i in range(0, len(records), chunk):
            conn.executemany(insert_sql, records[i:i+chunk])
            conn.commit()
            bar.update(min(chunk, len(records) - i))

    return len(records)


def save_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO index_meta(key, value) VALUES (?, ?)",
        (key, value),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> Optional[str]:
    row = conn.execute(
        "SELECT value FROM index_meta WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else None


# ─── Semantic layer ───────────────────────────────────────────────────────────

def embed_text(text: str) -> Optional[list[float]]:
    """Call Ollama nomic-embed-text and return the embedding vector."""
    try:
        r = requests.post(
            OLLAMA_URL,
            json={"model": EMBED_MODEL, "prompt": text},
            timeout=EMBED_TIMEOUT,
        )
        r.raise_for_status()
        return r.json().get("embedding")
    except Exception:
        return None


def check_embed_model() -> bool:
    """Verify nomic-embed-text is available in Ollama."""
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=5)
        names = [t["name"].split(":")[0] for t in r.json().get("models", [])]
        if EMBED_MODEL not in names:
            print(f"[!] Model '{EMBED_MODEL}' not found.")
            print(f"    Run: ollama pull {EMBED_MODEL}")
            return False
        return True
    except requests.exceptions.ConnectionError:
        print("[!] Ollama not running — semantic layer disabled.")
        return False


def build_semantic_index(conn: sqlite3.Connection, chroma_dir: Path) -> int:
    """
    Embed every file that has a summary and upsert into ChromaDB.
    Returns number of documents embedded.
    """
    if not HAS_CHROMA:
        print("[!] chromadb not installed. Run: pip install chromadb")
        return 0

    if not check_embed_model():
        return 0

    client     = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_or_create_collection(
        name="kernel_files",
        metadata={"hnsw:space": "cosine"},
    )

    # Fetch rows that have a summary
    rows = conn.execute(
        "SELECT id, path, filename, category, subcategory, tags, summary "
        "FROM files WHERE summary IS NOT NULL AND summary != ''"
    ).fetchall()

    if not rows:
        print("  No summaries found — run file_classifier.py with LLM first.")
        return 0

    embedded = 0
    print(f"  Embedding {len(rows):,} documents with {EMBED_MODEL}...")

    for i in range(0, len(rows), BATCH_SIZE):
        batch = rows[i : i + BATCH_SIZE]

        ids, embeddings, metadatas, documents = [], [], [], []

        for row in batch:
            doc_text = (
                f"{row['filename']} {row['category']} "
                f"{row['subcategory']} {row['tags']} {row['summary']}"
            )
            vec = embed_text(doc_text)
            if vec is None:
                continue

            ids.append(str(row["id"]))
            embeddings.append(vec)
            documents.append(row["summary"])
            metadatas.append({
                "path":        row["path"],
                "filename":    row["filename"],
                "category":    row["category"],
                "subcategory": row["subcategory"],
                "tags":        row["tags"],
            })
            embedded += 1

        if ids:
            collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas,
            )

        print(f"  ... {min(i + BATCH_SIZE, len(rows))}/{len(rows)}", end="\r")

    print(f"  Embedded {embedded:,} documents.              ")
    return embedded


# ─── Search ───────────────────────────────────────────────────────────────────

def fts_search(
    conn: sqlite3.Connection,
    query: str,
    category: Optional[str] = None,
    limit: int = MAX_RESULTS,
) -> list[dict]:
    """
    FTS5 keyword search.  Ranks by BM25, filters by category if given.
    Falls back to LIKE on filename if FTS returns nothing.
    """
    # Sanitise query — FTS5 is sensitive to special chars
    safe_query = query.replace('"', '""').strip()
    if not safe_query:
        return []

    cat_clause = "AND f.category LIKE ?" if category else ""
    cat_params = (f"%{category}%",) if category else ()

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
        bm25(files_fts)           AS score
    FROM files_fts
    JOIN files f ON files_fts.rowid = f.id
    WHERE files_fts MATCH ?
    {cat_clause}
    ORDER BY score
    LIMIT ?
    """

    try:
        params = (f'"{safe_query}"', *cat_params, limit)
        rows   = conn.execute(fts_sql, params).fetchall()
        if rows:
            return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        pass  # fall through to LIKE

    # Fallback: simple LIKE on filename + tags + summary
    like_sql = f"""
    SELECT
        id, path, filename, extension, category, subcategory,
        tags, summary, size_human, modified,
        0.0 AS score
    FROM files
    WHERE (
        filename  LIKE ? OR
        tags      LIKE ? OR
        summary   LIKE ? OR
        category  LIKE ?
    )
    {cat_clause}
    ORDER BY filename
    LIMIT ?
    """
    like_q = f"%{query}%"
    params = (like_q, like_q, like_q, like_q, *cat_params, limit)
    rows   = conn.execute(like_sql, params).fetchall()
    return [dict(r) for r in rows]


def semantic_search(
    query: str,
    chroma_dir: Path,
    limit: int = MAX_RESULTS,
) -> list[dict]:
    """ChromaDB cosine-similarity search."""
    if not HAS_CHROMA:
        return []
    if not chroma_dir.exists():
        print("  [!] Semantic index not built yet. Run: build --semantic")
        return []

    vec = embed_text(query)
    if vec is None:
        print("  [!] Could not embed query — is Ollama running?")
        return []

    client     = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_or_create_collection("kernel_files")

    results = collection.query(
        query_embeddings=[vec],
        n_results=min(limit, collection.count()),
    )

    hits = []
    for i, doc_id in enumerate(results["ids"][0]):
        meta = results["metadatas"][0][i]
        dist = results["distances"][0][i]
        hits.append({
            "id":          doc_id,
            "path":        meta.get("path",        ""),
            "filename":    meta.get("filename",    ""),
            "extension":   Path(meta.get("path","")).suffix,
            "category":    meta.get("category",    ""),
            "subcategory": meta.get("subcategory", ""),
            "tags":        meta.get("tags",        ""),
            "summary":     results["documents"][0][i],
            "size_human":  "",
            "modified":    "",
            "score":       1 - dist,   # convert distance → similarity
            "source":      "semantic",
        })
    return hits


def hybrid_merge(
    fts_hits: list[dict],
    sem_hits: list[dict],
    limit: int = MAX_RESULTS,
) -> list[dict]:
    """
    Merge FTS and semantic results.
    Files appearing in both get a bonus; unique hits from each are included.
    BM25 scores are negative (more negative = better), so we normalise first.
    """
    # Normalise FTS BM25 to [0, 1] (lower bm25 = better match)
    if fts_hits:
        scores   = [abs(h["score"]) for h in fts_hits]
        max_s    = max(scores) or 1
        for h in fts_hits:
            h["norm_score"] = 1 - (abs(h["score"]) / max_s)
            h["source"]     = "fts"

    # Semantic scores are already [0,1]
    for h in sem_hits:
        h["norm_score"] = h.get("score", 0.5)

    seen:   dict[str, dict] = {}
    for h in fts_hits + sem_hits:
        key = h["path"]
        if key in seen:
            # Bonus for appearing in both
            seen[key]["norm_score"] = min(
                1.0, seen[key]["norm_score"] + h["norm_score"] * 0.4
            )
            seen[key]["source"] = "hybrid"
        else:
            seen[key] = h

    merged = sorted(seen.values(), key=lambda x: -x["norm_score"])
    return merged[:limit]


# ─── Display ──────────────────────────────────────────────────────────────────

RESET  = "\033[0m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
CYAN   = "\033[96m"
YELLOW = "\033[93m"
GREEN  = "\033[92m"
RED    = "\033[91m"
BLUE   = "\033[94m"


def _cat_color(cat: str) -> str:
    palette = {
        "Document": CYAN,  "Academic": BLUE,  "Code": GREEN,
        "Data": YELLOW,    "Image": "\033[95m","Video": RED,
        "Audio": "\033[35m","Archive": DIM,   "Executable": DIM,
        "Other": DIM,
    }
    return palette.get(cat, RESET)


def render_results(
    hits:  list[dict],
    query: str,
    mode:  str,
    elapsed_ms: float,
) -> None:
    if not hits:
        print(f"\n  No results for {BOLD}{query!r}{RESET}\n")
        return

    print(f"\n  {BOLD}{len(hits)} result(s){RESET}  "
          f"for {CYAN}{query!r}{RESET}  "
          f"{DIM}({mode}, {elapsed_ms:.0f} ms){RESET}\n")

    for i, h in enumerate(hits, 1):
        fname    = h.get("filename", Path(h["path"]).name)
        cat      = h.get("category",    "")
        subcat   = h.get("subcategory", "")
        summary  = h.get("summary",     "")
        tags     = h.get("tags",        "")
        size     = h.get("size_human",  "")
        modified = h.get("modified",    "")[:10]
        source   = h.get("source",      "fts")
        path     = h.get("path",        "")

        cat_c    = _cat_color(cat)
        src_tag  = f"{DIM}[{source}]{RESET}" if source != "fts" else ""

        # Result line
        print(f"  {BOLD}{i:>2}.{RESET}  {BOLD}{fname}{RESET}  {src_tag}")

        # Category + meta line
        cat_str  = f"{cat_c}{cat}{RESET}"
        sub_str  = f"{DIM}/{subcat}{RESET}" if subcat else ""
        meta     = "  ".join(filter(None, [size, modified]))
        print(f"       {cat_str}{sub_str}   {DIM}{meta}{RESET}")

        # Tags
        if tags:
            tag_list = "  ".join(f"{DIM}#{t.strip()}{RESET}" for t in tags.split(",")[:5])
            print(f"       {tag_list}")

        # Summary (wrapped)
        if summary:
            wrapped = textwrap.fill(summary, width=70,
                                    initial_indent="       ",
                                    subsequent_indent="       ")
            print(f"{YELLOW}{wrapped}{RESET}")

        # Path (shortened for long paths)
        short_path = path if len(path) <= 72 else "..." + path[-69:]
        print(f"       {DIM}{short_path}{RESET}\n")


# ─── Build command ────────────────────────────────────────────────────────────

def cmd_build(args: argparse.Namespace) -> None:
    csv_path   = Path(args.classified)
    db_path    = Path(args.db)
    chroma_dir = Path(args.chroma_dir)
    ts         = datetime.now().isoformat(sep=" ", timespec="seconds")

    if not csv_path.exists():
        print(f"[!] File not found: {csv_path}")
        sys.exit(1)

    print(f"\nKERNEL File Index v{VERSION}  —  BUILD")
    print(f"Input  : {csv_path}")
    print(f"DB     : {db_path}\n")

    conn  = open_db(db_path)
    count = ingest_csv(conn, csv_path)

    # Stats
    stats = conn.execute(STATS_SQL).fetchone()
    total_gb = (stats["total_bytes"] or 0) / 1_073_741_824

    save_meta(conn, "last_build",   ts)
    save_meta(conn, "source_csv",   str(csv_path))
    save_meta(conn, "total_files",  str(stats["total_files"]))

    print(f"\n{'─'*52}")
    print(f"  Index built: {db_path}")
    print(f"  Files       : {stats['total_files']:,}")
    print(f"  Categories  : {stats['categories']:,}")
    print(f"  With summary: {stats['has_summary']:,}")
    print(f"  Duplicates  : {stats['duplicates']:,}")
    print(f"  Total size  : {total_gb:.2f} GB")
    print(f"{'─'*52}\n")

    # Semantic layer
    if args.semantic:
        if not HAS_CHROMA:
            print("[!] chromadb not installed. Run: pip install chromadb")
        else:
            print("Building semantic index...")
            n = build_semantic_index(conn, chroma_dir)
            save_meta(conn, "semantic_docs", str(n))
            print(f"  Semantic index: {chroma_dir}  ({n:,} documents)\n")

    conn.close()
    print(f"  Run searches with: python file_index.py search \"your query\"\n")


# ─── Search command ───────────────────────────────────────────────────────────

def cmd_search(args: argparse.Namespace) -> None:
    db_path    = Path(args.db)
    chroma_dir = Path(args.chroma_dir)
    query      = " ".join(args.query)
    mode       = args.mode
    limit      = args.limit

    if not db_path.exists():
        print(f"[!] Index not found: {db_path}")
        print(f"    Build it first: python file_index.py build classified.csv")
        sys.exit(1)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    t0 = datetime.now()

    if mode == "fts":
        hits = fts_search(conn, query, category=args.cat, limit=limit)
        for h in hits:
            h["source"] = "fts"

    elif mode == "semantic":
        hits = semantic_search(query, chroma_dir, limit=limit)
        if args.cat:
            hits = [h for h in hits
                    if args.cat.lower() in (h.get("category") or "").lower()]

    else:  # hybrid
        fts_hits = fts_search(conn, query, category=args.cat, limit=limit)
        sem_hits = semantic_search(query, chroma_dir, limit=limit)
        hits     = hybrid_merge(fts_hits, sem_hits, limit=limit)

    elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
    conn.close()

    render_results(hits, query, mode, elapsed_ms)

    # --open N  →  open the Nth result in Windows Explorer
    if args.open and hits:
        idx = min(args.open - 1, len(hits) - 1)
        target = Path(hits[idx]["path"])
        if target.exists():
            print(f"  Opening: {target}")
            subprocess.Popen(
                ["explorer", "/select,", str(target)],
                shell=True,
            )
        else:
            print(f"  [!] File not found at recorded path: {target}")


# ─── Stats command ────────────────────────────────────────────────────────────

def cmd_stats(args: argparse.Namespace) -> None:
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"[!] No index found at {db_path}")
        return

    conn  = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    stats = conn.execute(STATS_SQL).fetchone()
    total_gb = (stats["total_bytes"] or 0) / 1_073_741_824
    built    = get_meta(conn, "last_build") or "unknown"
    source   = get_meta(conn, "source_csv") or "unknown"
    sem_docs = get_meta(conn, "semantic_docs") or "0"

    cats = conn.execute("""
        SELECT category, COUNT(*) AS cnt,
               SUM(size_bytes) AS bytes
        FROM files
        GROUP BY category
        ORDER BY cnt DESC
    """).fetchall()

    print(f"\n{'─'*52}")
    print(f"  KERNEL INDEX STATS")
    print(f"{'─'*52}")
    print(f"  DB path       : {db_path}")
    print(f"  Last built    : {built}")
    print(f"  Source CSV    : {Path(source).name}")
    print(f"  Total files   : {stats['total_files']:,}")
    print(f"  Total size    : {total_gb:.2f} GB")
    print(f"  With summary  : {stats['has_summary']:,}")
    print(f"  Duplicates    : {stats['duplicates']:,}")
    print(f"  Semantic docs : {sem_docs}")
    print()
    print(f"  {'Category':<22} {'Files':>7}   {'Size':>10}")
    print(f"  {'─'*22}  {'─'*7}   {'─'*10}")
    for row in cats:
        size_gb = (row["bytes"] or 0) / 1_073_741_824
        bar     = "▪" * min(20, int(row["cnt"] / max(1, stats["total_files"] / 20)))
        print(f"  {row['category']:<22} {row['cnt']:>7,}   {size_gb:>7.2f} GB  {bar}")
    print(f"{'─'*52}\n")
    conn.close()


# ─── REPL command ─────────────────────────────────────────────────────────────

def cmd_repl(args: argparse.Namespace) -> None:
    """Interactive search REPL — type queries, press Enter."""
    db_path    = Path(args.db)
    chroma_dir = Path(args.chroma_dir)

    if not db_path.exists():
        print(f"[!] No index at {db_path}. Build first.")
        sys.exit(1)

    print(f"\n{BOLD}KERNEL Search{RESET}  {DIM}(type a query, or :q to quit, :stats for index info){RESET}\n")
    print(f"  Commands:  :q quit   :fts   force keyword   :sem force semantic")
    print(f"             :cat <Category>  filter   :open <n>  open nth result\n")

    mode = "fts"
    cat  = None

    while True:
        try:
            raw = input(f"{CYAN}kernel>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break

        if not raw:
            continue
        if raw in (":q", ":quit", "exit", "quit"):
            print("Bye.")
            break
        if raw == ":stats":
            cmd_stats(args)
            continue
        if raw == ":fts":
            mode = "fts";   print("  Mode → keyword (FTS5)"); continue
        if raw == ":sem":
            mode = "semantic"; print("  Mode → semantic");  continue
        if raw == ":hybrid":
            mode = "hybrid";   print("  Mode → hybrid");    continue
        if raw.startswith(":cat "):
            cat = raw[5:].strip() or None
            print(f"  Category filter → {cat or 'cleared'}"); continue
        if raw == ":cat":
            cat = None; print("  Category filter cleared"); continue

        # --open inline  e.g.  :open 2
        open_idx = None
        if raw.startswith(":open "):
            try: open_idx = int(raw.split()[1])
            except (ValueError, IndexError): pass
            continue

        # Run search
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        t0 = datetime.now()

        if mode == "fts":
            hits = fts_search(conn, raw, category=cat)
            for h in hits: h["source"] = "fts"
        elif mode == "semantic":
            hits = semantic_search(raw, chroma_dir)
        else:
            fts_hits = fts_search(conn, raw, category=cat)
            sem_hits = semantic_search(raw, chroma_dir)
            hits     = hybrid_merge(fts_hits, sem_hits)

        elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
        conn.close()
        render_results(hits, raw, mode, elapsed_ms)

        if open_idx and hits:
            idx    = min(open_idx - 1, len(hits) - 1)
            target = Path(hits[idx]["path"])
            if target.exists():
                subprocess.Popen(["explorer", "/select,", str(target)], shell=True)


# ─── CLI ──────────────────────────────────────────────────────────────────────

def make_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="file_index",
        description="KERNEL File Index — build and search your file inventory",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--db",         default=DB_FILE,    metavar="PATH", help=f"SQLite DB path (default: {DB_FILE})")
    p.add_argument("--chroma-dir", default=CHROMA_DIR, metavar="PATH", help=f"ChromaDB directory (default: {CHROMA_DIR})")
    p.add_argument("--version",    action="version",   version=f"file_index {VERSION}")

    sub = p.add_subparsers(dest="command", required=True)

    # build
    bp = sub.add_parser("build", help="Ingest classified.csv into the index")
    bp.add_argument("classified", help="Path to classified CSV")
    bp.add_argument("--semantic", action="store_true",
                    help="Also build ChromaDB semantic index (needs Ollama + nomic-embed-text)")

    # search
    sp = sub.add_parser("search", help="Search the index")
    sp.add_argument("query",  nargs="+", help="Search terms")
    sp.add_argument("--mode", choices=["fts", "semantic", "hybrid"], default="fts",
                    help="Search mode (default: fts)")
    sp.add_argument("--cat",  metavar="CATEGORY", help="Filter by category")
    sp.add_argument("--limit",type=int, default=MAX_RESULTS)
    sp.add_argument("--open", type=int, metavar="N",
                    help="Open the Nth result in Windows Explorer")

    # stats
    sub.add_parser("stats", help="Show index statistics")

    # repl
    sub.add_parser("repl", help="Interactive search REPL")

    return p


def main() -> None:
    parser = make_parser()
    args   = parser.parse_args()

    dispatch = {
        "build":  cmd_build,
        "search": cmd_search,
        "stats":  cmd_stats,
        "repl":   cmd_repl,
    }
    dispatch[args.command](args)


if __name__ == "__main__":
    main()
