"""Bilingual (Korean + English) financial news RSS ingestion and lexicon sentiment scorer."""

from __future__ import annotations

import email.utils
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import requests

from kr_sentiment.config import (
    DEFAULT_TIMEZONE,
    KST_TIMEZONE,
    NEWS_HISTORY_STATE_PATH,
    NEWS_RSS_FEEDS,
    RAW_DATA_DIR,
    USER_AGENT_BROWSER,
)

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Transparent Bilingual Financial Lexicon
# ---------------------------------------------------------------------------
KO_BULLISH_TERMS: Tuple[str, ...] = (
    "상승", "급등", "반등", "신고가", "강세", "순매수", "호실적", "랠리",
    "상향", "기대감", "돌파", "회복", "최고치", "수혜", "성장", "호조",
    "매수세", "긍정", "서프라이즈", "밸류업", "사상최고", "훈풍", "확대",
)

KO_BEARISH_TERMS: Tuple[str, ...] = (
    "하락", "급락", "폭락", "약세", "순매도", "우려", "충격", "하향",
    "침체", "경고", "공포", "불안", "매도세", "부진", "리스크", "위기",
    "관세", "추락", "후퇴", "위축", "악재", "쇼크", "둔화", "적자", "경계감",
)

EN_BULLISH_TERMS: Tuple[str, ...] = (
    "record high", "all-time high", "rally", "surge", "jump", "gain", "gains",
    "upgrade", "inflow", "inflows", "beat", "beats", "bullish", "rebound",
    "recovery", "soar", "advance", "climb", "outperform", "boost", "optimism",
    "buying", "breakout", "upbeat", "strong", "rise", "rises", "rising",
)

EN_BEARISH_TERMS: Tuple[str, ...] = (
    "sell-off", "selloff", "slump", "plunge", "drop", "drops", "fall", "falls",
    "falling", "outflow", "outflows", "downgrade", "fear", "fears", "shock",
    "risk", "risks", "weak", "weakness", "tariff", "tariffs", "tumble",
    "bearish", "decline", "slide", "retreat", "sink", "loss", "losses",
    "warning", "concern", "concerns", "recession", "crash", "pressure",
)

# Entity / topic keywords tracked for the dashboard keyword cloud
TOPIC_KEYWORDS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("KOSPI", "neutral", ("코스피", "kospi")),
    ("KOSDAQ", "neutral", ("코스닥", "kosdaq")),
    ("Samsung Electronics", "neutral", ("삼성전자", "samsung electronics", "samsung")),
    ("SK Hynix", "neutral", ("sk하이닉스", "하이닉스", "sk hynix", "hynix")),
    ("Foreign Flows", "neutral", ("외국인", "foreign")),
    ("Retail / Ants", "neutral", ("개인", "동학개미", "개미", "retail")),
    ("Semiconductors / AI", "neutral", ("반도체", "hbm", "semiconductor", "chip", "chips", "ai")),
    ("USD/KRW FX", "neutral", ("환율", "원달러", "원/달러", "won", "krw")),
    ("BOK / Rates", "neutral", ("한은", "기준금리", "금리", "bok", "bank of korea", "rate")),
    ("Tariffs / Trade", "bearish", ("관세", "무역", "수출", "tariff", "trade", "export")),
    ("Short-Selling", "caution", ("공매도", "short-selling", "short selling")),
    ("Value-Up / Dividends", "bullish", ("밸류업", "배당", "자사주", "value-up", "buyback", "dividend")),
    ("Battery / EV", "neutral", ("2차전지", "배터리", "lg에너지", "battery", "ev")),
    ("Autos", "neutral", ("현대차", "기아", "hyundai", "kia")),
    ("Defense / Shipbuilding", "neutral", ("방산", "조선", "defense", "shipbuilding")),
)

_EN_BULL_PATTERNS = [
    (term, re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE))
    for term in EN_BULLISH_TERMS
]
_EN_BEAR_PATTERNS = [
    (term, re.compile(r"\b" + re.escape(term) + r"\b", re.IGNORECASE))
    for term in EN_BEARISH_TERMS
]


