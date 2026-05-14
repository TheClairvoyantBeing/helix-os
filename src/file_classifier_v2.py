"""
file_classifier_v2.py
---------------------
Enriched version of file_classifier.py with multimodal capabilities:
- Text: PDF, Docx, TXT, MD
- Images: Vision LLM (llava) to describe content
- Data: Pandas to sample headers and structure of CSV/Excel
- Videos: Frame extraction + Vision LLM
"""

import os
import csv
import json
import logging
import argparse
import re
import time
import base64
import sys
import concurrent.futures
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict

import requests
from tqdm import tqdm

# --- Heavy imports ---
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


VERSION       = "2.0.0"
OLLAMA_URL    = "http://localhost:11434/api/generate"
DEFAULT_MODEL = "qwen2.5:7b"
VISION_MODEL  = "moondream"
CACHE_FILE    = "llm_cache_v2.json"
TEXT_PREVIEW  = 2000
MAX_SUMMARY   = 150
LLM_TIMEOUT   = 120

# --- File Type Logic ---

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
DATA_EXTS  = {".csv", ".xlsx", ".xls", ".parquet", ".json"}
DOC_EXTS   = {".pdf", ".doc", ".docx", ".txt", ".md", ".tex", ".rst", ".pptx"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".mka"}

NEW_COLUMNS = ["category", "subcategory", "tags", "summary", "classifier", "intelligence_level"]

# --- Text extraction ---

def extract_text_pdf(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    if not HAS_PYMUPDF: return ""
    try:
        doc = fitz.open(str(path))
        text = ""
        for page in doc:
            text += page.get_text()
            if len(text) >= max_chars: break
        doc.close()
        return re.sub(r"\s+", " ", text).strip()[:max_chars]
    except Exception: return ""

def extract_text_docx(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    if not HAS_DOCX: return ""
    try:
        doc = DocxDocument(str(path))
        text = " ".join(p.text for p in doc.paragraphs if p.text.strip())
        return re.sub(r"\s+", " ", text).strip()[:max_chars]
    except Exception: return ""

def extract_text_plain(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    for enc in ("utf-8", "latin-1", "cp1252"):
        try:
            with open(path, "r", encoding=enc, errors="ignore") as f:
                text = f.read(max_chars)
            return re.sub(r"\s+", " ", text).strip()
        except Exception: continue
    return ""

def extract_text_pptx(path: Path, max_chars: int = TEXT_PREVIEW) -> str:
    if not HAS_PPTX: return ""
    try:
        prs = Presentation(str(path))
        text = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    text.append(shape.text)
        full_text = " ".join(text)
        return re.sub(r"\s+", " ", full_text).strip()[:max_chars]
    except Exception: return ""

def extract_text(path: Path, ext: str) -> str:
    if ext == ".pdf": return extract_text_pdf(path)
    if ext in (".doc", ".docx", ".odt"): return extract_text_docx(path)
    if ext == ".pptx": return extract_text_pptx(path)
    if ext in (".txt", ".md", ".tex", ".rst"): return extract_text_plain(path)
    return ""

# --- Multimodal Helpers ---

def encode_image(image_path: Path) -> str:
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')

def extract_video_frames(video_path: Path) -> List[str]:
    if not HAS_OPENCV: return []
    frames_b64 = []
    try:
        cap = cv2.VideoCapture(str(video_path))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames > 0:
            for percent in [0.2, 0.5, 0.8]:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(total_frames * percent))
                success, frame = cap.read()
                if success:
                    frame = cv2.resize(frame, (512, 512), interpolation=cv2.INTER_AREA)
                    _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    frames_b64.append(base64.b64encode(buffer).decode('utf-8'))
        cap.release()
    except Exception: pass
    return frames_b64

_whisper_model = None
def transcribe_audio(path: Path) -> str:
    global _whisper_model
    if not HAS_WHISPER: return ""
    try:
        if _whisper_model is None:
            _whisper_model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = _whisper_model.transcribe(str(path), duration=60)
        return " ".join([segment.text for segment in segments]).strip()
    except Exception as e:
        return f"Audio transcription failed: {str(e)}"

def analyze_data_file(path: Path) -> str:
    if not HAS_PANDAS: return "Data file"
    ext = path.suffix.lower()
    try:
        if ext == ".csv": df = pd.read_csv(path, nrows=5)
        elif ext in (".xls", ".xlsx"): df = pd.read_excel(path, nrows=5)
        elif ext == ".parquet": df = pd.read_parquet(path).head(5)
        elif ext == ".json":
            with open(path, 'r') as f: data = json.load(f)
            df = pd.DataFrame(data).head(5)
        else: return f"Data file: {ext}"
        cols = list(df.columns)
        return f"Columns: {', '.join(cols[:15])} | Preview: {df.to_string(index=False, max_rows=2, max_cols=5)}"
    except Exception as e: return f"Data structure analysis failed: {str(e)[:50]}"

# --- Ollama Interface ---

def call_ollama(prompt: str, images: List[str] = None, model: str = DEFAULT_MODEL) -> Optional[dict]:
    payload = {
        "model": VISION_MODEL if images else model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1}
    }
    if images: payload["images"] = images

    try:
        r = requests.post(OLLAMA_URL, json=payload, timeout=LLM_TIMEOUT)
        r.raise_for_status()
        resp_text = r.json().get("response", "{}")
        resp_text = resp_text.strip()
        if resp_text.startswith("```json"): resp_text = resp_text[7:]
        if resp_text.startswith("```"): resp_text = resp_text[3:]
        if resp_text.endswith("```"): resp_text = resp_text[:-3]
        return json.loads(resp_text.strip())
    except json.JSONDecodeError:
        logging.warning(f"Ollama returned invalid JSON: {resp_text}")
        return None
    except Exception as e: 
        logging.error(f"Ollama call failed: {e}")
        return None

# --- Core Classifier ---

PROMPT_DOC = """Given the filename and text, return JSON: {{"category": "broad", "subcategory": "specific", "tags": ["tag1",...], "summary": "1 sentence"}}.
Filename: {filename}
Text: {text}"""

PROMPT_IMAGE = """Analyze this image. Return JSON: {{"category": "broad", "subcategory": "specific", "tags": ["tag1",...], "summary": "1 sentence"}}.
Filename: {filename}
Describe what is in the image and its likely purpose."""

PROMPT_DATA = """Analyze this data structure. Return JSON: {{"category": "broad", "subcategory": "specific", "tags": ["tag1",...], "summary": "1 sentence"}}.
Filename: {filename}
Structure: {structure}"""

PROMPT_VIDEO = """Analyze these keyframes from a video. Return JSON: {{"category": "broad", "subcategory": "specific", "tags": ["tag1",...], "summary": "1 sentence"}}.
Filename: {filename}
Describe what happens in the video based on these frames and its likely purpose."""

PROMPT_AUDIO = """Analyze this audio transcript. Return JSON: {{"category": "broad", "subcategory": "specific", "tags": ["tag1",...], "summary": "1 sentence"}}.
Filename: {filename}
Transcript: {transcript}"""

def classify_row(row: dict, cache: dict, vision_available: bool, model: str, cache_lock=None) -> dict:
    path = Path(row['path'])
    ext = path.suffix.lower()
    filename = path.name
    
    row['intelligence_level'] = "basic"
    row['classifier'] = "rule"
    
    cache_key = f"{row['path']}::{row.get('md5_hash', '')}"
    if cache_key in cache:
        row.update(cache[cache_key])
        row['classifier'] = "cached"
        return row

    result = None
    
    if ext in DOC_EXTS and path.exists():
        text = extract_text(path, ext)
        if len(text) > 40:
            result = call_ollama(PROMPT_DOC.format(filename=filename, text=text[:TEXT_PREVIEW]), model=model)
            row['intelligence_level'] = "text-analysis"

    elif ext in IMAGE_EXTS and path.exists() and vision_available:
        img_b64 = encode_image(path)
        result = call_ollama(PROMPT_IMAGE.format(filename=filename), images=[img_b64])
        row['intelligence_level'] = "vision-analysis"

    elif ext in DATA_EXTS and path.exists():
        struct = analyze_data_file(path)
        result = call_ollama(PROMPT_DATA.format(filename=filename, structure=struct), model=model)
        row['intelligence_level'] = "data-analysis"

    elif ext in AUDIO_EXTS and path.exists():
        transcript = transcribe_audio(path)
        if transcript:
            result = call_ollama(PROMPT_AUDIO.format(filename=filename, transcript=transcript), model=model)
            row['intelligence_level'] = "audio-analysis"

    elif ext in VIDEO_EXTS and path.exists() and vision_available:
        frames_b64 = extract_video_frames(path)
        if frames_b64:
            result = call_ollama(PROMPT_VIDEO.format(filename=filename), images=frames_b64)
            row['intelligence_level'] = "video-analysis"

    if result:
        row["category"]    = result.get("category", "Other")
        row["subcategory"] = result.get("subcategory", "")
        tags = result.get("tags", [])
        row["tags"]        = ", ".join(tags) if isinstance(tags, list) else str(tags)
        row["summary"]     = result.get("summary", "")
        row["classifier"]  = "llm-live"
        if cache_lock:
            with cache_lock:
                cache[cache_key] = result
        else:
            cache[cache_key] = result
    
    return row

def check_vision(model: str) -> bool:
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=5)
        names = [t["name"].split(":")[0] for t in r.json().get("models", [])]
        return model in names
    except: return False

