# Windows Installer & Distribution Guide

## Overview

KERNEL can be distributed as:
1. **Standalone EXE** - Single executable (PyInstaller)
2. **Portable ZIP** - Unzip and run, no installation needed
3. **Source Distribution** - For developers

## Prerequisites

- Python 3.9+
- Windows 10 or later
- 500 MB free disk space
- Internet connection (for initial Ollama download)

## Building the Windows Installer

### Step 1: Prepare Build Environment

```bash
# Install build dependencies
pip install -r requirements-build.txt

# Verify PyInstaller
pyinstaller --version
```

### Step 2: Run Build Script

```bash
# Double-click build.bat
build.bat

# Or from command line
build.bat
```

This will:
1. Check Python installation
2. Install build dependencies
3. Run PyInstaller with `kernel.spec`
4. Create `dist/kernel/` directory
5. Package into `dist/KERNEL_windows_latest.zip`

### Step 3: Test the Build

```bash
# Test the auditor
dist\kernel\auditor.bat --help

# Test the dashboard
dist\kernel\dashboard.bat
# Visit: http://localhost:5000
```

## Distribution Methods

### Method 1: GitHub Releases (Recommended)

```bash
# 1. Tag the release
git tag -a v1.0.0 -m "KERNEL v1.0.0 release"
git push origin v1.0.0

# 2. Create GitHub Release
# - Go to: https://github.com/username/KERNEL/releases/new
# - Tag: v1.0.0
# - Title: "KERNEL v1.0.0"
# - Upload: dist/KERNEL_windows_latest.zip
# - Add release notes

# 3. Users download via:
# https://github.com/username/KERNEL/releases/latest
```

### Method 2: Direct ZIP Distribution

```bash
# 1. Extract KERNEL_windows_latest.zip
# 2. Share with users
# 3. Users extract and run scripts directly

Users Run:
  auditor.bat          # Run file auditor
  classifier.bat       # Run classifier
  mover.bat           # Run file mover
  indexer.bat         # Build search index
  search.bat          # Search interface
  dashboard.bat       # Web dashboard
```

### Method 3: Self-Extracting Archive (NSIS)

For professional installers, use NSIS:

```bash
# Install NSIS
# Create installer.nsi script
makensis installer.nsi
# Output: KERNEL_Setup_v1.0.0.exe
```

## User Installation

### For End Users (ZIP Distribution)

1. **Download** `KERNEL_windows_latest.zip`
2. **Extract** to desired location (e.g., `C:\KERNEL`)
3. **Run scripts**:
   ```
   C:\KERNEL\auditor.bat --scan C:\MyFiles
   C:\KERNEL\dashboard.bat
   ```
4. **Search**:
   ```
   C:\KERNEL\search.bat "document pdf"
   ```

### For Developers (Source Distribution)

1. **Clone repository**:
   ```bash
   git clone https://github.com/username/KERNEL.git
   cd KERNEL
   ```
2. **Setup**:
   ```bash
   python -m venv venv
   .\venv\Scripts\activate
   pip install -r requirements.txt
   pip install -r requirements-build.txt
   ```
3. **Run**:
   ```bash
   python src/file_auditor.py --scan C:\MyFiles
   python src/webui.py  # Dashboard
   ```

## Build Artifacts

### Generated Files

```
dist/
├── kernel/                      # Main application
│   ├── kernel.exe              # Auditor entry point
│   ├── auditor.bat             # Run auditor
│   ├── classifier.bat          # Run classifier
│   ├── mover.bat               # Run mover
│   ├── indexer.bat             # Run indexer
│   ├── search.bat              # Run search
│   ├── dashboard.bat           # Run dashboard
│   ├── src/                    # Python modules
│   │   ├── file_auditor.py
│   │   ├── file_classifier_v2.py
│   │   ├── file_mover.py
│   │   ├── file_index.py
│   │   ├── search.py
│   │   ├── webui.py
│   │   ├── config.py
│   │   ├── logger.py
│   │   ├── utils.py
│   │   └── performance.py
│   └── *.md                    # Documentation
└── KERNEL_windows_latest.zip   # Portable archive
```

## Build Configuration

### PyInstaller Settings (kernel.spec)

- **Entry Point**: `src/file_auditor.py` (main executable)
- **Console**: Enabled (command-line output)
- **Data Files**: Markdown documentation
- **Hidden Imports**: Image/document processing libraries

### Customization

Edit `kernel.spec` to:
- Change entry point
- Add more data files
- Exclude unnecessary libraries
- Modify output directory

## Troubleshooting

### Build Fails: "Python not found"
```bash
# Make sure Python is in PATH
python --version
# If not, reinstall Python and select "Add Python to PATH"
```

### Build Fails: "Module not found"
```bash
# Check hidden imports in kernel.spec
# Add missing modules to hiddenimports list
pyinstaller kernel.spec --hidden-import=MODULE_NAME
```

### Executable Too Large (>500MB)
```bash
# This is normal for PyInstaller + all dependencies
# To reduce:
# 1. Remove unused modules from hiddenimports
# 2. Use UPX compression (included in PyInstaller)
# 3. Consider distributing source instead
```

### Antivirus False Positive
```bash
# PyInstaller exes sometimes trigger antivirus
# Solutions:
# 1. Code signing (requires certificate)
# 2. Whitelist the exe
# 3. Distribute source code instead
# 4. Use pre-release testing with antivirus vendors
```

## Release Checklist

Before releasing:

- [ ] All tests pass: `pytest tests/ --cov`
- [ ] CI/CD passes: Check GitHub Actions
- [ ] Build succeeds: Run `build.bat`
- [ ] Test all batch scripts work
- [ ] Test dashboard loads
- [ ] Test search functionality
- [ ] Documentation updated
- [ ] CHANGELOG updated
- [ ] Version number incremented
- [ ] Git tag created
- [ ] ZIP file size reasonable (<1GB)

## Continuous Distribution

### Automated Release via GitHub Actions

Add workflow for automated builds on tag:

```yaml
# .github/workflows/release.yml
name: Release

on:
  push:
    tags:
      - 'v*'

jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v3
      - uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      - run: pip install -r requirements-build.txt
      - run: pyinstaller kernel.spec
      - uses: actions/create-release@v1
        # Upload dist/KERNEL_windows_latest.zip
```

## Performance Optimization

### Build Time: ~5-10 minutes
- Uses PyInstaller (slow but reliable)
- Alternative: py2exe (faster, less compatible)

### Exe Size: ~300-500 MB
- Normal for Python + dependencies
- Consider UPX compression

### Runtime: First run ~2-5 seconds
- Python interpreter startup time
- Subsequent runs faster due to bytecode cache

## Security Considerations

1. **Code Signing**: Not currently signed (self-signed available)
2. **Integrity**: ZIP checksums provided
3. **Antivirus**: Some false positives possible
4. **Permissions**: Requires write access to target directories

## Next Steps

1. **Test build**: Run `build.bat`
2. **Verify output**: Check `dist/kernel/`
3. **Package**: Create GitHub Release
4. **Share**: Distribute ZIP file
5. **Monitor**: Track issues and feedback

---

For more help:
- Read: [DEPLOYMENT.md](DEPLOYMENT.md)
- Issues: GitHub Issues
- Discussions: GitHub Discussions
