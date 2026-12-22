# Copyright (c) 2026 HELIX. All rights reserved.
# HELIX Personal Intelligence OS
"""Offline 20-document synthetic-vault RAG vs. keyword-search baseline evaluation."""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from typing import Sequence

SYNTHETIC_VAULT: list[dict[str, str]] = [
    {"id": "doc_01", "topic": "encryption", "text": "AES-256-GCM archive export derives a 32-byte key via PBKDF2-HMAC-SHA256 with 310000 iterations and a 96-bit random nonce."},
    {"id": "doc_02", "topic": "security", "text": "Upload endpoint sanitizes filenames with Path.name, rejects traversal sequences, and enforces a 100 MiB streaming chunk cap."},
    {"id": "doc_03", "topic": "memory", "text": "Three-tier memory architecture separates working context, episodic conversation logs, and persistent semantic facts in SQLite."},
    {"id": "doc_04", "topic": "graph", "text": "GraphBuilder upserts file and concept nodes and creates shares_tag edges whenever ingestion publishes FileProcessed."},
    {"id": "doc_05", "topic": "hardware", "text": "HardwareProbe runs nvidia-smi with shell=False and a 5-second timeout to classify GPU VRAM into tiers 1 through 5."},
    {"id": "doc_06", "topic": "scheduler", "text": "Scheduler runs an async loop checking the UTC nightly consolidation hour and stops cleanly on asyncio.CancelledError."},
    {"id": "doc_07", "topic": "reflex", "text": "ReflexAgent reflects every five user turns, extracts JSON behavioural rules, sanitizes Markdown output, and appends rules.md."},
    {"id": "doc_08", "topic": "ingestion", "text": "FileWatcher hashes vault files with SHA-256 to deduplicate unchanged assets before emitting FileQueued events."},
    {"id": "doc_09", "topic": "pdf", "text": "PDF processor extracts page text via pdfplumber and caps embedded vector chunks at 50 windows of 1000 words."},
    {"id": "doc_10", "topic": "image", "text": "Image processor inspects Pillow metadata and decodes optional EXIF Make and Model tags with piexif error logging."},
    {"id": "doc_11", "topic": "audio", "text": "Audio processor extracts metadata and hands audio waveforms to local transcription without calling cloud endpoints."},
    {"id": "doc_12", "topic": "video", "text": "Video ingestion extracts keyframes and audio tracks into temporary files that are cleaned up in finally blocks."},
    {"id": "doc_13", "topic": "tasks", "text": "TaskAgent tracks deadlines, priority levels, and completion states inside the local SQLite database."},
    {"id": "doc_14", "topic": "calendar", "text": "CalendarAgent surfaces upcoming events to the FullCalendar dayGrid and timeGrid views in the Svelte 5 frontend."},
    {"id": "doc_15", "topic": "wiki", "text": "WikiAgent maintains auto-generated Markdown knowledge pages under the wiki directory and publishes WikiUpdated events."},
    {"id": "doc_16", "topic": "chat", "text": "ChatEngine retrieves top-k context chunks from ChromaDB and streams grounded responses via Server-Sent Events."},
    {"id": "doc_17", "topic": "wipe", "text": "Memory wipe requires X-Confirm-Wipe CONFIRM header and constant-time hmac.compare_digest validation when HELIX_WIPE_TOKEN is set."},
    {"id": "doc_18", "topic": "frontend", "text": "Svelte 5 interface exposes aria-label landmarks, focus-visible outlines, and prefers-reduced-motion CSS rules."},
    {"id": "doc_19", "topic": "backup", "text": "Obsidian backup utility verifies vault archive integrity using checksums without storing private vault metadata."},
    {"id": "doc_20", "topic": "mime", "text": "MIME detection tries python-magic when installed and falls back gracefully to stdlib mimetypes.guess_type on Linux."},
]

