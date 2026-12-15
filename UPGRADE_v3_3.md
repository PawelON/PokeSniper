# PokéSniper 3.3 — public catalogue discovery + release watch + watchdog

This update is additive to the already-deployed 3.2 and preserves your store list and dashboard buttons. Everything uses public sources and standard GitHub Actions without paid API keys.

## Files to upload

Overwrite:
- `src/scan.py`
- `.github/workflows/scan.yml` (one extra tracked file: `data/release_watch.json`)

Create:
- `src/catalog_sources.py` — Shopify product listing, WooCommerce public Store API, generic sitemap discovery (including Shoptet)
- `src/release_watch.py` — Pokémon official news + community **articles**; not proof of a new set or preorder
- `data/news_sources.csv` — list of allowed announcement sources
- `data/release_watch.json` — initial watch state (subsequent runs maintain it)
- `tests/test_catalog_sources.py` — 6 new offline tests
- `.github/workflows/watchdog.yml` — optional second job; daily GitHub Actions check with an issue opened on failure or missed runs

Keep the rest of the repository unchanged (`data/stores.csv`, `data/entrypoints.csv`, `docs/`, `data/history.json`). Do not overwrite your live data/history with old ZIP contents.

## How it works

1. Existing 172-store checklist remains authoritative.
2. Each reachable shop gets the existing homepage/category search.
3. If an engine is recognized, discover candidate links via Shopify `/products.json` or WooCommerce `/wp-json/wc/store/v1/products`; also check the public sitemap.
4. Check a **limited** number of product details for explicit English language + CZK price + stock. A discovered link is NOT an eligible deal on its own.
5. The official/community news pages add article links to a separate dashboard section. New articles are not automatically new expansions or preorders. The first run creates a baseline (does not falsely call existing posts 'new').
6. Dashboard checks the report age and optionally queries GitHub's public workflow API for last status. On a workflow failure or a missing daily scan, the separate watchdog opens one GitHub issue, then closes it after recovery. No Discord required.

## Realistic limitations

- This is a **best-effort crawler**, not a guarantee of visiting every product in all 172 stores.
- `max_products=8` limits actual detail pages for each store; with public catalog feeds, increase to ~20 only after inspecting execution time and rate limits.
- Some stores have no verified URL, non-public endpoints, different platforms, captchas, or robots restrictions; these stay marked unverified.
- Sitemap discovery has caps of 3 XMLs and 2.5 MB per response. Shopify/WooCommerce API is capped at two pages. No attempt to bypass access controls or enumerate guessed hidden URLs.
- Public GitHub Actions can be delayed; scheduled workflows can be disabled by GitHub after extended repository inactivity. A GitHub-only watchdog cannot detect GitHub-wide schedule failure if both workflows are suppressed. The dashboard's stale timestamp is a second signal.
- GitHub Issues from the watchdog are **public**, since the repository is public. You can disable the watchdog workflow if you don't want issues.
- Product listings and source reliability must be verified before spending money. Pages may have regional pricing or inaccurate structured-data stock.

## Install and test

1. Upload the eight files above to `main` preserving directories (GitHub UI may hide `.github` during bulk upload).
2. Go to Actions > PokeSniper scan > Run workflow.
3. Check log for `SUMMARY` and browse the refreshed dashboard.
4. In Actions > PokeSniper watchdog > Run workflow, verify it sees a successful recent scan.
5. Optional: increase `--max-products 8` to 16 or 20 in `.github/workflows/scan.yml` **after** confirming runtime and site policies.

**Free**: Public repo GitHub Actions standard runners + GitHub Pages within published GitHub Free conditions. No 24/7 PC, paid server or APIs needed.
