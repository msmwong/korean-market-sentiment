# Korean Market Sentiment Monitor (KMSI)

A quantitative, strictly causal **Korean Market Sentiment** analytics platform combining **Market Internals & Cross-Asset Signals**, **KRX Retail ("Donghak Ants") Flows & Macro Surveys**, and **Korean/Global Search Attention & Bilingual News Sentiment** from **100% free, zero-API-key public daily data** (`2015–present`), complete with a 5-tab interactive HTML dashboard, contrarian regime & tactical KOSPI overlay backtest, automated HKT email briefings/alerts, and GitHub Pages deployment.

---

## Overview & 5-Agent Architecture

Built collaboratively by the 5-agent engineering & research team:

| Agent | Role | Core Deliverables |
|---|---|---|
| **RX** | Project Manager | Quantitative specification (`SPEC.md`), 3-pillar & JSON payload contract, repository/workflow architecture, integration, and GitHub Pages release |
| **Kuuga** | Data Analysis | Parallel multi-source public data loader (Yahoo Finance, OECD SDMX, FRED, Naver Finance KRX APIs, Wikimedia Pageviews, Bilingual RSS), strictly causal 16-component KMSI engine, 5 bps Tactical KOSPI Overlay backtest, `kr-sentiment` CLI, GitHub Actions, `pytest` suite |
| **Kiva** | Art Design | *"Seoul Institutional Macro Terminal"* visual design system (`design_spec.md`), Light ("Seoul Paper") / Dark ("Namsan Obsidian") theme bootstrap, and inline-CSS Jinja2 email templates (`email_weekly.html`, `email_alert.html`) |
| **Agito** | Data Visualization | Self-contained 5-tab interactive HTML dashboard (`dist/korean_market_sentiment_dashboard.html` & `dist/index.html`) with bespoke inline SVG charts, `0–100` Fear & Greed gauge, collapsible statistics table, and live bilingual news pulse |
| **Ex-Aid** | Checker / Review | Independent numerical & statistical audit, zero-look-ahead causality verification (`<= 1e-12`), email/HTML/CSP/JS & browser runtime QA, and release sign-off |

---

## Methodology: 3 Pillars & 16 Strictly Causal Indicators

Every time-series component is oriented so **`+` = Bullish / Risk-On / Euphoric** and **`-` = Bearish / Risk-Off / Fearful**, standardized via a strictly causal **1260-trading-day (5-year) rolling z-score** (`min_periods=126`, `ddof=1`, clipped to `±3.0σ`), and aligned to the KOSPI (`^KS11`) trading calendar. Headline `kmsi_score` scales the 3-pillar raw composite by its strictly causal 5-year **Root-Mean-Square (RMS)** without rolling mean subtraction—preserving exact sign (`sign(kmsi_score) == sign(raw_composite)`) across multi-quarter bull and bear cycles—while `kmsi_momentum` stays a 252D z-score of 21D changes. Monthly macro surveys and export series are shifted forward by realistic publication lags (`+30d` / `+35d`) prior to forward-filling so no look-ahead bias can enter the historical panel.

### Pillar 1 — Market Internals & Cross-Asset (`45%` weight, 7 components)
1. **KOSPI Trend & Momentum (`kospi_trend`)**: `^KS11` 63D log-return & distance from 126D EMA.
2. **KOSDAQ Domestic Risk Appetite (`kosdaq_risk_appetite`)**: 70% absolute KOSDAQ (`^KQ11`) trend (`63D log-return` & `EMA126` distance) + 30% relative `^KQ11 / ^KS11` 63D performance.
3. **Semiconductor Bellwether Leadership (`semi_bellwether`)**: 65% Samsung Electronics (`005930.KS`) & SK Hynix (`000660.KS`) equal-weight 63D log-return + 35% `SOXX` global semi 63D log-return.
4. **KRX 10-Stock Blue-Chip Breadth (`krx_breadth`)**: Fraction of 10 liquid KRX leaders (`Samsung`, `SK Hynix`, `Naver`, `Kakao`, `Hyundai Motor`, `Kia`, `KB Financial`, `Shinhan Financial`, `Samsung Biologics`, `Celltrion`) above their 50D SMA blended with cross-sectional median 21D return.
5. **Korea Volatility Regime (`kr_vol_regime`, inverted)**: 1260D causal z-score blend of 20D KOSPI **downside semi-volatility**, 20D KOSDAQ downside semi-volatility, and `^VIX` spillover (upside melt-ups no longer read as crash panic).
6. **USD/KRW FX Risk (`usdkrw_fx_risk`, inverted)**: 63D USD/KRW (`KRW=X`) return (KRW appreciation = Risk-On).
7. **Korea Rates & EM Credit (`ktb_em_risk`)**: `EWY/EEM` relative strength, inverted FRED EM Corporate OAS (`BAMLEMCBPIOAS`), KTB 10Y ETF (`148070.KS`) momentum, and lagged KTB `10Y − 3M` curve slope (paired with live Naver KTB `10Y` & `3Y` yields).

