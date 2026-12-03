# INNERG Market Pulse

Public research page for the Home Base ecosystem. All 56 assets across six active sectors (the Robinhood Trading Desk 56) are available without login or payment. The crypto view is intentionally empty; ZCSH, a fund that holds Zcash, is tracked as an ETF under Core Funds. The page does not load Supabase Auth or call checkout. Paid INNERG ID membership, private videos, and other ecosystem access are unchanged.

The public weekly setup watch highlights STM, ALGT, BHE, and CECO for the week of September 14, 2026. Each setup shows a conditional entry trigger, the next checkpoint, and a support zone. These levels start a review. They do not place a trade or promise a result.

Public name: INNERG Market Pulse. Tagline: What moved. What matters. What I'm watching. The existing `innerg-watchlist` URL stays unchanged. Future live shows or daily editions are not yet advertised as available or scheduled.

## Data

`scripts/update_market_data.py` collects Yahoo Finance chart data into `data/watchlist.json`. The existing GitHub Actions schedule refreshes the file about every 30 minutes during U.S. weekday market hours. The page checks the published file every 60 seconds while visible. Refresh data checks that file; it does not request a new trade quote. This is scheduled data, not a real-time feed.

Missing data stays unavailable. Snapshots older than 48 hours are labeled. All price points and change windows remain visible through cards, search, sector filters, and sort within each sector. Each chart has an independent scale. Percentage changes exclude dividends. The latest daily point may be incomplete.

Each tracked asset has two public tags. The category tag matches the seven watchlist sector definitions; six currently hold assets and the crypto sector is empty. The asset-type tag identifies a Stock, ETF, Mutual Fund, or Crypto asset.

Charts support 1D, 1W, and 30D views on both asset cards and weekly movers. 1D uses five-minute samples from the latest regular stock session or the latest 24 hours for crypto. Week and month use dated daily samples over the last 7 or 30 calendar days. Drag the plot or use the native slider; arrow keys move one point and Home/End select endpoints. Readouts show actual recorded samples, never interpolated prices. Intraday times use Eastern time; daily dates use UTC to preserve provider day boundaries. Assets without usable intraday history show an unavailable state. Period and selected timestamp survive filtering and data refresh. Automatic refresh waits while a chart control has focus.

Legacy files in `supabase/` are retained for the existing shared membership infrastructure. They are not deployed or changed by this public-page update. Do not remove shared billing or member security based on the public Watchlist status. `data/watchlist-preview.json` remains for older cached clients; the current page uses the full file.

The Robinhood referral is public and disclosed. This page is research and education, not financial advice.

## Closing Bell report

The public Closing Bell Snapshot ranks five gainers and five losers from the non-crypto watchlist by regular-session daily percentage change. Crypto is excluded because it trades continuously. Before 4:00 PM Eastern, the report keeps the last completed session instead of labeling intraday prices as closing prices. `scripts/build_closing_report.py` creates `data/closing-report.json` and the 1600 by 900 email graphic at `assets/innerg-closing-bell.png`.

The final weekday market refresh runs at 4:20 PM Eastern. It rebuilds the closing report and graphic, commits changed public files, and deploys the site. The separate Codex closing-report task sends the same ten-name snapshot to the authenticated Gmail account after the public update.

## Sunday brief

`data/sunday-brief.json` supplies the compact public "What to watch for" section. Each item separates dated news, bullish interpretation, a development to watch, and downside risk. Prices are fixed references for that edition, not entry targets. Editions older than eight days are labeled as previous editions. A brief error does not block the watchlist.

Follow [the Sunday research workflow](docs/sunday-research.md) to add tickers, research, archive, test, and publish. The Sunday 11 AM Eastern Codex heartbeat is a local scheduled research run, not a guaranteed cloud news feed. The existing GitHub price refresh remains separate.

## Verification

```sh
python3 scripts/update_market_data.py
python3 scripts/build_closing_report.py
node --check app.js
node --check closing-report.mjs
node --check brief.mjs
node --check interactive-charts.mjs
node --test verify.mjs closing-report.test.mjs
python3 scripts/test_market_history.py
python3 -m http.server 4173
```

GitHub Pages publishes the root of `main`. Verify the public route and `data/watchlist.json` after pushing. Test search, sorting, ranges, refresh failure, and 390px mobile layout. No test user or payment is needed.
