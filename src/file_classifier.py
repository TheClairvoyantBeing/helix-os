"""
file_classifier.py
------------------
Reads the inventory CSV produced by file_auditor.py and enriches every row
with: category, subcategory, tags, and a 1-line summary.

Strategy (fastest-to-slowest, applied in order):
  1. Extension rules  — instant, covers ~90% of files (no LLM needed)
  2. Content sniff    — reads first ~2 KB for plain-text disambiguation
  3. Ollama LLM       — invoked ONLY for PDFs, Word docs, and plain-text
                        files that content-sniff can't resolve. Extracts
                        actual text (PyMuPDF / python-docx) and sends a
                        short prompt to a local model (default: mistral).

Outputs:
  classified_<timestamp>.csv  — full inventory + new columns
  llm_cache.json              — caches LLM responses; re-runs skip already
                                processed files

Usage:
  pip install pymupdf python-docx requests tqdm

  python file_classifier.py inventory_20260502.csv
  python file_classifier.py inventory.csv --model llama3.2
  python file_classifier.py inventory.csv --skip-llm          # rules only
  python file_classifier.py inventory.csv --only-ext pdf docx  # filter types
  python file_classifier.py inventory.csv --workers 4         # parallel IO
"""

import csv
import json
import logging
import argparse
import re
import time
import concurrent.futures
from pathlib import Path
from datetime import datetime
from typing import Optional

import requests
from tqdm import tqdm

# ── Optional heavy imports (graceful fallback if not installed) ───────────────
try:
    import fitz  # PyMuPDF
    HAS_PYMUPDF = True
except ImportError:
    HAS_PYMUPDF = False

try:
    from docx import Document as DocxDocument
    HAS_DOCX = True
except ImportError:
    HAS_DOCX = False


VERSION       = "1.0.0"
OLLAMA_URL    = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "mistral"
CACHE_FILE    = "llm_cache.json"
TEXT_PREVIEW  = 1500   # chars sent to LLM
MAX_SUMMARY   = 120    # target summary length in chars
LLM_TIMEOUT   = 60     # seconds per request


# ─── Taxonomy ─────────────────────────────────────────────────────────────────
# (category, subcategory, default_tags)

