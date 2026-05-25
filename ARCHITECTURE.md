# KERNEL Architecture & Design

## Overview

**KERNEL** is a 5-phase autonomous file organization pipeline that transforms chaotic digital file landscapes into a structured, searchable, and intelligent taxonomy using **local AI** (Ollama).

### Core Principles

1. **Local-First Privacy**: 100% offline via Ollama + local Python libraries
2. **Multimodal Awareness**: Processes text, images, video, audio, and data files
3. **Safety-First**: Dry-run by default, SHA-256 verification, full rollback support
4. **Progressive Discovery**: Doesn't assume taxonomy upfront; discovers structure from content
5. **Observable**: Structured logging, progress tracking, checkpointing

---

## Architecture Diagram

```
INPUT SOURCES
    │
    ├─ Google Takeout folders
    ├─ Local file directories
    └─ Network shares
    │
    ▼
 Phase 1: AUDIT (file_auditor.py)
    │
    ├─ Walk all directories recursively
    ├─ Compute MD5 for every file (parallel)
    ├─ Detect duplicates
    ├─ Generate inventory.csv
    └─ → output: inventory_YYYYMMDD_HHMMSS.csv
    │
    ▼
 Phase 2: CLASSIFY (file_classifier_v2.py)
    │
    ├─ Extract content (text, images, video frames, audio)
    ├─ Send to Ollama for AI classification
    ├─ Tag with: category, subcategory, tags, summary
    ├─ Cache results in llm_cache_v2.json
    └─ → output: classified_v2_YYYYMMDD_HHMMSS.csv
    │
    ▼
 Phase 2.5: TAXONOMY DISCOVERY
    │
    ├─ Analyze classification distribution
    ├─ Propose folder structure
    └─ → output: taxonomy.json (implicit in routing table)
    │
    ▼
 Phase 3: MOVE & VERIFY (file_mover.py)
    │
    ├─ Route files to KERNEL folder structure
    ├─ Copy with SHA-256 verification
    ├─ Detect & handle collisions
    └─ Generate rollback script
    │
    ├─ DRY-RUN MODE (default)
    │  └─ Print what would happen
    │
    └─ COMMIT MODE (--commit flag)
       ├─ Actually move files
       └─ Log all operations
    │
    ▼
 KERNEL OUTPUT STRUCTURE
    │
    ├─ 01_Personal/              ← Personal documents, IDs, medical
    ├─ 02_Education_and_Learning/ ← Courses, NPTEL, assignments
    ├─ 03_Reference/             ← Templates, snippets, eBooks
    ├─ 04_Quick_Share/           ← Temporary, shareable files
    ├─ 05_Business_and_Projects/ ← Active work, code, projects
    ├─ 06_Media/                 ← Images, video, audio, datasets
    ├─ 98_Backups/               ← Backup files
    └─ 99_Archive/YYYY/          ← Old files by year
    │
    ▼
 Phase 4: INDEX (file_index.py)
    │
    ├─ Build SQLite FTS5 full-text search index
    ├─ Optionally add semantic search (ChromaDB)
    ├─ Cache embeddings locally
    └─ → output: kernel.db
    │
    ▼
 Phase 5: SEARCH (search.py)
    │
    ├─ Query FTS5 index
    ├─ Filter by category, extension, date
    ├─ Optional semantic search
    ├─ Open results in Explorer
    └─ Copy paths to clipboard
```

---

## Module Breakdown

### `config.py` - Configuration Management
**Purpose**: Centralized config with environment variable support

**Key Classes**:
- `Config`: Singleton for all KERNEL settings
  - `OLLAMA_URL`, `OLLAMA_MODEL` (customizable via env vars)
  - `MAX_WORKERS`, `BATCH_SIZE` (parallel processing)
  - `LOG_LEVEL`, `LOG_FORMAT` (observability)
  - Feature flags (`ENABLE_SEMANTIC_SEARCH`, etc.)

**Usage**:
```python
from config import Config
print(Config.OLLAMA_URL)  # http://localhost:11434/api/generate
print(Config.get('MAX_WORKERS'))  # 4 (default)
```

**Env Vars** (example):
```bash
export KERNEL_OLLAMA_URL=http://localhost:11434/api/generate
export KERNEL_OLLAMA_MODEL=qwen2.5:7b
export KERNEL_MAX_WORKERS=8
export KERNEL_LOG_LEVEL=DEBUG
```

