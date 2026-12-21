# Changelog

All notable changes to `helix-os` are documented in this file.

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
