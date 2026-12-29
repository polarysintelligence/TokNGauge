<p align="center">
  <img src="docs/images/logo.png" width="360" alt="TokNGauge logo">
</p>

<h1 align="center">TokNGauge</h1>

<p align="center">
  <b>Local-first cost dashboard for your AI coding assistants.</b><br>
  GitHub Copilot CLI · Copilot in VS Code · Cursor · Claude CLI · Codex CLI · Gemini CLI
</p>

<p align="center">
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-22c55e"></a>
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <img alt="Frontend" src="https://img.shields.io/badge/frontend-vanilla%20JS-f7df1e">
  <img alt="Tests" src="https://img.shields.io/badge/tests-pytest%20%2B%20playwright-2563eb">
</p>

---

TokNGauge scans local session logs from your AI coding assistants and tells
you, in plain numbers, **how much your sessions are costing today, this week,
and this month** — all **without uploading anything anywhere**. Everything
runs on your machine: a tiny FastAPI server, vanilla JS, no build step.

## ✨ Features

- 🔌 **Six providers out of the box** — Copilot CLI, Copilot VS Code,
  Cursor, Claude CLI, Codex CLI, Gemini CLI. New providers are a
  drop-in module.
- 🎯 **Real measured tokens** when the provider emits them (Claude, Codex,
  Copilot CLI). Char-based heuristic only as a fallback, and labelled as such.
- 💱 **API-equivalent cost in USD / EUR / GBP** with per-version pricing:
  cache reads and writes, long-context tiers, fast mode and dated price changes.
  It is what the tokens would cost through the API, **not your invoice**.
- 📈 **Analysis**: month-end forecast against your own budget, period
  comparison, cost per git branch, subagents and cache use.
- 🗃️ **Sessions**: sortable list that flags sessions costing far more than
  their project's average, plus CSV / JSON export.
- 🔒 **Private**: listens on this machine only, sends nothing anywhere and
  never shows or exports prompts.
- 🌍 **i18n**: Spanish and English UI, switchable from settings.
- ⚙️ **User-tunable formula**: change `charsPerToken` and `inputMultiplier`
  on the fly. Settings persist at `<project_root>/config.json` (per-model
  prices in `<project_root>/pricing.json`).
- 🖥️ **Native-feeling taskbar icons** for Windows (`.ico`), macOS (`.icns`)
  and Linux/web (multi-size PNG + SVG).
- 🧪 **Tested** with `pytest` (unit) and **Playwright** (E2E).
- 🪶 **Simple to hack on**: ~7 files of backend, ~3 of frontend, zero
  bundlers.

## 🚀 Quick start

### macOS / Linux

```bash
git clone <your-fork>
cd ToknGauge
./start.sh
```

### Windows

```powershell
.\start.ps1
```

Then open <http://localhost:8770>. Set `TOKNGAUGE_PORT=8081` to change it.

> First run creates `.venv/` and installs `fastapi` + `uvicorn`. Nothing else
> is required at runtime.

## 📦 Providers

| Provider         | Source path                                       | Tokens |
|------------------|---------------------------------------------------|--------|
| `claude`         | `~/.claude/projects/**/*.jsonl` (with subagents)  | **measured** |
| `codex`          | `~/.codex/sessions/**/rollout-*.jsonl`            | **measured** |
| `copilot-cli`    | `~/.copilot/session-state/*/events.jsonl`         | **measured**; heuristic if a session has no usage record |
| `copilot-vscode` | VS Code `workspaceStorage` chat sessions          | char-based heuristic |
| `gemini`         | `~/.gemini/tmp/*/chats`, `logs.json`              | measured if present. Not yet checked against real logs |
| `cursor`         | Cursor `workspaceStorage` transcripts             | char-based heuristic. Current Cursor versions keep no usable token counts on disk, so it often shows nothing |

Each provider is a self-contained module under
[`backend/providers/`](backend/providers/) exposing `is_available()` and
`scan()`. See [CONTRIBUTING.md](CONTRIBUTING.md) for the recipe to add your
own (e.g. Continue, Sourcegraph Cody).

> The Cursor provider auto-detects the OS-specific
> `User/workspaceStorage` folder (override with `CURSOR_HOME`).

## ⚙️ Configuration

Open the **⚙️ Settings** panel from the header, or edit
`config.json` in the project root directly. Schema:

```json
{
  "language": "es",                  // "es" | "en"
  "currency": "USD",                 // "USD" | "EUR" | "GBP"
  "charsPerToken": 4,                // heuristic divisor for char→token
  "inputMultiplier": 5,              // input/output char ratio assumption
  "enabledProviders": ["copilot-cli", "copilot-vscode", "cursor", "claude", "codex", "gemini"],
  "fxRates": { "USD": 1.0, "EUR": 0.92, "GBP": 0.79 }, // see "Currency conversion"
  "monthlyBudgetUSD": 0,             // 0 = no budget
  "subscriptionMonthlyUSD": 0,       // what you pay per month; 0 = none
  "diskCache": true                  // see "Saved summary"
}
```

