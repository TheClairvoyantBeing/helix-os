"""
file_index.py - KERNEL Phase 4: Full-Text and Semantic Search Indexing
========================================================================

Builds a SQLite FTS5 full-text search index from classified.csv and
optionally adds semantic (meaning-based) search via ChromaDB + embeddings.

Dual-mode system in one file:
  build   — Ingest classified.csv into kernel.db with FTS5 virtual table
  search  — Query the index with keyword, semantic, or hybrid search
  stats   — Show index statistics and category breakdown
  repl    — Interactive search REPL for exploration

Features:
  • SQLite FTS5 with BM25 ranking for fast keyword search
  • Structured JSON logging with performance monitoring
  • Semantic layer (optional): ChromaDB + nomic-embed-text via Ollama
  • Hybrid search: Merge keyword + semantic results
  • Idempotent rebuild: safe re-runs with INSERT OR REPLACE
  • Performance profiling with timing decorators
  • Category filtering and result opening
  • Interactive REPL with command shortcuts
  • Color-coded terminal output

Indexes:
  • FTS5 virtual table: filename, extension, category, tags, summary
  • ChromaDB collection: Semantic embeddings for summaries
  • Metadata table: Build timestamps and statistics

Usage:
  python file_index.py build classified_*.csv
  python file_index.py build classified_*.csv --semantic
  python file_index.py search "transformer attention"
  python file_index.py search "llm training" --mode semantic
  python file_index.py search "pdf budget" --cat Document --limit 10
  python file_index.py stats
  python file_index.py repl

Author: KERNEL Team
Version: 2.0.0
"""

import os
import sys
import csv
import json
import sqlite3
import argparse
import subprocess
import textwrap
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, List, Any
from collections import defaultdict

import requests
from tqdm import tqdm

from config import Config
from logger import get_logger, setup_global_logger
from utils import human_size, read_json, write_json
from performance import time_it, ProfileSection, PerformanceMetrics

# Optional semantic imports
try:
    import chromadb
    from chromadb.config import Settings
    HAS_CHROMA = True
except ImportError:
    HAS_CHROMA = False

log = get_logger(__name__)

VERSION = "2.0.0"
DB_FILE = "kernel.db"
CHROMA_DIR = "kernel_chroma"
EMBED_MODEL = "nomic-embed-text"
OLLAMA_EMBED_URL = "http://localhost:11434/api/embeddings"
EMBED_TIMEOUT = 30
BATCH_SIZE = 64
MAX_RESULTS = 20

