
# KERNEL - The Intelligent Organiser

KERNEL is an autonomous digital file organization system that uses local AI to transform chaotic data into a structured, searchable, and intelligent taxonomy.

## 🎯 Quick Start: Unified CLI

The entire 5-phase pipeline can now be orchestrated from a single command:

```bash
# Show all available commands
python kernel.py --help

# Run complete pipeline (all 5 phases)
python kernel.py run-all --root ~/Documents --output KERNEL/

# Run individual phases
python kernel.py audit --root ~/Downloads --workers 4
python kernel.py classify --input inventory_*.csv
python kernel.py move --input classified_v2_*.csv --dry-run
python kernel.py index --input classified_v2_*.csv --enable-semantic
python kernel.py search "machine learning" --category Code --limit 20

# Show database statistics
python kernel.py status --database kernel.db

# Interactive search with filters
python kernel.py search "neural network" --category Document -e .pdf -e .txt --limit 10
```

**Log Output**: All operations log to `kernel.log` in structured JSON format for monitoring and debugging.

## 🚀 Recent Updates
- **Unified CLI**: Single entry point (`kernel.py`) for all phases with subcommands
- **Full Automation**: `run-all` command executes entire pipeline with one command
- **Comprehensive Logging**: Structured JSON logs for all phases with phase tracking
- **Parallel Processing**: Phase 2 now runs in parallel (up to 4 threads) using `ThreadPoolExecutor` for maximum speed.
- **Improved AI Models**: Upgraded to **Qwen 2.5 (7B)** for text/data and **Moondream** for vision (faster & more accurate).
- **Multimodal Support**: Now handles **Audio (faster-whisper)**, **Presentations (pptx)**, and **Multi-frame Video** extraction.
- **Professional Environment**: Fully managed `uv` virtual environment.

## 🧠 Design Philosophy & Modifications
1.  **Multimodal Awareness**: The system now "hears" audio, "sees" images/video, and "reads" docs/presentations.
2.  **Dynamic Taxonomy**: Buckets are discovered from content rather than being hardcoded.
3.  **Speed-First**: Parallel execution ensures your RTX 3050 Ti and CPU are fully utilized.
4.  **Local-First Privacy**: 100% offline via Ollama and local libraries.

## 📁 Project Structure
- `src/`: Core logic scripts and modules.
  - `kernel.py` - Unified CLI orchestrator (main entry point)
  - `file_auditor.py` - Phase 1: Directory scanning and duplicate detection
  - `file_classifier_v2.py` - Phase 2: Content extraction and AI classification
  - `file_mover.py` - Phase 3: Intelligent file routing with verification
  - `file_index.py` - Phase 4: Full-text and semantic search indexing
  - `search.py` - Phase 5: Query interface with REPL and filters
  - `config.py` - Configuration management (env vars or defaults)
  - `logger.py` - Structured JSON/text logging
  - `utils.py` - Shared utilities (retry logic, hashing, validation)
  - `performance.py` - Performance profiling and monitoring
  - `webui.py` - Flask real-time dashboard (optional)
- `tests/`: Comprehensive test suite (75+ tests)
- `output/`: The destination for your organized files.
- `takeout-*/`: Source data folders from Google Takeout.
- `.venv/`: Managed Python environment.

## 🛠 Pipeline Workflow

### 1. Audit (Phase 1)
**Command**: `python kernel.py audit --root <path> --workers 4`
Scans all input directories, performs MD5 hashing for duplicate detection, and generates a master inventory.
- **Status**: ✅ Completed.
- **Stats**: 25,393 files | 106.6 GB | 5,261 Duplicates.

### 2. Intelligent Classification (Phase 2)
**Command**: `python kernel.py classify --input inventory_*.csv`
The "Brain" of the system. It goes through the inventory and:
- **Texts**: Reads PDFs/Docs for context.
- **Images**: Uses Vision models to describe photos/scans.
- **Videos**: Extracts keyframes for visual analysis.
- **Data**: Samples CSV/Excel headers to understand datasets.

### 3. Taxonomy Discovery (Phase 2.5)
The model analyzes the distribution of file summaries and proposes a finalized folder structure.