Override the config path with `TOKNGAUGE_CONFIG=/path/to/file.json` (used by
the test suite).

### Saved summary

Reading every log can take a while, so TokNGauge keeps a summary on disk and
only re-reads the logs that changed. It holds, for each response, its token
totals, date, model and git branch, plus message lengths, session ids and
project folders. **Never prompts, answers or tool output.** It stays on this
machine, readable by your user only (`0600` files; on Windows, the permissions
of your LocalAppData folder):

- macOS `~/Library/Caches/TokNGauge`, Linux `~/.cache/tokngauge`,
  Windows `%LOCALAPPDATA%\TokNGauge\Cache` (or `TOKNGAUGE_CACHE_DIR`).
- Delete it from **Settings → Saved summary**, or just remove that folder.
  Turning the option off deletes it and stops writing it.

### Network access

The server listens on `127.0.0.1` and has no login.

| Variable                  | Meaning |
|---------------------------|---------|
| `TOKNGAUGE_PORT`          | Port (default `8770`). If it is taken, TokNGauge says so and exits; it never kills another program. |
| `TOKNGAUGE_HOST`          | Address to listen on. Anything but loopback lets whoever reaches it **read** your projects and costs without a password. Settings can still only be changed from this machine. |
| `TOKNGAUGE_ALLOWED_HOSTS` | Extra `Host` names to accept, comma separated (reverse proxy, container). |

Writes need `Content-Type: application/json`, also `DELETE`.

### Currency conversion (`fxRates`)

The backend **always computes costs in USD** (because pricing tables are
published in USD). Conversion to EUR / GBP happens in the browser using
`fxRates`, which expresses **how many units of each currency equal 1 USD**:

```json
"fxRates": { "USD": 1.0, "EUR": 0.92, "GBP": 0.79 }
```

So `$1.40 USD × 0.92 = €1.29`. Edit these from **Settings → FX rates** (or
the file directly) whenever the market drifts too far from the defaults.
USD is always pinned at `1.0`; invalid values are ignored on save.

### Per-model pricing

The official price table lives in [`backend/pricing.py`](backend/pricing.py),
with the date it was last checked. `pricing.json` stores **only your own
changes**, so new official prices arrive with each update. Files from 1.2 are
migrated: old default prices are dropped and your edits are kept.

```json
{
  "version": 2,
  "models": {
    "claude-opus-5-6": { "input": 3.5 },
    "my-custom-model": { "input": 1.0, "output": 2.0 }
  },
  "premium": {}
}
```

- All prices are **USD per 1M tokens**: `input`, `output`, `cacheRead`,
  `cacheWrite` (5 min) and `cacheWriteLong` (1 h).
- A price you edit is flat: it wins over long-context tiers and dated changes.
  The fields you leave alone keep following the official table.
- Models without an official price use the editable `unknown` rate, and the
  dashboard warns about them.
- `premium` holds the legacy Copilot premium-request multipliers. Copilot now
  bills in AI credits (1 credit = $0.01), which the dashboard shows instead.

**Official sources** (check them: prices change often):

- Anthropic — <https://platform.claude.com/docs/en/about-claude/pricing>
- OpenAI — <https://developers.openai.com/api/docs/pricing>
- Google — <https://ai.google.dev/gemini-api/docs/pricing>
- GitHub Copilot — <https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing>

Override the file path with `TOKNGAUGE_PRICING=/abs/path/to/pricing.json`.

### How costs are estimated

Each request found in the logs is priced on its own, with the rate that applied
on its date, and counted on the **local day** it happened:

```
cost_USD = ( input × price.input             (input excludes cached tokens)
           + output × price.output
           + cacheRead × price.cacheRead
           + cacheWrite × price.cacheWrite
           + cacheWriteLong × price.cacheWriteLong ) / 1_000_000
```

Repeated log lines for the same Claude message are counted once. When a source
reports no tokens, they are estimated from the text length:

```
output_tokens ≈ output_chars / charsPerToken
input_tokens  ≈ the larger of input_chars / charsPerToken
                and output_tokens × inputMultiplier
```

**Example.** A Claude Opus 5.6 request with 1,000 input, 8,000 output, 200,000
cache-read and 10,000 5-minute cache-write tokens:
`(1,000×4 + 8,000×20 + 200,000×0.20 + 10,000×5) / 1M = 0.254 USD`.

Not covered: data-residency surcharges, batch and flex discounts, hourly cache
storage and audio.

## 🌐 API

| Method | Path | Description |
|--------|------|-------------|
| GET    | `/api/providers` | Registered providers and status |
| GET / POST | `/api/config` | Read / partially update the config |
| GET / DELETE | `/api/cache` | Saved summary: size and location / delete it |
| GET / POST / DELETE | `/api/pricing` | Read / change / reset prices |
| GET    | `/api/cost?days=N&source=…&project=…&period=daily` | Aggregated cost (`days=1` is today) |
| GET    | `/api/cost/projects` | Projects |
| GET    | `/api/insights/analysis?period=30d` | Forecast, comparison, branches, subagents, cache |
| GET    | `/api/insights/sessions?sort=cost&page=1` | Paged sessions |
| GET    | `/api/export?format=csv&section=daily&from=…&to=…` | CSV / JSON export |

