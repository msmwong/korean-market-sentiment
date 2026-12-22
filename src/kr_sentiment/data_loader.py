"""Parallel free public data ingestion, disk caching, and provenance tracking for KMSI."""

from __future__ import annotations

import io
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
from curl_cffi import requests as cffi_requests

from kr_sentiment.config import (
    ALL_YAHOO_TICKERS,
    DAUM_KRX_FLOW_URL_TEMPLATE,
    FRED_SERIES,
    KRX_FLOW_HISTORY_MAX_DAYS,
    KRX_FLOW_HISTORY_PAGES,
    KRX_FLOWS_STATE_PATH,
    KST_TIMEZONE,
    NAVER_BOND_URLS,
    NAVER_TREND_URLS,
    NEWS_HISTORY_STATE_PATH,
    OECD_SDMX_KOR_SURVEYS_URL,
    RAW_DATA_DIR,
    USER_AGENT_BROWSER,
    USER_AGENT_WIKI,
    WIKI_EN_GLOBAL,
    WIKI_KO_BULLISH,
    WIKI_KO_FEAR,
    WIKI_START_DATE,
    YAHOO_START_DATE,
)
from kr_sentiment.news_sentiment import fetch_and_score_news

LOGGER = logging.getLogger(__name__)


@dataclass
class KMSIDataset:
    """Container for all raw public market, macro, Wikimedia, Naver, and news feeds."""

    yahoo_close: Dict[str, pd.Series] = field(default_factory=dict)
    yahoo_adj_close: Dict[str, pd.Series] = field(default_factory=dict)
    yahoo_volume: Dict[str, pd.Series] = field(default_factory=dict)
    fred_series: Dict[str, pd.Series] = field(default_factory=dict)
    wiki_ko_bullish: pd.DataFrame = field(default_factory=pd.DataFrame)
    wiki_ko_fear: pd.DataFrame = field(default_factory=pd.DataFrame)
    wiki_en_global: pd.DataFrame = field(default_factory=pd.DataFrame)
    naver_ktb_10y: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    naver_ktb_3y: pd.Series = field(default_factory=lambda: pd.Series(dtype=float))
    krx_live_flows: Dict[str, Any] = field(default_factory=dict)
    news_pulse: Dict[str, Any] = field(default_factory=dict)
    provenance: List[Dict[str, Any]] = field(default_factory=list)
    series_status: Dict[str, Dict[str, Any]] = field(default_factory=dict)


def _safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")


def _parse_krx_eok_to_bn(raw_val: Any) -> Optional[float]:
    """Convert Naver KRX investor flow string (100M KRW / 억원) to KRW Bn (10억원)."""
    if raw_val is None:
        return None
    s = str(raw_val).replace(",", "").replace("+", "").strip()
    if not s or s == "-":
        return None
    try:
        return round(float(s) / 10.0, 2)
    except ValueError:
        return None


def _parse_daum_krw_to_bn(raw_val: Any) -> Optional[float]:
    """Convert Daum Finance KRW investor flow value to KRW Bn (10억원), rounded to 1 decimal."""
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        return None
    if np.isnan(val) or np.isinf(val):
        return None
    return round(val / 1e9, 1)