# ─── ANSI Colors ──────────────────────────────────────────────────────────────

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[96m"
YELLOW = "\033[93m"
GREEN = "\033[92m"
RED = "\033[91m"
BLUE = "\033[94m"

# ─── Database Schema ──────────────────────────────────────────────────────────

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous  = NORMAL;
PRAGMA foreign_keys = ON;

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

# ─── Database Operations ──────────────────────────────────────────────────────

def open_db(db_path: Path) -> sqlite3.Connection:
    """Open or create SQLite database with FTS5 schema."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    log.debug(f"Opened database: {db_path}")
    return conn


@time_it(threshold=10.0)
def ingest_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    """
    Load classified.csv into the files table.
    
    Uses INSERT OR REPLACE for idempotent re-runs.
    
    Args:
        conn: SQLite connection
        csv_path: Path to classified_*.csv
    
    Returns:
        Number of rows inserted/updated
    """
    log.info(f"Ingesting CSV: {csv_path}")
    
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    
    if not rows:
        log.warning("CSV is empty")
        return 0
    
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
    
    records: List[Dict[str, Any]] = []
    for r in rows:
        try:
            size = int(r.get("size_bytes") or 0)
        except (ValueError, TypeError):
            size = 0
        
        records.append({
            "path": r.get("path", ""),
            "filename": r.get("filename", Path(r.get("path", "")).name),
            "extension": (r.get("extension", "") or "").lower().strip(),
            "category": r.get("category", "Other"),
            "subcategory": r.get("subcategory", ""),
            "size_bytes": size,
            "size_human": r.get("size_human", ""),
            "created": r.get("created", ""),
            "modified": r.get("modified", ""),
            "md5_hash": r.get("md5_hash", ""),
            "is_duplicate": r.get("is_duplicate", ""),
            "duplicate_of": r.get("duplicate_of", ""),
            "tags": r.get("tags", ""),
            "summary": r.get("summary", ""),
            "classifier": r.get("classifier", ""),
            "indexed_at": now,
        })
    
    chunk_size = 500
    with ProfileSection("ingest_csv"):
        with tqdm(total=len(records), unit="file", desc="Indexing", ncols=72) as bar:
            for i in range(0, len(records), chunk_size):
                chunk = records[i : i + chunk_size]
                conn.executemany(insert_sql, chunk)
                conn.commit()
                bar.update(min(chunk_size, len(records) - i))
    
    log.info(f"Ingested {len(records)} files")
    return len(records)


def save_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Save metadata to index_meta table."""
    conn.execute(
        "INSERT OR REPLACE INTO index_meta(key, value) VALUES (?, ?)",
        (key, value),
    )
    conn.commit()
    log.debug(f"Saved metadata: {key}={value}")


def get_meta(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """Retrieve metadata from index_meta table."""
    row = conn.execute(
        "SELECT value FROM index_meta WHERE key = ?", (key,)
    ).fetchone()
    return row["value"] if row else None


# ─── Semantic Indexing ────────────────────────────────────────────────────────

def embed_text(text: str, timeout: int = EMBED_TIMEOUT) -> Optional[List[float]]:
    """
    Embed text using Ollama nomic-embed-text model.
    
    Args:
        text: Text to embed
        timeout: Request timeout in seconds
    
    Returns:
        Embedding vector or None on error
    """
    if not text:
        return None
    
    try:
        response = requests.post(
            OLLAMA_EMBED_URL,
            json={"model": EMBED_MODEL, "prompt": text},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json().get("embedding")
    
    except requests.exceptions.ConnectionError:
        log.warning("Ollama not running at " + OLLAMA_EMBED_URL)
        return None
    
    except Exception as e:
        log.warning(f"Embedding failed: {e}")
        return None


def check_embed_model() -> bool:
    """Verify nomic-embed-text is available in Ollama."""
    try:
        response = requests.get("http://localhost:11434/api/tags", timeout=5)
        models = response.json().get("models", [])
        model_names = [m["name"].split(":")[0] for m in models]
        
        if EMBED_MODEL not in model_names:
            log.warning(f"Model {EMBED_MODEL} not found in Ollama")
            log.info(f"Install with: ollama pull {EMBED_MODEL}")
            return False
        
        log.debug(f"Model {EMBED_MODEL} available")
        return True
    
    except requests.exceptions.ConnectionError:
        log.warning("Cannot connect to Ollama")
        return False
    except Exception as e:
        log.warning(f"Model check failed: {e}")
        return False


@time_it(threshold=5.0)
def build_semantic_index(conn: sqlite3.Connection, chroma_dir: Path) -> int:
    """
    Embed documents and build ChromaDB semantic index.
    
    Args:
        conn: SQLite connection
        chroma_dir: Directory for ChromaDB persistence
    
    Returns:
        Number of documents embedded
    """
    if not HAS_CHROMA:
        log.warning("chromadb not installed: pip install chromadb")
        return 0
    
    if not check_embed_model():
        return 0
    
    log.info("Building semantic index...")
    
    with ProfileSection("build_semantic_index"):
        # Fetch documents with summaries
        rows = conn.execute(
            "SELECT id, path, filename, category, subcategory, tags, summary "
            "FROM files WHERE summary IS NOT NULL AND summary != ''"
        ).fetchall()
        
        if not rows:
            log.warning("No summaries found for semantic indexing")
            return 0
        
        log.info(f"Embedding {len(rows)} documents...")
        
        client = chromadb.PersistentClient(path=str(chroma_dir))
        collection = client.get_or_create_collection(
            name="kernel_files",
            metadata={"hnsw:space": "cosine"},
        )
        
        embedded = 0
        
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i : i + BATCH_SIZE]
            
            ids: List[str] = []
            embeddings: List[List[float]] = []
            documents: List[str] = []
            metadatas: List[Dict[str, str]] = []
            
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
                    "path": row["path"],
                    "filename": row["filename"],
                    "category": row["category"],
                    "subcategory": row["subcategory"],
                    "tags": row["tags"],
                })
                embedded += 1
            
            if ids:
                collection.upsert(
                    ids=ids,
                    embeddings=embeddings,
                    documents=documents,
                    metadatas=metadatas,
                )
            
            log.debug(f"Embedded {min(i + BATCH_SIZE, len(rows))}/{len(rows)}")
        
        log.info(f"Embedded {embedded} documents")
        return embedded


# ─── Search Operations ────────────────────────────────────────────────────────

