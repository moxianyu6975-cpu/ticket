# Windows Web Ticket Helper

A safer browser-based ticket helper for Damai/Maoyan web pages.

## Safety Model

- Uses a real browser profile for login state.
- Does not save account passwords.
- Does not export cookies to files.
- Stops before submit/payment pages by default.
- Does not solve CAPTCHA, slider verification, or payment.

## Install

Requires Python 3.9+.

```powershell
pip install playwright
python -m playwright install chromium
```

## Configure

Copy one example config and edit `target_url` to your target event page.

```powershell
copy config\web_damai.example.json config\web_damai.local.json
```

For Maoyan, start from `config\web_maoyan.example.json`.

## Run

Web UI:

```powershell
python run_dashboard.py
```

Then open:

```text
http://127.0.0.1:8765/
```

The dashboard lets you edit config, start/stop the helper, and view logs. The normal fields are platform, target URL, target date, target price, buyer names, and flow mode. Keyword fields are kept under the advanced section as fallback.

Flow modes:

- `auto`: try the platform flow first, then fall back to keyword matching.
- `selector_only`: only use the platform flow.
- `keyword_only`: only use keyword matching.

Damai is the primary platform flow. Maoyan is experimental because public web pages may enter verification.

For Damai, use a PC detail page such as `https://detail.damai.cn/item.htm?...`. Mobile H5 links like `https://m.damai.cn/shows/item.html?...` are rejected because the desktop browser flow cannot reliably operate those App-oriented pages.

Command line:

```powershell
python run_web_grabber.py --config config\web_damai.local.json
```

The browser will open. Log in manually if needed. In `auto` mode, the script tries the platform flow first, then falls back to keyword matching. When it detects submit/payment-like text, it stops so you can verify manually.
