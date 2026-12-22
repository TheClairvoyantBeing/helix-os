"""Physical Filesystem Hygiene Engine with 1-Click SQLite Undo Journal."""
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "db" / "hygiene_journal.db"

def get_connection():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn

def init_journal():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection()
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS file_moves (
                id TEXT PRIMARY KEY,
                src_path TEXT NOT NULL,
                dest_path TEXT NOT NULL,
                file_hash TEXT,
                timestamp TEXT NOT NULL,
                reverted INTEGER DEFAULT 0
            );
        """)
    conn.close()

init_journal()

EXTENSION_CATEGORIES = {
    "Documents": [".pdf", ".docx", ".txt", ".md", ".xlsx", ".pptx", ".csv"],
    "Images": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"],
    "Audio": [".mp3", ".wav", ".flac", ".ogg", ".aac"],
    "Code": [".py", ".js", ".ts", ".html", ".css", ".json", ".rs", ".cpp", ".dart"],
    "Archives": [".zip", ".tar", ".gz", ".7z", ".rar"]
}

def classify_file(filepath: Path) -> str:
    ext = filepath.suffix.lower()
    for cat, exts in EXTENSION_CATEGORIES.items():
        if ext in exts:
            return cat
    return "Miscellaneous"

def organize_file(filepath: Path, base_target_dir: Path) -> dict[str, str] | None:
    """Moves a file into its classified category folder and logs to journal for 100% undo."""
    filepath = Path(filepath)
    if not filepath.exists():
        return None

    cat = classify_file(filepath)
    cat_dir = base_target_dir / cat
    cat_dir.mkdir(parents=True, exist_ok=True)

    dest = cat_dir / filepath.name
    # Collision prevention
    if dest.exists() and dest != filepath:
        dest = cat_dir / f"{filepath.stem}_{uuid.uuid4().hex[:6]}{filepath.suffix}"

    move_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    shutil.move(str(filepath), str(dest))

    conn = get_connection()
    with conn:
        conn.execute(
            "INSERT INTO file_moves (id, src_path, dest_path, timestamp, reverted) VALUES (?, ?, ?, ?, 0)",
            (move_id, str(filepath), str(dest), now)
        )
    conn.close()

    return {"move_id": move_id, "category": cat, "dest_path": str(dest)}

def undo_move(move_id: str) -> bool:
    """Reverts a file move back to its original location."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM file_moves WHERE id = ? AND reverted = 0", (move_id,)).fetchone()
    if not row:
        conn.close()
        return False

    src = Path(row["src_path"])
    dest = Path(row["dest_path"])

    if dest.exists():
        src.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dest), str(src))
        with conn:
            conn.execute("UPDATE file_moves SET reverted = 1 WHERE id = ?", (move_id,))
        conn.close()
        return True

    conn.close()
    return False
