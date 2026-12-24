"""Comprehensive unit, causality, publication-lag, news lexicon, backtest, and alert tests for KMSI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
import pytest

from kr_sentiment.alerts import (
    build_shared_email_context,
    detect_kmsi_triggers,
    dispatch_email,
    render_alert_email,
    render_weekly_email,
)
from kr_sentiment.analytics import (
    build_dashboard_payload,
    compute_regime_forward_study,
    run_tactical_backtest,
)
from kr_sentiment.config import (
    ALL_YAHOO_TICKERS,
    COMPONENT_SPECS,
    FRED_PUBLICATION_LAGS,
    MOMENTUM_ZSCORE_WINDOW,
    WIKI_EN_GLOBAL,
    WIKI_KO_BULLISH,
    WIKI_KO_FEAR,
    ZSCORE_WINDOW,
    classify_bucket_index,
    classify_regime,
)
from kr_sentiment.dashboard_builder import build_dashboard
from kr_sentiment.data_loader import (
    KMSIDataset,
    _merge_krx_flow_history,
    _parse_daum_krw_to_bn,
    _parse_daum_krx_flow_rows,
    _parse_krx_eok_to_bn,
    _parse_oecd_kor_surveys,
)
from kr_sentiment.models import (
    apply_publication_lag,
    compute_kmsi_model,
    rolling_zscore,
    verify_end_truncation_causality,
)
from kr_sentiment.news_sentiment import (
    extract_top_keywords,
    parse_rss_items,
    persist_news_history,
    score_headline_text,
)


def _make_synthetic_dataset(n_days: int = 1100, seed: int = 42) -> KMSIDataset:
    """Build a deterministic multi-year synthetic KMSIDataset for unit & causality tests."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2014-01-02", periods=n_days)

    yahoo_close: Dict[str, pd.Series] = {}
    yahoo_adj: Dict[str, pd.Series] = {}
    yahoo_vol: Dict[str, pd.Series] = {}

    # Market factor so correlations & regimes look realistic
    mkt_shock = rng.normal(0.0003, 0.011, size=n_days)
    for idx, sym in enumerate(ALL_YAHOO_TICKERS):
        if sym == "^VIX":
            vals = np.clip(18.0 + np.cumsum(rng.normal(0.0, 0.4, size=n_days)), 10.0, 65.0)
            vol = np.full(n_days, np.nan)
        elif sym == "KRW=X":
            rets = -0.35 * mkt_shock + rng.normal(0.0, 0.004, size=n_days)
            vals = 1150.0 * np.exp(np.cumsum(rets))
            vol = np.full(n_days, np.nan)
        elif sym in ("252670.KS", "251340.KS"):
            rets = -1.8 * mkt_shock + rng.normal(0.0, 0.005, size=n_days)
            vals = 5000.0 * np.exp(np.cumsum(rets))
            vol = rng.uniform(5e6, 3e7, size=n_days)
        else:
            beta = 1.0 + (idx % 5) * 0.12
            rets = beta * mkt_shock + rng.normal(0.0001, 0.009, size=n_days)
            base = 2500.0 if sym == "^KS11" else (800.0 if sym == "^KQ11" else 50000.0)
            vals = base * np.exp(np.cumsum(rets))
            vol = rng.uniform(1e6, 1.5e7, size=n_days)

        ser = pd.Series(vals, index=dates, name=sym, dtype=float)
        yahoo_close[sym] = ser
        yahoo_adj[sym] = ser.copy()
        yahoo_vol[sym] = pd.Series(vol, index=dates, name=sym, dtype=float)

    # Monthly FRED macro series + daily EM OAS
    months = pd.date_range("2013-01-01", dates[-1], freq="MS")
    m_n = len(months)
    fred_series = {
        "CSCICP03KRM665S": pd.Series(100.0 + np.sin(np.linspace(0, 8, m_n)) * 2.5, index=months),
        "BSCICP03KRM665S": pd.Series(99.0 + np.cos(np.linspace(0, 8, m_n)) * 2.0, index=months),
        "XTEXVA01KRM667S": pd.Series(50e9 * np.exp(np.linspace(0.0, 0.35, m_n) + rng.normal(0, 0.03, m_n)), index=months),
        "IRLTLT01KRM156N": pd.Series(2.8 + np.sin(np.linspace(0, 6, m_n)) * 0.7, index=months),
        "IR3TIB01KRM156N": pd.Series(2.1 + np.sin(np.linspace(0, 6, m_n)) * 0.6, index=months),
        "BAMLEMCBPIOAS": pd.Series(np.clip(2.8 - 20.0 * mkt_shock + rng.normal(0, 0.05, n_days), 1.2, 6.0), index=dates),
    }

    # Daily Wikimedia views
    cal_days = pd.date_range("2015-07-01", dates[-1], freq="D")
    wiki_ko_bull = pd.DataFrame(
        {a: rng.integers(80, 1200, size=len(cal_days)).astype(float) for a in WIKI_KO_BULLISH},
        index=cal_days,
    )
    wiki_ko_fear = pd.DataFrame(
        {a: rng.integers(40, 800, size=len(cal_days)).astype(float) for a in WIKI_KO_FEAR},
        index=cal_days,
    )
    wiki_en_glob = pd.DataFrame(
        {a: rng.integers(100, 1500, size=len(cal_days)).astype(float) for a in WIKI_EN_GLOBAL},
        index=cal_days,
    )

    ktb10 = pd.Series(3.5 + rng.normal(0, 0.02, 30), index=dates[-30:])
    ktb3 = pd.Series(3.3 + rng.normal(0, 0.02, 30), index=dates[-30:])

    return KMSIDataset(
        yahoo_close=yahoo_close,
        yahoo_adj_close=yahoo_adj,
        yahoo_volume=yahoo_vol,
        fred_series=fred_series,
        wiki_ko_bullish=wiki_ko_bull,
        wiki_ko_fear=wiki_ko_fear,
        wiki_en_global=wiki_en_glob,
        naver_ktb_10y=ktb10,
        naver_ktb_3y=ktb3,
        krx_live_flows={
            "bizdate": dates[-1].strftime("%Y-%m-%d"),
            "kospi": {"personal_bn_krw": 510.2, "foreign_bn_krw": -620.5, "institutional_bn_krw": 115.0},
            "kosdaq": {"personal_bn_krw": 95.1, "foreign_bn_krw": -80.4, "institutional_bn_krw": -10.2},
            "history": [],
        },
        news_pulse={
            "as_of_hkt": "2026-12-15 06:00 HKT",
            "headline_count": 10,
            "kr_count": 5,
            "en_count": 5,
            "sentiment_score": 0.18,
            "sentiment_index_100": 59.0,
            "sentiment_label": "Mildly Bullish",
            "sentiment_tone": "bullish",
            "bullish_pct": 50.0,
            "neutral_pct": 30.0,
            "bearish_pct": 20.0,
            "top_keywords": [{"term": "KOSPI", "count": 6, "tone": "bullish"}],
            "headlines": [
                {
                    "title": "코스피 외국인 순매수에 강세 반등",
                    "source": "Test KR",
                    "lang": "ko",
                    "published": "2026-12-15 09:00",
                    "url": "https://example.com/kr1",
                    "score": 0.85,
                    "tone": "bullish",
                    "matched_terms": ["순매수", "강세", "반등"],
                }
            ],
            "history": [],
        },
        provenance=[{"name": "Synthetic Test", "series_count": 22, "status": "live", "last_date": dates[-1].strftime("%Y-%m-%d"), "lag_days": 0}],
    )


