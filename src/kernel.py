#!/usr/bin/env python3
"""
kernel.py - KERNEL Unified CLI Entry Point

Main orchestrator for the 5-phase intelligent file organization pipeline:
  1. Phase 1: Audit    - Scan directories, detect duplicates via MD5
  2. Phase 2: Classify - Extract content, apply AI-based categorization
  3. Phase 3: Move     - Route files to KERNEL taxonomy with verification
  4. Phase 4: Index    - Build searchable database (FTS5 + semantic)
  5. Phase 5: Search   - Query indexed files with advanced filters

Usage:
    python kernel.py audit --root /path/to/scan
    python kernel.py classify --input inventory.csv
    python kernel.py move --input classified.csv --dry-run
    python kernel.py index --input classified.csv
    python kernel.py search "query" --limit 20
    python kernel.py run-all --root /path/to/scan  # Full pipeline

All phases log to kernel.log in JSON format for monitoring and debugging.
Each phase can be run independently for incremental processing.
"""

import argparse
import sys
from pathlib import Path
from typing import Optional

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from config import Config
from logger import get_logger, setup_global_logger
from file_auditor import main as audit_phase
from file_classifier_v2 import main as classify_phase
from file_mover import main as move_phase
from file_index import main as index_phase
from search import main as search_phase
from performance import PerformanceMetrics

log = get_logger(__name__)