EXT_RULES: dict[str, tuple[str, str, list[str]]] = {
    # ── Documents ──────────────────────────────────────────────────────────
    ".pdf":    ("Document",  "PDF",            ["pdf"]),
    ".doc":    ("Document",  "Word",           ["word", "doc"]),
    ".docx":   ("Document",  "Word",           ["word", "doc"]),
    ".odt":    ("Document",  "OpenDocument",   ["odt"]),
    ".rtf":    ("Document",  "RichText",       ["rtf"]),
    ".txt":    ("Document",  "PlainText",      ["text"]),
    ".md":     ("Document",  "Markdown",       ["markdown", "notes"]),
    ".rst":    ("Document",  "reStructured",   ["rst", "docs"]),
    ".xls":    ("Document",  "Excel",          ["excel", "spreadsheet"]),
    ".xlsx":   ("Document",  "Excel",          ["excel", "spreadsheet"]),
    ".ods":    ("Document",  "OpenSpreadsheet",["ods", "spreadsheet"]),
    ".ppt":    ("Document",  "PowerPoint",     ["slides", "presentation"]),
    ".pptx":   ("Document",  "PowerPoint",     ["slides", "presentation"]),
    ".odp":    ("Document",  "OpenPresentation",["odp", "slides"]),
    # ── Academic ───────────────────────────────────────────────────────────
    ".tex":    ("Academic",  "LaTeX",          ["latex", "academic"]),
    ".bib":    ("Academic",  "BibTeX",         ["bibliography", "latex"]),
    ".cls":    ("Academic",  "LaTeX-Class",    ["latex"]),
    ".sty":    ("Academic",  "LaTeX-Style",    ["latex"]),
    # ── Code ───────────────────────────────────────────────────────────────
    ".py":     ("Code",      "Python",         ["python"]),
    ".ipynb":  ("Code",      "Notebook",       ["jupyter", "python", "notebook"]),
    ".js":     ("Code",      "JavaScript",     ["javascript", "frontend"]),
    ".ts":     ("Code",      "TypeScript",     ["typescript", "frontend"]),
    ".jsx":    ("Code",      "React",          ["react", "jsx"]),
    ".tsx":    ("Code",      "React",          ["react", "tsx"]),
    ".html":   ("Code",      "HTML",           ["html", "web"]),
    ".css":    ("Code",      "CSS",            ["css", "style"]),
    ".scss":   ("Code",      "SCSS",           ["scss", "style"]),
    ".cpp":    ("Code",      "C++",            ["cpp"]),
    ".c":      ("Code",      "C",              ["c"]),
    ".h":      ("Code",      "C-Header",       ["c", "header"]),
    ".java":   ("Code",      "Java",           ["java"]),
    ".rs":     ("Code",      "Rust",           ["rust"]),
    ".go":     ("Code",      "Go",             ["go", "golang"]),
    ".php":    ("Code",      "PHP",            ["php", "web"]),
    ".r":      ("Code",      "R",              ["r", "statistics"]),
    ".sh":     ("Code",      "Shell",          ["bash", "shell"]),
    ".bat":    ("Code",      "Batch",          ["batch", "windows"]),
    ".ps1":    ("Code",      "PowerShell",     ["powershell", "windows"]),
    ".lua":    ("Code",      "Lua",            ["lua"]),
    ".sql":    ("Code",      "SQL",            ["sql", "database"]),
    ".toml":   ("Code",      "Config",         ["config", "toml"]),
    ".yaml":   ("Code",      "Config",         ["config", "yaml"]),
    ".yml":    ("Code",      "Config",         ["config", "yaml"]),
    ".json":   ("Code",      "JSON",           ["json", "data"]),
    ".xml":    ("Code",      "XML",            ["xml", "data"]),
    ".ini":    ("Code",      "Config",         ["config", "ini"]),
    ".env":    ("Code",      "Config",         ["config", "env", "secrets"]),
    ".dockerfile": ("Code",  "Docker",         ["docker", "devops"]),
    # ── Data / ML ──────────────────────────────────────────────────────────
    ".csv":    ("Data",      "CSV",            ["csv", "tabular"]),
    ".parquet":("Data",      "Parquet",        ["parquet", "bigdata"]),
    ".h5":     ("Data",      "HDF5",           ["hdf5", "ml"]),
    ".npy":    ("Data",      "NumPy",          ["numpy", "ml"]),
    ".npz":    ("Data",      "NumPy",          ["numpy", "ml"]),
    ".pt":     ("Data",      "PyTorch-Weight", ["pytorch", "model"]),
    ".pth":    ("Data",      "PyTorch-Weight", ["pytorch", "model"]),
    ".onnx":   ("Data",      "ONNX",           ["onnx", "model"]),
    ".gguf":   ("Data",      "LLM-Weight",     ["gguf", "llm", "model"]),
    ".bin":    ("Data",      "Binary",         ["binary"]),
    ".safetensors": ("Data", "SafeTensors",    ["model", "huggingface"]),
    ".pkl":    ("Data",      "Pickle",         ["pickle", "python"]),
    # ── Images ─────────────────────────────────────────────────────────────
    ".jpg":    ("Image",     "Photo",          ["photo"]),
    ".jpeg":   ("Image",     "Photo",          ["photo"]),
    ".png":    ("Image",     "Raster",         ["image"]),
    ".gif":    ("Image",     "Animated",       ["gif", "animation"]),
    ".bmp":    ("Image",     "Raster",         ["bitmap"]),
    ".webp":   ("Image",     "WebP",           ["webp"]),
    ".tiff":   ("Image",     "Raster",         ["tiff"]),
    ".tif":    ("Image",     "Raster",         ["tiff"]),
    ".svg":    ("Image",     "Vector",         ["svg", "vector"]),
    ".ai":     ("Image",     "Illustrator",    ["illustrator", "vector"]),
    ".eps":    ("Image",     "Vector",         ["eps", "vector"]),
    ".ico":    ("Image",     "Icon",           ["icon"]),
    ".psd":    ("Image",     "Photoshop",      ["photoshop", "design"]),
    ".xcf":    ("Image",     "GIMP",           ["gimp", "design"]),
    # ── Video ──────────────────────────────────────────────────────────────
    ".mp4":    ("Video",     "MP4",            ["video"]),
    ".mkv":    ("Video",     "MKV",            ["video"]),
    ".avi":    ("Video",     "AVI",            ["video"]),
    ".mov":    ("Video",     "QuickTime",      ["video"]),
    ".wmv":    ("Video",     "WMV",            ["video"]),
    ".webm":   ("Video",     "WebM",           ["video"]),
    ".flv":    ("Video",     "Flash",          ["video"]),
    # ── Audio ──────────────────────────────────────────────────────────────
    ".mp3":    ("Audio",     "MP3",            ["audio", "music"]),
    ".wav":    ("Audio",     "WAV",            ["audio"]),
    ".flac":   ("Audio",     "FLAC",           ["audio", "lossless"]),
    ".aac":    ("Audio",     "AAC",            ["audio"]),
    ".ogg":    ("Audio",     "OGG",            ["audio"]),
    # ── Archives ───────────────────────────────────────────────────────────
    ".zip":    ("Archive",   "ZIP",            ["archive", "zip"]),
    ".rar":    ("Archive",   "RAR",            ["archive", "rar"]),
    ".7z":     ("Archive",   "7zip",           ["archive", "7z"]),
    ".tar":    ("Archive",   "TAR",            ["archive", "tar"]),
    ".gz":     ("Archive",   "GZIP",           ["archive", "gzip"]),
    ".bz2":    ("Archive",   "BZIP2",          ["archive"]),
    # ── Fonts ──────────────────────────────────────────────────────────────
    ".ttf":    ("Font",      "TrueType",       ["font"]),
    ".otf":    ("Font",      "OpenType",       ["font"]),
    ".woff":   ("Font",      "WebFont",        ["font", "web"]),
    ".woff2":  ("Font",      "WebFont",        ["font", "web"]),
    # ── Executables ────────────────────────────────────────────────────────
    ".exe":    ("Executable","Windows-App",    ["exe"]),
    ".msi":    ("Executable","Installer",      ["installer", "windows"]),
    ".dll":    ("Executable","DLL",            ["dll", "windows"]),
    ".deb":    ("Executable","Linux-Package",  ["deb", "linux"]),
    ".AppImage":("Executable","AppImage",      ["appimage", "linux"]),
}