# ---------------------------------------------------------------------------
# 1. Publication Lag & Zero-Look-Ahead Causality Tests
# ---------------------------------------------------------------------------
def test_publication_lag_strict_delay():
    cal = pd.bdate_range("2024-01-01", "2024-04-30")
    monthly = pd.Series(
        [100.0, 110.0, 120.0],
        index=pd.DatetimeIndex(["2024-01-01", "2024-02-01", "2024-03-01"]),
    )

    lag30 = apply_publication_lag(monthly, 30, cal)
    # 2024-01-01 + 30d = 2024-01-31 -> must be NaN on 2024-01-30 and 100.0 on 2024-01-31
    assert pd.isna(lag30.loc["2024-01-30"])
    assert lag30.loc["2024-01-31"] == 100.0
    # 2024-02-01 + 30d = 2024-03-02 (Sat) -> still 100.0 on 2024-03-01 (Fri), becomes 110.0 on 2024-03-04 (Mon)
    assert lag30.loc["2024-03-01"] == 100.0
    assert lag30.loc["2024-03-04"] == 110.0

    lag35 = apply_publication_lag(monthly, 35, cal)
    # 2024-01-01 + 35d = 2024-02-05 -> NaN on 2024-02-02, 100.0 on 2024-02-05
    assert pd.isna(lag35.loc["2024-02-02"])
    assert lag35.loc["2024-02-05"] == 100.0

    assert FRED_PUBLICATION_LAGS["CSCICP03KRM665S"] == 30
    assert FRED_PUBLICATION_LAGS["BSCICP03KRM665S"] == 30
    assert FRED_PUBLICATION_LAGS["XTEXVA01KRM667S"] == 35
    assert FRED_PUBLICATION_LAGS["IRLTLT01KRM156N"] == 30
    assert FRED_PUBLICATION_LAGS["IR3TIB01KRM156N"] == 30


def test_end_truncation_causality_invariance_1e12():
    ds = _make_synthetic_dataset(n_days=1050, seed=101)
    model = compute_kmsi_model(ds)
    res = verify_end_truncation_causality(ds, full_model=model, truncation_offsets=(21, 63), tol=1e-12)
    assert res["causality_passed"] is True
    assert res["causality_max_diff"] <= 1e-12
    assert len(res["checks"]) == 2
    assert all(c["passed"] for c in res["checks"])