def _parse_daum_krx_flow_rows(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Optional[float]]]:
    """Parse Daum Finance daily market_index/days JSON rows into bizdate -> investor flow dicts."""
    parsed: Dict[str, Dict[str, Optional[float]]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        date_str = str(row.get("date") or "").strip()[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
            continue
        entry = {
            "personal_bn_krw": _parse_daum_krw_to_bn(row.get("individualStraightPurchasePrice")),
            "foreign_bn_krw": _parse_daum_krw_to_bn(row.get("foreignStraightPurchasePrice")),
            "institutional_bn_krw": _parse_daum_krw_to_bn(row.get("institutionStraightPurchasePrice")),
        }
        if all(v is None for v in entry.values()):
            continue
        if date_str not in parsed:
            parsed[date_str] = entry
    return parsed


def _is_cache_fresh(path: Path, max_age_hours: float = 12.0) -> bool:
    if not path.exists():
        return False
    return (time.time() - path.stat().st_mtime) < (max_age_hours * 3600.0)


# ---------------------------------------------------------------------------
# 1. Yahoo Finance v8 Chart API
# ---------------------------------------------------------------------------
def _fetch_yahoo_symbol(
    symbol: str,
    start_date: str = YAHOO_START_DATE,
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
) -> Tuple[str, pd.DataFrame, str]:
    """Fetch daily OHLCV/adjclose from Yahoo v8 chart API with disk cache fallback."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"yahoo_{_safe_filename(symbol)}.csv"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=12.0):
        df = pd.read_csv(cache_path, parse_dates=["date"]).set_index("date")
        return symbol, df, "cached"

    p1 = int(pd.Timestamp(start_date, tz="UTC").timestamp())
    p2 = int(datetime.now(timezone.utc).timestamp()) + 86400
    hosts = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")

    last_err: Optional[Exception] = None
    for attempt in range(3):
        host = hosts[attempt % len(hosts)]
        url = (
            f"https://{host}/v8/finance/chart/{quote(symbol, safe='')}"
            f"?period1={p1}&period2={p2}&interval=1d&includeAdjustedClose=true"
        )
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=20,
            )
            if resp.status_code == 200:
                payload = resp.json()
                result_list = payload.get("chart", {}).get("result") or []
                if not result_list:
                    raise ValueError(f"Empty chart result for {symbol}")
                res = result_list[0]
                meta = res.get("meta") or {}
                tz_name = meta.get("exchangeTimezoneName") or "UTC"
                try:
                    tz = ZoneInfo(tz_name)
                except Exception:
                    tz = timezone.utc

                timestamps = res.get("timestamp") or []
                quote_obj = (res.get("indicators", {}).get("quote") or [{}])[0]
                closes = quote_obj.get("close") or []
                volumes = quote_obj.get("volume") or [np.nan] * len(timestamps)
                adj_list = res.get("indicators", {}).get("adjclose") or []
                adj_closes = adj_list[0].get("adjclose") if adj_list else closes

                rows = []
                for ts, c, ac, v in zip(timestamps, closes, adj_closes, volumes):
                    if c is None:
                        continue
                    dt_local = datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone(tz)
                    day_ts = pd.Timestamp(dt_local.date())
                    rows.append(
                        {
                            "date": day_ts,
                            "close": float(c),
                            "adj_close": float(ac) if ac is not None else float(c),
                            "volume": float(v) if v is not None else np.nan,
                        }
                    )

                if not rows:
                    raise ValueError(f"No valid bars for {symbol}")

                df = (
                    pd.DataFrame(rows)
                    .drop_duplicates(subset=["date"], keep="last")
                    .sort_values("date")
                    .set_index("date")
                )
                df.to_csv(cache_path, index_label="date")
                return symbol, df, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(0.5 * (attempt + 1))

    # Fallback via yfinance (uses curl_cffi + crumb session) if v8 endpoint was rate-limited
    try:
        import yfinance as yf

        hist = yf.Ticker(symbol).history(start=start_date, interval="1d", auto_adjust=False, actions=False)
        if hist is not None and not hist.empty and "Close" in hist.columns:
            idx = pd.to_datetime(hist.index)
            if idx.tz is not None:
                idx = idx.tz_localize(None)
            df = pd.DataFrame(
                {
                    "close": pd.to_numeric(hist["Close"], errors="coerce"),
                    "adj_close": pd.to_numeric(hist.get("Adj Close", hist["Close"]), errors="coerce"),
                    "volume": pd.to_numeric(hist.get("Volume", np.nan), errors="coerce"),
                },
                index=idx.normalize(),
            ).dropna(subset=["close"])
            df["adj_close"] = df["adj_close"].fillna(df["close"])
            df = df[~df.index.duplicated(keep="last")].sort_index()
            if not df.empty:
                df.to_csv(cache_path, index_label="date")
                return symbol, df, "live"
    except Exception as exc:
        last_err = exc

    if cache_path.exists():
        LOGGER.warning("Yahoo %s failed (%s); using cached CSV.", symbol, last_err)
        df = pd.read_csv(cache_path, parse_dates=["date"]).set_index("date")
        return symbol, df, "cached"

    LOGGER.error("Yahoo %s failed with no cache: %s", symbol, last_err)
    empty = pd.DataFrame(columns=["close", "adj_close", "volume"], index=pd.DatetimeIndex([], name="date"))
    return symbol, empty, "unavailable"


# ---------------------------------------------------------------------------
# 2. FRED CSV via curl_cffi
# ---------------------------------------------------------------------------
def _fetch_fred_series(
    series_id: str,
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
) -> Tuple[str, pd.Series, str]:
    """Fetch FRED CSV using curl_cffi Chrome impersonation with retry and cache fallback."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"fred_{_safe_filename(series_id)}.csv"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=24.0):
        ser = _read_fred_csv(cache_path.read_text(encoding="utf-8"), series_id)
        return series_id, ser, "cached"

    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={quote(series_id, safe='')}"
    last_err: Optional[Exception] = None
    for attempt in range(4):
        try:
            resp = cffi_requests.get(url, impersonate="chrome", timeout=25)
            if resp.status_code == 200 and "," in resp.text:
                ser = _read_fred_csv(resp.text, series_id)
                if not ser.empty:
                    cache_path.write_text(resp.text, encoding="utf-8")
                    return series_id, ser, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(1.2 * (attempt + 1))

    if cache_path.exists():
        LOGGER.warning("FRED %s failed (%s); using cached CSV.", series_id, last_err)
        ser = _read_fred_csv(cache_path.read_text(encoding="utf-8"), series_id)
        return series_id, ser, "cached"

    LOGGER.warning("FRED %s unavailable and no cache exists: %s", series_id, last_err)
    return series_id, pd.Series(dtype=float, name=series_id), "unavailable"


def _read_fred_csv(csv_text: str, series_id: str) -> pd.Series:
    df = pd.read_csv(io.StringIO(csv_text))
    if df.shape[1] < 2:
        return pd.Series(dtype=float, name=series_id)
    date_col = df.columns[0]
    val_col = df.columns[1]
    dates = pd.to_datetime(df[date_col], errors="coerce")
    vals = pd.to_numeric(df[val_col], errors="coerce")
    ser = pd.Series(vals.values, index=dates, name=series_id).dropna()
    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    return ser


# ---------------------------------------------------------------------------
# 2b. OECD SDMX Live Korea Surveys (CCICP -> CCSI, BCICP -> BSI)
# ---------------------------------------------------------------------------
def _parse_oecd_kor_surveys(csv_text: str) -> Dict[str, pd.Series]:
    """Parse OECD SDMX CSV into canonical CCSI (CSCICP03KRM665S) and BSI (BSCICP03KRM665S) monthly series."""
    df = pd.read_csv(io.StringIO(csv_text))
    if not {"MEASURE", "TIME_PERIOD", "OBS_VALUE"}.issubset(df.columns):
        return {}

    measure_map = {
        "CCICP": "CSCICP03KRM665S",
        "BCICP": "BSCICP03KRM665S",
    }
    out: Dict[str, pd.Series] = {}
    for measure, canonical_id in measure_map.items():
        sub = df.loc[df["MEASURE"] == measure, ["TIME_PERIOD", "OBS_VALUE"]].copy()
        if sub.empty:
            continue
        dates = pd.to_datetime(sub["TIME_PERIOD"].astype(str).str.strip() + "-01", errors="coerce")
        vals = pd.to_numeric(sub["OBS_VALUE"], errors="coerce")
        ser = pd.Series(vals.values, index=dates, name=canonical_id).dropna()
        ser = ser[~ser.index.duplicated(keep="last")].sort_index()
        if not ser.empty:
            out[canonical_id] = ser.astype(float)
    return out


def _fetch_oecd_kor_surveys(
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
) -> Tuple[Dict[str, pd.Series], str]:
    """Fetch live Korea CCSI & BSI from OECD SDMX REST API with disk cache in data/raw/oecd_kor_surveys.csv."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / "oecd_kor_surveys.csv"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=24.0):
        parsed = _parse_oecd_kor_surveys(cache_path.read_text(encoding="utf-8"))
        if parsed:
            return parsed, "cached"

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            resp = requests.get(
                OECD_SDMX_KOR_SURVEYS_URL,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=25,
            )
            if resp.status_code == 200 and "TIME_PERIOD" in resp.text:
                parsed = _parse_oecd_kor_surveys(resp.text)
                if parsed:
                    cache_path.write_text(resp.text, encoding="utf-8")
                    return parsed, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(1.0 * (attempt + 1))

    if cache_path.exists():
        LOGGER.warning("OECD SDMX Korea surveys failed (%s); falling back to cached CSV.", last_err)
        parsed = _parse_oecd_kor_surveys(cache_path.read_text(encoding="utf-8"))
        if parsed:
            return parsed, "cached"

    LOGGER.warning("OECD SDMX Korea surveys unavailable (%s); falling back to FRED.", last_err)
    return {}, "unavailable"


# ---------------------------------------------------------------------------
# 3. Wikimedia Pageviews REST API
# ---------------------------------------------------------------------------
def _fetch_wiki_article(
    project: str,
    article: str,
    start_date: str = WIKI_START_DATE,
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
) -> Tuple[str, str, pd.Series, str]:
    """Fetch daily Wikimedia pageviews for an article from 2015-07-01 to present."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_art = _safe_filename(quote(article, safe=""))
    cache_path = cache_dir / f"wiki_{_safe_filename(project)}_{safe_art}.json"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=18.0):
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        return project, article, _parse_wiki_items(raw, article), "cached"

    start_compact = pd.Timestamp(start_date).strftime("%Y%m%d")
    end_compact = datetime.now(timezone.utc).strftime("%Y%m%d")
    encoded_article = quote(article, safe="")
    url = (
        f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
        f"{project}/all-access/user/{encoded_article}/daily/{start_compact}/{end_compact}"
    )

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT_WIKI},
                timeout=20,
            )
            if resp.status_code == 200:
                raw = resp.json()
                ser = _parse_wiki_items(raw, article)
                if not ser.empty:
                    cache_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
                    return project, article, ser, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(0.8 * (attempt + 1))

    if cache_path.exists():
        LOGGER.warning("Wikimedia %s/%s failed (%s); using cache.", project, article, last_err)
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        return project, article, _parse_wiki_items(raw, article), "cached"

    LOGGER.warning("Wikimedia %s/%s unavailable: %s", project, article, last_err)
    return project, article, pd.Series(dtype=float, name=article), "unavailable"


