# Korean Market Sentiment Monitor (KMSI) — RX Quantitative Specification & Payload Contract

> **Project Manager:** RX  
> **Team:** RX (Project Manager) · Kuuga (Data Analysis) · Kiva (Art Design) · Agito (Data Visualization) · Ex-Aid (Checker / Review)  
> **Repository:** `msmwong/korean-market-sentiment`  
> **CLI Command:** `kr-sentiment`  
> **Python Package:** `src/kr_sentiment/`

---

## 1. Scope & 3-Pillar Architecture

The **Korean Market Sentiment Index (`KMSI`)** is a strictly causal, daily multi-pillar quantitative sentiment system (history `2015-07-01` to present, aligned to the KOSPI `^KS11` trading calendar) built exclusively from **100% free, zero-API-key public data feeds**:

| Pillar | Weight | ID | Focus |
|---|---:|---|---|
| **Pillar 1** | **45%** | `pillar_market_internals` | Market Internals & Cross-Asset (KOSPI/KOSDAQ, Semis, Breadth, Vol, USD/KRW, Rates/EM Credit) |
| **Pillar 2** | **35%** | `pillar_retail_macro` | KRX Retail ("Donghak Ants") Flows & Macro Surveys (KODEX Lev/Inv-2X, KOSDAQ150 Lev/Inv, EWY Offshore Flow, BOK/OECD CCSI & BSI, Korea Exports + Live KRX Foreign/Retail/Inst Flow) |
| **Pillar 3** | **20%** | `pillar_search_news` | Search Attention & Bilingual Financial News Sentiment (Korean Wikipedia FOMO vs. Fear Clusters, Retail Attention Heat, Global Korea Attention + Live Korean/English RSS Headline Sentiment) |

---

## 2. Exact 16-Component Universe & Causality Rules

Every time-series component is oriented so **`+` = Bullish / Risk-On / Euphoric** and **`-` = Bearish / Risk-Off / Fearful**, standardized via a strictly causal **1260-trading-day (5-year) rolling z-score** (`min_periods=126`, `ddof=1`), and clipped to `[-3.0, +3.0]` before pillar aggregation so sustained multi-quarter bull markets and monthly macro surveys retain full cycle context.

### Strict Zero-Look-Ahead Rules (Verified by Ex-Aid to `1e-12`)
1. **No future information**: Rolling z-scores, EMAs, returns, volatility, and composites at date $t$ use only observations $\le t$.
2. **Real-world publication lags** on monthly FRED/OECD macro series before forward-filling onto the daily KOSPI calendar:
   - `CSCICP03KRM665S` (Korea Consumer Confidence CCSI): **`+30 calendar days`**
   - `BSCICP03KRM665S` (Korea Business Confidence BSI): **`+30 calendar days`**
   - `XTEXVA01KRM667S` (Korea Exports Value): **`+35 calendar days`**
   - `IRLTLT01KRM156N` (Korea 10Y KTB Yield) & `IR3TIB01KRM156N` (Korea 3M Rate): **`+30 calendar days`**
3. **End-truncation invariance**: Re-running the full pipeline on any truncated history ending at $T - k$ ($k \in \{21, 63\}$) must match the full-sample values on all dates $\le T - k$ within `1e-12`.

### Component Table