def main():
    parser = argparse.ArgumentParser(description="KERNEL Intelligent Classifier v2")
    parser.add_argument("inventory", help="Path to inventory CSV")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Text model")
    parser.add_argument("--vision", default=VISION_MODEL, help="Vision model")
    parser.add_argument("--output", help="Output CSV path")
    args = parser.parse_args()

    inv_path = Path(args.inventory)
    if not inv_path.exists():
        print(f"Error: {inv_path} not found")
        return

    with open(inv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    if not rows:
        print("Error: Inventory is empty")
        return

    cache = {}
    if Path(CACHE_FILE).exists():
        with open(CACHE_FILE, "r") as f: cache = json.load(f)

    vision_ready = check_vision(args.vision)
    if not vision_ready:
        print(f"Warning: Vision model '{args.vision}' not found. Image/Video analysis will be basic.")

    out_cols = list(rows[0].keys()) + [c for c in NEW_COLUMNS if c not in rows[0]]
    
    print(f"Processing {len(rows)} files...")
    
    import threading
    cache_lock = threading.Lock()
    
    max_workers = 1 # Process 1 file at a time (Best for 4GB VRAM stability)
    processed_count = 0
    
    def process_row(row):
        return classify_row(row, cache, vision_ready, args.model, cache_lock)
        
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        # We map over rows, but since dicts are mutable, we could just submit them
        futures = [executor.submit(process_row, row) for row in rows]
        
        for future in tqdm(concurrent.futures.as_completed(futures), total=len(rows)):
            processed_count += 1
            if processed_count % 50 == 0:
                with cache_lock:
                    with open(CACHE_FILE, "w") as f: json.dump(cache, f)

    with open(CACHE_FILE, "w") as f: json.dump(cache, f)
    
    out_path = args.output or f"classified_v2_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_cols, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    
    print(f"Classification complete: {out_path}")

if __name__ == "__main__":
    main()