def _parse_wiki_items(raw_json: Dict[str, Any], name: str) -> pd.Series:
    items = raw_json.get("items") or []
    dates: List[pd.Timestamp] = []
    views: List[float] = []
    for item in items:
        ts = str(item.get("timestamp") or "")
        if len(ts) >= 8:
            dates.append(pd.Timestamp(f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"))
            views.append(float(item.get("views") or 0.0))
    if not dates:
        return pd.Series(dtype=float, name=name)
    ser = pd.Series(views, index=pd.DatetimeIndex(dates), name=name)
    ser = ser[~ser.index.duplicated(keep="last")].sort_index()
    return ser


# ---------------------------------------------------------------------------
# 4. Naver Mobile APIs (KRX Investor Flows & Daily KTB Yields)
# ---------------------------------------------------------------------------
def _fetch_naver_json(
    key: str,
    url: str,
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
) -> Tuple[Optional[Dict[str, Any]], str]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"naver_{_safe_filename(key)}.json"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=4.0):
        return json.loads(cache_path.read_text(encoding="utf-8")), "cached"

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT_BROWSER}, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                return data, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(0.8 * (attempt + 1))

    if cache_path.exists():
        LOGGER.warning("Naver %s failed (%s); using cache.", key, last_err)
        return json.loads(cache_path.read_text(encoding="utf-8")), "cached"

    LOGGER.warning("Naver %s unavailable: %s", key, last_err)
    return None, "unavailable"


