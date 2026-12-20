"""
file_classifier_v2.py
---------------------
Multimodal intelligent file classifier for KERNEL Phase 2.

Analyzes files using Ollama AI with support for:
  - Text files (PDF, DOCX, TXT, MD, PPTX)
  - Images (with vision model)
  - Data files (CSV, Excel, JSON, Parquet)
  - Videos (frame extraction + analysis)
  - Audio (transcription + analysis)

Features:
  - Structured logging with JSON format
  - Performance monitoring and profiling
  - Error handling with exponential backoff retry
  - LLM response caching
  - Configurable models and timeouts
  - Type hints throughout

Usage:
    python file_classifier_v2.py inventory_*.csv
    python file_classifier_v2.py inventory.csv --model qwen2.5:7b --workers 4
    python file_classifier_v2.py inventory.csv --output classified.csv --log-level DEBUG
"""

import csv
import json
import argparse
import re
import base64
import threading
import concurrent.futures
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Any
from concurrent.futures import ThreadPoolExecutor

import requests
from tqdm import tqdm

# Optional heavy imports
try: import fitz; HAS_PYMUPDF = True
except ImportError: HAS_PYMUPDF = False
try: from docx import Document as DocxDocument; HAS_DOCX = True
except ImportError: HAS_DOCX = False
try: from PIL import Image as PILImage; HAS_PILLOW = True
except ImportError: HAS_PILLOW = False
try: import cv2; HAS_OPENCV = True
except ImportError: HAS_OPENCV = False
try: import pandas as pd; HAS_PANDAS = True
except ImportError: HAS_PANDAS = False
try: from pptx import Presentation; HAS_PPTX = True
except ImportError: HAS_PPTX = False
try: from faster_whisper import WhisperModel; HAS_WHISPER = True
except ImportError: HAS_WHISPER = False

from config import Config
from logger import get_logger
from utils import retry, read_json, write_json
from performance import time_it, ProfileSection, get_metrics

log = get_logger(__name__)

VERSION = "2.0.0"
NEW_COLUMNS = ["category", "subcategory", "tags", "summary", "classifier", "intelligence_level"]

# File type mappings
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
DATA_EXTS = {".csv", ".xlsx", ".xls", ".parquet", ".json"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".txt", ".md", ".tex", ".rst", ".pptx"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".mka"}


# ─── Text Extraction ──────────────────────────────────────────────────────────

@time_it(threshold=2.0)
def extract_text_pdf(path: Path, max_chars: int = Config.TEXT_PREVIEW_CHARS) -> str:
    """Extract text from PDF files using PyMuPDF."""
    if not HAS_PYMUPDF:
        log.debug(f"PyMuPDF not available: {path.name}")
        return ""
    
    try:
        doc = fitz.open(str(path))
        text = ""
        try:
            for page in doc:
                text += page.get_text()
                if len(text) >= max_chars:
                    break
        finally:
            doc.close()
        
        text = re.sub(r"\s+", " ", text).strip()[:max_chars]
        log.debug(f"Extracted {len(text)} chars from PDF: {path.name}")
        return text
    
    except Exception as e:
        log.warning(f"PDF extraction failed for {path.name}: {e}")
        return ""


@time_it(threshold=1.5)
def extract_text_docx(path: Path, max_chars: int = Config.TEXT_PREVIEW_CHARS) -> str:
    """Extract text from DOCX files."""
    if not HAS_DOCX:
        log.debug(f"python-docx not available: {path.name}")
        return ""
    
    try:
        doc = DocxDocument(str(path))
        text = " ".join(p.text for p in doc.paragraphs if p.text.strip())
        text = re.sub(r"\s+", " ", text).strip()[:max_chars]
        log.debug(f"Extracted {len(text)} chars from DOCX: {path.name}")
        return text
    except Exception as e:
        log.warning(f"DOCX extraction failed for {path.name}: {e}")
        return ""


@time_it(threshold=1.0)
def extract_text_plain(path: Path, max_chars: int = Config.TEXT_PREVIEW_CHARS) -> str:
    """Extract text from plain text files with encoding detection."""
    for encoding in ("utf-8", "latin-1", "cp1252"):
        try:
            with open(path, "r", encoding=encoding, errors="ignore") as f:
                text = f.read(max_chars)
            
            text = re.sub(r"\s+", " ", text).strip()
            log.debug(f"Extracted {len(text)} chars from {path.name}")
            return text
        except Exception:
            continue
    
    log.warning(f"Could not extract text from {path.name}")
    return ""


