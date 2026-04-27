# Lead Gen System — Setup & Usage

## Folder Structure

```
lead_gen/
├── main.py                        # Pipeline entry point
├── browser.py                     # Stealth Chrome driver factory
├── scraper.py                     # Website data extraction
├── enrichment.py                  # Signal detection & ICP classification
├── storage.py                     # Google Sheets writer
├── config.py                      # All settings — edit this first
├── requirements.txt
│
├── discovery/
│   ├── search_engine.py           # Bing + DuckDuckGo search
│   └── directory_scraper.py       # Directory-based URL collection
│
└── utils/
    ├── email_extractor.py         # Multi-strategy email extraction
    ├── filters.py                 # URL quality filtering
    └── logger.py                  # Colored console + file logging
```

---

## 1. Install Requirements

```bash
pip install -r requirements.txt
```

> Requires Python 3.10+. Chrome must be installed on your machine.
> `undetected-chromedriver` auto-downloads the matching ChromeDriver.

---

## 2. Google Sheets Setup

### A. Create a service account

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a project → Enable **Google Sheets API** and **Google Drive API**
3. Create a **Service Account** → Download the JSON key
4. Rename the JSON file to `credentials.json` and place in `lead_gen/`

### B. Create the spreadsheet

1. Create a Google Sheet named exactly: `Lead Gen Output`
2. Share it with the service account email (found in the JSON as `client_email`)
   - Give **Editor** access

### C. Verify config

In `config.py`, confirm:
```python
CREDENTIALS_FILE  = "credentials.json"
SPREADSHEET_NAME  = "Lead Gen Output"
WORKSHEET_NAME    = "Leads"
```

---

## 3. Customize Queries (config.py)

Edit `SEARCH_QUERIES` to match your target market:

```python
SEARCH_QUERIES = [
    "shopify clothing store USA",
    "online fashion brand UAE",
    "ecommerce beauty brand Dubai",
    # ... add more
]
```

---

## 4. Run the Pipeline

### Full run (search + directories → scrape → Sheets):
```bash
python main.py
```

### Search only (Bing/DuckDuckGo):
```bash
python main.py --source search
```

### Directory scraping only:
```bash
python main.py --source directories
```

### Headless (no visible browser):
```bash
python main.py --headless
```

### Set max leads before stopping:
```bash
python main.py --max-leads 100
```

### Test run (no Sheets write):
```bash
python main.py --dry-run
```

### With proxy:
```bash
python main.py --proxy http://user:pass@proxy_ip:port
```

### Combined example:
```bash
python main.py --source both --max-leads 150 --headless
```

---

## 5. How CAPTCHA Issues Are Handled

| Problem | Solution |
|---|---|
| Selenium fingerprint triggers Google/Bing bot detection | `undetected-chromedriver` patches Chrome at binary level — removes all automation flags |
| Google CAPTCHA on search | System **does not use Google**. Primary is Bing, fallback is DuckDuckGo. Both have no CAPTCHA issues at normal volumes. |
| Site-level bot detection (Cloudflare etc.) | Detected and logged as `status=captcha`. Skipped with delay. Not retried blindly. |
| Rate limiting | Random human-like delays between all requests. 30–60s cooldown every 5 searches. Extended 20–40s breaks every 15 pages. |

---

## 6. Output Columns (Google Sheet)

| Column | Description |
|---|---|
| Website URL | Full URL |
| Company Name | Extracted from OG tags, schema, or page title |
| Email | Best email (ranked by quality — info@, contact@ preferred) |
| Domain | Clean domain for deduplication |
| Platform | Shopify / WooCommerce / BigCommerce / etc. |
| Ad Pixels Detected | Meta Pixel, Google Ads, TikTok, Klaviyo, Hotjar |
| Meta Pixel | Yes/No |
| Google Ads | Yes/No |
| ICP Type | Ecommerce Fashion / Beauty / Luxury / General |
| ICP Confidence | High / Medium / Low |
| Ecommerce Signals | Whether site has cart/checkout signals |
| Email Capture | Whether site has newsletter/lead capture |
| Emails Found (Count) | Total emails extracted (raw) |
| Scrape Status | ok / timeout / captcha / failed |

---

## 7. Tips for Best Results

- **Run during off-peak hours** (late night / early morning) — less bot traffic, faster responses
- **Use proxy rotation** for high-volume runs (50+ leads/hour) — prevents IP-level blocks
- **Keep `--headless` off** during initial testing so you can see what's happening
- **Check `lead_gen.log`** for detailed per-site status
- **Edit `BLOCKLIST_DOMAINS`** in `config.py` if you keep getting specific junk domains
- **Adjust `ICP_SIGNALS`** in `config.py` to tune classification for your niche

---

## 8. Known Limitations

- Email extraction depends on whether the business publishes contact info publicly
- Some Shopify stores hide emails behind forms — those will have `no email`
- Directory scraping (Clutch, BuiltWith) can change structure — check logs if yields are low
- Very aggressive bot protection (Cloudflare Turnstile, hCaptcha) will still block even with uc