def _fetch_daum_krx_flow_history(
    market: str,
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
    pages: int = KRX_FLOW_HISTORY_PAGES,
) -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """Fetch 1Y+ daily historical KRX investor flows from Daum Finance with disk cache fallback."""
    market_upper = market.upper()
    market_lower = market_upper.lower()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"daum_krx_flows_{market_lower}.json"

    if not refresh and _is_cache_fresh(cache_path, max_age_hours=4.0):
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            rows = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            parsed = _parse_daum_krx_flow_rows(rows or [])
            if parsed:
                return parsed, "cached"
        except (OSError, json.JSONDecodeError) as exc:
            LOGGER.warning("Could not read Daum KRX flow cache %s: %s", cache_path, exc)

    headers = {
        "Referer": f"https://finance.daum.net/domestic/{market_lower}",
        "User-Agent": "Mozilla/5.0",
    }
    combined_rows: List[Dict[str, Any]] = []
    seen_dates: set[str] = set()
    pages_succeeded = 0
    last_err: Optional[Exception] = None

    for page in range(1, max(1, int(pages)) + 1):
        url = DAUM_KRX_FLOW_URL_TEMPLATE.format(page=page, market=market_upper)
        page_rows: Optional[List[Dict[str, Any]]] = None
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=headers, timeout=15)
                if resp.status_code == 200:
                    payload = resp.json()
                    data_list = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(data_list, list):
                        page_rows = data_list
                        break
                    last_err = ValueError(f"Unexpected Daum JSON shape for {market_upper} page {page}")
                else:
                    last_err = RuntimeError(f"HTTP {resp.status_code}")
            except Exception as exc:
                last_err = exc
            time.sleep(0.5 * (attempt + 1))

        if page_rows is None:
            LOGGER.warning("Daum %s page %d failed (%s)", market_upper, page, last_err)
            break

        pages_succeeded += 1
        if not page_rows:
            break
        for row in page_rows:
            if not isinstance(row, dict):
                continue
            d_key = str(row.get("date") or "").strip()[:10]
            if d_key and d_key not in seen_dates:
                seen_dates.add(d_key)
                combined_rows.append(row)

    # If later pages failed transiently, preserve older cached rows behind fresh page-1 rows
    if pages_succeeded < pages and cache_path.exists():
        try:
            raw_cached = json.loads(cache_path.read_text(encoding="utf-8"))
            cached_rows = (
                raw_cached.get("data")
                if isinstance(raw_cached, dict)
                else (raw_cached if isinstance(raw_cached, list) else [])
            )
            for row in cached_rows or []:
                if not isinstance(row, dict):
                    continue
                d_key = str(row.get("date") or "").strip()[:10]
                if d_key and d_key not in seen_dates:
                    seen_dates.add(d_key)
                    combined_rows.append(row)
        except (OSError, json.JSONDecodeError):
            pass

    parsed_live = _parse_daum_krx_flow_rows(combined_rows)
    if pages_succeeded > 0 and parsed_live:
        cache_payload = {
            "market": market_upper,
            "pages": pages_succeeded,
            "fetched_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": combined_rows,
        }
        cache_path.write_text(json.dumps(cache_payload, ensure_ascii=False), encoding="utf-8")
        return parsed_live, "live"

    if cache_path.exists():
        LOGGER.warning("Daum %s failed (%s); falling back to cached JSON.", market_upper, last_err)
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            rows = raw.get("data") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            parsed = _parse_daum_krx_flow_rows(rows or [])
            if parsed:
                return parsed, "cached"
        except (OSError, json.JSONDecodeError) as exc:
            LOGGER.warning("Could not parse cached Daum %s JSON: %s", market_upper, exc)

    LOGGER.warning("Daum %s unavailable and no cache exists: %s", market_upper, last_err)
    return {}, "unavailable"