def test_news_sentiment_threshold_causality_invariance():
    """Verify strict end-truncation invariance even when news history crosses the 30-observation threshold."""
    ds = _make_synthetic_dataset(n_days=1050, seed=101)
    dates = ds.yahoo_close["^KS11"].index[-45:]
    ds.news_pulse["history"] = [
        {"date": d.strftime("%Y-%m-%d"), "sentiment_score": float(np.sin(i * 0.3) * 0.5)}
        for i, d in enumerate(dates)
    ]
    model = compute_kmsi_model(ds)
    assert model.news_included_in_composite is True
    # First 29 observations must stay NaN; observations from #30 onward must be populated
    assert model.components_z.loc[dates[:29], "news_headline_sentiment"].isna().all()
    assert model.components_z.loc[dates[29:], "news_headline_sentiment"].notna().all()

    res = verify_end_truncation_causality(ds, full_model=model, truncation_offsets=(21, 63), tol=1e-12)
    assert res["causality_passed"] is True
    assert res["causality_max_diff"] <= 1e-12


def test_rolling_zscore_zero_variance_and_clipping():
    idx = pd.bdate_range("2020-01-01", periods=300)
    const = pd.Series(50.0, index=idx)
    z_const = rolling_zscore(const, window=252, min_periods=126, clip=3.0)
    assert z_const.isna().all()

    spike = pd.Series(np.zeros(300), index=idx)
    spike.iloc[0:299] = np.linspace(-1.0, 1.0, 299)
    spike.iloc[299] = 1000.0
    z_spike = rolling_zscore(spike, window=252, min_periods=126, clip=3.0)
    assert z_spike.iloc[-1] == 3.0


def test_recalibrated_rms_sign_preservation_and_downside_vol():
    assert ZSCORE_WINDOW == 1260
    assert MOMENTUM_ZSCORE_WINDOW == 252

    ds = _make_synthetic_dataset(n_days=1050, seed=101)
    model = compute_kmsi_model(ds)

    valid = model.kmsi_score.dropna().index
    assert len(valid) > 200
    # Zero-mean-shift RMS scaling guarantees exact sign preservation
    prod = model.kmsi_score.loc[valid] * model.raw_composite.loc[valid]
    assert (prod >= 0.0).all()
    assert model.kmsi_score.loc[valid].abs().max() <= 3.5 + 1e-12

    # Pure upside parabolic rally in KOSPI/KOSDAQ must not spike downside semi-vol
    ds_rally = _make_synthetic_dataset(n_days=1050, seed=101)
    dates = ds_rally.yahoo_close["^KS11"].index
    rally_dates = dates[-60:]
    for sym in ("^KS11", "^KQ11"):
        base = ds_rally.yahoo_close[sym].copy()
        start_px = float(base.loc[dates[-61]])
        # +1.5% every single day -> zero negative daily returns -> zero downside semi-vol
        base.loc[rally_dates] = start_px * (1.015 ** np.arange(1, 61))
        ds_rally.yahoo_close[sym] = base
        ds_rally.yahoo_adj_close[sym] = base.copy()
    # Keep VIX calm during rally
    ds_rally.yahoo_close["^VIX"].loc[rally_dates] = 13.0
    ds_rally.yahoo_adj_close["^VIX"].loc[rally_dates] = 13.0

    m_rally = compute_kmsi_model(ds_rally)
    # Inverted vol regime must be positive (calm / risk-on) rather than crash-negative
    assert float(m_rally.components_z["kr_vol_regime"].iloc[-1]) > 0.0
    assert float(m_rally.kmsi_score.iloc[-1]) > 0.0

    # Verify CCSI/BSI anchored at 100.0 is positive whenever both surveys > 100
    above_100 = (model.aligned_market["bok_ccsi"] > 100.0) & (model.aligned_market["bok_bsi"] > 100.0)
    if above_100.any():
        assert (model.components_raw.loc[above_100, "bok_ccsi_bsi"] > 0.0).all()


# ---------------------------------------------------------------------------
# 2. Regime Classification & Units Conversion Tests
# ---------------------------------------------------------------------------
def test_regime_classification_and_bucket_mapping():
    assert classify_regime(1.75)[0] == "Extreme Greed / Euphoria"
    assert classify_regime(1.75)[1] == "caution"
    assert classify_regime(1.00)[0] == "Optimistic / Risk-On"
    assert classify_regime(1.00)[1] == "bullish"
    assert classify_regime(0.00)[0] == "Neutral / Balanced"
    assert classify_regime(-1.00)[0] == "Cautious / Risk-Off"
    assert classify_regime(-1.60)[0] == "Extreme Fear / Capitulation"
    assert classify_regime(-1.60)[1] == "bearish"

    assert classify_bucket_index(-1.50) == 0
    assert classify_bucket_index(-1.00) == 1
    assert classify_bucket_index(0.00) == 2
    assert classify_bucket_index(1.00) == 3
    assert classify_bucket_index(1.50) == 4