### Pillar 2 — KRX Retail ("Donghak Ants") Flows & Macro Surveys (`35%` weight, 5 components + live KRX tape)
8. **KOSPI200 Retail Leverage vs. Inverse-2X ("곱버스") Ratio (`kodex_lev_inv_ratio`)**: 20D log dollar-volume ratio of KODEX Leverage (`122630.KS`) vs. KODEX 200 Futures Inverse 2X (`252670.KS`) + signed volume impulse.
9. **KOSDAQ150 Retail Leverage vs. Inverse Ratio (`kosdaq_lev_inv_ratio`)**: 20D log dollar-volume ratio of `233740.KS` vs. `251340.KS`.
10. **Offshore Foreign Flow Proxy (`ewy_offshore_flow`)**: `EWY` 20D signed dollar-volume flow intensity + FX-adjusted `EWY` vs. `^KS11` offshore basis change.
11. **Korea Consumer & Business Surveys (`bok_ccsi_bsi`, `+30d` lag)**: Live OECD SDMX (`CCICP` & `BCICP`, FRED fallback) anchored around 100 (`0.5 * (CCSI − 100) + 0.5 * (BSI − 100)`) and standardized over the 1260D causal cycle window.
12. **Korea Export Cycle Impulse (`korea_exports_macro`, `+35d` lag)**: FRED `XTEXVA01KRM667S` 12M YoY growth rate.
- **Live KRX Investor Flows**: Real-time daily KOSPI & KOSDAQ Retail (Personal), Foreign, and Institutional net buying (KRW Bn) fetched from Naver Finance APIs and persisted in `data/state/krx_investor_flows.json`.

### Pillar 3 — Search Attention & Bilingual News Pulse (`20%` weight, 4 components)
13. **Korean Wikipedia FOMO vs. Fear Polarity (`wiki_fomo_fear_polarity`)**: 20D log-ratio of daily `ko.wikipedia` views for Bullish/FOMO terms (`코스피`, `코스닥`, `삼성전자`, `SK하이닉스`, `주식`) vs. Fear/Hedging terms (`공매도`, `인버스`, `환율`, `금융위기`, `기준금리`).
14. **Korean Retail Attention Heat (`wiki_retail_attention_heat`)**: Total Korean equity pageview surge vs. 126D baseline, smoothly scaled by `tanh(21D KOSPI log-return / 0.05)`.
15. **Global Korea Market Attention (`global_korea_attention`)**: `en.wikipedia` (`KOSPI`, `Samsung_Electronics`, `South_Korean_won`) 20D/126D surge smoothly scaled by `tanh(21D EWY log-return / 0.05)`.
16. **Bilingual Financial News Sentiment (`news_headline_sentiment`)**: Live Korean (`Google News KR`) + English (`Google News EN`, `Korea Herald Business`) financial RSS headlines scored with a transparent bilingual financial lexicon and persisted daily in `data/state/news_sentiment_history.json`.

### Headline KMSI Regimes

| `kmsi_score` (`σ`) | `kmsi_index` (`0–100`) | Regime | Contrarian Desk Implication |
|---|---|---|---|
| `≥ +1.50σ` | `88 – 100` | **Extreme Greed / Euphoria** | Crowded upside; elevated 1M–3M pullback risk |
| `+0.75σ to +1.50σ` | `73 – 88` | **Optimistic / Risk-On** | Healthy bullish momentum & breadth |
| `−0.75σ to +0.75σ` | `27 – 73` | **Neutral / Balanced** | Mid-cycle consolidation; stock-specific alpha |
| `−1.50σ to −0.75σ` | `12 – 27` | **Cautious / Risk-Off** | Defensive positioning & FX/vol stress |
| `≤ −1.50σ` | `0 – 12` | **Extreme Fear / Capitulation** | Contrarian accumulation / rebound setup |

---

## 5-Tab Interactive Dashboard

