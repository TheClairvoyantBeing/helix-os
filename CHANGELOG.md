# Changelog

All notable changes to `helix-os` are documented in this file.

## [0.2.0] - 2026-12-22

### Added
- Explicit `MAX_UPLOAD_CHUNKS` loop iteration guard in `helix/api/routes/files.py` upload streaming and B904 exception chaining.
- Input validation for AES-256-GCM passphrase length, PBKDF2 salt length, and 96-bit nonce length in `helix/agents/export_agent.py` (plus `_decrypt_data` verification helper).
- LLM reflection rule sanitization (`_sanitize_rule`) before DB and `rules.md` persistence in `helix/agents/reflex_agent.py`.
- Deterministic 20-document offline synthetic-vault benchmark (`tests/test_rag_vs_keyword_eval.py`) comparing TF-IDF cosine RAG retrieval vs. keyword-search baseline on `Recall@5` and latency, documented in `README.md`.

### Changed
- Fixed cross-OS CI collection failure by reusing the optional `python-magic` fallback (`_detect_mime`) in `helix/api/routes/files.py` instead of a hard `import magic`.
- Replaced all 10 silent `except ...: pass` blocks across `helix/` and `ingestors/filesystem/src/` with structured `logger.debug` / `logger.warning` calls (`ruff --select S110` returns 0 findings).
- Split oversized `helix/` functions into `<= 60`-line helpers: `ReflexAgent.reflect`, `GraphBuilder._on_file_processed`, and `IngestionQueue._process_file`.
- Expanded `.github/workflows/ci.yml` to run `ruff check helix/ ingestors/ --select E,F,W,B,S110 --ignore E501`, `mypy helix --ignore-missing-imports`, `pytest tests/ -q`, and frontend `npm ci && npm run build`.
- Gated `.github/workflows/release.yml` cross-OS PyInstaller bundling to `workflow_dispatch` with top-level `permissions: contents: read`.
- Fixed `mypy` errors in `helix/hygiene/file_mover.py` and `helix/main.py`, and cleaned all Ruff findings across `helix/` and `ingestors/`.
- Bumped `pyproject.toml` and `frontend/package.json` to `0.2.0`.

### Removed
- Removed orphaned `tests/test_voice_gate.py` (referencing `helix.voice`, which was removed in `68858c8`) and its stale entry from `README.md`.

## [0.1.0] - 2026-12-21

### Added
- Path traversal protection (`_sanitize_upload_filename`, `resolve().is_relative_to(root_path)`) and 100 MiB streaming upload cap on `POST /api/v1/upload`.
- Explicit `X-Confirm-Wipe: CONFIRM` header and optional `HELIX_WIPE_TOKEN` (`hmac.compare_digest`) check on `POST /api/v1/chat/memory/wipe`.
- Accessibility landmarks (`aria-label`, `role`, `aria-current`), `:focus-visible` outlines, and `prefers-reduced-motion` support across the Svelte 5 frontend and D3 graph view.
- `CHANGELOG.md` and `SECURITY.md` documenting local-vault and AES-256-GCM threat boundaries.

### Changed
- Added `sys_platform == 'win32'` marker to `python-magic-bin` in `pyproject.toml`.
- Upgraded `.github/workflows/ci.yml` with `permissions: contents: read`, `poetry install --no-interaction`, full `pytest`, `ruff==0.17.7`, and `npm ci`.
- Cleaned `ingestors/filesystem/.github/workflows/ci-cd.yml` (removed `continue-on-error: true`, broken `build` job, and placeholder `deploy-docs` job; added `permissions: contents: read`).
- Replaced recursive PST folder traversal in `ingestors/filesystem/src/email_processor.py` with an iterative bounded stack (`max_depth=32`).
- Replaced bare `except:` and silent `except: pass` blocks in `webui.py`, `watcher.py`, and `llm_client.py` with debug/warning logging.
- Fixed clone URL in `README.md` to `helix-os.git` and scrubbed local user paths from docs and `file_auditor.py`.

### Removed
- Removed redundant duplicate `legacy/synapse/` subtree (verified `helix/main.py` retains all newer error-handling callbacks; resolves MIT vs AGPL-3.0 licence conflict).