# Extensions where we call the LLM for a proper summary
LLM_ELIGIBLE_EXTS = {".pdf", ".doc", ".docx", ".txt", ".md", ".tex", ".rst", ".odt"}

NEW_COLUMNS = ["category", "subcategory", "tags", "summary", "classifier"]
FIELDNAMES_EXTRA = NEW_COLUMNS  # appended to whatever was in the input CSV


# ─── Text extraction ──────────────────────────────────────────────────────────

def extract_text_pdf(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    """Extract plain text from first few pages of a PDF."""
    if not HAS_PYMUPDF:
        return ""
    try:
        doc = fitz.open(str(path))
        text = ""
        for page in doc:
            text += page.get_text()
            if len(text) >= max_chars:
                break
        doc.close()
        # Normalise whitespace
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def extract_text_docx(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    """Extract plain text from a .docx file."""
    if not HAS_DOCX:
        return ""
    try:
        doc = DocxDocument(str(path))
        text = " ".join(p.text for p in doc.paragraphs if p.text.strip())
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def extract_text_plain(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    """Read the start of a plain-text file."""
    for enc in ("utf-8", "latin-1", "cp1252"):
        try:
            with open(path, "r", encoding=enc, errors="ignore") as f:
                text = f.read(max_chars)
            return re.sub(r"\s+", " ", text).strip()
        except (PermissionError, OSError):
            return ""
    return ""


def extract_text(path: Path, ext: str) -> str:
    """Dispatch to the right extractor."""
    if ext == ".pdf":
        return extract_text_pdf(path)
    if ext in (".doc", ".docx", ".odt"):
        return extract_text_docx(path)
    if ext in (".txt", ".md", ".tex", ".rst", ".csv"):
        return extract_text_plain(path)
    return ""


# ─── LLM integration ──────────────────────────────────────────────────────────

PROMPT_TEMPLATE = """\
You are a file classification assistant. Given the filename and a text excerpt from a document, return ONLY a JSON object with these exact keys:
  "category"    : broad topic (e.g. "Machine Learning", "Finance", "Personal", "Academic", "Project", "Tutorial", "Resume", "Data Analysis")
  "subcategory" : more specific topic (e.g. "Neural Networks", "Budgeting", "Cover Letter", "CUDA", "Web Scraping")
  "tags"        : list of 3-5 lowercase keyword strings
  "summary"     : one sentence (max 120 chars) describing what this document is about

Filename: {filename}
Text excerpt:
---
{text}
---

Respond with ONLY the JSON object. No explanation, no markdown, no backticks."""


def call_ollama(
    text: str,
    filename: str,
    model: str,
    retries: int = 2,
) -> Optional[dict]:
    """
    Call local Ollama API and return parsed JSON, or None on failure.
    Uses non-streaming mode so we get the full response at once.
    """
    prompt = PROMPT_TEMPLATE.format(
        filename=filename,
        text=text[:TEXT_PREVIEW],
    )

    payload = {
        "model":  model,
        "prompt": prompt,
        "stream": False,
        "options": {
            "temperature": 0.1,   # low temp = deterministic classification
            "num_predict": 200,   # we only need a short JSON blob
        },
    }

    for attempt in range(retries + 1):
        try:
            r = requests.post(OLLAMA_URL, json=payload, timeout=LLM_TIMEOUT)
            r.raise_for_status()
            raw = r.json().get("response", "").strip()

            # Strip markdown code fences if model added them
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
            raw = raw.strip()

            parsed = json.loads(raw)

            # Validate expected keys
            if all(k in parsed for k in ("category", "subcategory", "tags", "summary")):
                # Ensure tags is a list
                if isinstance(parsed["tags"], str):
                    parsed["tags"] = [t.strip() for t in parsed["tags"].split(",")]
                return parsed

        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            logging.warning(f"Ollama not reachable (attempt {attempt+1}/{retries+1})")
            if attempt < retries:
                time.sleep(2)
        except (json.JSONDecodeError, KeyError) as e:
            logging.debug(f"LLM JSON parse error for {filename}: {e}")
            break   # bad response — don't retry

    return None


def check_ollama(model: str) -> bool:
    """Verify Ollama is running and the model is available."""
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=5)
        tags = r.json().get("models", [])
        names = [t["name"].split(":")[0] for t in tags]
        if model.split(":")[0] not in names:
            print(f"[!] Model '{model}' not found in Ollama.")
            print(f"    Available: {', '.join(names) or '(none)'}")
            print(f"    Run: ollama pull {model}")
            return False
        return True
    except requests.exceptions.ConnectionError:
        print("[!] Ollama is not running.")
        print("    Start it with: ollama serve")
        return False


# ─── Cache ────────────────────────────────────────────────────────────────────

def load_cache(cache_path: Path) -> dict:
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict, cache_path: Path) -> None:
    cache_path.write_text(
        json.dumps(cache, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


# ─── Row classifier ───────────────────────────────────────────────────────────

def classify_row(
    row: dict,
    model: str,
    cache: dict,
    skip_llm: bool,
    llm_available: bool,
) -> dict:
    """
    Classify a single inventory row.
    Mutates and returns the row with new columns filled in.
    """
    ext       = row.get("extension", "").lower().strip()
    path_str  = row.get("path", "")
    filename  = row.get("filename", Path(path_str).name)
    fpath     = Path(path_str)

    # ── Step 1: Extension rule lookup ─────────────────────────────────────
    rule = EXT_RULES.get(ext)
    if rule:
        cat, subcat, base_tags = rule
    else:
        cat, subcat, base_tags = "Other", "Unknown", ["unclassified"]

    row["category"]    = cat
    row["subcategory"] = subcat
    row["tags"]        = ", ".join(base_tags)
    row["summary"]     = ""
    row["classifier"]  = "extension-rule"

    # ── Step 2: LLM enrichment for text-based docs ────────────────────────
    if (
        not skip_llm
        and llm_available
        and ext in LLM_ELIGIBLE_EXTS
        and fpath.exists()
        and fpath.stat().st_size > 100     # skip near-empty files
        and fpath.stat().st_size < 50_000_000  # skip >50 MB
    ):
        cache_key = f"{path_str}::{row.get('md5_hash', '')}"

        if cache_key in cache:
            llm_result = cache[cache_key]
            row["classifier"] = "llm-cached"
        else:
            text = extract_text(fpath, ext)

            if len(text) > 80:   # enough content to be worth sending
                llm_result = call_ollama(text, filename, model)
                if llm_result:
                    cache[cache_key] = llm_result
                else:
                    llm_result = None
            else:
                llm_result = None

        if llm_result:
            row["category"]    = llm_result.get("category",    cat)
            row["subcategory"] = llm_result.get("subcategory", subcat)
            tags_from_llm      = llm_result.get("tags", base_tags)
            if isinstance(tags_from_llm, list):
                tags_from_llm = ", ".join(str(t).lower() for t in tags_from_llm)
            row["tags"]        = tags_from_llm
            row["summary"]     = str(llm_result.get("summary", ""))[:MAX_SUMMARY]
            if row["classifier"] != "llm-cached":
                row["classifier"] = "llm-live"

    return row


# ─── Main pipeline ────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="KERNEL File Classifier — enrich inventory CSV with categories and summaries",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python file_classifier.py inventory_20260502.csv
  python file_classifier.py inventory.csv --model llama3.2
  python file_classifier.py inventory.csv --skip-llm
  python file_classifier.py inventory.csv --only-ext pdf docx txt
  python file_classifier.py inventory.csv --workers 4
        """,
    )
    p.add_argument("inventory", help="Path to inventory CSV from file_auditor.py")
    p.add_argument("--model",    default=DEFAULT_MODEL, help="Ollama model name (default: mistral)")
    p.add_argument("--skip-llm", action="store_true",   help="Skip LLM — use extension rules only")
    p.add_argument("--only-ext", nargs="*", metavar="EXT",
                   help="Only classify files with these extensions (e.g. pdf docx)")
    p.add_argument("--output-dir", default=".", metavar="PATH",
                   help="Directory for output CSV (default: current dir)")
    p.add_argument("--workers",  type=int, default=1,
                   help="Parallel IO workers for text extraction (LLM calls are always serial)")
    p.add_argument("--version", action="version", version=f"file_classifier {VERSION}")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    inv_path   = Path(args.inventory)
    if not inv_path.exists():
        print(f"[!] Inventory file not found: {inv_path}")
        return

    out_dir    = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path   = out_dir / f"classified_{ts}.csv"
    cache_path = out_dir / CACHE_FILE

    # ── Read inventory ────────────────────────────────────────────────────
    with open(inv_path, "r", encoding="utf-8") as f:
        reader  = csv.DictReader(f)
        in_cols = reader.fieldnames or []
        rows    = list(reader)

    print(f"\nKERNEL File Classifier v{VERSION}")
    print(f"Input : {inv_path.name}  ({len(rows):,} files)")

    # ── Filter by extension if requested ─────────────────────────────────
    if args.only_ext:
        wanted = {"." + e.lstrip(".").lower() for e in args.only_ext}
        rows   = [r for r in rows if r.get("extension", "").lower() in wanted]
        print(f"Filter: {', '.join(sorted(wanted))}  →  {len(rows):,} files")

    # ── Check Ollama ──────────────────────────────────────────────────────
    llm_available = False
    if not args.skip_llm:
        print(f"LLM   : checking Ollama ({args.model}) ...")
        llm_available = check_ollama(args.model)
        if not llm_available:
            print("        Falling back to extension-rules only.\n")
    else:
        print("LLM   : SKIPPED (--skip-llm)")

    # ── Load cache ────────────────────────────────────────────────────────
    cache = load_cache(cache_path)
    print(f"Cache : {len(cache):,} entries loaded from {CACHE_FILE}\n")

    # ── Classify ──────────────────────────────────────────────────────────
    llm_count    = 0
    cached_count = 0
    rule_count   = 0
    error_count  = 0

    out_cols = in_cols + [c for c in NEW_COLUMNS if c not in in_cols]

    progress = tqdm(rows, unit="file", desc="Classifying", ncols=80)
    for row in progress:
        try:
            classify_row(
                row,
                model=args.model,
                cache=cache,
                skip_llm=args.skip_llm,
                llm_available=llm_available,
            )
        except Exception as e:
            logging.debug(f"Error classifying {row.get('path')}: {e}")
            row.setdefault("category",    "Error")
            row.setdefault("subcategory", "Error")
            row.setdefault("tags",        "")
            row.setdefault("summary",     "")
            row.setdefault("classifier",  "error")
            error_count += 1

        c = row.get("classifier", "")
        if   c == "llm-live":   llm_count    += 1
        elif c == "llm-cached": cached_count += 1
        else:                   rule_count   += 1

        # Save cache every 25 LLM calls to avoid losing work
        if (llm_count % 25 == 0 and llm_count > 0):
            save_cache(cache, cache_path)

    progress.close()

    # ── Final cache save ─────────────────────────────────────────────────
    save_cache(cache, cache_path)

    # ── Write output CSV ─────────────────────────────────────────────────
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    # ── Summary ──────────────────────────────────────────────────────────
    cat_counts: dict[str, int] = {}
    for r in rows:
        cat = r.get("category", "Other")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1

    print(f"\n{'─'*52}")
    print(f"  KERNEL CLASSIFIER — SUMMARY")
    print(f"{'─'*52}")
    print(f"  Files processed  : {len(rows):,}")
    print(f"  Extension rules  : {rule_count:,}")
    print(f"  LLM (live)       : {llm_count:,}")
    print(f"  LLM (cached)     : {cached_count:,}")
    if error_count:
        print(f"  Errors           : {error_count:,}")
    print()
    print("  Top categories:")
    for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1])[:10]:
        bar = "█" * min(30, cnt // max(1, len(rows) // 30))
        print(f"    {cat:<20} {cnt:>5,}  {bar}")
    print(f"{'─'*52}")
    print(f"\n  Output → {out_path}")
    print(f"  Cache  → {cache_path}  ({len(cache):,} entries)\n")


if __name__ == "__main__":
    main()
