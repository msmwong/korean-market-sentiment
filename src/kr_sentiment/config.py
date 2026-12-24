"""Configuration, data universe, publication lags, and shared contracts for KMSI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

# ---------------------------------------------------------------------------
# Filesystem paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
STATE_DIR = DATA_DIR / "state"
DIST_DIR = PROJECT_ROOT / "dist"
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

DASHBOARD_PAYLOAD_PATH = PROCESSED_DATA_DIR / "dashboard_payload.json"
DASHBOARD_HTML_PATH = DIST_DIR / "korean_market_sentiment_dashboard.html"
DASHBOARD_INDEX_PATH = DIST_DIR / "index.html"
DASHBOARD_DIST_PAYLOAD_PATH = DIST_DIR / "dashboard_payload.json"

KRX_FLOWS_STATE_PATH = STATE_DIR / "krx_investor_flows.json"
NEWS_HISTORY_STATE_PATH = STATE_DIR / "news_sentiment_history.json"
ALERT_HISTORY_PATH = STATE_DIR / "alert_history.json"
SENTIMENT_STATE_PATH = STATE_DIR / "sentiment_state.json"

WEEKLY_PREVIEW_PATH = PROCESSED_DATA_DIR / "weekly_briefing_preview.html"
ALERT_PREVIEW_PATH = PROCESSED_DATA_DIR / "alert_preview.html"

# ---------------------------------------------------------------------------
# Project metadata & defaults
# ---------------------------------------------------------------------------
PROJECT_TITLE = "Korean Market Sentiment Monitor (KMSI)"
TEAM_MEMBERS = ["RX", "Kuuga", "Kiva", "Agito", "Ex-Aid"]
DEFAULT_TIMEZONE = "Asia/Hong_Kong"
KST_TIMEZONE = "Asia/Seoul"
DEFAULT_DASHBOARD_URL = os.environ.get(
    "KMSI_DASHBOARD_URL",
    "https://msmwong.github.io/korean-market-sentiment/",
)
DEFAULT_RECIPIENT_EMAIL = os.environ.get("ALERT_TO_EMAIL", "")

YAHOO_START_DATE = "2014-01-01"
WIKI_START_DATE = "2015-07-01"
HISTORY_START_DATE = "2015-07-01"

USER_AGENT_BROWSER = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
USER_AGENT_WIKI = (
    "KoreanMarketSentimentResearch/1.0 "
    "(https://github.com/msmwong/korean-market-sentiment)"
)

# ---------------------------------------------------------------------------
# Yahoo Finance universe
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BreadthStockSpec:
    ticker: str
    name: str
    sector: str


KRX_BREADTH_LEADERS: Tuple[BreadthStockSpec, ...] = (
    BreadthStockSpec("005930.KS", "Samsung Electronics", "Semiconductors"),
    BreadthStockSpec("000660.KS", "SK Hynix", "Semiconductors"),
    BreadthStockSpec("035420.KS", "NAVER", "Internet / Tech"),
    BreadthStockSpec("035720.KS", "Kakao", "Internet / Tech"),
    BreadthStockSpec("005380.KS", "Hyundai Motor", "Autos"),
    BreadthStockSpec("000270.KS", "Kia", "Autos"),
    BreadthStockSpec("105560.KS", "KB Financial", "Financials"),
    BreadthStockSpec("055550.KS", "Shinhan Financial", "Financials"),
    BreadthStockSpec("207940.KS", "Samsung Biologics", "Healthcare / Bio"),
    BreadthStockSpec("068270.KS", "Celltrion", "Healthcare / Bio"),
)

YAHOO_CORE_TICKERS: Tuple[str, ...] = (
    "^KS11",      # KOSPI Composite
    "^KQ11",      # KOSDAQ Composite
    "^VIX",       # CBOE VIX
    "KRW=X",      # USD/KRW FX
    "EWY",        # iShares MSCI South Korea ETF
    "EEM",        # iShares MSCI Emerging Markets ETF
    "SOXX",       # iShares Semiconductor ETF
    "148070.KS",  # KOSEF 10Y KTB ETF
    "122630.KS",  # KODEX Leverage (2X KOSPI200)
    "252670.KS",  # KODEX 200 Futures Inverse 2X ("곱버스")
    "233740.KS",  # KODEX KOSDAQ150 Leverage
    "251340.KS",  # KODEX KOSDAQ150 Inverse
)

ALL_YAHOO_TICKERS: Tuple[str, ...] = tuple(
    dict.fromkeys(YAHOO_CORE_TICKERS + tuple(s.ticker for s in KRX_BREADTH_LEADERS))
)

# ---------------------------------------------------------------------------
# FRED macro & credit series + real-world publication lags (calendar days)
# ---------------------------------------------------------------------------
FRED_SERIES: Dict[str, Dict[str, object]] = {
    "CSCICP03KRM665S": {"name": "Korea Consumer Confidence (CCSI)", "lag_days": 30},
    "BSCICP03KRM665S": {"name": "Korea Business Confidence (BSI)", "lag_days": 30},
    "XTEXVA01KRM667S": {"name": "Korea Exports Value (USD)", "lag_days": 35},
    "IRLTLT01KRM156N": {"name": "Korea 10Y KTB Yield (OECD)", "lag_days": 30},
    "IR3TIB01KRM156N": {"name": "Korea 3M Rate (OECD)", "lag_days": 30},
    "BAMLEMCBPIOAS": {"name": "ICE BofA EM Corporate Plus OAS", "lag_days": 1},
}

FRED_PUBLICATION_LAGS: Dict[str, int] = {
    sid: int(meta["lag_days"]) for sid, meta in FRED_SERIES.items()
}

OECD_SDMX_KOR_SURVEYS_URL = (
    "https://sdmx.oecd.org/public/rest/data/"
    "OECD.SDD.STES,DSD_STES@DF_CLI,/KOR.M.CCICP+BCICP...AA...H"
    "?startPeriod=2014-01&format=csvfilewithlabels"
)

# ---------------------------------------------------------------------------
# Naver Mobile APIs (KRX investor flows & daily KTB yields)
# ---------------------------------------------------------------------------
NAVER_TREND_URLS: Dict[str, str] = {
    "kospi": "https://m.stock.naver.com/api/index/KOSPI/trend",
    "kosdaq": "https://m.stock.naver.com/api/index/KOSDAQ/trend",
}

NAVER_BOND_URLS: Dict[str, str] = {
    "ktb_10y": "https://m.stock.naver.com/front-api/marketIndex/prices?category=bond&reutersCode=KR10YT=RR&page=1&pageSize=60",
    "ktb_3y": "https://m.stock.naver.com/front-api/marketIndex/prices?category=bond&reutersCode=KR3YT=RR&page=1&pageSize=60",
}

# ---------------------------------------------------------------------------
# Daum Finance API (1Y+ daily historical KRX investor net buying flows)
# ---------------------------------------------------------------------------
DAUM_KRX_FLOW_URL_TEMPLATE = (
    "https://finance.daum.net/api/market_index/days?page={page}&perPage=100&market={market}"
)
KRX_FLOW_HISTORY_PAGES = 3
KRX_FLOW_HISTORY_MAX_DAYS = 300

# ---------------------------------------------------------------------------
# Wikimedia Pageviews clusters
# ---------------------------------------------------------------------------
WIKI_KO_BULLISH: Tuple[str, ...] = (
    "코스피",
    "코스닥",
    "삼성전자",
    "SK하이닉스",
    "주식",
)
WIKI_KO_FEAR: Tuple[str, ...] = (
    "공매도",
    "인버스",
    "환율",
    "금융위기",
    "기준금리",
)
WIKI_EN_GLOBAL: Tuple[str, ...] = (
    "KOSPI",
    "Samsung_Electronics",
    "South_Korean_won",
)

# ---------------------------------------------------------------------------
# Bilingual financial news RSS feeds
# ---------------------------------------------------------------------------
NEWS_RSS_FEEDS: Tuple[Dict[str, str], ...] = (
    {
        "id": "gnews_kr",
        "name": "Google News KR",
        "lang": "ko",
        "url": (
            "https://news.google.com/rss/search?q="
            "%EC%BD%94%EC%8A%A4%ED%94%BC+OR+%EC%BD%94%EC%8A%A4%EB%8B%A5+OR+"
            "%EC%82%BC%EC%84%B1%EC%A0%84%EC%9E%90+OR+SK%ED%95%98%EC%9D%B4%EB%8B%89%EC%8A%A4"
            "+when:7d&hl=ko&gl=KR&ceid=KR:ko"
        ),
    },
    {
        "id": "gnews_en",
        "name": "Google News EN",
        "lang": "en",
        "url": (
            "https://news.google.com/rss/search?q="
            "KOSPI+OR+Korea+stocks+OR+Samsung+Electronics+OR+SK+Hynix"
            "+when:7d&hl=en-US&gl=US&ceid=US:en"
        ),
    },
    {
        "id": "korea_herald",
        "name": "Korea Herald Business",
        "lang": "en",
        "url": "https://www.koreaherald.com/rss/020200000000.xml",
    },
)

# ---------------------------------------------------------------------------
# 3-Pillar & 16-Component quantitative model configuration
# ---------------------------------------------------------------------------
PILLAR_CONFIG: Dict[str, Dict[str, object]] = {
    "pillar_market_internals": {
        "name": "Market Internals & Cross-Asset",
        "short_name": "Market Internals",
        "weight": 0.45,
    },
    "pillar_retail_macro": {
        "name": "Retail Flows & Macro Surveys",
        "short_name": "Retail & Macro",
        "weight": 0.35,
    },
    "pillar_search_news": {
        "name": "Search Attention & News Pulse",
        "short_name": "Search & News",
        "weight": 0.20,
    },
}


@dataclass(frozen=True)
class ComponentSpec:
    id: str
    name: str
    pillar: str
    pillar_label: str
    sign: str
    source: str
    lag_days: int


COMPONENT_SPECS: Tuple[ComponentSpec, ...] = (
    # Pillar 1: Market Internals & Cross-Asset (7 components)
    ComponentSpec(
        "kospi_trend", "KOSPI Trend & Momentum", "pillar_market_internals",
        "Market Internals", "+", "Yahoo Finance (^KS11)", 0,
    ),
    ComponentSpec(
        "kosdaq_risk_appetite", "KOSDAQ vs KOSPI Risk Appetite", "pillar_market_internals",
        "Market Internals", "+", "Yahoo Finance (^KQ11 / ^KS11)", 0,
    ),
    ComponentSpec(
        "semi_bellwether", "Korea Semis & SOXX Bellwether", "pillar_market_internals",
        "Market Internals", "+", "Yahoo Finance (005930, 000660, SOXX)", 0,
    ),
    ComponentSpec(
        "krx_breadth", "KRX Top-10 Leaders Breadth", "pillar_market_internals",
        "Market Internals", "+", "Yahoo Finance (10 KRX Leaders)", 0,
    ),
    ComponentSpec(
        "kr_vol_regime", "Korea Volatility & VIX Regime", "pillar_market_internals",
        "Market Internals", "-", "Yahoo Finance (^KS11, ^KQ11, ^VIX)", 0,
    ),
    ComponentSpec(
        "usdkrw_fx_risk", "USD/KRW FX Sentiment", "pillar_market_internals",
        "Market Internals", "-", "Yahoo Finance (KRW=X)", 0,
    ),
    ComponentSpec(
        "ktb_em_risk", "EWY/EEM, EM Credit & KTB Curve", "pillar_market_internals",
        "Market Internals", "+", "Yahoo (EWY, EEM, 148070.KS) & FRED", 30,
    ),
    # Pillar 2: KRX Retail Flows & Macro Surveys (5 components)
    ComponentSpec(
        "kodex_lev_inv_ratio", "KODEX Leverage vs Inverse-2X", "pillar_retail_macro",
        "Retail & Macro", "+", "Yahoo Finance (122630.KS / 252670.KS)", 0,
    ),
    ComponentSpec(
        "kosdaq_lev_inv_ratio", "KOSDAQ150 Leverage vs Inverse", "pillar_retail_macro",
        "Retail & Macro", "+", "Yahoo Finance (233740.KS / 251340.KS)", 0,
    ),
    ComponentSpec(
        "ewy_offshore_flow", "EWY Offshore Flow & Basis", "pillar_retail_macro",
        "Retail & Macro", "+", "Yahoo Finance (EWY, ^KS11, KRW=X)", 0,
    ),
    ComponentSpec(
        "bok_ccsi_bsi", "Korea Consumer & Business Confidence", "pillar_retail_macro",
        "Retail & Macro", "+", "OECD SDMX (CCICP & BCICP) / FRED", 30,
    ),
    ComponentSpec(
        "korea_exports_macro", "Korea Exports YoY Growth", "pillar_retail_macro",
        "Retail & Macro", "+", "FRED / OECD (XTEXVA01KRM667S)", 35,
    ),
    # Pillar 3: Search Attention & News Pulse (4 components)
    ComponentSpec(
        "wiki_fomo_fear_polarity", "Korean Wiki FOMO vs Fear Polarity", "pillar_search_news",
        "Search & News", "+", "Wikimedia REST API (ko.wikipedia)", 0,
    ),
    ComponentSpec(
        "wiki_retail_attention_heat", "Korean Retail Search Attention Heat", "pillar_search_news",
        "Search & News", "+", "Wikimedia REST API (ko.wikipedia)", 0,
    ),
    ComponentSpec(
        "global_korea_attention", "Global Korea Equity Attention", "pillar_search_news",
        "Search & News", "+", "Wikimedia REST API (en.wikipedia)", 0,
    ),
    ComponentSpec(
        "news_headline_sentiment", "Bilingual Financial News Sentiment", "pillar_search_news",
        "Search & News", "+", "Google News KR/EN & Korea Herald RSS", 0,
    ),
)

# Rolling window & standardization constants
ZSCORE_WINDOW = 1260
ZSCORE_MIN_PERIODS = 126
MOMENTUM_ZSCORE_WINDOW = 252
COMPONENT_CLIP = 3.0
PILLAR_CLIP = 3.0
KMSI_CLIP = 3.5
KMSI_INDEX_SCALE = 1.25
MOMENTUM_DELTA_DAYS = 21
NEWS_HISTORY_MIN_COMPOSITE_OBS = 30

# Regime boundaries (shared contract with Kiva & Agito)
REGIME_BANDS: Tuple[Tuple[float, str, str, str], ...] = (
    (
        1.50,
        "Extreme Greed / Euphoria",
        "caution",
        "Crowded bullish positioning; elevated 1M-3M pullback risk warrants disciplined profit-taking.",
    ),
    (
        0.75,
        "Optimistic / Risk-On",
        "bullish",
        "Healthy bullish momentum, supportive breadth, and constructive cross-asset flows.",
    ),
    (
        -0.75,
        "Neutral / Balanced",
        "neutral",
        "Mid-cycle consolidation with balanced sentiment; favor stock-specific and sector-relative alpha.",
    ),
    (
        -1.50,
        "Cautious / Risk-Off",
        "caution",
        "Defensive positioning amid FX, volatility, or breadth stress; await momentum stabilization.",
    ),
    (
        -99.0,
        "Extreme Fear / Capitulation",
        "bearish",
        "Washout sentiment regime historically associated with strong 3M-6M contrarian rebound setups.",
    ),
)

REGIME_STUDY_BUCKETS: Tuple[str, ...] = (
    "Extreme Fear (<= -1.5)",
    "Cautious (-1.5 to -0.75)",
    "Neutral (-0.75 to +0.75)",
    "Optimistic (+0.75 to +1.5)",
    "Extreme Greed (>= +1.5)",
)

# Alert trigger thresholds
ALERT_EXTREME_HIGH = 1.50
ALERT_EXTREME_LOW = -1.50
ALERT_MOMENTUM_ABS = 1.75
ALERT_PILLAR_DIV_ABS = 2.00
ALERT_PILLAR_EXTREME_ABS = 2.00

# Backtest configuration
BACKTEST_COST_BPS = 5.0
BACKTEST_IS_FRACTION = 0.70

# Historical Korea market regime events (SPEC.md)
KOREA_MARKET_EVENTS: Tuple[Dict[str, str], ...] = (
    {"date": "2020-03-19", "label": "COVID Crash & Donghak Ant Surge"},
    {"date": "2021-07-06", "label": "KOSPI 3,305 Cycle Peak"},
    {"date": "2022-10-25", "label": "USD/KRW 1,440 & Legoland Credit Shock"},
    {"date": "2023-11-06", "label": "KRX Short-Selling Ban"},
    {"date": "2024-02-26", "label": "Korea Corporate Value-Up Program"},
    {"date": "2024-12-04", "label": "Martial Law FX & Political Shock"},
    {"date": "2025-03-31", "label": "KRX Short-Selling Resumption"},
)


def classify_regime(score: float | None) -> Tuple[str, str, str]:
    """Classify kmsi_score into (regime_label, regime_tone, contrarian_summary)."""
    if score is None or score != score:
        return (
            "Neutral / Balanced",
            "neutral",
            "Insufficient history to classify sentiment regime.",
        )
    if score >= 1.50:
        return REGIME_BANDS[0][1], REGIME_BANDS[0][2], REGIME_BANDS[0][3]
    if score >= 0.75:
        return REGIME_BANDS[1][1], REGIME_BANDS[1][2], REGIME_BANDS[1][3]
    if score > -0.75:
        return REGIME_BANDS[2][1], REGIME_BANDS[2][2], REGIME_BANDS[2][3]
    if score > -1.50:
        return REGIME_BANDS[3][1], REGIME_BANDS[3][2], REGIME_BANDS[3][3]
    return REGIME_BANDS[4][1], REGIME_BANDS[4][2], REGIME_BANDS[4][3]


def classify_pillar_tone(score: float | None) -> str:
    """Map pillar z-score to UI tone token ('bullish', 'neutral', 'caution', 'bearish')."""
    if score is None or score != score:
        return "neutral"
    if score >= 1.50:
        return "caution"
    if score >= 0.50:
        return "bullish"
    if score > -0.50:
        return "neutral"
    if score > -1.50:
        return "caution"
    return "bearish"


def classify_bucket_index(score: float) -> int:
    """Return index 0..4 into REGIME_STUDY_BUCKETS matching SPEC boundary inequalities."""
    if score <= -1.50:
        return 0
    if score < -0.75:
        return 1
    if score < 0.75:
        return 2
    if score < 1.50:
        return 3
    return 4