def test_naver_eok_to_bn_krw_conversion():
    assert _parse_krx_eok_to_bn("+11,776") == 1177.6
    assert _parse_krx_eok_to_bn("-17,487") == -1748.7
    assert _parse_krx_eok_to_bn("985") == 98.5
    assert _parse_krx_eok_to_bn(None) is None


def test_daum_krx_flow_parsing_merge_and_1y_retention():
    # 1. Exact KRW -> KRW Bn (10억원) conversion matching Naver (+7,434 억원 == +743.4 Bn)
    assert _parse_daum_krw_to_bn(743383024882.0) == 743.4
    assert _parse_daum_krw_to_bn(-874017948284.0) == -874.0
    assert _parse_daum_krw_to_bn(None) is None
    assert _parse_daum_krw_to_bn("not-a-number") is None

    # 2. Daum JSON row parsing with None-handling and duplicate-date deduplication
    raw_daum_kospi = [
        {
            "date": "2026-12-22 00:00:00",
            "individualStraightPurchasePrice": 743383024882.0,
            "foreignStraightPurchasePrice": -621413762355.0,
            "institutionStraightPurchasePrice": -183233337190.0,
        },
        # Duplicate older entry for same date should not overwrite first (fresher) row
        {
            "date": "2026-12-22 00:00:00",
            "individualStraightPurchasePrice": 111000000000.0,
            "foreignStraightPurchasePrice": -111000000000.0,
            "institutionStraightPurchasePrice": 0.0,
        },
        {
            "date": "2026-12-21 00:00:00",
            "individualStraightPurchasePrice": -874017948284.0,
            "foreignStraightPurchasePrice": -475670524909.0,
            "institutionStraightPurchasePrice": 1301508154215.0,
        },
        # All-None row should be ignored safely
        {
            "date": "2026-12-20 00:00:00",
            "individualStraightPurchasePrice": None,
            "foreignStraightPurchasePrice": None,
            "institutionStraightPurchasePrice": None,
        },
    ]
    parsed_kp = _parse_daum_krx_flow_rows(raw_daum_kospi)
    assert set(parsed_kp.keys()) == {"2026-12-21", "2026-12-22"}
    assert parsed_kp["2026-12-22"] == {
        "personal_bn_krw": 743.4,
        "foreign_bn_krw": -621.4,
        "institutional_bn_krw": -183.2,
    }

    parsed_kq = _parse_daum_krx_flow_rows(
        [
            {
                "date": "2026-12-22 00:00:00",
                "individualStraightPurchasePrice": 185556443640.0,
                "foreignStraightPurchasePrice": -124930632520.0,
                "institutionStraightPurchasePrice": -45986439129.0,
            },
            {
                "date": "2026-12-21 00:00:00",
                "individualStraightPurchasePrice": 14378143392.0,
                "foreignStraightPurchasePrice": -120486366670.0,
                "institutionStraightPurchasePrice": 128718458559.0,
            },
        ]
    )

    # 3. Merge precedence: Daum overrides stale prior intraday state; live Naver overrides latest (>= Daum max date)
    existing_state = [
        {
            "bizdate": "2026-12-21",
            "kospi": {"personal_bn_krw": 40.4, "foreign_bn_krw": -667.3, "institutional_bn_krw": 622.0},
            "kosdaq": {"personal_bn_krw": -112.9, "foreign_bn_krw": 12.4, "institutional_bn_krw": 126.5},
        }
    ]
    naver_live_same_day = {
        "bizdate": "2026-12-22",
        "kospi": {"personal_bn_krw": 750.0, "foreign_bn_krw": -625.0, "institutional_bn_krw": -180.0},
        "kosdaq": {"personal_bn_krw": 190.2, "foreign_bn_krw": -120.1, "institutional_bn_krw": -50.0},
    }
    merged = _merge_krx_flow_history(existing_state, parsed_kp, parsed_kq, naver_snapshot=naver_live_same_day)
    assert [r["bizdate"] for r in merged] == ["2026-12-21", "2026-12-22"]
    # Prior date must keep Daum authoritative closed-session numbers, not stale intraday state
    assert merged[0]["kospi"]["personal_bn_krw"] == -874.0
    assert merged[0]["kosdaq"]["institutional_bn_krw"] == 128.7
    # Latest date must reflect live Naver override
    assert merged[1]["kospi"]["personal_bn_krw"] == 750.0
    assert merged[1]["kosdaq"]["personal_bn_krw"] == 190.2

    # 4. Stale Naver snapshot (< latest Daum date) must NOT overwrite Daum authoritative history
    stale_naver = {
        "bizdate": "2026-12-21",
        "kospi": {"personal_bn_krw": 999.9, "foreign_bn_krw": -999.9, "institutional_bn_krw": 0.0},
        "kosdaq": {"personal_bn_krw": 0.0, "foreign_bn_krw": 0.0, "institutional_bn_krw": 0.0},
    }
    merged_stale_nav = _merge_krx_flow_history([], parsed_kp, parsed_kq, naver_snapshot=stale_naver)
    assert merged_stale_nav[0]["kospi"]["personal_bn_krw"] == -874.0

    # 5. >= 1Y retention: 320 trading days trims cleanly to most recent 300 sorted ascending
    bdays = pd.bdate_range("2025-09-01", periods=320)
    daum_kp_many = {
        d.strftime("%Y-%m-%d"): {"personal_bn_krw": float(i), "foreign_bn_krw": float(-i), "institutional_bn_krw": 0.0}
        for i, d in enumerate(bdays)
    }
    daum_kq_many = {
        d.strftime("%Y-%m-%d"): {"personal_bn_krw": float(i) * 0.5, "foreign_bn_krw": float(-i) * 0.5, "institutional_bn_krw": 0.0}
        for i, d in enumerate(bdays)
    }
    merged_300 = _merge_krx_flow_history([], daum_kp_many, daum_kq_many, max_days=300)
    assert len(merged_300) == 300
    assert merged_300[0]["bizdate"] == bdays[-300].strftime("%Y-%m-%d")
    assert merged_300[-1]["bizdate"] == bdays[-1].strftime("%Y-%m-%d")
    assert [r["bizdate"] for r in merged_300] == sorted({r["bizdate"] for r in merged_300})
    span_days = (pd.Timestamp(merged_300[-1]["bizdate"]) - pd.Timestamp(merged_300[0]["bizdate"])).days
    assert span_days >= 365