@time_it(threshold=1.0)
def fts_search(
    conn: sqlite3.Connection,
    query: str,
    category: Optional[str] = None,
    limit: int = MAX_RESULTS,
) -> List[Dict[str, Any]]:
    """
    Full-text search using FTS5 with BM25 ranking.
    
    Args:
        conn: SQLite connection
        query: Search query
        category: Optional category filter
        limit: Max results (default 20)
    
    Returns:
        List of matching file records
    """
    safe_query = query.replace('"', '""').strip()
    if not safe_query:
        return []
    
    cat_clause = "AND f.category LIKE ?" if category else ""
    cat_params = (f"%{category}%",) if category else ()
    
    fts_sql = f"""
    SELECT
        f.id, f.path, f.filename, f.extension, f.category, f.subcategory,
        f.tags, f.summary, f.size_human, f.modified,
        bm25(files_fts) AS score
    FROM files_fts
    JOIN files f ON files_fts.rowid = f.id
    WHERE files_fts MATCH ?
    {cat_clause}
    ORDER BY score
    LIMIT ?
    """
    
    try:
        params = (f'"{safe_query}"', *cat_params, limit)
        rows = conn.execute(fts_sql, params).fetchall()
        if rows:
            return [dict(r) for r in rows]
    except sqlite3.OperationalError as e:
        log.warning(f"FTS query failed: {e}")
    
    # Fallback: LIKE search
    like_sql = f"""
    SELECT
        id, path, filename, extension, category, subcategory,
        tags, summary, size_human, modified, 0.0 AS score
    FROM files
    WHERE (filename LIKE ? OR tags LIKE ? OR summary LIKE ? OR category LIKE ?)
    {cat_clause}
    ORDER BY filename
    LIMIT ?
    """
    
    like_q = f"%{query}%"
    params = (like_q, like_q, like_q, like_q, *cat_params, limit)
    rows = conn.execute(like_sql, params).fetchall()
    return [dict(r) for r in rows]


@time_it(threshold=1.0)
def semantic_search(
    query: str,
    chroma_dir: Path,
    limit: int = MAX_RESULTS,
) -> List[Dict[str, Any]]:
    """
    Semantic search using ChromaDB embeddings.
    
    Args:
        query: Search query
        chroma_dir: ChromaDB directory path
        limit: Max results
    
    Returns:
        List of semantically similar file records
    """
    if not HAS_CHROMA or not chroma_dir.exists():
        return []
    
    vec = embed_text(query)
    if vec is None:
        log.warning("Could not embed query")
        return []
    
    client = chromadb.PersistentClient(path=str(chroma_dir))
    collection = client.get_or_create_collection("kernel_files")
    
    results = collection.query(
        query_embeddings=[vec],
        n_results=min(limit, collection.count()),
    )
    
    hits: List[Dict[str, Any]] = []
    for i, doc_id in enumerate(results["ids"][0]):
        meta = results["metadatas"][0][i]
        dist = results["distances"][0][i]
        
        hits.append({
            "id": doc_id,
            "path": meta.get("path", ""),
            "filename": meta.get("filename", ""),
            "extension": Path(meta.get("path", "")).suffix,
            "category": meta.get("category", ""),
            "subcategory": meta.get("subcategory", ""),
            "tags": meta.get("tags", ""),
            "summary": results["documents"][0][i],
            "size_human": "",
            "modified": "",
            "score": 1 - dist,
            "source": "semantic",
        })
    
    return hits


def hybrid_merge(
    fts_hits: List[Dict[str, Any]],
    sem_hits: List[Dict[str, Any]],
    limit: int = MAX_RESULTS,
) -> List[Dict[str, Any]]:
    """
    Merge FTS and semantic results with bonus for appearing in both.
    
    Args:
        fts_hits: Results from FTS5 search
        sem_hits: Results from semantic search
        limit: Max results to return
    
    Returns:
        Merged and re-ranked results
    """
    # Normalize FTS BM25 scores to [0,1]
    if fts_hits:
        scores = [abs(h["score"]) for h in fts_hits]
        max_s = max(scores) or 1
        for h in fts_hits:
            h["norm_score"] = 1 - (abs(h["score"]) / max_s)
            h["source"] = "fts"
    
    # Semantic scores already [0,1]
    for h in sem_hits:
        h["norm_score"] = h.get("score", 0.5)
    
    seen: Dict[str, Dict[str, Any]] = {}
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


# ─── Display and Rendering ────────────────────────────────────────────────────