| # | Component ID | Pillar | Sign | Public Source & Formula |
|---|---|---|---|---|
| 1 | `kospi_trend` | P1 | `+` | Yahoo `^KS11`: equal blend of 63D log-return & `(Close / EMA126 - 1)` |
| 2 | `kosdaq_risk_appetite` | P1 | `+` | Yahoo `^KQ11` & `^KS11`: `0.70 * (0.5 * log(KQ/KQ_63) + 0.5 * (KQ/EMA126 - 1)) + 0.30 * log((KQ/KS)/(KQ/KS)_63)` (absolute + relative blend) |
| 3 | `semi_bellwether` | P1 | `+` | Yahoo `005930.KS` (Samsung), `000660.KS` (SK Hynix) & `SOXX`: `0.65 * (0.5 * log(Samsung/Samsung_63) + 0.5 * log(SKHynix/SKHynix_63)) + 0.35 * log(SOXX/SOXX_63)` |
| 4 | `krx_breadth` | P1 | `+` | 10 liquid KRX leaders (`005930.KS`, `000660.KS`, `035420.KS`, `035720.KS`, `005380.KS`, `000270.KS`, `105560.KS`, `055550.KS`, `207940.KS`, `068270.KS`): fraction above 50D SMA blended with cross-sectional median 21D return |
| 5 | `kr_vol_regime` | P1 | `-` (inverted) | `-1 *` equal 1260D causal z-score blend of 20D annualized **downside semi-volatility** of `^KS11`, 20D downside semi-volatility of `^KQ11`, and `^VIX` level |
| 6 | `usdkrw_fx_risk` | P1 | `-` (inverted) | `-1 *` 63D log-change in `KRW=X` (KRW appreciation = positive sentiment) |
| 7 | `ktb_em_risk` | P1 | `+` | Equal blend of `EWY`/`EEM` 63D relative return, inverted FRED `BAMLEMCBPIOAS` (EM Corp OAS), and Korea bond momentum (`148070.KS` 63D return + lagged KTB curve `10Y - 3M` steepness) |
| 8 | `kodex_lev_inv_ratio` | P2 | `+` | Yahoo `122630.KS` (KODEX Leverage 2X) vs `252670.KS` (KODEX 200 Futures Inverse 2X "곱버스"): `log(20D avg dollar vol 122630 / 20D avg dollar vol 252670)` + 20D signed volume impulse |
| 9 | `kosdaq_lev_inv_ratio` | P2 | `+` | Yahoo `233740.KS` (KODEX KOSDAQ150 Leverage) vs `251340.KS` (KODEX KOSDAQ150 Inverse): `log(20D avg dollar vol 233740 / 20D avg dollar vol 251340)` |
| 10 | `ewy_offshore_flow` | P2 | `+` | Yahoo `EWY`: 20D average of signed dollar-volume flow (`sign(ret) * dollar_vol / 63D_avg_dollar_vol`) + 20D `EWY` vs FX-adjusted `^KS11` offshore basis change |
| 11 | `bok_ccsi_bsi` | P2 | `+` | FRED/OECD `CSCICP03KRM665S` (CCSI, `+30d` lag) & `BSCICP03KRM665S` (BSI, `+30d` lag): `0.5 * (CCSI - 100) + 0.5 * (BSI - 100)` anchored at 100 and standardized over 1260D |
| 12 | `korea_exports_macro` | P2 | `+` | FRED `XTEXVA01KRM667S` (`+35d` lag): 12M YoY Korea exports growth rate |
| 13 | `wiki_fomo_fear_polarity` | P3 | `+` | Wikimedia REST API (`ko.wikipedia`, daily 2015–present): 20D rolling `log((1 + Bullish Cluster Views) / (1 + Fear Cluster Views))` where Bullish = `[코스피, 코스닥, 삼성전자, SK하이닉스, 주식]` and Fear = `[공매도, 인버스, 환율, 금융위기, 기준금리]` |
| 14 | `wiki_retail_attention_heat` | P3 | `+` | Wikimedia `ko.wikipedia` total equity attention ratio (`20D mean / 126D mean - 1`) scaled smoothly by `tanh(21D ^KS11 log-return / 0.05)` |
| 15 | `global_korea_attention` | P3 | `+` | Wikimedia `en.wikipedia` (`KOSPI`, `Samsung_Electronics`, `South_Korean_won`) 20D/126D attention ratio scaled smoothly by `tanh(21D EWY log-return / 0.05)` |
| 16 | `news_headline_sentiment` | P3 | `+` | Live Bilingual RSS News Sentiment (`Google News KR`, `Google News EN`, `Korea Herald Business`): lexicon-scored polarity `[-1, +1]` persisted daily in `data/state/news_sentiment_history.json` (used in historical composite once `>= 30` observations exist; always displayed live in Tab 4 & emails alongside Wikipedia historical proxy) |