## 🧪 Testing

```bash
# All unit + HTTP tests
source .venv/bin/activate
pip install -r requirements-dev.txt
pytest tests/ -q --ignore=tests/playwright

# Just one file
pytest tests/test_providers.py -v       # provider parsers
pytest tests/test_costs.py -v           # tokens, dates and totals
pytest tests/test_cost_api.py -v        # FastAPI endpoints

# End-to-end (Playwright spins up its own server on :8766)
cd tests/playwright
npm install
npx playwright install chromium
npx playwright test
```

CI runs the same suite on Python 3.9 and 3.13 via [`.github/workflows/tests.yml`](.github/workflows/tests.yml) on every push and PR to `main`.

## 🖥️ Menu-bar / tray app

TokNGauge ships a tiny tray app for each OS that **launches the server
automatically** and shows a minimalist gauge glyph next to the clock.
Clicking it opens a small **embedded** mini-window with the full UI —
no browser tab needed.

Full setup, autostart and troubleshooting per OS:
**[`apps/README.md`](apps/README.md)**.

Quick launch (after `pip install -r requirements.txt` in a venv):

```bash
# macOS
pip install pyobjc-framework-Cocoa pyobjc-framework-WebKit
python apps/menubar-mac/tray.py

# Linux (Debian/Ubuntu, GTK backend)
# System libs (incl. dev headers needed to build PyGObject/pycairo from source)
sudo apt install gir1.2-webkit2-4.1 python3-gi gir1.2-gtk-3.0 libcairo2-dev \
                 python3-dev libgirepository1.0-dev \
                 gir1.2-ayatanaappindicator3-0.1
pip install pystray "pywebview[gtk]" Pillow cairosvg
python apps/menubar-linux/tray.py
```

```powershell
# Windows (PowerShell) — requires Edge WebView2 Runtime
pip install pystray pywebview Pillow cairosvg
python apps\menubar-windows\tray.py
```

### Platform assets

The raw artwork each app / installer consumes:

- **macOS** — [`apps/menubar-mac/Resources/`](apps/menubar-mac/) with
  `AppIcon.icns` and template-friendly `TrayIcon@1x.png` / `TrayIcon@2x.png`.
- **Windows** — [`apps/menubar-windows/Resources/`](apps/menubar-windows/)
  with a multi-resolution `AppIcon.ico` plus a 32×32 `TrayIcon.png`.
- **Linux** — [`apps/menubar-linux/data/`](apps/menubar-linux/) with
  `tokngauge.svg`, `tokngauge.png`, an indicator-friendly
  `tokngauge-tray.png`, and a ready-to-install
  [`tokngauge.desktop`](apps/menubar-linux/data/tokngauge.desktop).

Regenerate everything from the SVG master with `python scripts/build_icons.py`.

## 🎨 Regenerating the icons

The icons under [`static/icons/`](static/icons/) are committed, but you can
rebuild them from the SVG source:

```bash
pip install -r requirements-dev.txt   # adds Pillow + cairosvg
python scripts/build_icons.py
```

## 🗂️ Project layout

```
backend/
  config.py                persisted user config + validation
  cost_estimation.py       provider orchestrator + billing
  cost_api.py              FastAPI routes
  models.py  pricing.py    model names and official prices
  insights.py insights_api.py  analysis, sessions and export
  security.py              Host / Origin checks and response headers
  providers/               pluggable scanners (one file per provider)
static/
  index.html  app.js  insights.js  style.css  insights.css  i18n.js
  icons/      icon.svg, icon.ico, icon.icns, icon-{16…1024}.png
tests/
  test_providers.py        pytest unit tests
  playwright/              E2E suite + config
apps/
  menubar-mac/Resources/   AppIcon.icns + TrayIcon@1x/@2x.png + gauge.svg
  menubar-windows/Resources/  AppIcon.ico + TrayIcon.png + gauge.svg
  menubar-linux/data/      tokngauge.svg/.png + tokngauge.desktop
scripts/
  build_icons.py           regenerate icons from SVG
server.py                  uvicorn entry point
start.sh / start.ps1       launchers
```

## 🤝 Contributing

PRs welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md). The guiding principle is **keep it
simple**: no build step, no framework, small files, real tests.

## 📜 License

[MIT](LICENSE) © 2026 Polarys Intelligence.

## 🙏 Acknowledgements

- Provider-scanning ideas adapted from an earlier TypeScript prototype
  ("ToknGaugeOld") — distilled here into the simplest possible Python form.
- The analysis, sessions and export views were inspired by the public
  documentation of [CodeBurn](https://github.com/getagentseal/codeburn) (MIT).
  No code, text or artwork was taken from it.
- Claude · Codex · Gemini · Copilot trademarks belong to their respective
  owners; TokNGauge is an independent local tool and is not affiliated with
  any of them.
