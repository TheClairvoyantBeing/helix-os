# KERNEL Deployment Guide

## Prerequisites

- **OS**: Windows 10+ (or macOS/Linux with Python 3.9+)
- **Python**: 3.9 or later
- **Disk Space**: At least as much free space as your data volume
- **RAM**: 8GB+ recommended
- **GPU** (optional): Significantly speeds up Phase 2 (classification)

---

## Step 1: Verify Prerequisites

### Check Python Version
```powershell
python --version
# Output should be: Python 3.9.x or later
```

If Python is not installed, [download from python.org](https://www.python.org/downloads/) and ensure you **check "Add Python to PATH"** during installation.

### Check Ollama Installation
```powershell
ollama --version
```

If not installed:
1. [Download Ollama](https://ollama.ai)
2. Run installer and follow prompts
3. Restart terminal

---

## Step 2: Setup KERNEL Project

### Clone/Extract the Project
```powershell
cd D:\YourProjects  # Or wherever you want KERNEL
git clone <repo-url>  # or extract the ZIP
cd theOrganiser
```

### Create Virtual Environment
```powershell
# Create isolated Python environment
python -m venv .venv

# Activate it
.venv\Scripts\Activate.ps1

# If you get execution policy error, run:
# Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### Install Dependencies
```powershell
# Upgrade pip first
python -m pip install --upgrade pip

# Install all KERNEL dependencies
pip install -r requirements.txt

# Verify installation
python -c "import pymupdf, pandas, chromadb; print('✓ All dependencies installed')"
```

---

## Step 3: Download and Prepare Ollama Models

Keep the `.venv\Scripts\activate` terminal open, and open a **NEW PowerShell window** for this:

```powershell
# Download required models (this takes a few minutes per model)
ollama pull qwen2.5:7b          # Main LLM (~4.7 GB)
ollama pull moondream           # Vision model (~26 MB)
ollama pull nomic-embed-text    # Embedding model (~274 MB)

# Verify all models are installed
ollama list
```

**Expected output:**
```
NAME                           ID              SIZE      MODIFIED
qwen2.5:7b                      845dbda0ea48    4.7 GB    ...
moondream:latest               2df4f4355dbd    26 MB     ...
nomic-embed-text:latest        0d1b2fbb6e40    274 MB    ...
```

### Start Ollama Server
Keep this running in a separate terminal window:

```powershell
ollama serve
# Output: Listening on 127.0.0.1:11434
```

---

## Step 4: Prepare Your Data

### Organize Your Source Directories
KERNEL works best when your source data is organized by location. For example:

```
D:\
├── Takeout1\
│   ├── archive_part1\
│   └── ...
├── Takeout2\
├── Takeout3\
└── MyProjects\
```

### Test on a Small Subset (Recommended)
Before processing your entire dataset, test with a smaller folder:

```powershell
mkdir D:\Test_Data
# Copy 100-200 files here for testing
```

---

## Step 5: Run Phase 1 - Audit

In your KERNEL terminal with `.venv` activated:

```powershell
cd src

# Test run on test data (fast, no MD5)
python file_auditor.py D:\Test_Data --skip-hash --log-level INFO

# Full run on real data (will compute MD5 for duplicates)
python file_auditor.py D:\Takeout1 D:\Takeout2 D:\MyProjects --log-level INFO

# Optional: Use more workers if you have many CPU cores
python file_auditor.py D:\Takeout1 --workers 8
```

**What happens:**
1. Walks all directories
2. Collects file metadata (size, dates, extension)
3. Computes MD5 hash for each file (with parallel workers)
4. Detects and groups duplicates
5. Writes output CSVs

**Output files** (in current directory):
- `inventory_20260525_143012.csv` — Full listing of all files
- `duplicates_20260525_143012.csv` — Grouped duplicates by hash

**Expected Output:**
```
══════════════════════════════════════════════════════════════════
  KERNEL File Auditor v2.0.0
══════════════════════════════════════════════════════════════════
  Scanning: D:\Takeout1, D:\Takeout2, D:\MyProjects
  Workers: 4
  Hash mode: ON (MD5 for every file)
══════════════════════════════════════════════════════════════════

Scanned 25,453 files
────────────────────────────────────────────────────────────────
  KERNEL FILE AUDIT - SUMMARY
────────────────────────────────────────────────────────────────
  Total files   : 25,453
  Total size    : 106.8 GB
  Duplicates    : 5,261 files  (12.3 GB reclaimable)
  Time taken    : 342.5s
────────────────────────────────────────────────────────────────
```

---

## Step 6: Run Phase 2 - Classification (The AI Brain)

This is the longest phase — it sends file content to Ollama for intelligent classification.

```powershell
# Use the inventory CSV from Phase 1
# Make sure Ollama is still running!

python file_classifier_v2.py inventory_20260525_143012.csv --log-level INFO

# Optional: Reduce workers if running out of memory
python file_classifier_v2.py inventory_20260525_143012.csv --workers 2

# Optional: Skip certain modalities (faster if you don't need them)
python file_classifier_v2.py inventory_20260525_143012.csv --skip-audio --skip-video
```

**What happens:**
1. Reads inventory CSV
2. For each file:
   - **Text files**: Extracts text (PDF, Word, TXT, Markdown)
   - **Images**: Sends to Moondream (vision LLM) for description
   - **Video**: Extracts 3 keyframes, analyzes with vision LLM
   - **Audio**: Transcribes with faster-whisper
   - **Data files**: Samples CSV/Excel headers
3. Sends extracted content to **Qwen 2.5 7B** for classification
4. Caches results in `llm_cache_v2.json` (can resume if interrupted)
5. Writes classified results

**Output files:**
- `classified_v2_20260525_153045.csv` — Inventory + AI tags

**New Columns:**
```
category: "Document" | "Image" | "Video" | "Code" | "Data" | ...
subcategory: "PDF" | "Academic Paper" | "Tutorial" | ...
tags: "ai, machine-learning, python" | ...
summary: "A 50-page paper on transformer attention mechanisms"
classifier: "vision_llm" | "text_llm" | "extension_rule"
intelligence_level: "high" | "medium" | "low"
```

**Duration Estimate:**
- 10K files: 1-2 hours
- 25K files: 2-4 hours (can be parallelized with `--workers 4+`)
- With GPU acceleration: 50% faster

**If interrupted:** Simply re-run the same command; it will resume from cache.

---

## Step 7: Run Phase 3 - Move Files (DRY-RUN FIRST!)

### DRY-RUN (Always do this first!)

```powershell
# This shows exactly what would happen WITHOUT moving anything
python file_mover.py classified_v2_20260525_153045.csv --kernel D:\KERNEL
```

**Review the output carefully:**
- Does the routing look correct?
- Are files going to the right buckets?
- Are there collisions or issues?

If something looks wrong, you can:
- **Adjust routing table** in `file_mover.py`
- **Re-run classification** with different tags
- **Manually fix CSV** if needed

### COMMIT MODE (Actually move files)

Once you're satisfied with the dry-run:

```powershell
# This actually moves/copies files
python file_mover.py classified_v2_20260525_153045.csv --kernel D:\KERNEL --commit

# Optional: Also delete originals after verification
python file_mover.py classified_v2_20260525_153045.csv --kernel D:\KERNEL --commit --delete-after-verify
```

**What happens:**
1. For each file in the classification CSV:
   - Determine destination folder based on category/subcategory
   - Copy file to destination with SHA-256 verification
   - If verification passes, optionally delete original
   - Log operation
2. Generates rollback script if needed

**Output files:**
- Files moved to `D:\KERNEL\01_Personal\`, `D:\KERNEL\02_Education_and_Learning\`, etc.
- `move_log_20260525_163045.csv` — Log of all operations
- `undo_20260525_163045.py` — Script to undo all moves

**If something goes wrong:**

```powershell
# Reverse all moves using the auto-generated undo script
python undo_20260525_163045.py
```

**Expected Output:**
```
────────────────────────────────────────────────────────────────
  KERNEL File Mover v1.0.0 — DRY RUN
────────────────────────────────────────────────────────────────
  Source CSV: classified_v2_20260525_153045.csv
  Target:    D:\KERNEL
  Mode:      DRY-RUN (no changes)

Files to move: 25,453
Plan:
  01_Personal/                      : 2,145 files
  02_Education_and_Learning/        : 5,634 files
  03_Reference/                     : 3,421 files
  04_Quick_Share/                   : 1,200 files
  05_Business_and_Projects/         : 8,956 files
  06_Media/                         : 3,421 files
  98_Backups/                       : 421 files
  99_Archive/                       : 255 files

Total size to move: 106.8 GB
Estimated time: 45-60 minutes
────────────────────────────────────────────────────────────────

Run with --commit to execute these moves.
```

---

## Step 8: Build Search Index (Phase 4)

```powershell
# Build FTS5 full-text search index
python file_index.py build classified_v2_20260525_153045.csv

# Optional: Add semantic search (slower to build, but more powerful searches)
python file_index.py build classified_v2_20260525_153045.csv --semantic
```

**Output files:**
- `kernel.db` — SQLite database with FTS5 index (~50-100 MB for 25K files)
- `kernel_chroma/` — ChromaDB embeddings (if `--semantic` used)

**Duration:** 5-10 minutes

---

## Step 9: Start Searching! (Phase 5)

```powershell
# Basic search
python search.py "pytorch weights"

# Filter by category
python search.py "report" --cat Document --ext pdf

# Date range
python search.py "2025" --after 2025-01-01 --before 2025-03-31

# Open result in Explorer
python search.py "campuspe internship" --open 1

# Copy file path to clipboard
python search.py "notes" --copy 1

# Interactive REPL
python search.py
```

---

## Production Setup (Advanced)

### Use PowerShell Alias for Quick Access

Add to your PowerShell profile (`$PROFILE`):

```powershell
function kfind {
    & "D:\theOrganiser\src\search.py" @args
}

function kaudit {
    & "D:\theOrganiser\src\file_auditor.py" @args
}
```

Then reload:
```powershell
. $PROFILE
kfind "pytorch"
```

### Automate with Windows Task Scheduler

Create a weekly maintenance task:

```powershell
# Create scheduled task to re-index weekly
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -File D:\theOrganiser\maintenance.ps1"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 2am
Register-ScheduledTask -Action $action -Trigger $trigger -TaskName "KERNEL Weekly Reindex" -Description "Rebuild KERNEL search index"
```

---

## Troubleshooting

### Phase 1: Audit runs slowly

**Solution**: Most of the time is MD5 hashing. You can:
- Increase workers: `--workers 16`
- Or skip hashing: `--skip-hash` (you won't get duplicate detection)

### Phase 2: "Connection refused" to Ollama

**Solution**: Make sure Ollama is running:
```powershell
ollama serve  # In a separate terminal
```

### Phase 2: Out of memory

**Solution**: Reduce parallel workers:
```powershell
python file_classifier_v2.py inventory_*.csv --workers 1
```

### Phase 3: "Destination already exists"

**Solution**: File mover auto-renames with suffix. It's safe and happens automatically. You'll see it in the move_log.

### Phase 4: "kernel.db is locked"

**Solution**: Close any open search.py processes:
```powershell
Get-Process python | Stop-Process -Force
python file_index.py build classified_v2_*.csv
```

### Can't find my file after moving

**Solution**: Search the index:
```powershell
python search.py "filename"
python search.py "keyword" --cat Document
```

---

## Next Steps

1. ✅ Complete all 5 phases
2. 📚 Read [ARCHITECTURE.md](ARCHITECTURE.md) for deep-dive
3. 🛠️ Customize routing table in `file_mover.py` if needed
4. 🔄 Set up automated re-indexing (optional)
5. 🚀 Consider GPU acceleration for Phase 2 (if available)

---

## Support & Issues

- 📖 Check [ARCHITECTURE.md](ARCHITECTURE.md) for detailed module docs
- 🐛 Review logs: `kernel.log` (if configured)
- 💬 Check comments in source code
- ↩️ Use `undo_*.py` script if anything goes wrong

---

## Quick Command Reference

```powershell
# Activate environment
.venv\Scripts\Activate.ps1

# Phase 1: Audit
python src/file_auditor.py D:\Data --log-level INFO

# Phase 2: Classify
python src/file_classifier_v2.py inventory_*.csv

# Phase 3: Dry-run move
python src/file_mover.py classified_v2_*.csv --kernel D:\KERNEL

# Phase 3: Commit moves
python src/file_mover.py classified_v2_*.csv --kernel D:\KERNEL --commit

# Phase 3: Undo moves
python undo_*.py

# Phase 4: Build index
python src/file_index.py build classified_v2_*.csv --semantic

# Phase 5: Search
python src/search.py "keyword" --cat Document --open 1

# Check Ollama
ollama list
ollama serve
```

---

## Performance Benchmarks

On a typical machine (RTX 3050 Ti, 16GB RAM, SSD):

| Phase | 10K Files | 25K Files | Notes |
|-------|-----------|-----------|-------|
| 1: Audit | 2 min | 5 min | Linear with file count |
| 2: Classify | 30 min | 2-3 hours | Can be parallelized |
| 3: Move | 10 min | 30 min | Depends on disk I/O |
| 4: Index | 2 min | 5 min | Builds FTS5 + semantic |
| 5: Search | <100ms | <100ms | Sub-second queries |

---

**Ready to start?** Begin with [Step 1](#step-1-verify-prerequisites)!