def create_parser() -> argparse.ArgumentParser:
    """
    Create main argument parser with all subcommands.
    
    Returns:
        ArgumentParser configured with all phase subcommands
    """
    parser = argparse.ArgumentParser(
        prog='kernel',
        description='KERNEL: Intelligent 5-Phase File Organization System',
        epilog='''
Examples:
  # Run individual phases
  python kernel.py audit --root ~/Downloads --workers 4
  python kernel.py classify --input inventory_20250526_143022.csv
  python kernel.py move --input classified_v2_*.csv --dry-run
  python kernel.py index --input classified_v2_*.csv --enable-semantic
  python kernel.py search "machine learning" --category Document

  # Run full pipeline
  python kernel.py run-all --root ~/Downloads --output KERNEL/

  # Search with filters
  python kernel.py search "neural network" --category Code --extension py --limit 10

  # Real-time monitoring
  python kernel.py status  # Show current index stats
        ''',
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        '--log-level',
        choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'],
        default='INFO',
        help='Logging level (default: INFO)',
    )
    parser.add_argument(
        '--log-format',
        choices=['json', 'text'],
        default='text',
        help='Log output format (default: text)',
    )
    parser.add_argument(
        '--config',
        type=Path,
        help='Custom config file (YAML/JSON)',
    )

    subparsers = parser.add_subparsers(dest='phase', help='Pipeline phase to run')

    # ─── Phase 1: Audit ───────────────────────────────────────────────────────
    audit = subparsers.add_parser(
        'audit',
        help='Phase 1: Scan directories, compute file hashes, detect duplicates',
        description='Scans target directory, computes MD5 hashes, identifies duplicate files.',
    )
    audit.add_argument(
        '--root', '-r',
        type=Path,
        required=True,
        help='Root directory to scan',
    )
    audit.add_argument(
        '--workers', '-w',
        type=int,
        default=4,
        help='Number of parallel workers for hashing (default: 4)',
    )
    audit.add_argument(
        '--output', '-o',
        type=Path,
        default=Path('inventory_TIMESTAMP.csv'),
        help='Output CSV file for inventory (default: inventory_TIMESTAMP.csv)',
    )
    audit.add_argument(
        '--skip-dirs',
        default='.venv,__pycache__,.git,node_modules',
        help='Directories to skip (comma-separated)',
    )
    audit.set_defaults(func=phase_audit)

    # ─── Phase 2: Classify ───────────────────────────────────────────────────
    classify = subparsers.add_parser(
        'classify',
        help='Phase 2: Extract content, apply AI-based categorization',
        description='Analyzes file contents (text, images, audio, data) and uses Ollama AI to classify.',
    )
    classify.add_argument(
        '--input', '-i',
        type=Path,
        required=True,
        help='Input inventory CSV from Phase 1',
    )
    classify.add_argument(
        '--output', '-o',
        type=Path,
        default=Path('classified_v2_TIMESTAMP.csv'),
        help='Output CSV with classifications (default: classified_v2_TIMESTAMP.csv)',
    )
    classify.add_argument(
        '--model',
        default='qwen2.5:7b',
        help='Ollama model for classification (default: qwen2.5:7b)',
    )
    classify.add_argument(
        '--skip-existing',
        action='store_true',
        help='Skip files already in output CSV (incremental mode)',
    )
    classify.set_defaults(func=phase_classify)

    # ─── Phase 3: Move ───────────────────────────────────────────────────────
    move = subparsers.add_parser(
        'move',
        help='Phase 3: Route files to KERNEL taxonomy with verification',
        description='Moves files to KERNEL folder structure with SHA-256 verification.',
    )
    move.add_argument(
        '--input', '-i',
        type=Path,
        required=True,
        help='Input classified CSV from Phase 2',
    )
    move.add_argument(
        '--kernel-root', '-k',
        type=Path,
        default=Path('KERNEL'),
        help='Root KERNEL folder (default: KERNEL)',
    )
    move.add_argument(
        '--dry-run',
        action='store_true',
        default=True,
        help='Show planned moves without executing (default: enabled)',
    )
    move.add_argument(
        '--commit',
        action='store_true',
        help='Actually move files (requires explicit flag)',
    )
    move.add_argument(
        '--delete-after-verify',
        action='store_true',
        help='Delete source after successful move (use with caution)',
    )
    move.set_defaults(func=phase_move)

    # ─── Phase 4: Index ───────────────────────────────────────────────────────
    index = subparsers.add_parser(
        'index',
        help='Phase 4: Build searchable database (FTS5 + semantic)',
        description='Builds SQLite FTS5 full-text search index and optional semantic search.',
    )
    index.add_argument(
        '--input', '-i',
        type=Path,
        required=True,
        help='Input classified CSV from Phase 2',
    )
    index.add_argument(
        '--output', '-o',
        type=Path,
        default=Path('kernel.db'),
        help='Output SQLite database (default: kernel.db)',
    )
    index.add_argument(
        '--enable-semantic',
        action='store_true',
        help='Build semantic search index via ChromaDB (slower, optional)',
    )
    index.add_argument(
        '--semantic-model',
        default='nomic-embed-text',
        help='Ollama embedding model (default: nomic-embed-text)',
    )
    index.set_defaults(func=phase_index)

    # ─── Phase 5: Search ───────────────────────────────────────────────────────
    search = subparsers.add_parser(
        'search',
        help='Phase 5: Query indexed files with advanced filters',
        description='Search files by keyword, semantic similarity, or browse by category.',
    )
    search.add_argument(
        'query',
        nargs='?',
        default='',
        help='Search query (optional if using filters)',
    )
    search.add_argument(
        '--database', '-d',
        type=Path,
        default=Path('kernel.db'),
        help='SQLite database to search (default: kernel.db)',
    )
    search.add_argument(
        '--mode',
        choices=['keyword', 'semantic', 'hybrid', 'compact', 'json'],
        default='keyword',
        help='Search mode (default: keyword)',
    )
    search.add_argument(
        '--category', '-c',
        help='Filter by category (e.g., "Code", "Document")',
    )
    search.add_argument(
        '--extension', '-e',
        action='append',
        dest='extensions',
        help='Filter by extension (can specify multiple: -e .py -e .txt)',
    )
    search.add_argument(
        '--after',
        help='Files modified after date (YYYY-MM-DD)',
    )
    search.add_argument(
        '--before',
        help='Files modified before date (YYYY-MM-DD)',
    )
    search.add_argument(
        '--limit', '-l',
        type=int,
        default=20,
        help='Maximum results to display (default: 20)',
    )
    search.set_defaults(func=phase_search)

    # ─── Full Pipeline ────────────────────────────────────────────────────────
    run_all = subparsers.add_parser(
        'run-all',
        help='Run complete 5-phase pipeline',
        description='Executes all phases in sequence: audit → classify → move → index → search demo.',
    )
    run_all.add_argument(
        '--root', '-r',
        type=Path,
        required=True,
        help='Root directory to scan',
    )
    run_all.add_argument(
        '--output', '-o',
        type=Path,
        default=Path('KERNEL'),
        help='Output KERNEL folder (default: KERNEL)',
    )
    run_all.add_argument(
        '--workers', '-w',
        type=int,
        default=4,
        help='Parallel workers (default: 4)',
    )
    run_all.add_argument(
        '--skip-audit',
        action='store_true',
        help='Skip Phase 1 (use existing inventory)',
    )
    run_all.add_argument(
        '--dry-run',
        action='store_true',
        default=True,
        help='Dry-run mode for Phase 3 (default: enabled)',
    )
    run_all.set_defaults(func=phase_run_all)

    # ─── Status / Info ────────────────────────────────────────────────────────
    status = subparsers.add_parser(
        'status',
        help='Show current index statistics and system info',
        description='Displays database stats, index size, and Ollama connectivity.',
    )
    status.add_argument(
        '--database', '-d',
        type=Path,
        default=Path('kernel.db'),
        help='SQLite database to inspect (default: kernel.db)',
    )
    status.set_defaults(func=phase_status)

    return parser