def _category_color(cat: str) -> str:
    """Get ANSI color code for category."""
    palette: Dict[str, str] = {
        "Document": CYAN,
        "Academic": BLUE,
        "Code": GREEN,
        "Data": YELLOW,
        "Image": "\033[95m",
        "Video": RED,
        "Audio": "\033[35m",
        "Archive": DIM,
        "Executable": DIM,
        "Other": DIM,
    }
    return palette.get(cat, RESET)


def render_results(
    hits: List[Dict[str, Any]],
    query: str,
    mode: str,
    elapsed_ms: float,
) -> None:
    """Display search results with formatting."""
    if not hits:
        print(f"\n  No results for {BOLD}{query!r}{RESET}\n")
        return
    
    print(f"\n  {BOLD}{len(hits)} result(s){RESET}  "
          f"for {CYAN}{query!r}{RESET}  "
          f"{DIM}({mode}, {elapsed_ms:.0f} ms){RESET}\n")
    
    for i, h in enumerate(hits, 1):
        fname = h.get("filename", Path(h["path"]).name)
        cat = h.get("category", "")
        subcat = h.get("subcategory", "")
        summary = h.get("summary", "")
        tags = h.get("tags", "")
        size = h.get("size_human", "")
        modified = (h.get("modified", "")[:10] if h.get("modified") else "")
        source = h.get("source", "fts")
        path = h.get("path", "")
        
        cat_c = _category_color(cat)
        src_tag = f"{DIM}[{source}]{RESET}" if source != "fts" else ""
        
        # Result line
        print(f"  {BOLD}{i:>2}.{RESET}  {BOLD}{fname}{RESET}  {src_tag}")
        
        # Category + meta line
        cat_str = f"{cat_c}{cat}{RESET}"
        sub_str = f"{DIM}/{subcat}{RESET}" if subcat else ""
        meta = "  ".join(filter(None, [size, modified]))
        print(f"       {cat_str}{sub_str}   {DIM}{meta}{RESET}")
        
        # Tags
        if tags:
            tag_list = "  ".join(
                f"{DIM}#{t.strip()}{RESET}" for t in tags.split(",")[:5]
            )
            print(f"       {tag_list}")
        
        # Summary (wrapped)
        if summary:
            wrapped = textwrap.fill(
                summary,
                width=70,
                initial_indent="       ",
                subsequent_indent="       ",
            )
            print(f"{YELLOW}{wrapped}{RESET}")
        
        # Path (shortened for long paths)
        short_path = path if len(path) <= 72 else "..." + path[-69:]
        print(f"       {DIM}{short_path}{RESET}\n")


# ─── Commands ──────────────────────────────────────────────────────────────────

def cmd_build(args: argparse.Namespace) -> None:
    """Build or rebuild the index from classified.csv."""
    csv_path = Path(args.classified)
    db_path = Path(args.db)
    chroma_dir = Path(args.chroma_dir)
    
    log.info(f"KERNEL File Index v{VERSION} — BUILD")
    log.info(f"Input: {csv_path}")
    log.info(f"DB: {db_path}")
    
    if not csv_path.exists():
        log.error(f"File not found: {csv_path}")
        return 1
    
    conn = open_db(db_path)
    count = ingest_csv(conn, csv_path)
    
    # Get stats
    stats = conn.execute(STATS_SQL).fetchone()
    total_gb = (stats["total_bytes"] or 0) / 1_073_741_824
    
    ts = datetime.now().isoformat(sep=" ", timespec="seconds")
    save_meta(conn, "last_build", ts)
    save_meta(conn, "source_csv", str(csv_path))
    save_meta(conn, "total_files", str(stats["total_files"]))
    
    print(f"\n{'─'*60}")
    print(f"  KERNEL File Index v{VERSION} — BUILD COMPLETE")
    print(f"{'─'*60}")
    print(f"  Index built    : {db_path}")
    print(f"  Files          : {stats['total_files']:,}")
    print(f"  Categories     : {stats['categories']:,}")
    print(f"  With summary   : {stats['has_summary']:,}")
    print(f"  Duplicates     : {stats['duplicates']:,}")
    print(f"  Total size     : {total_gb:.2f} GB")
    
    # Semantic layer
    if args.semantic:
        if not HAS_CHROMA:
            log.warning("chromadb not installed: pip install chromadb")
        else:
            n = build_semantic_index(conn, chroma_dir)
            save_meta(conn, "semantic_docs", str(n))
            print(f"  Semantic index : {chroma_dir}  ({n:,} documents)")
    
    print(f"{'─'*60}\n")
    
    conn.close()
    log.info("Build completed")