def _load_krx_flow_history(path: Path = KRX_FLOWS_STATE_PATH) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            rows = [r for r in raw if isinstance(r, dict) and "bizdate" in r]
            rows.sort(key=lambda r: str(r["bizdate"]))
            return rows
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Could not read KRX flows state %s: %s", path, exc)
    return []


def _merge_krx_flow_history(
    existing_history: List[Dict[str, Any]],
    daum_kospi: Dict[str, Dict[str, Optional[float]]],
    daum_kosdaq: Dict[str, Dict[str, Optional[float]]],
    naver_snapshot: Optional[Dict[str, Any]] = None,
    max_days: int = KRX_FLOW_HISTORY_MAX_DAYS,
) -> List[Dict[str, Any]]:
    """Merge existing state, Daum 1Y+ authoritative history, and live Naver snapshot chronologically."""
    empty_flows = lambda: {
        "personal_bn_krw": None,
        "foreign_bn_krw": None,
        "institutional_bn_krw": None,
    }

    by_date: Dict[str, Dict[str, Any]] = {}
    for row in existing_history:
        if not isinstance(row, dict) or not row.get("bizdate"):
            continue
        d = str(row["bizdate"])[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", d):
            continue
        kp_src = row.get("kospi") if isinstance(row.get("kospi"), dict) else {}
        kq_src = row.get("kosdaq") if isinstance(row.get("kosdaq"), dict) else {}
        by_date[d] = {
            "bizdate": d,
            "kospi": {k: kp_src.get(k) for k in ("personal_bn_krw", "foreign_bn_krw", "institutional_bn_krw")},
            "kosdaq": {k: kq_src.get(k) for k in ("personal_bn_krw", "foreign_bn_krw", "institutional_bn_krw")},
        }

    # Daum Finance authoritative closed-session history overrides prior state entries
    daum_dates = sorted(set(daum_kospi.keys()) | set(daum_kosdaq.keys()))
    for d in daum_dates:
        prev = by_date.get(d, {})
        kp = dict(daum_kospi[d]) if d in daum_kospi else dict(prev.get("kospi") or empty_flows())
        kq = dict(daum_kosdaq[d]) if d in daum_kosdaq else dict(prev.get("kosdaq") or empty_flows())
        by_date[d] = {
            "bizdate": d,
            "kospi": kp,
            "kosdaq": kq,
        }

    # Live Naver snapshot overrides/fills only the latest session (>= latest Daum date)
    latest_daum_date = daum_dates[-1] if daum_dates else None
    if isinstance(naver_snapshot, dict) and naver_snapshot.get("bizdate"):
        nav_date = str(naver_snapshot["bizdate"])[:10]
        nav_kp = naver_snapshot.get("kospi") if isinstance(naver_snapshot.get("kospi"), dict) else {}
        nav_kq = naver_snapshot.get("kosdaq") if isinstance(naver_snapshot.get("kosdaq"), dict) else {}
        has_live = any(v is not None for v in nav_kp.values()) or any(v is not None for v in nav_kq.values())
        if has_live and re.match(r"^\d{4}-\d{2}-\d{2}$", nav_date):
            if latest_daum_date is None or nav_date >= latest_daum_date:
                base = by_date.get(nav_date, {"bizdate": nav_date, "kospi": empty_flows(), "kosdaq": empty_flows()})
                merged_kp = dict(base["kospi"])
                merged_kq = dict(base["kosdaq"])
                for k in ("personal_bn_krw", "foreign_bn_krw", "institutional_bn_krw"):
                    if nav_kp.get(k) is not None:
                        merged_kp[k] = nav_kp[k]
                    if nav_kq.get(k) is not None:
                        merged_kq[k] = nav_kq[k]
                by_date[nav_date] = {
                    "bizdate": nav_date,
                    "kospi": merged_kp,
                    "kosdaq": merged_kq,
                }

    merged = [by_date[d] for d in sorted(by_date.keys())]
    if max_days > 0:
        merged = merged[-max_days:]
    return merged


def _persist_krx_flow_history(
    history: List[Dict[str, Any]],
    path: Path = KRX_FLOWS_STATE_PATH,
    max_days: int = KRX_FLOW_HISTORY_MAX_DAYS,
) -> List[Dict[str, Any]]:
    trimmed = history[-max_days:] if max_days > 0 else list(history)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(trimmed, indent=2, ensure_ascii=False), encoding="utf-8")
    return trimmed