### 4. Verified Move (Phase 3)
**Command**: `python kernel.py move --input classified_v2_*.csv --dry-run` (or add `--commit` to execute)
Routes files into the discovered buckets with SHA-256 verification and rollback safety.

### 5. Full-Text Indexing (Phase 4)
**Command**: `python kernel.py index --input classified_v2_*.csv`
Builds SQLite FTS5 database with optional semantic search via ChromaDB.

### 6. Advanced Search (Phase 5)
**Command**: `python kernel.py search "your query" --category Code -e .py --limit 20`
Query indexed files with category/extension/date filters, color-coded output, and JSON export.

## 💻 Command Reference

### Unified Pipeline Commands
```powershell
# Full automation (all 5 phases)
python kernel.py run-all --root C:\Users\evion\Documents --output KERNEL\

# Individual phases
python kernel.py audit --root C:\path\to\scan --workers 4
python kernel.py classify --input inventory_20250526_*.csv --model qwen2.5:7b
python kernel.py move --input classified_v2_*.csv --kernel-root KERNEL --dry-run
python kernel.py index --input classified_v2_*.csv --enable-semantic
python kernel.py search "query" --mode keyword --limit 20

# Advanced search
python kernel.py search "neural network" --category Code --extension py txt --after 2025-01-01
python kernel.py search "database" --mode semantic --limit 10
python kernel.py search "" --category Document --mode compact  # Browse all docs

# System info
python kernel.py status --database kernel.db
python kernel.py --help  # Show full help

### Environment Setup
```powershell
# Create environment
uv venv .venv

# Install dependencies
uv pip install pymupdf python-docx requests tqdm chromadb opencv-python Pillow pandas openpyxl
```

### Execution Commands

#### 1. Audit (Full Scan)
```powershell
# Scans takeout folders and creates inventory
python src/file_auditor.py takeout-20260501T140816Z-3-001 takeout-20260501T140816Z-3-002 takeout-20260501T140816Z-3-003
```

#### 2. Intelligent Classification (The Brain)
```powershell
# Runs parallel AI classification (Audio, Video, Images, Docs)
# It automatically resumes from where it left off using llm_cache_v2.json
.venv\Scripts\python src/file_classifier_v2.py inventory_20260502_144608.csv
```

#### 3. Verify Parallel Execution
```powershell
# Run on a small test subset to verify threading and models
.venv\Scripts\python src/file_classifier_v2.py test_inventory.csv
```

### AI Model Management (Ollama)
```powershell
ollama pull qwen2.5:7b
ollama pull moondream
```

---

## 🧹 Starting from Scratch (Nuclear Option)
If you want to wipe everything and start the entire process over from the beginning:

1. **Reset Ollama**: 
   Right-click the Ollama icon in your taskbar tray and select **Quit**. Then start it again. This clears any hung models from your GPU memory.

2. **Clean Project Files**:
   Run this command to delete the cache and all previous outputs:
   ```powershell
   Remove-Item llm_cache_v2.json, classified_v2_*.csv, inventory_*.csv, duplicates_*.csv -ErrorAction SilentlyContinue
   Remove-Item output/* -Recurse -Force -ErrorAction SilentlyContinue
   ```

3. **Restart Pipeline**:
   Follow the **Execution Commands** above in order (Audit -> Classify -> Move).

---
*Created by Antigravity AI Coding Assistant*

## Repository Standardization

This repository was standardized on 2026-09-05 under the ownership of [TheClairvoyantBeing](https://github.com/TheClairvoyantBeing).

### Changes applied

- Added a consistent `.gitignore` hygiene section covering IDE metadata (`.idea/`, `.vscode/`), Python caches, Node dependencies, build output, virtual environments, coverage output, `.env` files, and `reviews.md`.
- Ensured `requirements.txt` exists. Existing dependency declarations were preserved; repositories without detected Python dependencies contain a clearly marked placeholder.
- Standardized the repository license to the GNU Affero General Public License v3 (AGPLv3), with TheClairvoyantBeing as the copyright holder. AGPLv3 requires corresponding source to remain available when covered software is distributed or provided as a network service.
- This section records the repository-level maintenance changes; existing project-specific setup, usage, architecture, and development documentation remains above.
