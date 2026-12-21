# Security Policy

## Scope & Threat Model
`helix-os` is a local-first personal intelligence OS designed to run on loopback (`127.0.0.1`) with local Ollama inference, SQLite, and ChromaDB storage.

- **Upload Safety:** `POST /api/v1/upload` validates filenames strictly (rejecting path separators, `..`, null bytes, and paths resolving outside the configured vault root) and enforces a streaming 100 MiB maximum size cap (`413` on overflow).
- **Destructive Actions:** `POST /api/v1/chat/memory/wipe` requires `X-Confirm-Wipe: CONFIRM`. When `HELIX_WIPE_TOKEN` is configured, requests must also supply a matching `X-Helix-Token` verified with `hmac.compare_digest`.
- **Encrypted Export:** Export archives use AES-256-GCM encryption via `cryptography`. Always provide a strong user passphrase rather than relying on defaults.
- **Network Exposure:** Do not expose FastAPI directly to the public internet without adding full user authentication, TLS termination, and strict CORS/CSRF enforcement.
- **Vault Privacy:** Never commit personal vault data, `.obsidian/` plugins, `.env` files, or exported archives.

## Reporting a Vulnerability
Do not open a public issue containing exploit details or personal data. Use GitHub private vulnerability reporting on this repository.