def test_oecd_sdmx_kor_surveys_parsing_and_lag():
    csv_sample = (
        "MEASURE,TIME_PERIOD,OBS_VALUE\n"
        "CCICP,2026-10,100.5866\n"
        "CCICP,2026-11,100.3967\n"
        "BCICP,2026-10,99.6119\n"
        "BCICP,2026-11,99.6898\n"
    )
    parsed = _parse_oecd_kor_surveys(csv_sample)
    assert set(parsed.keys()) == {"CSCICP03KRM665S", "BSCICP03KRM665S"}
    assert parsed["CSCICP03KRM665S"].index.max() == pd.Timestamp("2026-11-01")
    assert round(float(parsed["CSCICP03KRM665S"].iloc[-1]), 4) == 100.3967
    assert round(float(parsed["BSCICP03KRM665S"].iloc[-1]), 4) == 99.6898

    cal = pd.bdate_range("2026-10-01", "2026-12-15")
    ccsi_lagged = apply_publication_lag(parsed["CSCICP03KRM665S"], 30, cal)
    # 2026-11-01 + 30d = 2026-12-01 -> 2026-11 value must not appear on 2026-11-30, appears on 2026-12-01
    assert round(float(ccsi_lagged.loc["2026-11-30"]), 4) == 100.5866
    assert round(float(ccsi_lagged.loc["2026-12-01"]), 4) == 100.3967


# ---------------------------------------------------------------------------
# 3. Bilingual News Lexicon & RSS Parser Tests
# ---------------------------------------------------------------------------
def test_bilingual_news_lexicon_and_rss_parsing(tmp_path: Path):
    ko_bull_score, ko_bull_tone, ko_bull_terms = score_headline_text("코스피 외국인 순매수에 급등 신고가 돌파", lang="ko")
    assert ko_bull_score > 0.5
    assert ko_bull_tone == "bullish"
    assert "급등" in ko_bull_terms

    ko_bear_score, ko_bear_tone, ko_bear_terms = score_headline_text("코스닥 급락 공포 확산에 외국인 순매도 충격", lang="ko")
    assert ko_bear_score < -0.5
    assert ko_bear_tone == "bearish"
    assert "급락" in ko_bear_terms

    en_bull_score, en_bull_tone, _ = score_headline_text("KOSPI rallies to record high on Samsung Electronics beat and inflows", lang="en")
    assert en_bull_score > 0.5
    assert en_bull_tone == "bullish"

    en_bear_score, en_bear_tone, _ = score_headline_text("Korea stocks plunge amid tariff fears and foreign selloff", lang="en")
    assert en_bear_score < -0.5
    assert en_bear_tone == "bearish"

    neut_score, neut_tone, _ = score_headline_text("Seoul exchange schedules market briefing for Tuesday", lang="en")
    assert neut_score == 0.0
    assert neut_tone == "neutral"

    xml_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>코스피 반등 강세 마감 - 한국경제</title>
        <link>https://example.com/1</link>
        <pubDate>Tue, 15 Dec 2026 06:00:00 GMT</pubDate>
      </item>
      <item>
        <title>SK하이닉스 호실적 기대감 상승 - 매일경제</title>
        <link>https://example.com/2</link>
        <pubDate>Tue, 15 Dec 2026 05:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    items = parse_rss_items(xml_sample, "Google News KR", "ko")
    assert len(items) == 2
    assert items[0]["source"] == "한국경제"
    assert items[0]["tone"] == "bullish"

    kws = extract_top_keywords(items)
    assert any(k["term"] == "KOSPI" for k in kws)

    hist_path = tmp_path / "news_sentiment_history.json"
    h1 = persist_news_history({"date": "2026-12-14", "sentiment_score": 0.12}, path=hist_path)
    h2 = persist_news_history({"date": "2026-12-15", "sentiment_score": 0.25}, path=hist_path)
    assert len(h1) == 1
    assert len(h2) == 2
    assert h2[-1]["date"] == "2026-12-15"