def score_headline_text(text: str, lang: str = "auto") -> Tuple[float, str, List[str]]:
    """Score a single Korean or English headline using the transparent financial lexicon.

    Returns ``(score_in_-1_to_1, tone, matched_terms)``.
    """
    clean = (text or "").strip()
    if not clean:
        return 0.0, "neutral", []

    has_hangul = bool(re.search(r"[\uac00-\ud7a3]", clean))
    use_ko = lang == "ko" or (lang == "auto" and has_hangul)
    use_en = lang == "en" or (lang == "auto" and not has_hangul)

    pos_matches: List[str] = []
    neg_matches: List[str] = []

    if use_ko:
        for term in KO_BULLISH_TERMS:
            if term in clean:
                pos_matches.append(term)
        for term in KO_BEARISH_TERMS:
            if term in clean:
                neg_matches.append(term)

    # Always scan English financial terms as well (many Korean headlines mix English tickers/terms)
    if use_en or re.search(r"[A-Za-z]{3,}", clean):
        for term, pat in _EN_BULL_PATTERNS:
            if pat.search(clean):
                pos_matches.append(term)
        for term, pat in _EN_BEAR_PATTERNS:
            if pat.search(clean):
                neg_matches.append(term)

    # Deduplicate matched terms while preserving order
    pos_unique = list(dict.fromkeys(pos_matches))
    neg_unique = list(dict.fromkeys(neg_matches))
    pos_n = len(pos_unique)
    neg_n = len(neg_unique)

    if pos_n == 0 and neg_n == 0:
        return 0.0, "neutral", []

    raw_score = (pos_n - neg_n) / (pos_n + neg_n + 0.5)
    score = round(max(-1.0, min(1.0, raw_score)), 4)

    if score >= 0.15:
        tone = "bullish"
    elif score <= -0.15:
        tone = "bearish"
    else:
        tone = "neutral"

    matched = pos_unique + neg_unique
    return score, tone, matched[:6]


def classify_news_aggregate(score: float) -> Tuple[str, str]:
    """Map aggregate news polarity [-1, +1] to (label, tone)."""
    if score >= 0.25:
        return "Bullish", "bullish"
    if score >= 0.08:
        return "Mildly Bullish", "bullish"
    if score > -0.08:
        return "Neutral", "neutral"
    if score > -0.25:
        return "Mildly Bearish", "caution"
    return "Bearish", "bearish"