### Supplementary Live Institutional Feeds (Displayed in Dashboard & Persisted in `data/state/`)
- **Live KRX Investor Flows** (`m.stock.naver.com/api/index/KOSPI/trend` & `/KOSDAQ/trend`): Latest trading-day Retail (`personalValue`), Foreign (`foreignValue`), and Institutional (`institutionalValue`) net buying (KRW 100M / 억원), persisted chronologically in `data/state/krx_investor_flows.json`.
- **Live Daily KTB 10Y & 3Y Yields** (`m.stock.naver.com/front-api/marketIndex/prices?category=bond&reutersCode=KR10YT=RR` and `KR3YT=RR`): Latest daily KTB 10Y, KTB 3Y, and 10Y–3Y spread (`bps`).

---

## 3. Composite KMSI, Regimes & Alerts

- **Pillar Scores**: Equal-weighted average of available clipped component z-scores within each pillar, clipped to `[-3.0, +3.0]`.
- **Raw Composite**: `0.45 * P1 + 0.35 * P2 + 0.20 * P3` (renormalized dynamically if a pillar is unavailable early in sample).
- **Headline `kmsi_score` (`σ`)**: Zero-mean-shift causal 5-year (`1260D`, `min_periods=126`) Root-Mean-Square (RMS) scaling of Raw Composite (`raw_composite / sqrt(rolling_mean(raw_composite^2, 1260))`), clipped to `[-3.5, +3.5]`, preserving exact sign (`sign(kmsi_score) == sign(raw_composite)`).
- **Fear & Greed Index (`kmsi_index`, `0–100`)**: `100.0 * norm.cdf(kmsi_score / 1.25)`.
- **Sentiment Momentum (`kmsi_momentum`)**: 252D rolling z-score of 21D change in `kmsi_score`.

### Regimes & Tone Mapping (Shared Contract with Kiva & Agito)

| `kmsi_score` Range | `kmsi_index` | `regime_label` | `regime_tone` | Contrarian Implication |
|---|---|---|---|---|
| `>= +1.50σ` | `88–100` | `Extreme Greed / Euphoria` | `caution` | Crowded upside; elevated 1M–3M pullback risk |
| `+0.75σ to +1.50σ` | `73–88` | `Optimistic / Risk-On` | `bullish` | Healthy bullish momentum & breadth |
| `-0.75σ to +0.75σ` | `27–73` | `Neutral / Balanced` | `neutral` | Mid-cycle consolidation; stock-specific alpha |
| `-1.50σ to -0.75σ` | `12–27` | `Cautious / Risk-Off` | `caution` | Defensive positioning & FX/vol stress |
| `<= -1.50σ` | `0–12` | `Extreme Fear / Capitulation` | `bearish` | Contrarian accumulation / rebound setup |

### Event-Driven Alert Triggers (SHA-256 Deduplicated)
1. Headline KMSI breaches `>= +1.50σ` (Extreme Greed) or `<= -1.50σ` (Extreme Fear).
2. Regime transition across any of the 5 regime boundaries.
3. Sentiment Momentum shock: `|kmsi_momentum| >= 1.75σ`.
4. Pillar divergence alert: `|P1 - P2| >= 2.0σ` (e.g., Retail Euphoria vs. Market Breakdown) or any single Pillar `|score| >= 2.0σ`.

---

## 4. Contrarian Forward-Return Study & Tactical Backtest

- **Conditional Forward Returns** (strictly causal using daily `kmsi_score` bucket at date $t$):
  - Assets: `KOSPI (^KS11)`, `KOSDAQ (^KQ11)`, `EWY (USD)`, `Korea Semis (005930/000660 EW)`
  - Horizons: `1M (21d)`, `3M (63d)`, `6M (126d)`
  - Metrics per bucket: `count`, `mean_ret_pct`, `median_ret_pct`, `hit_rate_pct`, `avg_max_dd_pct`
