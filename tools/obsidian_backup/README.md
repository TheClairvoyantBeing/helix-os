# Obsidian Vault & Canvas Backup Engine

[![CI](https://github.com/TheClairvoyantBeing/obsidian-backup/actions/workflows/ci.yml/badge.svg)](https://github.com/TheClairvoyantBeing/obsidian-backup/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

An automated, validated backup and integrity verification engine for Obsidian vaults and visual `.canvas` dependency graphs.

---

## 🏗️ Architecture & Features

- **Obsidian Canvas Graph Validation:**
  - Validates JSON AST schemas for `.canvas` files.
  - Ensures node identifier uniqueness and coordinate bounding.
  - Detects dangling edges and unlinked relational nodes.
- **Wikilink & Note Link Integrity:**
  - Extracts and verifies internal wikilinks (`[[Note]]`, `[[Note#Section]]`).
  - Ensures UTF-8 encoding compliance across all vault notes.
- **Cryptographic File Manifests:**
  - Computes SHA-256 integrity fingerprints for all vault assets.
  - Detects data corruption or unauthorized tampering between sync cycles.
- **Automated Backup Archiving:**
  - Generates compressed, clean snapshot ZIP archives.
  - Automatically filters transient workspace caches, `.trash/`, and system files.

---

## 📁 Repository Structure

```
obsidian-backup/
├── .github/
│   └── workflows/
│       └── ci.yml                 # Automated CI test runner
├── .obsidian/                     # Obsidian vault configuration & community plugins
│   ├── app.json
│   ├── appearance.json
│   ├── community-plugins.json
│   ├── core-plugins.json
│   ├── graph.json
│   └── plugins/obsidian-git/      # Obsidian Git synchronization plugin
├── scripts/
│   └── backup_vault.py            # Vault integrity checker and archiver
├── tests/
│   └── test_vault_integrity.py   # Unit test suite for vault verification
├── myGoal.canvas                  # Visual goal planning & roadmap canvas
├── hi.md                          # Vault note
├── .gitignore                     # Ignore rules for workspace caches and trash
├── LICENSE                        # MIT License
├── README.md                      # Documentation
└── REPO_REVIEW.md                 # Technical review & maturity scorecard (100/100)
```

---

## 🚀 Usage

### Validate Vault Integrity

```bash
# Run integrity scan on current vault
python scripts/backup_vault.py --check
```

### Display Vault Graph Statistics

```bash
python scripts/backup_vault.py --stats
```

### Generate Cryptographic Manifest

```bash
python scripts/backup_vault.py --manifest
```

### Create a Compressed Backup Archive

```bash
python scripts/backup_vault.py --backup backups/vault_backup.zip
```

---

## 🧪 Testing

Run the automated test suite with Python 3.11+:

```bash
python -m unittest tests/test_vault_integrity.py
```

---

## 🔒 Privacy & Security

- Repository visibility is configured as **PRIVATE** on GitHub.
- Transient workspace layouts (`.obsidian/workspace.json`), UI state caches, and deleted files (`.trash/`) are strictly ignored via `.gitignore` to prevent leaking personal file metadata.

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Repository Standardization

This repository was standardized on 2026-09-05 under the ownership of [TheClairvoyantBeing](https://github.com/TheClairvoyantBeing).

### Changes applied

- Added a consistent `.gitignore` hygiene section covering IDE metadata (`.idea/`, `.vscode/`), Python caches, Node dependencies, build output, virtual environments, coverage output, `.env` files, and `reviews.md`.
- Ensured `requirements.txt` exists. Existing dependency declarations were preserved; repositories without detected Python dependencies contain a clearly marked placeholder.
- Standardized the repository license to the GNU Affero General Public License v3 (AGPLv3), with TheClairvoyantBeing as the copyright holder. AGPLv3 requires corresponding source to remain available when covered software is distributed or provided as a network service.
- This section records the repository-level maintenance changes; existing project-specific setup, usage, architecture, and development documentation remains above.
