
# KERNEL - The Intelligent Organiser

KERNEL is an autonomous digital file organization system that uses local AI to transform chaotic data into a structured, searchable, and intelligent taxonomy.

## 🚀 Recent Updates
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
- `src/`: Core logic scripts.
- `output/`: The destination for your organized files.
- `takeout-*/`: Source data folders from Google Takeout.
- `.venv/`: Managed Python environment.

## 🛠 Pipeline Workflow

### 1. Audit (Phase 1)
**Script**: `src/file_auditor.py`
Scans all input directories, performs MD5 hashing for duplicate detection, and generates a master inventory.
- **Status**: ✅ Completed.
- **Stats**: 25,393 files | 106.6 GB | 5,261 Duplicates.

### 2. Intelligent Classification (Phase 2)
**Script**: `src/file_classifier_v2.py`
The "Brain" of the system. It goes through the inventory and:
- **Texts**: Reads PDFs/Docs for context.
- **Images**: Uses Vision models to describe photos/scans.
- **Videos**: Extracts keyframes for visual analysis.
- **Data**: Samples CSV/Excel headers to understand datasets.

### 3. Taxonomy Discovery (Phase 2.5)
The model analyzes the distribution of file summaries and proposes a finalized folder structure.

### 4. Verified Move (Phase 3)
**Script**: `src/file_mover.py`
Routes files into the discovered buckets with SHA-256 verification and rollback safety.

## 💻 Command Reference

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