EVAL_QUERIES: list[tuple[str, str]] = [
    ("how are backup archives encrypted with nonce and key derivation", "doc_01"),
    ("protect file uploads from directory traversal and huge payloads", "doc_02"),
    ("working episodic semantic persistence layers", "doc_03"),
    ("linking files to concepts with shares_tag edges", "doc_04"),
    ("detect nvidia gpu vram tier with timeout", "doc_05"),
    ("nightly utc consolidation cancellation loop", "doc_06"),
    ("extract behavioural json rules every five turns", "doc_07"),
    ("deduplicate vault files using sha256 digest", "doc_08"),
    ("pdfplumber chunking limit words", "doc_09"),
    ("pillow exif camera make and model tags", "doc_10"),
    ("offline audio waveform metadata transcription", "doc_11"),
    ("video keyframes cleanup finally block", "doc_12"),
    ("deadlines and priorities stored locally", "doc_13"),
    ("fullcalendar daygrid events in svelte ui", "doc_14"),
    ("markdown wiki pages updated event", "doc_15"),
    ("chromadb streaming server-sent events answers", "doc_16"),
    ("hmac compare_digest token confirmation header", "doc_17"),
    ("accessibility focus-visible reduced motion styles", "doc_18"),
    ("vault checksum integrity verification utility", "doc_19"),
    ("python-magic fallback to mimetypes on linux", "doc_20"),
]


def _tokenize(text: str) -> list[str]:
    return [tok for tok in re.findall(r"[a-z0-9_]+", text.lower()) if len(tok) > 2]


def _keyword_search(query: str, docs: Sequence[dict[str, str]], k: int = 5) -> list[str]:
    q_terms = set(_tokenize(query))
    scored = []
    for doc in docs:
        d_terms = set(_tokenize(doc["text"]))
        overlap = len(q_terms & d_terms)
        scored.append((overlap, doc["id"]))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [doc_id for _, doc_id in scored[:k]]


def _build_tfidf_index(docs: Sequence[dict[str, str]]) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    doc_tokens = {doc["id"]: Counter(_tokenize(doc["text"])) for doc in docs}
    n_docs = len(docs)
    df: Counter[str] = Counter()
    for counts in doc_tokens.values():
        for term in counts:
            df[term] += 1
    idf = {term: math.log((1 + n_docs) / (1 + freq)) + 1.0 for term, freq in df.items()}

    vectors: dict[str, dict[str, float]] = {}
    for doc_id, counts in doc_tokens.items():
        vec = {term: (1.0 + math.log(count)) * idf[term] for term, count in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors[doc_id] = {term: v / norm for term, v in vec.items()}
    return idf, vectors


def _rag_vector_search(
    query: str,
    idf: dict[str, float],
    vectors: dict[str, dict[str, float]],
    k: int = 5,
) -> list[str]:
    q_counts = Counter(_tokenize(query))
    q_vec = {term: (1.0 + math.log(count)) * idf[term] for term, count in q_counts.items() if term in idf}
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
    q_norm_vec = {term: v / q_norm for term, v in q_vec.items()}

    scored = []
    for doc_id, d_vec in vectors.items():
        score = sum(weight * d_vec.get(term, 0.0) for term, weight in q_norm_vec.items())
        scored.append((score, doc_id))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [doc_id for _, doc_id in scored[:k]]


def _evaluate_retriever(search_fn, queries: Sequence[tuple[str, str]]) -> tuple[float, float]:
    hits = 0
    t0 = time.perf_counter()
    for query, expected_id in queries:
        if expected_id in search_fn(query):
            hits += 1
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return hits / len(queries), elapsed_ms / len(queries)


def test_rag_vs_keyword_recall_at_5_and_latency():
    """Deterministic 20-document offline benchmark: TF-IDF cosine RAG vs. keyword overlap."""
    assert len(SYNTHETIC_VAULT) == 20
    assert len(EVAL_QUERIES) == 20

    idf, vectors = _build_tfidf_index(SYNTHETIC_VAULT)
    kw_recall, kw_ms = _evaluate_retriever(
        lambda q: _keyword_search(q, SYNTHETIC_VAULT, k=5), EVAL_QUERIES
    )
    rag_recall, rag_ms = _evaluate_retriever(
        lambda q: _rag_vector_search(q, idf, vectors, k=5), EVAL_QUERIES
    )

    assert rag_recall >= 0.95, f"RAG Recall@5 too low: {rag_recall:.2f}"
    assert rag_recall >= kw_recall, f"RAG ({rag_recall:.2f}) should match or beat keyword ({kw_recall:.2f})"
    assert rag_ms < 50.0, f"RAG mean latency unexpectedly high: {rag_ms:.3f} ms"
    assert kw_ms < 50.0, f"Keyword mean latency unexpectedly high: {kw_ms:.3f} ms"