def _persist_krx_flow_snapshot(
    snapshot: Dict[str, Any],
    path: Path = KRX_FLOWS_STATE_PATH,
    max_days: int = KRX_FLOW_HISTORY_MAX_DAYS,
) -> List[Dict[str, Any]]:
    history = _load_krx_flow_history(path)
    merged = _merge_krx_flow_history(history, {}, {}, naver_snapshot=snapshot, max_days=max_days)
    return _persist_krx_flow_history(merged, path=path, max_days=max_days)


def _format_bizdate(raw_bizdate: Optional[str]) -> str:
    s = re.sub(r"\D+", "", str(raw_bizdate or ""))
    if len(s) == 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return datetime.now(timezone.utc).astimezone(ZoneInfo(KST_TIMEZONE)).strftime("%Y-%m-%d")


def _fetch_krx_flows_and_bonds(
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
    flows_state_path: Path = KRX_FLOWS_STATE_PATH,
    persist_state: bool = True,
) -> Tuple[Dict[str, Any], pd.Series, pd.Series, Dict[str, Any], Dict[str, Any]]:
    """Fetch Naver live KRX flows/KTB yields and Daum Finance 1Y+ historical KRX investor flows."""
    kospi_raw, st_kp = _fetch_naver_json("trend_kospi", NAVER_TREND_URLS["kospi"], refresh=refresh, cache_dir=cache_dir)
    kosdaq_raw, st_kq = _fetch_naver_json("trend_kosdaq", NAVER_TREND_URLS["kosdaq"], refresh=refresh, cache_dir=cache_dir)
    b10_raw, st_10 = _fetch_naver_json("bond_ktb_10y", NAVER_BOND_URLS["ktb_10y"], refresh=refresh, cache_dir=cache_dir)
    b3_raw, st_3 = _fetch_naver_json("bond_ktb_3y", NAVER_BOND_URLS["ktb_3y"], refresh=refresh, cache_dir=cache_dir)

    daum_kospi, st_daum_kp = _fetch_daum_krx_flow_history("KOSPI", refresh=refresh, cache_dir=cache_dir)
    daum_kosdaq, st_daum_kq = _fetch_daum_krx_flow_history("KOSDAQ", refresh=refresh, cache_dir=cache_dir)

    bizdate = _format_bizdate((kospi_raw or {}).get("bizdate") or (kosdaq_raw or {}).get("bizdate"))
    kospi_flows = {
        "personal_bn_krw": _parse_krx_eok_to_bn((kospi_raw or {}).get("personalValue")),
        "foreign_bn_krw": _parse_krx_eok_to_bn((kospi_raw or {}).get("foreignValue")),
        "institutional_bn_krw": _parse_krx_eok_to_bn((kospi_raw or {}).get("institutionalValue")),
    }
    kosdaq_flows = {
        "personal_bn_krw": _parse_krx_eok_to_bn((kosdaq_raw or {}).get("personalValue")),
        "foreign_bn_krw": _parse_krx_eok_to_bn((kosdaq_raw or {}).get("foreignValue")),
        "institutional_bn_krw": _parse_krx_eok_to_bn((kosdaq_raw or {}).get("institutionalValue")),
    }

    has_live_flow = any(v is not None for v in kospi_flows.values()) or any(v is not None for v in kosdaq_flows.values())
    snapshot = {
        "bizdate": bizdate,
        "kospi": kospi_flows,
        "kosdaq": kosdaq_flows,
    }

    existing_history = _load_krx_flow_history(flows_state_path)
    history = _merge_krx_flow_history(
        existing_history=existing_history,
        daum_kospi=daum_kospi,
        daum_kosdaq=daum_kosdaq,
        naver_snapshot=snapshot if has_live_flow else None,
        max_days=KRX_FLOW_HISTORY_MAX_DAYS,
    )
    if persist_state and history:
        history = _persist_krx_flow_history(history, path=flows_state_path, max_days=KRX_FLOW_HISTORY_MAX_DAYS)

    latest_entry = history[-1] if history else snapshot
    krx_live_flows = {
        "bizdate": latest_entry["bizdate"],
        "kospi": latest_entry["kospi"],
        "kosdaq": latest_entry["kosdaq"],
        "source": "Daum Finance (1Y+ Daily History) + Naver Finance (Live)",
        "history": history,
    }

    def _parse_bond_series(raw: Optional[Dict[str, Any]], name: str) -> pd.Series:
        rows = (raw or {}).get("result") or []
        dates: List[pd.Timestamp] = []
        vals: List[float] = []
        for row in rows:
            dt_str = str(row.get("localTradedAt") or "")[:10]
            px = row.get("closePrice")
            if dt_str and px is not None:
                try:
                    dates.append(pd.Timestamp(dt_str))
                    vals.append(float(str(px).replace(",", "")))
                except ValueError:
                    continue
        if not dates:
            return pd.Series(dtype=float, name=name)
        ser = pd.Series(vals, index=pd.DatetimeIndex(dates), name=name)
        return ser[~ser.index.duplicated(keep="last")].sort_index()

    ktb_10y = _parse_bond_series(b10_raw, "ktb_10y")
    ktb_3y = _parse_bond_series(b3_raw, "ktb_3y")

    statuses = [st_kp, st_kq, st_10, st_3]
    if any(s == "live" for s in statuses):
        overall_status = "live"
    elif any(s == "cached" for s in statuses):
        overall_status = "cached"
    else:
        overall_status = "unavailable"

    last_date = bizdate
    if not ktb_10y.empty:
        last_date = max(last_date, ktb_10y.index.max().strftime("%Y-%m-%d"))

    naver_provenance = {
        "name": "Naver Mobile KRX & KTB Feeds",
        "series_count": 4,
        "status": overall_status,
        "last_date": last_date,
        "lag_days": 0,
    }

    daum_statuses = [st_daum_kp, st_daum_kq]
    if any(s == "live" for s in daum_statuses):
        daum_status = "live"
    elif any(s == "cached" for s in daum_statuses):
        daum_status = "cached"
    else:
        daum_status = "unavailable"

    daum_all_dates = sorted(set(daum_kospi.keys()) | set(daum_kosdaq.keys()))
    daum_last_date = daum_all_dates[-1] if daum_all_dates else "N/A"
    daum_provenance = {
        "name": "Daum Finance KRX Investor Flows (1Y+)",
        "series_count": 2,
        "status": daum_status,
        "last_date": daum_last_date,
        "lag_days": 0,
    }

    return krx_live_flows, ktb_10y, ktb_3y, naver_provenance, daum_provenance


