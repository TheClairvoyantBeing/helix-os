# -*- mode: python ; coding: utf-8 -*-
"""
kernel.spec
-----------
PyInstaller specification for building KERNEL Windows standalone executable.

Build with:
    pyinstaller kernel.spec

Output: dist/kernel/
"""

import sys
from pathlib import Path

# Determine base path
base_path = Path(sys.argv[0]).parent if sys.argv[0] else Path.cwd()
src_path = base_path / "src"

a = Analysis(
    [str(src_path / "file_auditor.py")],
    pathex=[str(src_path)],
    binaries=[],
    datas=[
        ("ARCHITECTURE.md", "."),
        ("DEPLOYMENT.md", "."),
        ("CONTRIBUTING.md", "."),
        ("README.md", "."),
    ],
    hiddenimports=[
        'pymupdf',
        'docx',
        'PIL',
        'cv2',
        'pandas',
        'pptx',
        'faster_whisper',
        'requests',
        'chromadb',
        'sqlite3',
        'flask',
        'psutil',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludedimports=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=None)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="kernel",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

# Create directory for all scripts
# This allows users to run any script from dist/kernel/
import os
import shutil
from distutils.core import setup

# After building, copy all source files to dist/kernel/src
if os.path.exists("dist/kernel/src"):
    shutil.rmtree("dist/kernel/src")
os.makedirs("dist/kernel/src", exist_ok=True)

for py_file in src_path.glob("*.py"):
    if not py_file.name.startswith("__"):
        shutil.copy(py_file, f"dist/kernel/src/{py_file.name}")

# Copy data files
for md_file in base_path.glob("*.md"):
    shutil.copy(md_file, f"dist/kernel/{md_file.name}")

# Create batch runner scripts
batch_runners = {
    "auditor.bat": "python src/file_auditor.py %*",
    "classifier.bat": "python src/file_classifier_v2.py %*",
    "mover.bat": "python src/file_mover.py %*",
    "indexer.bat": "python src/file_index.py %*",
    "search.bat": "python src/search.py %*",
    "dashboard.bat": "python src/webui.py",
}

for bat_file, cmd in batch_runners.items():
    with open(f"dist/kernel/{bat_file}", "w") as f:
        f.write(f"@echo off\n{cmd}\npause\n")