def cmd_search(args: argparse.Namespace) -> None:
    """Execute a search query."""
    db_path = Path(args.db)
    chroma_dir = Path(args.chroma_dir)
    query = " ".join(args.query)
    mode = args.mode
    limit = args.limit
    
    if not db_path.exists():
        log.error(f"Index not found: {db_path}")
        log.info("Build it first: python file_index.py build classified.csv")
        return 1
    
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
            hits = [h for h in hits if args.cat.lower() in (h.get("category", "") or "").lower()]
    
    else:  # hybrid
        fts_hits = fts_search(conn, query, category=args.cat, limit=limit)
        sem_hits = semantic_search(query, chroma_dir, limit=limit)
        hits = hybrid_merge(fts_hits, sem_hits, limit=limit)
    
    elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
    conn.close()
    
    render_results(hits, query, mode, elapsed_ms)
    
    # --open N → open the Nth result in Windows Explorer
    if args.open and hits:
        idx = min(args.open - 1, len(hits) - 1)
        target = Path(hits[idx]["path"])
        if target.exists():
            log.info(f"Opening: {target}")
            subprocess.Popen(
                ["explorer", "/select,", str(target)],
                shell=True,
            )
        else:
            log.warning(f"File not found: {target}")


def cmd_stats(args: argparse.Namespace) -> None:
    """Display index statistics."""
    db_path = Path(args.db)
    
    if not db_path.exists():
        log.error(f"Index not found: {db_path}")
        return 1
    
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    
    stats = conn.execute(STATS_SQL).fetchone()
    total_gb = (stats["total_bytes"] or 0) / 1_073_741_824
    built = get_meta(conn, "last_build") or "unknown"
    source = get_meta(conn, "source_csv") or "unknown"
    sem_docs = get_meta(conn, "semantic_docs") or "0"
    
    cats = conn.execute("""
        SELECT category, COUNT(*) AS cnt, SUM(size_bytes) AS bytes
        FROM files
        GROUP BY category
        ORDER BY cnt DESC
    """).fetchall()
    
    print(f"\n{'─'*60}")
    print(f"  KERNEL INDEX STATISTICS")
    print(f"{'─'*60}")
    print(f"  DB path        : {db_path}")
    print(f"  Last built     : {built}")
    print(f"  Source CSV     : {Path(source).name}")
    print(f"  Total files    : {stats['total_files']:,}")
    print(f"  Total size     : {total_gb:.2f} GB")
    print(f"  With summary   : {stats['has_summary']:,}")
    print(f"  Duplicates     : {stats['duplicates']:,}")
    print(f"  Semantic docs  : {sem_docs}")
    print()
    print(f"  {'Category':<24} {'Files':>7}   {'Size':>10}")
    print(f"  {'─'*24}  {'─'*7}   {'─'*10}")
    
    for row in cats:
        size_gb = (row["bytes"] or 0) / 1_073_741_824
        bar = "▪" * min(20, int(row["cnt"] / max(1, stats["total_files"] / 20)))
        print(f"  {row['category']:<24} {row['cnt']:>7,}   {size_gb:>7.2f} GB  {bar}")
    
    print(f"{'─'*60}\n")
    conn.close()