---

### `logger.py` - Structured Logging
**Purpose**: Consistent logging with JSON or text output, optional file persistence

**Key Classes**:
- `JSONFormatter`: Output logs as JSON lines (machine-readable)
- `TextFormatter`: Output logs as colored text (human-readable)

**Features**:
- Automatic timestamp, level, function name, line number
- Extra context fields
- Exception tracebacks
- File handler (if `KERNEL_LOG_FILE` set)

**Usage**:
```python
from logger import get_logger, setup_global_logger

# Get logger for module
log = get_logger(__name__)
log.info("Processing started", extra={"file_count": 1000})
log.error("Failed to process", exc_info=True)

# Change global format
setup_global_logger(level="DEBUG", fmt="json")
```

---

### `utils.py` - Shared Utilities
**Purpose**: Reusable functions for error handling, retry logic, validation

**Key Functions**:
- `@retry()`: Decorator for automatic retry with exponential backoff
- `human_size()`: Convert bytes to readable format (1.2 GB)
- `md5_file()`, `sha256_file()`: Hash computation with error handling
- `safe_copy()`: Copy with verification
- `open_file_explorer()`: Cross-platform file explorer
- `validate_csv_columns()`: CSV validation
- `read_json()`, `write_json()`: JSON I/O with defaults
- `fmt_timestamp_compact()`: `20260525_143012` format

**Usage**:
```python
from utils import retry, human_size, safe_copy

@retry(max_attempts=3, backoff=2)
def fetch_data():
    ...

size_str = human_size(1234567890)  # "1.1 GB"
safe_copy(src, dst, verify=True)
```

---

### `file_auditor.py` - Phase 1: Audit & Inventory
**Purpose**: Scan all input directories and generate master inventory

**Input**: Root directories (can be multiple)

**Processing**:
1. Recursively walk directories
2. Collect metadata: size, dates, extensions
3. Compute MD5 hash in parallel (configurable workers)
4. Detect duplicates by grouping identical hashes
5. Sort results and write CSVs

**Outputs**:
- `inventory_YYYYMMDD_HHMMSS.csv` — Full file listing
- `duplicates_YYYYMMDD_HHMMSS.csv` — Only duplicate groups

**Key Arguments**:
```bash
python file_auditor.py C:\Data
  --skip-hash            # Fast mode (no MD5)
  --exclude .git venv    # Skip additional dirs
  --workers 8            # Parallel hash threads
  --log-level DEBUG      # More verbose output
```

**Checkpointing**: Uses timestamps to allow multiple independent runs

---

### `file_classifier_v2.py` - Phase 2: Multimodal Classification
**Purpose**: Extract content and use AI to tag files intelligently

**Input**: `inventory_*.csv` from Phase 1

**Processing**:
1. **Text Files**: Extract text from PDFs, Word docs, TXT, Markdown
2. **Images**: Send to vision LLM (Moondream) for description
3. **Video**: Extract 3 keyframes, analyze with vision LLM
4. **Audio**: Transcribe with faster-whisper
5. **Data**: Sample headers from CSVs/Excel to understand schema
6. **Ollama Query**: Send extracted content to LLM for classification
7. **Caching**: Store results in `llm_cache_v2.json` (can resume)

**Outputs**:
- `classified_v2_YYYYMMDD_HHMMSS.csv` — Enhanced inventory with AI tags

**Columns Added**:
- `category`: Top-level bucket (e.g., "Document", "Media")
- `subcategory`: Fine-grained tag (e.g., "Academic Paper")
- `tags`: Comma-separated keywords extracted by AI
- `summary`: 1-line summary of content
- `classifier`: Which method classified it (extension, AI, etc.)
- `intelligence_level`: How confident the classification is

**Key Arguments**:
```bash
python file_classifier_v2.py inventory_20260525_143012.csv
  --skip-images          # Don't process images (faster)
  --skip-audio           # Don't transcribe audio
  --workers 4            # Parallel processing
  --cache-only           # Use cached results only
```

---

### `file_mover.py` - Phase 3: Safe File Routing
**Purpose**: Move files to organized folder structure with verification

**Input**: `classified_v2_*.csv` from Phase 2