- **Tactical KOSPI Overlay Backtest** (`5 bps` one-way transaction cost, `T+1` execution lag, zero look-ahead):
  - Weight schedule driven solely by lagged `kmsi_score` & `kmsi_momentum`:
    - Extreme Fear (`<= -1.50σ`) or recovering from oversold: `1.25x` contrarian overweight
    - Risk-On (`+0.25σ to +1.50σ`): `1.00x` full exposure
    - Neutral (`-0.75σ to +0.25σ`): `0.85x` core exposure
    - Risk-Off Stress (`-1.50σ to -0.75σ` with negative momentum): `0.40x` defensive
    - Extreme Greed (`>= +1.50σ` with rolling-over momentum `< 0`): `0.50x` trim
  - Reported across **Full Sample**, **70% In-Sample (IS)**, and **30% Out-of-Sample (OOS)**: CAGR, Ann Vol, Sharpe, Max Drawdown, Calmar, Turnover, vs. `KOSPI Buy & Hold`.

---

## 5. JSON Payload Schema (`data/processed/dashboard_payload.json`)

Kuuga produces `dashboard_payload.json`, which Agito embeds into `dashboard.html` and Kiva's email templates consume via `alerts.py`:

```json
{
  "meta": {
    "project": "Korean Market Sentiment Monitor (KMSI)",
    "generated_at_utc": "ISO-8601",
    "generated_at_hkt": "YYYY-MM-DD HH:MM HKT",
    "as_of_date": "YYYY-MM-DD",
    "history_start": "YYYY-MM-DD",
    "n_trading_days": 2500,
    "team": ["RX", "Kuuga", "Kiva", "Agito", "Ex-Aid"]
  },
  "latest": {
    "kmsi_score": 0.42,
    "kmsi_index": 63.1,
    "kmsi_percentile_all": 66.4,
    "kmsi_percentile_5y": 64.2,
    "kmsi_wow_delta": 0.18,
    "kmsi_mom_delta": -0.25,
    "kmsi_momentum": 0.31,
    "regime_label": "Neutral / Balanced",
    "regime_tone": "neutral",
    "contrarian_summary": "...",
    "pillars": {
      "pillar_market_internals": {"name": "Market Internals & Cross-Asset", "weight": 0.45, "score": 0.55, "wow": 0.12, "percentile": 70.1, "tone": "bullish"},
      "pillar_retail_macro": {"name": "Retail Flows & Macro Surveys", "weight": 0.35, "score": 0.30, "wow": 0.21, "percentile": 61.5, "tone": "neutral"},
      "pillar_search_news": {"name": "Search Attention & News Pulse", "weight": 0.20, "score": 0.28, "wow": 0.05, "percentile": 59.0, "tone": "neutral"}
    },
    "market_snapshot": {
      "kospi_close": 2500.0, "kospi_1d_pct": -0.5, "kospi_1m_pct": 2.1, "kospi_ytd_pct": 5.4,
      "kosdaq_close": 750.0, "kosdaq_1d_pct": -0.3, "kosdaq_1m_pct": 1.8,
      "usdkrw": 1430.5, "usdkrw_1m_pct": 1.2,
      "ewy_close": 60.2, "ewy_1m_pct": 1.1,
      "kospi_vol_20d": 16.5, "vix": 15.2,
      "ktb_10y": 3.65, "ktb_3y": 3.56, "ktb_spread_bps": 9.7,
      "ccsi_latest": 100.2, "bsi_latest": 99.1, "exports_yoy_pct": 7.4
    },
    "krx_live_flows": {
      "bizdate": "2026-12-15",
      "kospi": {"personal_bn_krw": 1177.6, "foreign_bn_krw": -1748.7, "institutional_bn_krw": 98.5},
      "kosdaq": {"personal_bn_krw": 173.6, "foreign_bn_krw": -160.4, "institutional_bn_krw": -6.8},
      "history": []
    }
  },
  "timeseries": {
    "dates": ["YYYY-MM-DD", "..."],
    "kmsi_score": [],
    "kmsi_index": [],
    "kmsi_momentum": [],
    "pillar_market_internals": [],
    "pillar_retail_macro": [],
    "pillar_search_news": [],
    "kospi": [],
    "kosdaq": [],
    "usdkrw": [],
    "ewy": [],
    "semi_basket": [],
    "kospi_vol_20d": [],
    "kodex_lev_inv_z": [],
    "kosdaq_lev_inv_z": [],
    "ewy_flow_z": [],
    "bok_ccsi": [],
    "bok_bsi": [],
    "exports_yoy": [],
    "wiki_fomo_fear_z": [],
    "wiki_attention_heat_z": [],
    "global_attention_z": []
  },
  "events": [
    {"date": "2020-03-19", "label": "COVID Crash & Donghak Ant Surge"},
    {"date": "2021-07-06", "label": "KOSPI 3,305 Cycle Peak"},
    {"date": "2022-10-25", "label": "USD/KRW 1,440 & Legoland Credit Shock"},
    {"date": "2023-11-06", "label": "KRX Short-Selling Ban"},
    {"date": "2024-02-26", "label": "Korea Corporate Value-Up Program"},
    {"date": "2024-12-04", "label": "Martial Law FX & Political Shock"},
    {"date": "2025-03-31", "label": "KRX Short-Selling Resumption"}
  ],
  "components": [
    {
      "id": "kospi_trend", "name": "KOSPI Trend & Momentum", "pillar": "pillar_market_internals",
      "pillar_label": "Market Internals", "sign": "+", "source": "Yahoo Finance (^KS11)",
      "lag_days": 0, "latest_z": 0.45, "wow_delta": 0.10, "percentile_5y": 65.2,
      "sparkline_63d": [], "status": "live", "last_date": "YYYY-MM-DD"
    }
  ],
  "breadth_stocks": [
    {
      "ticker": "005930.KS", "name": "Samsung Electronics", "sector": "Semiconductors",
      "close": 70000, "ret_1d_pct": 0.5, "ret_21d_pct": 3.2, "ret_63d_pct": 8.1,
      "above_50dma": true, "dist_50dma_pct": 4.2, "sparkline_63d": []
    }
  ],
  "news_pulse": {
    "as_of_hkt": "YYYY-MM-DD HH:MM HKT",
    "headline_count": 60,
    "kr_count": 30,
    "en_count": 30,
    "sentiment_score": 0.14,
    "sentiment_index_100": 57.0,
    "sentiment_label": "Mildly Bullish",
    "sentiment_tone": "bullish",
    "bullish_pct": 45.0,
    "neutral_pct": 30.0,
    "bearish_pct": 25.0,
    "top_keywords": [{"term": "KOSPI", "count": 18, "tone": "neutral"}],
    "headlines": [
      {
        "title": "...", "source": "...", "lang": "ko", "published": "YYYY-MM-DD HH:MM",
        "url": "https://...", "score": 0.65, "tone": "bullish", "matched_terms": ["반등", "외국인 순매수"]
      }
    ],
    "history": []
  },
  "regime_study": {
    "buckets": ["Extreme Fear (<= -1.5)", "Cautious (-1.5 to -0.75)", "Neutral (-0.75 to +0.75)", "Optimistic (+0.75 to +1.5)", "Extreme Greed (>= +1.5)"],
    "assets": {
      "KOSPI": {"1M": [], "3M": [], "6M": []},
      "KOSDAQ": {"1M": [], "3M": [], "6M": []},
      "EWY": {"1M": [], "3M": [], "6M": []},
      "Semis": {"1M": [], "3M": [], "6M": []}
    }
  },
  "backtest": {
    "dates": [],
    "strategy_nav": [],
    "benchmark_nav": [],
    "strategy_dd": [],
    "benchmark_dd": [],
    "strategy_weight": [],
    "split_date": "YYYY-MM-DD",
    "metrics": {
      "full": {"strategy": {}, "benchmark": {}},
      "is": {"strategy": {}, "benchmark": {}},
      "oos": {"strategy": {}, "benchmark": {}}
    }
  },
  "audit": {
    "causality_max_diff": 0.0,
    "causality_passed": true,
    "sources": [
      {"name": "Yahoo Finance", "series_count": 20, "status": "live", "last_date": "YYYY-MM-DD", "lag_days": 0}
    ],
    "alert_history": []
  }
}
```