def cmd_repl(args: argparse.Namespace) -> None:
    """Interactive search REPL."""
    db_path = Path(args.db)
    chroma_dir = Path(args.chroma_dir)
    
    if not db_path.exists():
        log.error(f"Index not found: {db_path}")
        log.info("Build first: python file_index.py build classified.csv")
        return 1
    
    print(f"\n{BOLD}KERNEL Search REPL{RESET}  {DIM}(type queries or :q to quit){RESET}\n")
    print(f"  Commands: :q quit  :fts :sem :hybrid  :stats  :cat <CATEGORY>  :open <N>\n")
    
    mode: str = "fts"
    cat: Optional[str] = None
    
    while True:
        try:
            raw = input(f"{CYAN}kernel>{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break
        
        if not raw:
            continue
        
        if raw in (":q", ":quit", "exit"):
            print("Bye.")
            break
        
        if raw == ":stats":
            cmd_stats(args)
            continue
        
        if raw == ":fts":
            mode = "fts"
            print("  Mode → keyword (FTS5)")
            continue
        
        if raw == ":sem":
            mode = "semantic"
            print("  Mode → semantic")
            continue
        
        if raw == ":hybrid":
            mode = "hybrid"
            print("  Mode → hybrid")
            continue
        
        if raw.startswith(":cat "):
            cat = raw[5:].strip() or None
            print(f"  Category filter → {cat or 'cleared'}")
            continue
        
        if raw == ":cat":
            cat = None
            print("  Category filter cleared")
            continue
        
        # Run search
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        t0 = datetime.now()
        
        if mode == "fts":
            hits = fts_search(conn, raw, category=cat)
            for h in hits:
                h["source"] = "fts"
        elif mode == "semantic":
            hits = semantic_search(raw, chroma_dir)
        else:
            fts_hits = fts_search(conn, raw, category=cat)
            sem_hits = semantic_search(raw, chroma_dir)
            hits = hybrid_merge(fts_hits, sem_hits)
        
        elapsed_ms = (datetime.now() - t0).total_seconds() * 1000
        conn.close()
        
        render_results(hits, raw, mode, elapsed_ms)


# ─── CLI ──────────────────────────────────────────────────────────────────────

def make_parser() -> argparse.ArgumentParser:
    """Build argument parser."""
    parser = argparse.ArgumentParser(
        prog="file_index.py",
        description="KERNEL Phase 4: Full-text and semantic search indexing",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python file_index.py build classified_20250125_120000.csv\n"
            "  python file_index.py build classified_*.csv --semantic\n"
            "  python file_index.py search \"transformer attention\"\n"
            "  python file_index.py search \"llm training\" --mode semantic\n"
            "  python file_index.py search \"budget\" --cat Document --limit 10\n"
            "  python file_index.py stats\n"
            "  python file_index.py repl\n"
        ),
    )
    
    parser.add_argument(
        "--db",
        default=DB_FILE,
        metavar="PATH",
        help=f"SQLite database path (default: {DB_FILE})",
    )
    parser.add_argument(
        "--chroma-dir",
        default=CHROMA_DIR,
        metavar="PATH",
        help=f"ChromaDB directory (default: {CHROMA_DIR})",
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
        version=f"file_index {VERSION}",
    )
    
    subparsers = parser.add_subparsers(dest="command", required=True)
    
    # build subcommand
    build_parser = subparsers.add_parser(
        "build",
        help="Ingest classified.csv into the index",
    )
    build_parser.add_argument(
        "classified",
        help="Path to classified_*.csv from file_classifier_v2.py",
    )
    build_parser.add_argument(
        "--semantic",
        action="store_true",
        help="Build semantic index with ChromaDB (requires Ollama + nomic-embed-text)",
    )
    
    # search subcommand
    search_parser = subparsers.add_parser(
        "search",
        help="Search the index",
    )
    search_parser.add_argument(
        "query",
        nargs="+",
        help="Search terms",
    )
    search_parser.add_argument(
        "--mode",
        choices=["fts", "semantic", "hybrid"],
        default="fts",
        help="Search mode (default: fts)",
    )
    search_parser.add_argument(
        "--cat",
        metavar="CATEGORY",
        help="Filter by category",
    )
    search_parser.add_argument(
        "--limit",
        type=int,
        default=MAX_RESULTS,
        help=f"Max results (default: {MAX_RESULTS})",
    )
    search_parser.add_argument(
        "--open",
        type=int,
        metavar="N",
        help="Open the Nth result in Windows Explorer",
    )
    
    # stats subcommand
    subparsers.add_parser(
        "stats",
        help="Show index statistics",
    )
    
    # repl subcommand
    subparsers.add_parser(
        "repl",
        help="Interactive search REPL",
    )
    
    return parser


def main() -> int:
    """Main entry point."""
    parser = make_parser()
    args = parser.parse_args()
    
    # Setup logging
    setup_global_logger(level=args.log_level, format_type="text")
    
    log.info(f"KERNEL File Index v{VERSION}")
    log.debug(f"Command: {args.command}")
    
    dispatch: Dict[str, Any] = {
        "build": cmd_build,
        "search": cmd_search,
        "stats": cmd_stats,
        "repl": cmd_repl,
    }
    
    try:
        result = dispatch[args.command](args)
        return result or 0
    except Exception as e:
        log.error(f"Fatal error: {e}", exc_info=True)
        return 1
    finally:
        metrics = PerformanceMetrics.get_instance()
        if metrics.timings:
            log.debug(f"Performance:\n{metrics.report()}")


if __name__ == "__main__":
    exit(main())