# ---------------------------------------------------------------------------
# 4. Regime Forward-Return Study, Tactical Backtest & Payload Contract Tests
# ---------------------------------------------------------------------------
def test_regime_study_backtest_and_payload_schema():
    ds = _make_synthetic_dataset(n_days=1050, seed=77)
    model = compute_kmsi_model(ds)
    payload = build_dashboard_payload(ds, model, run_causality_check=True)

    # Top-level SPEC contract keys
    for key in (
        "meta", "latest", "timeseries", "events", "components",
        "breadth_stocks", "news_pulse", "regime_study", "backtest", "audit",
    ):
        assert key in payload

    assert len(payload["components"]) == len(COMPONENT_SPECS) == 16
    assert len(payload["breadth_stocks"]) == 10
    assert payload["audit"]["causality_passed"] is True
    assert payload["audit"]["causality_max_diff"] <= 1e-12

    # Check timeseries alignment
    ts = payload["timeseries"]
    n = len(ts["dates"])
    assert n == payload["meta"]["n_trading_days"]
    for k in (
        "kmsi_score", "kmsi_index", "kmsi_momentum",
        "pillar_market_internals", "pillar_retail_macro", "pillar_search_news",
        "kospi", "kosdaq", "usdkrw", "ewy", "semi_basket", "kospi_vol_20d",
        "kodex_lev_inv_z", "kosdaq_lev_inv_z", "ewy_flow_z",
        "bok_ccsi", "bok_bsi", "exports_yoy",
        "wiki_fomo_fear_z", "wiki_attention_heat_z", "global_attention_z",
    ):
        assert len(ts[k]) == n

    # Regime study structure
    rs = compute_regime_forward_study(model)
    assert len(rs["buckets"]) == 5
    for asset in ("KOSPI", "KOSDAQ", "EWY", "Semis"):
        for horizon in ("1M", "3M", "6M"):
            assert len(rs["assets"][asset][horizon]) == 5

    # Backtest metrics and transaction cost drag
    bt_5 = run_tactical_backtest(model, cost_bps=5.0)
    bt_0 = run_tactical_backtest(model, cost_bps=0.0)
    assert bt_5["split_date"] is not None
    assert bt_5["metrics"]["full"]["strategy"]["cagr_pct"] <= bt_0["metrics"]["full"]["strategy"]["cagr_pct"]
    for split in ("full", "is", "oos"):
        assert bt_5["metrics"][split]["strategy"]["sharpe"] is not None
        assert bt_5["metrics"][split]["benchmark"]["sharpe"] is not None


