# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Ticket grabbing automation for Chinese ticketing platforms (Damai, Maoyan). Two modes:
- **Web mode** — Playwright-based browser automation (Chromium). Clicks buy buttons on event pages.
- **Mobile mode** — Appium-based Android app automation (UiAutomator2). Operates the native Damai app.

Both modes deliberately stop before submit/payment for safety. The user must handle login, CAPTCHAs, and final checkout manually (unless `auto_submit` is explicitly enabled).

## Commands

### Run
```bash
# Web CLI mode
python run_web_grabber.py --config config/web_damai.local.json

# Mobile CLI mode (requires Appium server + Android device)
python run_mobile_grabber.py --config config/mobile_damai.local.json

# Dashboard mode (web UI on http://127.0.0.1:8765)
python run_dashboard.py

# Environment check
python -m web_grabber.check_environment --mode web
python -m web_grabber.check_environment --mode mobile
python -m web_grabber.check_environment --mode all
```

### Test
```bash
python -m unittest discover test           # all tests
python -m unittest test.test_web_core      # core logic tests only
python -m unittest test.test_dashboard     # dashboard tests only
python -m unittest test.test_mobile_config # mobile config tests
```

### Dependencies
```bash
# Web mode
pip install playwright
python -m playwright install chromium

# Mobile mode (additionally)
pip install Appium-Python-Client
npm install -g appium
appium driver install uiautomator2
```

Python 3.9+ required.

## Architecture

**Three-layer design with two modes:**

- **`web_grabber/core.py`** — Pure logic, no I/O beyond file reads. Config loading/merging (`DEFAULT_CONFIG` + user JSON), keyword matching (`find_first_keyword`), name masking (`mask_name`), text list normalization (`normalize_text_list`), safety boundary check (`is_submit_like`).
- **`web_grabber/platform_flows/`** — Platform-driven flows:
  - `damai.py` — Damai web flow with multi-fallback selectors (CSS class → text search → JS). Handles city/date/price/quantity selection, buy button polling, buyer selection (4 methods), order submission (4 methods). Detects mobile redirect.
  - `maoyan.py` — Maoyan web flow (experimental).
  - `mobile_damai.py` — Damai mobile Appium flow (`DamaiBot` class). Coordinate-based batch clicking, index-based price selection, retry mechanism.
  - `common.py` — `FlowResult` dataclass, page state detection, text matching utilities.
- **`web_grabber/browser.py`** — Playwright async automation engine. Persistent Chromium context, anti-detection flags, platform flow dispatch with keyword fallback.
- **`web_grabber/dashboard.py`** — Self-contained HTTP server (stdlib only). Mode toggle (Web/Mobile), live log display, subprocess runner.
- **`web_grabber/check_environment.py`** — Environment checker for Python, Playwright, Chrome, Appium, Android SDK.

**Entry points:**
- `run_web_grabber.py` → `browser.main()` (web mode)
- `run_mobile_grabber.py` → `mobile_damai.main()` (mobile mode)
- `run_dashboard.py` → `dashboard.main()` (dashboard UI)

**Safety invariants:**
- `submit_mode` defaults `"manual_submit"` → forces `stop_before_submit=True`, `auto_submit=False`
- Web mode halts on submit/payment page detection
- Mobile mode stops after buyer selection when `stop_before_submit=True`
- Buyer names are masked in logs via `mask_name()`

## Configuration

Config files live in `config/`. Example configs (`*.example.json`) are templates; users copy to `*.local.json` and edit. All `*.local.json` files are gitignored (contain personal data).

Key web config fields: `target_url`, `platform`, `user_data_dir`, `headless`, `poll_interval_ms`, `max_runtime_sec`, `flow_mode`, `target_city`, `target_dates`, `target_prices`, `ticket_count`, `buyer_names`.

Key mobile config fields: `appium_server_url`, `search_keyword`, `target_city`, `target_dates`, `target_prices`, `price_index`, `buyer_names`, `max_retries`, `device_name`, `platform_version`.

Key safety fields: `submit_mode` (`manual_submit`/`auto_submit`), `stop_before_submit`, `auto_submit`.

## Security Notes

- No pickle anywhere. Web login uses Playwright persistent context. Mobile uses Appium `noReset`.
- All personal configs (`*.local.json`) are gitignored.
- Browser profiles (`.browser-profile/`) are gitignored.
- Anti-detection: `--disable-blink-features=AutomationControlled` Chromium arg.

## Testing Notes

Tests use `unittest` (not pytest). Tests cover core logic, dashboard form parsing, and mobile config — no browser/integration tests. The browser and Appium automation layers are untested.