# ---------------------------------------------------------------------------
# Master parallel dataset loader
# ---------------------------------------------------------------------------
def load_all_kmsi_data(
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
    persist_state: bool = True,
) -> KMSIDataset:
    """Fetch all Yahoo, FRED, Wikimedia, Naver, and News RSS datasets in parallel."""
    ds = KMSIDataset()
    cache_dir.mkdir(parents=True, exist_ok=True)

    LOGGER.info("Loading KMSI datasets (refresh=%s)...", refresh)

    yahoo_statuses: List[str] = []
    yahoo_last_dates: List[str] = []

    fred_statuses: List[str] = []
    fred_last_dates: List[str] = []

    wiki_statuses: List[str] = []
    wiki_last_dates: List[str] = []
    ko_bull_dict: Dict[str, pd.Series] = {}
    ko_fear_dict: Dict[str, pd.Series] = {}
    en_glob_dict: Dict[str, pd.Series] = {}

    with ThreadPoolExecutor(max_workers=3) as yahoo_pool, ThreadPoolExecutor(max_workers=6) as other_pool:
        yahoo_futs = {
            yahoo_pool.submit(_fetch_yahoo_symbol, sym, YAHOO_START_DATE, refresh, cache_dir): sym
            for sym in ALL_YAHOO_TICKERS
        }
        fred_futs = {
            other_pool.submit(_fetch_fred_series, sid, refresh, cache_dir): sid
            for sid in FRED_SERIES
        }
        oecd_fut = other_pool.submit(_fetch_oecd_kor_surveys, refresh, cache_dir)
        wiki_tasks: List[Tuple[str, str, str]] = (
            [("ko.wikipedia", a, "ko_bull") for a in WIKI_KO_BULLISH]
            + [("ko.wikipedia", a, "ko_fear") for a in WIKI_KO_FEAR]
            + [("en.wikipedia", a, "en_glob") for a in WIKI_EN_GLOBAL]
        )
        wiki_futs = {
            other_pool.submit(_fetch_wiki_article, proj, art, WIKI_START_DATE, refresh, cache_dir): (proj, art, grp)
            for proj, art, grp in wiki_tasks
        }
        naver_fut = other_pool.submit(
            _fetch_krx_flows_and_bonds, refresh, cache_dir, KRX_FLOWS_STATE_PATH, persist_state
        )
        news_fut = other_pool.submit(
            fetch_and_score_news, refresh, cache_dir, NEWS_HISTORY_STATE_PATH, persist_state
        )

        # Collect Yahoo results
        for fut in as_completed(yahoo_futs):
            sym, df, st = fut.result()
            yahoo_statuses.append(st)
            if not df.empty:
                ds.yahoo_close[sym] = df["close"].astype(float)
                ds.yahoo_adj_close[sym] = df["adj_close"].astype(float)
                ds.yahoo_volume[sym] = df["volume"].astype(float)
                ld = df.index.max().strftime("%Y-%m-%d")
                yahoo_last_dates.append(ld)
                ds.series_status[sym] = {"status": st, "last_date": ld, "rows": len(df)}
            else:
                ds.series_status[sym] = {"status": st, "last_date": None, "rows": 0}

        # Collect FRED results
        for fut in as_completed(fred_futs):
            sid, ser, st = fut.result()
            fred_statuses.append(st)
            if not ser.empty:
                ds.fred_series[sid] = ser.astype(float)
                ld = ser.index.max().strftime("%Y-%m-%d")
                fred_last_dates.append(ld)
                ds.series_status[sid] = {"status": st, "last_date": ld, "rows": len(ser)}
            else:
                ds.series_status[sid] = {"status": st, "last_date": None, "rows": 0}

        # Overlay live OECD SDMX Korea CCSI & BSI as primary (with FRED retained for pre-2014 or fallback)
        oecd_surveys, oecd_status = oecd_fut.result()
        oecd_last_dates: List[str] = []
        for canonical_id, oecd_ser in oecd_surveys.items():
            fred_fallback = ds.fred_series.get(canonical_id, pd.Series(dtype=float))
            merged_ser = oecd_ser.combine_first(fred_fallback).sort_index()
            ds.fred_series[canonical_id] = merged_ser.astype(float)
            ld = oecd_ser.index.max().strftime("%Y-%m-%d")
            oecd_last_dates.append(ld)
            ds.series_status[canonical_id] = {
                "status": oecd_status,
                "last_date": ld,
                "rows": len(merged_ser),
                "source": "OECD SDMX",
            }

        # Collect Wikimedia results
        for fut in as_completed(wiki_futs):
            proj, art, grp = wiki_futs[fut]
            _, _, ser, st = fut.result()
            wiki_statuses.append(st)
            if not ser.empty:
                ld = ser.index.max().strftime("%Y-%m-%d")
                wiki_last_dates.append(ld)
                if grp == "ko_bull":
                    ko_bull_dict[art] = ser
                elif grp == "ko_fear":
                    ko_fear_dict[art] = ser
                else:
                    en_glob_dict[art] = ser
                ds.series_status[f"wiki:{proj}:{art}"] = {"status": st, "last_date": ld, "rows": len(ser)}
            else:
                ds.series_status[f"wiki:{proj}:{art}"] = {"status": st, "last_date": None, "rows": 0}

        # Collect Naver, Daum & News
        krx_flows, ktb_10y, ktb_3y, naver_prov, daum_prov = naver_fut.result()
        news_pulse, news_prov = news_fut.result()

    ds.wiki_ko_bullish = pd.DataFrame(ko_bull_dict).sort_index() if ko_bull_dict else pd.DataFrame()
    ds.wiki_ko_fear = pd.DataFrame(ko_fear_dict).sort_index() if ko_fear_dict else pd.DataFrame()
    ds.wiki_en_global = pd.DataFrame(en_glob_dict).sort_index() if en_glob_dict else pd.DataFrame()
    ds.naver_ktb_10y = ktb_10y
    ds.naver_ktb_3y = ktb_3y
    ds.krx_live_flows = krx_flows
    ds.news_pulse = news_pulse

    def _agg_status(statuses: List[str]) -> str:
        if any(s == "live" for s in statuses):
            return "live"
        if any(s == "cached" for s in statuses):
            return "cached"
        return "unavailable"

    ds.provenance = [
        {
            "name": "Yahoo Finance",
            "series_count": len(ALL_YAHOO_TICKERS),
            "status": _agg_status(yahoo_statuses),
            "last_date": max(yahoo_last_dates) if yahoo_last_dates else "N/A",
            "lag_days": 0,
        },
        {
            "name": "OECD SDMX Korea Surveys (CCSI/BSI)",
            "series_count": 2,
            "status": oecd_status,
            "last_date": max(oecd_last_dates) if oecd_last_dates else "N/A",
            "lag_days": 30,
        },
        {
            "name": "FRED / OECD Macro & Credit",
            "series_count": len(FRED_SERIES),
            "status": _agg_status(fred_statuses),
            "last_date": max(fred_last_dates) if fred_last_dates else "N/A",
            "lag_days": 35,
        },
        {
            "name": "Wikimedia Pageviews REST API",
            "series_count": len(WIKI_KO_BULLISH) + len(WIKI_KO_FEAR) + len(WIKI_EN_GLOBAL),
            "status": _agg_status(wiki_statuses),
            "last_date": max(wiki_last_dates) if wiki_last_dates else "N/A",
            "lag_days": 0,
        },
        naver_prov,
        daum_prov,
        news_prov,
    ]
    return ds