def phase_audit(args):
    """Execute Phase 1: Audit."""
    log.info("Starting Phase 1: Audit", extra={"phase": 1, "root": str(args.root)})
    try:
        result = audit_phase(
            root=args.root,
            max_workers=args.workers,
            output_file=args.output,
            skip_dirs=args.skip_dirs.split(','),
            log_level=args.log_level,
        )
        log.info("Phase 1 completed successfully", extra={"phase": 1, "result": result})
        return 0
    except Exception as e:
        log.error(f"Phase 1 failed: {e}", extra={"phase": 1, "error": str(e)})
        return 1


def phase_classify(args):
    """Execute Phase 2: Classify."""
    log.info("Starting Phase 2: Classify", extra={"phase": 2, "input": str(args.input)})
    try:
        result = classify_phase(
            input_file=args.input,
            output_file=args.output,
            model=args.model,
            skip_existing=args.skip_existing,
            log_level=args.log_level,
        )
        log.info("Phase 2 completed successfully", extra={"phase": 2, "result": result})
        return 0
    except Exception as e:
        log.error(f"Phase 2 failed: {e}", extra={"phase": 2, "error": str(e)})
        return 1


def phase_move(args):
    """Execute Phase 3: Move."""
    log.info(
        "Starting Phase 3: Move",
        extra={
            "phase": 3,
            "input": str(args.input),
            "dry_run": args.dry_run and not args.commit,
        },
    )
    try:
        result = move_phase(
            input_file=args.input,
            kernel_root=args.kernel_root,
            dry_run=args.dry_run and not args.commit,
            delete_after_verify=args.delete_after_verify,
            log_level=args.log_level,
        )
        log.info("Phase 3 completed successfully", extra={"phase": 3, "result": result})
        return 0
    except Exception as e:
        log.error(f"Phase 3 failed: {e}", extra={"phase": 3, "error": str(e)})
        return 1


def phase_index(args):
    """Execute Phase 4: Index."""
    log.info(
        "Starting Phase 4: Index",
        extra={"phase": 4, "input": str(args.input), "semantic": args.enable_semantic},
    )
    try:
        result = index_phase(
            input_file=args.input,
            output_db=args.output,
            enable_semantic=args.enable_semantic,
            semantic_model=args.semantic_model,
            log_level=args.log_level,
        )
        log.info("Phase 4 completed successfully", extra={"phase": 4, "result": result})
        return 0
    except Exception as e:
        log.error(f"Phase 4 failed: {e}", extra={"phase": 4, "error": str(e)})
        return 1


def phase_search(args):
    """Execute Phase 5: Search."""
    log.info(
        "Starting Phase 5: Search",
        extra={"phase": 5, "query": args.query[:50] if args.query else "(no query)"},
    )
    try:
        result = search_phase(
            query=args.query,
            database=args.database,
            mode=args.mode,
            category=args.category,
            extensions=args.extensions,
            after_date=args.after,
            before_date=args.before,
            limit=args.limit,
            log_level=args.log_level,
        )
        log.info("Phase 5 completed successfully", extra={"phase": 5, "result": result})
        return 0
    except Exception as e:
        log.error(f"Phase 5 failed: {e}", extra={"phase": 5, "error": str(e)})
        return 1


