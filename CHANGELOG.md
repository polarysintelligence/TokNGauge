# Changelog

All notable changes to this project will be documented in this file. The
format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [1.3.0] — Unreleased

### Fixed
- **Claude** cost was inflated: repeated log lines for one message were summed.
  Subagent logs, tool calls and 1-hour cache writes are now counted properly.
- **Codex** charged cached tokens twice and gave a whole session to its last model.
- **Copilot CLI** uses the token counts in its logs instead of estimating.
- Every model version has its own price; Opus 5 is no longer billed as Opus 4,
  nor GPT-5 / GPT-6 as GPT-4o.
- Cost belongs to the local day of each request, not to the UTC start of the session.
- A failing provider or a damaged log or config file no longer breaks or hides data silently.

### Security
- Listens on `127.0.0.1` by default (was every interface, with no password).
- Host / Origin checks, strict CSP, and escaping of every name taken from logs.
- The launchers never kill the program that holds the port.

### Added
- Official prices of 85 models, checked on 2026-12-29, with cache, long-context,
  fast-mode, dated and Copilot-specific rates.
- Analysis view: month forecast and budget, period comparison, git branches,
  subagents and cache use. Sessions view and CSV / JSON export.
- Token summary saved on disk (this machine and user only, no conversations) for
  a faster start; it can be deleted or turned off in Settings.
- Warnings for models without a price and for estimated cost.
- CI workflow, and tests for all of the above.

### Changed
- `pricing.json` stores only your changes; old files are migrated.
- Copilot AI credits replace premium requests in the dashboard.
- `summary.totalTokens` includes cached tokens. `DELETE` calls need
  `Content-Type: application/json`. `/docs` and `/redoc` are off.

## [1.2.0] — 2026-05

### Added
- **New provider** keeping the drop-in module pattern:
  - `cursor` — auto-detects the OS-specific Cursor `workspaceStorage`
    (macOS / Linux / Windows; override with `CURSOR_HOME`) and parses
    `anysphere.cursor-chat/transcripts/*.jsonl`. Char-based estimation.
- **Platform-specific tray / taskbar asset folders** mirroring the layout
  of the legacy `ToknGaugeOld` project:
  - `apps/menubar-mac/Resources/` — `AppIcon.icns`, `TrayIcon@1x/@2x.png`,
    `gauge.svg`.
  - `apps/menubar-windows/Resources/` — `AppIcon.ico`, `TrayIcon.png`,
    `gauge.svg`.
  - `apps/menubar-linux/data/` — `tokngauge.svg`, `tokngauge.png`,
    `tokngauge-tray.png`, `tokngauge.desktop`.
- Unit tests for the `cursor` provider (`tests/test_providers.py`).

### Changed
- `start.sh` and `start.ps1` now **free the target port** before launching,
  killing any leftover listener so iterative restarts "just work".
- `start.sh` honours `TOKNGAUGE_PORT` for the banner and the freed port.
- Settings save flow now `await`s the re-render so the "✓ Saved" flash is
  reliably visible (fixes a Playwright flake).
- Playwright timeouts bumped to 60 s to comfortably cover cold scans on
  machines with many local AI sessions.

## [1.1.0] — 2026-05

### Added
- **Multi-provider scanning** via pluggable `backend/providers/` package:
  - `claude` — reads `~/.claude/projects/*/*.jsonl` and uses *real* measured
    tokens from `message.usage` (input / output / cache read / cache write).
  - `codex` — reads `~/.codex/sessions/**/rollout-*.jsonl` and aggregates
    `token_count` events (cumulative input / output / cached input).
  - `gemini` — best-effort scanner for `~/.gemini/{logs.json,chats,sessions}`.
  - Existing Copilot CLI + Copilot VS Code logic extracted into their own
    modules: `copilot_cli`, `copilot_vscode`.
- **Persisted user configuration** at `~/.tokngauge/config.json`
  (`TOKNGAUGE_CONFIG` env var overrides the path). Exposed via
  `GET/POST /api/config`.
- **Settings panel** in the UI: language, currency, formula
  (`charsPerToken` & `inputMultiplier`) and per-provider enable toggles.
- **Internationalisation** (`static/i18n.js`) with **es** and **en** catalogs.
- **Branded multi-resolution icons** (`static/icons/icon.svg` source +
  generated PNG 16→1024, `icon.ico` for Windows, `icon.icns` for macOS,
  `manifest.webmanifest` and full favicon link set in `index.html`).
- `scripts/build_icons.py` to regenerate icons from the SVG.
- `start.ps1` Windows launcher mirror of `start.sh`.
- **Playwright** E2E suite (`tests/playwright/`) + **pytest** unit tests
  (`tests/test_providers.py`).
- `LICENSE` (MIT), `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`.

### Changed
- `/api/cost` now returns `byProvider` aggregations and supports filtering by
  any registered provider id (legacy `cli`/`vscode` values still accepted).
- Billing logic prefers measured tokens (when present) over the char-based
  heuristic, and accounts for cache read/write pricing when reported.
- `TOKNGAUGE_RELOAD=1` opt-in for uvicorn auto-reload (off by default for
  cleaner production runs).

### Backwards compatibility
- `/api/cost` and `/api/cost/projects` query shapes are preserved; new fields
  are additive.
- Existing Copilot CLI / VS Code data continues to work unchanged.

## [1.0.0] — 2025

- Initial release: Copilot CLI + VS Code cost dashboard.
