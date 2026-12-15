# 🎯 PokéSniper 3.0

Free, conservative Pokémon TCG public store scanner. All **172 original stores** in `data/stores.csv` are loaded and given an audit status. GitHub Actions performs daily scans, commits a report and updates a static dashboard without an always-on PC.

## Quick start (GitHub)

1. Upload **all files, including `.github/workflows/scan.yml`**, to the root of your public `PawelON/PokeSniper` repository. Browser upload of a ZIP itself won't extract it: unzip first, then upload the extracted files, or use `git push`.
2. Go to **Actions → PokeSniper scan → Run workflow** to perform the first scan. Allow Actions on the repository if GitHub asks.
3. Go to **Settings → Pages → Build and deployment → Deploy from a branch**, select branch **main**, folder **/docs**, save. The site should appear at `https://pawelon.github.io/PokeSniper/` after publication.
4. Optional Discord: add `DISCORD_WEBHOOK_URL` in **Settings → Secrets and variables → Actions → New repository secret**. Never commit the webhook to Git.

The cron workflow triggers at UTC 07:00 and 08:00 with a Prague 09:00 guard to accommodate daylight saving time. GitHub scheduled workflows can run late or be skipped; **the schedule is best effort, not a guaranteed wall-clock alarm**. It runs once per day under normal conditions. Manual runs bypass the time guard.

## What it checks

- Standard ETB ≤ **1767 Kč**, special ETB ≤ **1819 Kč**.
- 36-pack booster box ≤ **3700 Kč**, 6-pack bundle ≤ **750 Kč**.
- Pokémon Center ETB ≤ **3000 Kč**, premium/figure/UPC products ≤ **2500 Kč**.
- Matching products require a **direct product page with JSON-LD `Product`/`Offer`**, CZK price, explicit stock/preorder and explicit English language. Sites without matching structured data are marked **unverified**, not fake zero stock.
- Premium content resale values and Pokémon Center UK/US restocks are **not implemented in v0.1**; the dashboard must not pretend they are monitored.

## Accuracy and coverage

The seed workbook contained 172 **candidates**, **not 172 verified working web URLs**. A number of entries have no URL. We retain them in the audit as `missing_url`; known domain mappings in `KNOWN_URLS` are used only where reasonably known.

This v0.1 is a **best-effort first-page scanner**, not a full catalog index. It inspects up to eight candidate product pages per retailer (configurable). A loaded site is not counted as a completely audited catalog. **`fully_audited` deliberately remains 0** until a full sitemap/feed connector exists. Price verification is conservative: product name, price, currency, explicit availability and English flag must match; this may omit genuine offers, especially where language is not stated. Bad or unavailable sites are reported individually.

`docs/report.json` records per-store status and offers. `data/history.json` stores summaries for the most recent 60 runs, and `docs/index.html` is a static dashboard. The workflow commits them automatically. No subscription service, API key or database server is needed.

Note: vendor scraping can be rate-limited or forbidden by site terms/robots. The monitor is intentionally low-concurrency, requires public pages, has no CAPTCHA bypass and never asserts full coverage without proof.

## Local smoke test

```bash
python -m pip install -r requirements.txt
python src/scan.py --limit-stores 5 --max-workers 2 --max-products 3 --dry-run
```

Remove `--dry-run` to update the dashboard and history locally. To scan the full checklist, omit `--limit-stores`.

## Files

- `data/stores.csv`: original 172-store checklist, with original source and notes.
- `src/scan.py`: conservative scanner and dashboard generator.
- `.github/workflows/scan.yml`: free scheduled/manual GitHub Actions runner.
- `docs/index.html`: generated GitHub Pages website.
- `docs/report.json`: generated per-store audit.
- `data/history.json`: generated scan summary history.
- `tests/test_scan.py`: offline parser checks.