1. **Headline KMSI & 3-Pillar Overview**: `0–100` semi-circular Fear & Greed SVG gauge, Headline KMSI (`σ`), WoW/MoM deltas, 21D momentum, live market & KRX investor flow KPI strip, interactive multi-line SVG chart (`1M`–`ALL`) with KOSPI overlay, Korean macro event annotations, clickable pillar toggles, and collapsible dynamic **Show/Hide Statistics** table.
2. **Market Internals & 10-Stock Breadth**: Rebased relative performance (`KOSPI`, `KOSDAQ`, `Korea Semis`, `EWY`), `USD/KRW` vs. `20D KOSPI Realized Vol` stress chart, and sortable 10-stock KRX blue-chip breadth table with 63D sparklines.
3. **Donghak Ants Retail Flows & Macro Surveys**: Live KRX KOSPI & KOSDAQ Retail vs. Foreign vs. Institutional diverging flow bars, KODEX & KOSDAQ150 Leverage/Inverse-2X speculation curves, and lagged OECD/BOK CCSI/BSI + Korea Exports macro panels.
4. **Search Attention & Bilingual News Pulse**: Korean & Global Wikipedia search-attention curves, bilingual news sentiment index (`0–100`), keyword pill cloud, and language/tone-filterable live KR/EN headline feed.
5. **Contrarian Regimes, Backtest & Data Audit**: Conditional 1M/3M/6M forward-return matrix across `KOSPI`, `KOSDAQ`, `EWY`, and `Semis`, strictly causal 5 bps Tactical KOSPI Overlay equity & drawdown curves (`70/30` IS/OOS split), zero-look-ahead causality scorecard (`<= 1e-12`), 16-component provenance table, and persisted alert log.

---

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install --no-build-isolation --no-deps -e .

# 1. Refresh all free public feeds, compute 16 indicators & KMSI, run backtest, build HTML dashboard
kr-sentiment -v run --refresh

# 2. Rebuild standalone HTML dashboard from cached payload
kr-sentiment dashboard

# 3. Run zero-look-ahead causality & data provenance audit
kr-sentiment audit

# 4. Preview Monday Weekly Briefing & Extreme Alert HTML emails locally (never sends)
kr-sentiment weekly --mode dry-run
kr-sentiment alert --mode dry-run --force

# 5. Serve dashboard locally with one-click live POST /api/refresh support
kr-sentiment serve --host 127.0.0.1 --port 8765

# 6. Run full unit & causality test suite
pytest -v
```

---

## On-Demand Update Trigger

The dashboard header includes a **`↻ Refresh Data`** button opening an on-demand refresh modal with four seamless paths:

1. **Cloud One-Click Refresh (GitHub Actions)**: Trigger `.github/workflows/daily_sentiment.yml` directly from the hosted GitHub Pages dashboard using a fine-grained GitHub PAT (`actions: write`, stored locally in your browser's `localStorage` only), monitor workflow progress in real time, and hot-reload the newly published `dist/dashboard_payload.json` in place without losing your active tab or zoom state.
2. **Zero-Token Pull Latest Published Data**: Click **Pull Latest Published Data** to fetch `dashboard_payload.json` with `Cache-Control: no-store` from GitHub Pages (no token required) and immediately update all charts, gauges, and tables in place.
3. **Local Interactive Server (`kr-sentiment serve`)**: Run `kr-sentiment serve --host 127.0.0.1 --port 8765` and open `http://127.0.0.1:8765/`. The Refresh modal auto-detects `GET /api/status` and executes a serialized live `POST /api/refresh` pipeline rebuild (`dist/index.html`, `dist/korean_market_sentiment_dashboard.html`, and `dist/dashboard_payload.json`) directly from the UI.
4. **GitHub Actions UI**: Open the repository's **Actions → Daily KMSI Sentiment Refresh & Extreme Alerts → Run workflow** button directly from the modal's quick link.

---

## Automated HKT Workflows & GitHub Pages

- **Daily Market Refresh & Extreme Alerts** (`.github/workflows/daily_sentiment.yml`): Runs **Mon–Sat 06:00 AM HKT** (`0 22 * * 0-5` UTC), refreshes all feeds, rebuilds & deploys `dist/` (including `dist/dashboard_payload.json` for in-place hot-reload) to GitHub Pages, and dispatches SHA-256 deduplicated alerts only when an extreme condition triggers (`KMSI ≥ +1.50σ / ≤ −1.50σ`, regime transition, `|Momentum| ≥ 1.75σ`, or `|P1 − P2| ≥ 2.0σ` / any pillar `≥ 2.0σ`).
- **Weekly Executive Briefing** (`.github/workflows/weekly_briefing.yml`): Runs **Monday 07:30 AM HKT** (`30 23 * * 0` UTC).
- **SMTP Secrets** (Repository Settings → Secrets → Actions): `SMTP_HOST`, `SMTP_PORT` (`587`), `SMTP_USER`, `SMTP_PASS` (or `GMAIL_APP_PASSWORD`), `ALERT_TO_EMAIL`. Automatically falls back to `--mode dry-run` when secrets are unset.
- **Live Hosted Dashboard**: [https://msmwong.github.io/korean-market-sentiment/](https://msmwong.github.io/korean-market-sentiment/)

---

*Disclaimer: Independent quantitative market research & educational software built exclusively from public datasets. Informational purposes only — not investment advice.*