def phase_run_all(args):
    """Execute full pipeline: all 5 phases in sequence."""
    log.info("Starting Full Pipeline", extra={"root": str(args.root), "output": str(args.output)})
    
    metrics = PerformanceMetrics()
    
    try:
        # Phase 1: Audit
        if not args.skip_audit:
            log.info("Running Phase 1 (Audit)...")
            audit_phase(
                root=args.root,
                max_workers=args.workers,
                output_file=Path("inventory_temp.csv"),
                skip_dirs=".venv,__pycache__,.git,node_modules".split(','),
                log_level=args.log_level,
            )
            inventory_file = Path("inventory_temp.csv")
        else:
            # Look for recent inventory
            import glob
            inventory_files = sorted(glob.glob("inventory_*.csv"), reverse=True)
            if not inventory_files:
                raise FileNotFoundError("No inventory file found. Run audit first.")
            inventory_file = Path(inventory_files[0])
            log.info(f"Using existing inventory: {inventory_file}")

        # Phase 2: Classify
        log.info("Running Phase 2 (Classify)...")
        classify_phase(
            input_file=inventory_file,
            output_file=Path("classified_v2_temp.csv"),
            model='qwen2.5:7b',
            skip_existing=False,
            log_level=args.log_level,
        )
        classified_file = Path("classified_v2_temp.csv")

        # Phase 3: Move
        log.info("Running Phase 3 (Move) - DRY-RUN MODE...")
        move_phase(
            input_file=classified_file,
            kernel_root=args.output,
            dry_run=args.dry_run,
            delete_after_verify=False,
            log_level=args.log_level,
        )

        # Phase 4: Index
        log.info("Running Phase 4 (Index)...")
        index_phase(
            input_file=classified_file,
            output_db=Path(args.output) / "kernel.db",
            enable_semantic=False,
            semantic_model='nomic-embed-text',
            log_level=args.log_level,
        )

        # Phase 5: Search (demo)
        log.info("Running Phase 5 (Search) - Demo query...")
        search_phase(
            query="machine learning",
            database=Path(args.output) / "kernel.db",
            mode='keyword',
            category=None,
            extensions=None,
            after_date=None,
            before_date=None,
            limit=5,
            log_level=args.log_level,
        )

        metrics.report()
        log.info("Full Pipeline completed successfully!")
        return 0

    except Exception as e:
        log.error(f"Pipeline failed at phase: {e}")
        metrics.report()
        return 1


def phase_status(args):
    """Show database statistics and system info."""
    log.info("Fetching system status...", extra={"database": str(args.database)})
    
    if not args.database.exists():
        log.error(f"Database not found: {args.database}")
        print(f"❌ Database not found: {args.database}")
        return 1

    try:
        import sqlite3
        conn = sqlite3.connect(str(args.database))
        conn.row_factory = sqlite3.Row

        # File count
        row = conn.execute("SELECT COUNT(*) as cnt FROM files").fetchone()
        file_count = row['cnt'] if row else 0

        # Categories
        rows = conn.execute(
            "SELECT category, COUNT(*) as cnt FROM files GROUP BY category ORDER BY cnt DESC"
        ).fetchall()
        categories = {r['category']: r['cnt'] for r in rows}

        # Duplicates
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM files WHERE is_duplicate = 'DUPLICATE'"
        ).fetchone()
        dup_count = row['cnt'] if row else 0

        # Total size
        row = conn.execute("SELECT SUM(size_bytes) as total_bytes FROM files").fetchone()
        total_bytes = row['total_bytes'] if row and row['total_bytes'] else 0

        conn.close()

        # Display
        from utils import human_size
        print("\n" + "="*60)
        print("📊 KERNEL Index Status")
        print("="*60)
        print(f"  Total Files:    {file_count:,}")
        print(f"  Total Size:     {human_size(total_bytes)}")
        print(f"  Duplicates:     {dup_count:,}")
        print(f"\n  Categories:")
        for cat, cnt in sorted(categories.items(), key=lambda x: x[1], reverse=True):
            print(f"    • {cat}: {cnt:,}")
        print("="*60 + "\n")

        log.info("Status report generated", extra={"files": file_count, "categories": len(categories)})
        return 0

    except Exception as e:
        log.error(f"Failed to read status: {e}")
        return 1


def main():
    """Main entry point."""
    parser = create_parser()
    args = parser.parse_args()

    # Setup logging
    setup_global_logger(level=args.log_level, fmt=args.log_format)
    log.info("KERNEL CLI started", extra={"log_level": args.log_level, "phase": args.phase})

    if not args.phase:
        parser.print_help()
        return 1

    # Execute phase
    exit_code = args.func(args)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