**Key Safety Features**:
1. **Dry-Run by Default**: Shows exactly what would happen
2. **SHA-256 Verification**: Verifies copy before deleting original
3. **Collision Handling**: Auto-renames if destination exists
4. **Rollback Script**: Auto-generates `undo_*.py` to reverse all moves
5. **Idempotent**: Safe to re-run (won't re-move already-moved files)

**Routing Logic** (`routing_table` in code):
- Matches on `(category, subcategory)` tuple
- Falls back to category only
- File extensions can override (e.g., `.gguf` → `06_Media`)
- Default: `99_Archive/`

**Outputs**:
- Moved files in `KERNEL/` directory structure
- `move_log_YYYYMMDD_HHMMSS.csv` — Log of all operations
- `undo_YYYYMMDD_HHMMSS.py` — Rollback script

**Modes**:
```bash
# DRY-RUN (default): print plan
python file_mover.py classified_v2_*.csv --kernel D:\KERNEL

# COMMIT: actually move files
python file_mover.py classified_v2_*.csv --kernel D:\KERNEL --commit

# COMMIT + delete originals (risky!)
python file_mover.py classified_v2_*.csv --kernel D:\KERNEL --commit --delete-after-verify
```

---

### `file_index.py` - Phase 4: Indexing & Search
**Purpose**: Build fast searchable index of all files

**Input**: `classified_v2_*.csv` from Phase 2

**Indexing Modes**:

1. **FTS5 (Full-Text Search)**:
   - Built into SQLite
   - Searches: filename, summary, tags, category, extension
   - BM25 relevance ranking
   - No external dependencies

2. **Semantic Search** (optional):
   - Uses ChromaDB to store embeddings
   - Ollama's `nomic-embed-text` model
   - Find similar files by meaning, not just keywords
   - Slower but more powerful

3. **Hybrid** (optional):
   - Combines FTS5 + semantic results
   - Re-ranks for best overall results

**Outputs**:
- `kernel.db` — SQLite database with FTS5 index
- `kernel_chroma/` — ChromaDB vector store (if semantic enabled)

**Key Arguments**:
```bash
# Build FTS5 index only
python file_index.py build classified_v2_*.csv

# Add semantic search layer
python file_index.py build classified_v2_*.csv --semantic

# Query the index
python file_index.py search "pytorch weights"
  --cat Data              # Filter by category
  --ext .pt .safetensors  # Filter by extension
  --after 2025-01-01      # Date range
  --mode semantic         # Use semantic search only
  --limit 10              # Max results
```

---

### `search.py` - Phase 5: User-Facing Search
**Purpose**: Fast CLI for searching the indexed files

**Features**:
- **FTS5 Query**: Boolean queries, phrase search, wildcards
- **Filters**: Category, extension, date range
- **Open in Explorer**: `--open 1` to highlight file
- **Copy Path**: `--copy 1` to clipboard
- **JSON Output**: `--json` for scripting
- **Stats**: `--stats` to see index health
- **REPL**: Interactive mode if no query given

**Examples**:
```bash
python search.py "pytorch attention"
python search.py "pdf about llm" --cat Academic --ext pdf
python search.py "campuspe report" --after 2025-01-01 --open 1
python search.py --stats
python search.py  # Interactive mode
```

---

## Folder Structure (Output)

```
KERNEL/
├── 01_Personal/
│   ├── _INBOX/           ← New files before sorting
│   └── [personal docs]
│
├── 02_Education_and_Learning/
│   ├── courses/          ← NPTEL, IBM, Google course materials
│   ├── notes/            ← Lecture notes, study guides
│   └── certificates/
│
├── 03_Reference/
│   ├── templates/        ← Document templates
│   ├── snippets/         ← Code snippets, configs
│   ├── ebooks/           ← PDFs, ebooks
│   └── manuals/          ← Software manuals, guides
│
├── 04_Quick_Share/       ← Temporary, files to share
│
├── 05_Business_and_Projects/
│   ├── active/           ← Currently worked on
│   ├── archived/         ← Completed projects
│   ├── ideas/            ← Project proposals
│   ├── code/             ← Source code
│   ├── datasets/         ← Data files
│   └── resumes/
│
├── 06_Media/
│   ├── images/
│   ├── videos/
│   ├── audio/
│   └── models/           ← ML models, weights (.gguf, .pt)
│
├── 98_Backups/           ← Backup copies
│
└── 99_Archive/
    ├── 2023/             ← Old files by year
    ├── 2024/
    └── 2025/
```

---

## Workflow: End-to-End Example

```bash
# 1. Setup environment
cd theOrganiser
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 2. Start Ollama with required models
ollama pull qwen2.5:7b
ollama pull moondream
ollama pull nomic-embed-text
ollama serve  # Leave running

# 3. Phase 1: Audit
python src/file_auditor.py D:\Takeout1 D:\Takeout2
# Output: inventory_20260525_143012.csv, duplicates_*.csv

# 4. Review inventory
python src/search.py --stats  # Not yet built, just shows what would be scanned

# 5. Phase 2: Classify (this will take a while)
python src/file_classifier_v2.py inventory_20260525_143012.csv --workers 4
# Output: classified_v2_20260525_153045.csv

# 6. Phase 3: Dry-run move
python src/file_mover.py classified_v2_20260525_153045.csv --kernel D:\KERNEL
# Review the plan

# 7. Phase 3: Actually move (with commit flag)
python src/file_mover.py classified_v2_20260525_153045.csv --kernel D:\KERNEL --commit
# Output: Files moved, move_log_*.csv, undo_*.py created

# 8. Phase 4: Build index
python src/file_index.py build classified_v2_20260525_153045.csv --semantic
# Output: kernel.db, kernel_chroma/

# 9. Phase 5: Search!
python src/search.py "pytorch"
python src/search.py "pdf about ai" --cat Academic
python src/search.py "campuspe report" --open 1
```

---

## Error Recovery

### If a phase fails mid-way:

1. **Phase 1 (Audit)**: Safe to re-run (just updates CSVs)
2. **Phase 2 (Classify)**: Has caching (`llm_cache_v2.json`), just re-run
3. **Phase 3 (Move)**: Has rollback script (`undo_*.py`):
   ```bash
   python undo_20260525_153045.py
   ```
4. **Phase 4 (Index)**: Safe to rebuild:
   ```bash
   python src/file_index.py build classified_v2_*.csv --semantic
   ```

---

## Performance Considerations

| Operation | Time | Notes |
|-----------|------|-------|
| Phase 1 (25K files) | 5-10 min | Depends on MD5 hashing & disk speed |
| Phase 2 (25K files) | 2-4 hours | Ollama AI classification, can be parallelized |
| Phase 3 (Move) | 30-60 min | Depends on disk I/O & verification speed |
| Phase 4 (Index) | 5-10 min | Building FTS5 + semantic embeddings |
| Phase 5 (Search) | <100ms | Sub-second queries |

### Optimization Tips:

- Use `--workers 8+` in Phase 1 if you have many CPU cores
- Run Phase 2 on GPU-enabled Ollama setup for faster AI
- Use `--skip-images` and `--skip-audio` in Phase 2 if not needed
- Build semantic search index only if needed (slower but more powerful)

---

## Security & Privacy

- ✅ **100% Offline**: No cloud API calls, everything local via Ollama
- ✅ **No Telemetry**: No data sent anywhere
- ✅ **Local Caching**: LLM cache and embeddings stored locally
- ✅ **Reversible**: Full rollback capability with `undo_*.py`
- ✅ **Verification**: SHA-256 hashing ensures data integrity

---

## Troubleshooting

### Ollama not responding
```bash
# Check if running
ollama list

# Restart
ollama serve
```

### Out of memory during classification
```bash
# Reduce workers
python src/file_classifier_v2.py inventory_*.csv --workers 1

# Or use batch mode
python src/file_classifier_v2.py inventory_*.csv --batch-size 16
```

### Duplicate files not detected
```bash
# Ensure Phase 1 wasn't run with --skip-hash
python src/file_auditor.py --help
```

### Search index corrupt
```bash
# Rebuild from scratch
rm kernel.db kernel_chroma -r
python src/file_index.py build classified_v2_*.csv
```

---

## See Also

- [DEPLOYMENT.md](DEPLOYMENT.md) — Step-by-step setup & execution
- [CONTRIBUTING.md](CONTRIBUTING.md) — Development guidelines
- [README.md](README.md) — Project overview