# ---------------------------------------------------------------------------
# 5. Alert Triggers, SHA-256 Deduplication, Email Contract & Dashboard Builder
# ---------------------------------------------------------------------------
def test_alert_triggers_dedup_and_jinja_contract(tmp_path: Path):
    ds = _make_synthetic_dataset(n_days=900, seed=9)
    model = compute_kmsi_model(ds)
    payload = build_dashboard_payload(ds, model, run_causality_check=False)

    # Inject extreme values to trigger all 4 classes
    payload["latest"]["kmsi_score"] = -2.15
    payload["latest"]["kmsi_index"] = 4.3
    payload["latest"]["kmsi_momentum"] = -1.95
    payload["latest"]["regime_label"] = "Extreme Fear / Capitulation"
    payload["latest"]["regime_tone"] = "bearish"
    payload["latest"]["pillars"]["pillar_market_internals"]["score"] = -2.35
    payload["latest"]["pillars"]["pillar_retail_macro"]["score"] = 0.25

    prev_state = {"regime_label": "Cautious / Risk-Off", "kmsi_score": -1.10}
    triggers = detect_kmsi_triggers(payload, prev_state=prev_state)
    codes = {t["code"] for t in triggers}
    assert "KMSI_EXTREME_FEAR" in codes
    assert "KMSI_REGIME_TRANSITION" in codes
    assert "KMSI_MOMENTUM_SHOCK" in codes
    assert "PILLAR_DIVERGENCE" in codes
    assert "PILLAR_MARKET_INTERNALS_EXTREME" in codes

    # Verify exact shared Jinja2 context keys
    ctx = build_shared_email_context(payload)
    required_shared = {
        "project_title", "as_of_date", "generated_at_hkt", "dashboard_url",
        "kmsi_score", "kmsi_index", "kmsi_percentile_all", "kmsi_percentile_5y",
        "kmsi_wow_delta", "kmsi_mom_delta", "kmsi_momentum",
        "regime_label", "regime_tone", "contrarian_summary",
        "pillars", "market_snapshot", "krx_live_flows", "top_components",
        "news_pulse", "contrarian_context",
    }
    assert required_shared.issubset(ctx.keys())
    assert "top_headlines" in ctx["news_pulse"]
    assert len(ctx["pillars"]) == 3
    assert all("weight_pct" in p for p in ctx["pillars"])

    # Create minimal test templates to verify Jinja rendering & SHA-256 dedup
    tpl_dir = tmp_path / "templates"
    tpl_dir.mkdir()
    (tpl_dir / "email_weekly.html").write_text(
        "<html><body>{{ project_title }} {{ kmsi_score }} {{ regime_label }} {{ contrarian_context.bucket_label }}</body></html>",
        encoding="utf-8",
    )
    (tpl_dir / "email_alert.html").write_text(
        "<html><body>{{ alert_severity }} {{ alert_headline }} {{ previous_regime }} {{ triggers|length }}</body></html>",
        encoding="utf-8",
    )

    weekly = render_weekly_email(payload, templates_dir=tpl_dir)
    assert weekly.should_send is True
    assert "Extreme Fear / Capitulation" in weekly.html

    alert_email = render_alert_email(payload, prev_state=prev_state, templates_dir=tpl_dir)
    assert alert_email.severity == "CRITICAL"
    assert alert_email.should_send is True
    assert "Cautious / Risk-Off" in alert_email.html

    # Test SHA-256 deduplication by simulating an already-sent history entry
    hist_path = tmp_path / "alert_history.json"
    state_path = tmp_path / "sentiment_state.json"
    preview_path = tmp_path / "alert_preview.html"

    hist_path.write_text(
        json.dumps([{"fingerprint": alert_email.fingerprint, "status": "SENT"}]),
        encoding="utf-8",
    )
    rec_dup = dispatch_email(
        alert_email,
        payload,
        mode="smtp",
        recipient="test@example.com",
        force=False,
        state_path=state_path,
        history_path=hist_path,
        preview_path=preview_path,
    )
    assert rec_dup["status"] == "SKIPPED_DUPLICATE"
    assert preview_path.exists()


def test_dashboard_builder_placeholders_and_graceful_skip(tmp_path: Path):
    proc_dir = tmp_path / "processed"
    dist_dir = tmp_path / "dist"
    proc_dir.mkdir()
    payload_file = proc_dir / "dashboard_payload.json"
    payload_file.write_text(
        json.dumps(
            {
                "meta": {"project": "KMSI", "as_of_date": "2026-12-22", "generated_at_utc": "2026-12-22T02:00:00Z"},
                "latest": {"bad_nan": float("nan"), "bad_inf": float("inf"), "ok": 1.25},
                "audit": {},
            },
            allow_nan=True,
        ),
        encoding="utf-8",
    )
    out_file = dist_dir / "korean_market_sentiment_dashboard.html"

    # Graceful skip when template doesn't exist
    res_missing = build_dashboard(
        payload_path=payload_file,
        output_path=out_file,
        template_path=tmp_path / "missing_dashboard.html",
        missing_template_ok=True,
    )
    assert res_missing is None

    # Test both /*__KMSI_PAYLOAD__*/ and __KMSI_PAYLOAD__
    for ph in ("/*__KMSI_PAYLOAD__*/", "__KMSI_PAYLOAD__"):
        tpl = tmp_path / "dashboard.html"
        tpl.write_text(f"<html><script>const DATA = {ph};</script></html>", encoding="utf-8")
        built = build_dashboard(
            payload_path=payload_file,
            output_path=out_file,
            alert_history_path=None,
            template_path=tpl,
            missing_template_ok=False,
        )
        assert built is not None and built.exists()
        assert (dist_dir / "index.html").exists()
        dist_json_path = dist_dir / "dashboard_payload.json"
        assert dist_json_path.exists()

        html = built.read_text(encoding="utf-8")
        assert '"project":"KMSI"' in html
        assert ph not in html

        # Published dist/dashboard_payload.json must be compact & strictly NaN/Inf-free JSON
        raw_dist_json = dist_json_path.read_text(encoding="utf-8")
        assert "NaN" not in raw_dist_json and "Infinity" not in raw_dist_json
        parsed = json.loads(raw_dist_json)
        assert parsed["meta"]["project"] == "KMSI"
        assert parsed["latest"]["bad_nan"] is None
        assert parsed["latest"]["bad_inf"] is None
        assert parsed["latest"]["ok"] == 1.25