@time_it(threshold=1.5)
def extract_text_pptx(path: Path, max_chars: int = Config.TEXT_PREVIEW_CHARS) -> str:
    """Extract text from PowerPoint presentations."""
    if not HAS_PPTX:
        log.debug(f"python-pptx not available: {path.name}")
        return ""
    
    try:
        prs = Presentation(str(path))
        text = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    text.append(shape.text)
        
        full_text = " ".join(text)
        full_text = re.sub(r"\s+", " ", full_text).strip()[:max_chars]
        log.debug(f"Extracted {len(full_text)} chars from PPTX: {path.name}")
        return full_text
    except Exception as e:
        log.warning(f"PPTX extraction failed for {path.name}: {e}")
        return ""


def extract_text(path: Path, ext: str) -> str:
    """Extract text from a file based on extension."""
    if ext == ".pdf":
        return extract_text_pdf(path)
    elif ext in (".doc", ".docx", ".odt"):
        return extract_text_docx(path)
    elif ext == ".pptx":
        return extract_text_pptx(path)
    elif ext in (".txt", ".md", ".tex", ".rst"):
        return extract_text_plain(path)
    
    return ""


# ─── Multimodal Helpers ───────────────────────────────────────────────────────

def encode_image(image_path: Path) -> str:
    """Encode image to base64 for API transmission."""
    try:
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode('utf-8')
    except Exception as e:
        log.error(f"Failed to encode image {image_path.name}: {e}")
        return ""


@time_it(threshold=5.0)
def extract_video_frames(video_path: Path, num_frames: int = 3) -> List[str]:
    """Extract keyframes from video using OpenCV."""
    if not HAS_OPENCV:
        log.debug(f"OpenCV not available: {video_path.name}")
        return []
    
    frames_b64 = []
    try:
        cap = cv2.VideoCapture(str(video_path))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        
        if total_frames <= 0:
            log.warning(f"Video has no frames: {video_path.name}")
            cap.release()
            return []
        
        positions = [0.2, 0.5, 0.8]
        for pos in positions:
            frame_idx = int(total_frames * pos)
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            success, frame = cap.read()
            
            if success:
                frame = cv2.resize(frame, (512, 512), interpolation=cv2.INTER_AREA)
                _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                frames_b64.append(base64.b64encode(buffer).decode('utf-8'))
        
        cap.release()
        log.debug(f"Extracted {len(frames_b64)} frames from video: {video_path.name}")
    
    except Exception as e:
        log.warning(f"Video extraction failed for {video_path.name}: {e}")
    
    return frames_b64


_whisper_model = None
_whisper_lock = threading.Lock()


@time_it(threshold=10.0)
def transcribe_audio(path: Path, duration_limit: int = 60) -> str:
    """Transcribe audio file using Faster-Whisper."""
    global _whisper_model
    
    if not HAS_WHISPER:
        log.debug(f"Faster-Whisper not available: {path.name}")
        return ""
    
    try:
        with _whisper_lock:
            if _whisper_model is None:
                log.info("Loading Whisper model...")
                _whisper_model = WhisperModel(Config.WHISPER_MODEL, device="cpu", compute_type="int8")
        
        segments, _ = _whisper_model.transcribe(str(path), duration=duration_limit)
        text = " ".join([segment.text for segment in segments]).strip()
        log.debug(f"Transcribed {len(text)} chars from audio: {path.name}")
        return text
    
    except Exception as e:
        log.warning(f"Audio transcription failed for {path.name}: {e}")
        return ""