def _parse_pubdate(raw_date: Optional[str]) -> Tuple[str, float]:
    """Convert RSS pubDate into ('YYYY-MM-DD HH:MM', unix_ts) in KST."""
    if not raw_date:
        now_kst = datetime.now(timezone.utc).astimezone(ZoneInfo(KST_TIMEZONE))
        return now_kst.strftime("%Y-%m-%d %H:%M"), now_kst.timestamp()
    try:
        dt = email.utils.parsedate_to_datetime(raw_date.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_kst = dt.astimezone(ZoneInfo(KST_TIMEZONE))
        return dt_kst.strftime("%Y-%m-%d %H:%M"), dt_kst.timestamp()
    except Exception:
        try:
            dt = datetime.fromisoformat(raw_date.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_kst = dt.astimezone(ZoneInfo(KST_TIMEZONE))
            return dt_kst.strftime("%Y-%m-%d %H:%M"), dt_kst.timestamp()
        except Exception:
            now_kst = datetime.now(timezone.utc).astimezone(ZoneInfo(KST_TIMEZONE))
            return now_kst.strftime("%Y-%m-%d %H:%M"), now_kst.timestamp()


def _clean_google_news_title(title: str, default_source: str) -> Tuple[str, str]:
    """Split 'Headline text - Publisher' formatting common in Google News RSS."""
    clean = re.sub(r"\s+", " ", (title or "").strip())
    if " - " in clean:
        parts = clean.rsplit(" - ", 1)
        if len(parts[0]) >= 12 and 1 <= len(parts[1]) <= 40:
            return parts[0].strip(), parts[1].strip()
    return clean, default_source


def _fetch_rss_xml(
    feed: Dict[str, str],
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
    timeout: int = 15,
) -> Tuple[Optional[str], str]:
    """Fetch RSS XML with retry and local cache fallback."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"rss_{feed['id']}.xml"

    # Use fresh cache (< 2 hours old) if not explicitly refreshing
    if not refresh and cache_path.exists():
        age_sec = time.time() - cache_path.stat().st_mtime
        if age_sec < 7200:
            return cache_path.read_text(encoding="utf-8", errors="replace"), "cached"

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            resp = requests.get(
                feed["url"],
                headers={"User-Agent": USER_AGENT_BROWSER},
                timeout=timeout,
            )
            if resp.status_code == 200 and resp.text.strip():
                cache_path.write_text(resp.text, encoding="utf-8")
                return resp.text, "live"
            last_err = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_err = exc
        time.sleep(1.0 * (attempt + 1))

    if cache_path.exists():
        LOGGER.warning("RSS feed %s failed (%s); falling back to cache.", feed["id"], last_err)
        return cache_path.read_text(encoding="utf-8", errors="replace"), "cached"

    LOGGER.warning("RSS feed %s unavailable and no cache exists: %s", feed["id"], last_err)
    return None, "unavailable"


def parse_rss_items(xml_text: str, feed_name: str, lang: str, max_items: int = 35) -> List[Dict[str, Any]]:
    """Parse RSS XML items into normalized headline records."""
    if not xml_text:
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        LOGGER.warning("Failed to parse RSS XML for %s: %s", feed_name, exc)
        return []

    items: List[Dict[str, Any]] = []
    for item in root.findall(".//item")[:max_items]:
        raw_title = item.findtext("title") or ""
        link = (item.findtext("link") or "").strip()
        pub_date = item.findtext("pubDate") or item.findtext("published")
        source_el = item.find("source")
        src_text = (source_el.text or "").strip() if source_el is not None and source_el.text else ""

        title, parsed_source = _clean_google_news_title(raw_title, src_text or feed_name)
        if not title:
            continue
        source = src_text or parsed_source or feed_name
        published_str, ts = _parse_pubdate(pub_date)
        score, tone, matched = score_headline_text(title, lang=lang)

        items.append(
            {
                "title": title,
                "source": source,
                "lang": lang,
                "published": published_str,
                "_ts": ts,
                "url": link,
                "score": score,
                "tone": tone,
                "matched_terms": matched,
            }
        )
    return items


def extract_top_keywords(headlines: List[Dict[str, Any]], limit: int = 12) -> List[Dict[str, Any]]:
    """Extract top recurring entities, themes, and lexicon drivers from headlines."""
    counts: Counter[str] = Counter()
    tone_votes: Dict[str, List[float]] = {}
    default_tones: Dict[str, str] = {}

    for h in headlines:
        title_lower = (h.get("title") or "").lower()
        h_score = float(h.get("score") or 0.0)
        for label, default_tone, patterns in TOPIC_KEYWORDS:
            if any(p in title_lower for p in patterns):
                counts[label] += 1
                tone_votes.setdefault(label, []).append(h_score)
                default_tones[label] = default_tone

    results: List[Dict[str, Any]] = []
    for term, cnt in counts.most_common(limit):
        scores = tone_votes.get(term, [])
        avg_s = sum(scores) / len(scores) if scores else 0.0
        if avg_s >= 0.12:
            tone = "bullish"
        elif avg_s <= -0.12:
            tone = "bearish"
        else:
            tone = default_tones.get(term, "neutral")
        results.append({"term": term, "count": int(cnt), "tone": tone})
    return results


def load_news_history(path: Path = NEWS_HISTORY_STATE_PATH) -> List[Dict[str, Any]]:
    """Load persisted daily news sentiment history sorted chronologically."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            rows = [r for r in raw if isinstance(r, dict) and "date" in r]
            rows.sort(key=lambda r: str(r["date"]))
            return rows
    except (OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("Could not read news sentiment history %s: %s", path, exc)
    return []


def persist_news_history(
    snapshot: Dict[str, Any],
    path: Path = NEWS_HISTORY_STATE_PATH,
    max_days: int = 730,
) -> List[Dict[str, Any]]:
    """Upsert today's daily news sentiment snapshot into data/state/news_sentiment_history.json."""
    history = load_news_history(path)
    snap_date = str(snapshot["date"])
    by_date = {str(row["date"]): row for row in history}
    by_date[snap_date] = snapshot
    merged = [by_date[d] for d in sorted(by_date.keys())][-max_days:]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return merged


def fetch_and_score_news(
    refresh: bool = False,
    cache_dir: Path = RAW_DATA_DIR,
    history_path: Path = NEWS_HISTORY_STATE_PATH,
    persist: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Fetch bilingual financial RSS feeds, score headlines, persist daily history, and return news_pulse + provenance."""
    all_items: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()
    feed_statuses: List[str] = []

    for feed in NEWS_RSS_FEEDS:
        xml_text, status = _fetch_rss_xml(feed, refresh=refresh, cache_dir=cache_dir)
        feed_statuses.append(status)
        if not xml_text:
            continue
        parsed = parse_rss_items(xml_text, feed["name"], feed["lang"])
        for it in parsed:
            norm_key = re.sub(r"\W+", "", it["title"].lower())[:60]
            if norm_key and norm_key not in seen_titles:
                seen_titles.add(norm_key)
                all_items.append(it)

    # Sort newest first
    all_items.sort(key=lambda x: x.get("_ts", 0.0), reverse=True)
    for it in all_items:
        it.pop("_ts", None)

    headline_count = len(all_items)
    kr_count = sum(1 for h in all_items if h["lang"] == "ko")
    en_count = sum(1 for h in all_items if h["lang"] == "en")

    if headline_count > 0:
        avg_score = round(sum(float(h["score"]) for h in all_items) / headline_count, 4)
        bull_n = sum(1 for h in all_items if h["tone"] == "bullish")
        bear_n = sum(1 for h in all_items if h["tone"] == "bearish")
        neut_n = headline_count - bull_n - bear_n
        bull_pct = round(100.0 * bull_n / headline_count, 1)
        bear_pct = round(100.0 * bear_n / headline_count, 1)
        neut_pct = round(max(0.0, 100.0 - bull_pct - bear_pct), 1)
    else:
        avg_score = 0.0
        bull_pct = 0.0
        neut_pct = 100.0
        bear_pct = 0.0

    sent_index = round(max(0.0, min(100.0, 50.0 * (1.0 + avg_score))), 1)
    sent_label, sent_tone = classify_news_aggregate(avg_score)
    top_keywords = extract_top_keywords(all_items)

    now_utc = datetime.now(timezone.utc)
    now_hkt = now_utc.astimezone(ZoneInfo(DEFAULT_TIMEZONE))
    now_kst = now_utc.astimezone(ZoneInfo(KST_TIMEZONE))
    as_of_hkt = now_hkt.strftime("%Y-%m-%d %H:%M HKT")
    today_kst = now_kst.strftime("%Y-%m-%d")

    daily_snapshot = {
        "date": today_kst,
        "sentiment_score": avg_score,
        "sentiment_index_100": sent_index,
        "headline_count": headline_count,
        "kr_count": kr_count,
        "en_count": en_count,
        "bullish_pct": bull_pct,
        "bearish_pct": bear_pct,
    }

    if persist and headline_count > 0:
        history = persist_news_history(daily_snapshot, path=history_path)
    else:
        history = load_news_history(history_path)

    news_pulse: Dict[str, Any] = {
        "as_of_hkt": as_of_hkt,
        "headline_count": headline_count,
        "kr_count": kr_count,
        "en_count": en_count,
        "sentiment_score": avg_score,
        "sentiment_index_100": sent_index,
        "sentiment_label": sent_label,
        "sentiment_tone": sent_tone,
        "bullish_pct": bull_pct,
        "neutral_pct": neut_pct,
        "bearish_pct": bear_pct,
        "top_keywords": top_keywords,
        "headlines": all_items[:60],
        "history": history,
    }

    if any(s == "live" for s in feed_statuses):
        overall_status = "live"
    elif any(s == "cached" for s in feed_statuses):
        overall_status = "cached"
    else:
        overall_status = "unavailable"

    provenance = {
        "name": "Bilingual Financial News RSS",
        "series_count": len(NEWS_RSS_FEEDS),
        "status": overall_status,
        "last_date": today_kst,
        "lag_days": 0,
    }
    return news_pulse, provenance