def test_serve_endpoints_status_refresh_and_error(tmp_path: Path):
    import threading
    import time
    import urllib.error
    import urllib.request

    from kr_sentiment.cli import create_dashboard_server

    dist_dir = tmp_path / "dist"
    proc_dir = tmp_path / "processed"
    dist_dir.mkdir()
    proc_dir.mkdir()

    (dist_dir / "index.html").write_text("<html><body>KMSI Local</body></html>", encoding="utf-8")
    initial_payload = {
        "meta": {"as_of_date": "2026-12-22", "generated_at_utc": "2026-12-22T01:00:00Z"},
        "latest": {"kmsi_score": 0.42},
    }
    (dist_dir / "dashboard_payload.json").write_text(json.dumps(initial_payload), encoding="utf-8")
    fallback_payload_path = proc_dir / "dashboard_payload.json"
    fallback_payload_path.write_text(
        json.dumps({"meta": {"as_of_date": "2026-12-21", "generated_at_utc": "2026-12-21T01:00:00Z"}}),
        encoding="utf-8",
    )

    call_log = []
    should_fail = {"flag": False}

    def fake_refresh():
        call_log.append("start")
        time.sleep(0.05)
        if should_fail["flag"]:
            raise RuntimeError("Upstream feed timeout")
        updated = {
            "meta": {"as_of_date": "2026-12-23", "generated_at_utc": "2026-12-23T02:30:00Z"},
            "latest": {"kmsi_score": 0.88, "nan_val": float("nan")},
        }
        (dist_dir / "dashboard_payload.json").write_text(
            json.dumps({"meta": updated["meta"], "latest": {"kmsi_score": 0.88, "nan_val": None}}),
            encoding="utf-8",
        )
        call_log.append("end")
        return updated

    server = create_dashboard_server(
        host="127.0.0.1",
        port=0,
        dist_dir=dist_dir,
        payload_path=fallback_payload_path,
        refresh_fn=fake_refresh,
    )
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # 1. Static / and /dashboard_payload.json with Cache-Control: no-store
        with urllib.request.urlopen(f"{base_url}/") as resp:
            assert resp.status == 200
            assert "KMSI Local" in resp.read().decode("utf-8")
            assert resp.headers.get("Cache-Control") == "no-store"

        with urllib.request.urlopen(f"{base_url}/dashboard_payload.json?t=999") as resp:
            assert resp.status == 200
            assert resp.headers.get("Cache-Control") == "no-store"
            assert json.loads(resp.read().decode("utf-8"))["meta"]["as_of_date"] == "2026-12-22"

        # 2. GET /api/status reads dist/dashboard_payload.json
        with urllib.request.urlopen(f"{base_url}/api/status") as resp:
            assert resp.status == 200
            assert resp.headers.get("Cache-Control") == "no-store"
            status_body = json.loads(resp.read().decode("utf-8"))
            assert status_body == {
                "ok": True,
                "mode": "local",
                "as_of_date": "2026-12-22",
                "generated_at_utc": "2026-12-22T01:00:00Z",
            }

        # 3. Fallback to data/processed/dashboard_payload.json when dist JSON is absent
        (dist_dir / "dashboard_payload.json").unlink()
        with urllib.request.urlopen(f"{base_url}/api/status") as resp:
            fallback_status = json.loads(resp.read().decode("utf-8"))
            assert fallback_status["ok"] is True
            assert fallback_status["mode"] == "local"
            assert fallback_status["as_of_date"] == "2026-12-21"

        # 4. Concurrent POST /api/refresh calls serialize cleanly via lock and return exact contract
        results = []

        def do_post():
            req = urllib.request.Request(f"{base_url}/api/refresh", data=b"{}", method="POST")
            with urllib.request.urlopen(req) as resp:
                results.append((resp.status, json.loads(resp.read().decode("utf-8"))))

        t1 = threading.Thread(target=do_post)
        t2 = threading.Thread(target=do_post)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        assert len(results) == 2
        # Serialized execution: start -> end -> start -> end (never interleaved)
        assert call_log == ["start", "end", "start", "end"]
        for status_code, body in results:
            assert status_code == 200
            assert body["ok"] is True
            assert body["as_of_date"] == "2026-12-23"
            assert body["generated_at_utc"] == "2026-12-23T02:30:00Z"
            assert body["payload"]["latest"]["kmsi_score"] == 0.88
            assert body["payload"]["latest"]["nan_val"] is None

        # 5. Error path returns HTTP 500 with {"ok": false, "error": ...}
        should_fail["flag"] = True
        req_err = urllib.request.Request(f"{base_url}/api/refresh", data=b"", method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_err)
        assert exc_info.value.code == 500
        err_body = json.loads(exc_info.value.read().decode("utf-8"))
        assert err_body["ok"] is False
        assert "Upstream feed timeout" in err_body["error"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