def analyze_data_file(path: Path) -> str:
    """Analyze data file structure (CSV, Excel, JSON, etc.)."""
    if not HAS_PANDAS:
        log.debug(f"Pandas not available: {path.name}")
        return f"Data file: {path.suffix}"
    
    ext = path.suffix.lower()
    try:
        if ext == ".csv":
            df = pd.read_csv(path, nrows=5)
        elif ext in (".xls", ".xlsx"):
            df = pd.read_excel(path, nrows=5)
        elif ext == ".parquet":
            df = pd.read_parquet(path).head(5)
        elif ext == ".json":
            with open(path, 'r') as f:
                data = json.load(f)
            df = pd.DataFrame(data if isinstance(data, list) else [data]).head(5)
        else:
            return f"Data file: {ext}"
        
        cols = list(df.columns)
        preview = df.to_string(index=False, max_rows=2, max_cols=5)
        result = f"Columns: {', '.join(cols[:15])}\nPreview:\n{preview}"
        log.debug(f"Analyzed data structure for {path.name}")
        return result
    
    except Exception as e:
        log.warning(f"Data analysis failed for {path.name}: {e}")
        return f"Data file: {ext}"


# ─── Ollama Interface ──────────────────────────────────────────────────────────

@retry(max_attempts=3, backoff=2.0)
def call_ollama(
    prompt: str,
    images: Optional[List[str]] = None,
    model: str = Config.OLLAMA_MODEL,
    timeout: int = Config.OLLAMA_TIMEOUT
) -> Optional[Dict[str, Any]]:
    """Call Ollama API with error handling and retry logic."""
    payload = {
        "model": Config.OLLAMA_VISION_MODEL if images else model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1}
    }
    
    if images:
        payload["images"] = images
    
    try:
        log.debug(f"Calling Ollama with model {payload['model']}...")
        response = requests.post(
            Config.OLLAMA_URL,
            json=payload,
            timeout=timeout
        )
        response.raise_for_status()
        
        resp_text = response.json().get("response", "{}")
        resp_text = resp_text.strip()
        
        # Clean up JSON markers
        for marker in ("```json", "```"):
            if resp_text.startswith(marker):
                resp_text = resp_text[len(marker):]
            if resp_text.endswith("```"):
                resp_text = resp_text[:-3]
        
        result = json.loads(resp_text.strip())
        log.debug("Ollama call succeeded")
        return result
    
    except json.JSONDecodeError as e:
        log.error(f"Ollama returned invalid JSON: {resp_text[:100]}")
        return None
    except requests.RequestException as e:
        log.error(f"Ollama API call failed: {e}")
        raise
    except Exception as e:
        log.error(f"Unexpected error in Ollama call: {e}")
        return None


# ─── Classification Prompts ────────────────────────────────────────────────────

PROMPT_DOC = """Given the filename and text content, classify the document. Return JSON with:
- category: Broad category (e.g., "Document", "Code")
- subcategory: Specific type (e.g., "Technical Report")
- tags: List of relevant tags
- summary: One sentence describing the content

Filename: {filename}
Text preview: {text}"""

PROMPT_IMAGE = """Analyze this image and classify it. Return JSON with:
- category: Type of image (e.g., "Photograph", "Diagram")
- subcategory: Specific classification
- tags: List of tags describing content
- summary: One sentence describing what's shown

Filename: {filename}"""

PROMPT_DATA = """Analyze this data file structure. Return JSON with:
- category: Data type (e.g., "Database", "Statistics")
- subcategory: Specific data type
- tags: List of tags
- summary: One sentence describing the dataset

Filename: {filename}
Data structure: {structure}"""

PROMPT_VIDEO = """Analyze these keyframes from a video. Return JSON with:
- category: Video type (e.g., "Tutorial", "Recording")
- subcategory: Specific type
- tags: List of tags
- summary: One sentence describing the content

Filename: {filename}"""

PROMPT_AUDIO = """Analyze this audio transcript. Return JSON with:
- category: Audio type (e.g., "Podcast", "Meeting")
- subcategory: Specific type
- tags: List of tags
- summary: One sentence describing the content

Filename: {filename}
Transcript: {transcript}"""


# ─── Classification Logic ──────────────────────────────────────────────────────

