#!/usr/bin/env python3
"""
kernel.py (Root Entry Point)

Unified CLI orchestrator for the KERNEL 5-phase pipeline.
This wrapper makes kernel.py executable from the project root.

Usage:
    python kernel.py --help                    # Show all commands
    python kernel.py audit --root ~/Downloads  # Run Phase 1
    python kernel.py classify --input *.csv    # Run Phase 2
    python kernel.py run-all --root ~/data     # Full pipeline
    python kernel.py search "query"            # Phase 5
    python kernel.py status                    # Show DB statistics

For more information, see:
    - ARCHITECTURE.md  - System design and workflow
    - DEPLOYMENT.md    - Setup and configuration guide
    - CONTRIBUTING.md  - Development guidelines
"""

import sys
from pathlib import Path

# Add src to path
src_path = Path(__file__).parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

if __name__ == '__main__':
    from kernel import main
    sys.exit(main())