def classify_row(
    row: Dict[str, Any],
    cache: Dict[str, Any],
    vision_available: bool,
    model: str,
    cache_lock: Optional[threading.Lock] = None
) -> Dict[str, Any]:
    """Classify a single file row."""
    path = Path(row['path'])
    ext = path.suffix.lower()
    filename = path.name
    
    # Initialize defaults
    row['intelligence_level'] = "basic"
    row['classifier'] = "rule"
    
    # Check cache
    cache_key = f"{row['path']}::{row.get('md5_hash', '')}"
    if cache_key in cache:
        cached = cache[cache_key]
        row.update(cached)
        row['classifier'] = "cached"
        log.debug(f"Cache hit for {filename}")
        return row
    
    result = None
    
    try:
        # Classify based on file type
        if ext in DOC_EXTS and path.exists():
            with ProfileSection("text_classification"):
                text = extract_text(path, ext)
                if len(text) > 40:
                    result = call_ollama(
                        PROMPT_DOC.format(filename=filename, text=text[:Config.TEXT_PREVIEW_CHARS]),
                        model=model
                    )
                    row['intelligence_level'] = "text-analysis"
        
        elif ext in IMAGE_EXTS and path.exists() and vision_available:
            with ProfileSection("vision_classification"):
                img_b64 = encode_image(path)
                if img_b64:
                    result = call_ollama(
                        PROMPT_IMAGE.format(filename=filename),
                        images=[img_b64]
                    )
                    row['intelligence_level'] = "vision-analysis"
        
        elif ext in DATA_EXTS and path.exists():
            with ProfileSection("data_classification"):
                struct = analyze_data_file(path)
                result = call_ollama(
                    PROMPT_DATA.format(filename=filename, structure=struct),
                    model=model
                )
                row['intelligence_level'] = "data-analysis"
        
        elif ext in AUDIO_EXTS and path.exists():
            with ProfileSection("audio_classification"):
                transcript = transcribe_audio(path)
                if transcript:
                    result = call_ollama(
                        PROMPT_AUDIO.format(filename=filename, transcript=transcript),
                        model=model
                    )
                    row['intelligence_level'] = "audio-analysis"
        
        elif ext in VIDEO_EXTS and path.exists() and vision_available:
            with ProfileSection("video_classification"):
                frames_b64 = extract_video_frames(path)
                if frames_b64:
                    result = call_ollama(
                        PROMPT_VIDEO.format(filename=filename),
                        images=frames_b64
                    )
                    row['intelligence_level'] = "video-analysis"
        
        # Update row with results
        if result:
            row["category"] = result.get("category", "Other")
            row["subcategory"] = result.get("subcategory", "")
            tags = result.get("tags", [])
            row["tags"] = ", ".join(tags) if isinstance(tags, list) else str(tags)
            row["summary"] = result.get("summary", "")
            row["classifier"] = "llm-live"
            
            # Cache the result
            if cache_lock:
                with cache_lock:
                    cache[cache_key] = {
                        "category": row["category"],
                        "subcategory": row["subcategory"],
                        "tags": row["tags"],
                        "summary": row["summary"],
                    }
            else:
                cache[cache_key] = {
                    "category": row["category"],
                    "subcategory": row["subcategory"],
                    "tags": row["tags"],
                    "summary": row["summary"],
                }
    
    except Exception as e:
        log.error(f"Classification failed for {filename}: {e}")
        row['classifier'] = "error"
    
    return row


@retry(max_attempts=3)
def check_vision_availability(model: str) -> bool:
    """Check if vision model is available in Ollama."""
    try:
        response = requests.get(
            f"{Config.OLLAMA_URL.replace('/api/generate', '/api/tags')}",
            timeout=5
        )
        response.raise_for_status()
        models = response.json().get("models", [])
        model_names = {m["name"].split(":")[0] for m in models}
        available = model in model_names
        log.info(f"Vision model '{model}' available: {available}")
        return available
    
    except Exception as e:
        log.warning(f"Could not check vision model: {e}")
        return False


# ─── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    """Main entry point for the classifier."""
    parser = argparse.ArgumentParser(
        description="KERNEL Intelligent Classifier v2",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python file_classifier_v2.py inventory_20250525_120000.csv
  python file_classifier_v2.py inventory.csv --model qwen2.5:7b --workers 4"""
    )
    
    parser.add_argument("inventory", help="Path to inventory CSV file")
    parser.add_argument("--model", default=Config.OLLAMA_MODEL, help="Text LLM model name")
    parser.add_argument("--vision", default=Config.OLLAMA_VISION_MODEL, help="Vision model name")
    parser.add_argument("--output", default=None, help="Output CSV path")
    parser.add_argument("--workers", type=int, default=1, help="Number of worker threads")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    parser.add_argument("--log-format", default="json", choices=["json", "text"])
    
    args = parser.parse_args()
    
    # Setup logging
    from logger import setup_global_logger
    setup_global_logger(args.log_level, args.log_format)
    
    log.info(f"KERNEL Classifier v{VERSION} started", extra={
        "model": args.model,
        "vision_model": args.vision,
        "workers": args.workers,
    })
    
    # Validate inventory file
    inv_path = Path(args.inventory)
    if not inv_path.exists():
        log.error(f"Inventory file not found: {inv_path}")
        return
    
    log.info(f"Reading inventory: {inv_path}")
    
    try:
        with open(inv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                log.error("Inventory CSV has no headers")
                return
            
            rows = list(reader)
    
    except Exception as e:
        log.error(f"Failed to read inventory: {e}")
        return
    
    if not rows:
        log.error("Inventory CSV is empty")
        return
    
    log.info(f"Loaded {len(rows)} files from inventory")
    
    # Load cache
    cache_path = Config.CACHE_DIR / "llm_cache_v2.json"
    cache: Dict[str, Any] = {}
    
    try:
        if cache_path.exists():
            cache = read_json(cache_path)
            log.info(f"Loaded {len(cache)} cached classifications")
        else:
            log.info("No cache file found, starting fresh")
    except Exception as e:
        log.warning(f"Failed to load cache: {e}")
        cache = {}
    
    # Check Ollama
    log.info("Checking Ollama availability...")
    try:
        response = requests.get(
            f"{Config.OLLAMA_URL.replace('/api/generate', '/api/tags')}",
            timeout=5
        )
        response.raise_for_status()
        log.info("✓ Ollama is available")
    except Exception as e:
        log.error(f"Ollama not available: {e}")
        return
    
    # Check vision model
    vision_ready = check_vision_availability(args.vision)
    if not vision_ready:
        log.warning(f"Vision model '{args.vision}' not available")
    else:
        log.info(f"✓ Vision model '{args.vision}' is available")
    
    # Prepare output columns
    out_cols = list(rows[0].keys()) + [c for c in NEW_COLUMNS if c not in rows[0]]
    
    # Process files
    log.info(f"Starting classification with {args.workers} worker(s)...")
    
    cache_lock = threading.Lock()
    processed_count = 0
    error_count = 0
    cache_hits = 0
    
    def process_row_wrapper(row: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal cache_hits
        result = classify_row(row, cache, vision_ready, args.model, cache_lock)
        if result.get('classifier') == 'cached':
            cache_hits += 1
        return result
    
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = [executor.submit(process_row_wrapper, row.copy()) for row in rows]
            
            for i, future in enumerate(tqdm(concurrent.futures.as_completed(futures), 
                                           total=len(rows), desc="Classifying")):
                try:
                    result = future.result()
                    rows[i] = result
                    processed_count += 1
                    
                    # Save cache periodically
                    if processed_count % max(1, len(rows) // 10) == 0:
                        with cache_lock:
                            Config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
                            write_json(cache_path, cache)
                            log.debug(f"Cache saved ({len(cache)} entries)")
                
                except Exception as e:
                    log.error(f"Error processing file: {e}")
                    error_count += 1
    
    except KeyboardInterrupt:
        log.warning("Interrupted by user")
        return
    except Exception as e:
        log.error(f"Fatal error: {e}")
        return
    
    # Final cache save
    Config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    write_json(cache_path, cache)
    log.info(f"Cache saved with {len(cache)} entries")
    
    # Write output
    out_path = Path(args.output or f"classified_v2_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
    
    try:
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=out_cols, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        
        log.info(f"Classification complete: {out_path}")
        log.info(f"Summary: {len(rows)} total, {cache_hits} cached, {error_count} errors")
    
    except Exception as e:
        log.error(f"Failed to write output CSV: {e}")
        return
    
    # Performance metrics
    metrics = get_metrics()
    log.info("Performance report:")
    for line in metrics.report().split("\n"):
        if line.strip():
            log.info(line)


if __name__ == "__main__":
    main()
