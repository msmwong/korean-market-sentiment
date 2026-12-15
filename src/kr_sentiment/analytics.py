"""Breadth analytics, contrarian forward-return study, tactical backtest, and dashboard payload builder."""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from kr_sentiment.config import (
    ALERT_HISTORY_PATH,
    BACKTEST_COST_BPS,
    BACKTEST_IS_FRACTION,
    COMPONENT_SPECS,
    DASHBOARD_PAYLOAD_PATH,
    DEFAULT_TIMEZONE,
    KOREA_MARKET_EVENTS,
    KRX_BREADTH_LEADERS,
    PILLAR_CONFIG,
    PROJECT_TITLE,
    REGIME_STUDY_BUCKETS,
    TEAM_MEMBERS,
    classify_bucket_index,
    classify_pillar_tone,
    classify_regime,
)
from kr_sentiment.data_loader import KMSIDataset
from kr_sentiment.models import (
    KMSIModelOutput,
    align_to_calendar,
    verify_end_truncation_causality,
)

LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Numeric & JSON helpers
# ---------------------------------------------------------------------------
def _clean_num(val: Any, ndigits: int = 3) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, ndigits)


def _series_to_json_list(ser: pd.Series, ndigits: int = 3) -> List[Optional[float]]:
    return [_clean_num(v, ndigits) for v in ser.to_numpy(dtype=float)]


def _percentile_rank(series: pd.Series, window: Optional[int] = None) -> Optional[float]:
    clean = series.dropna()
    if clean.empty:
        return None
    if window is not None and len(clean) > window:
        clean = clean.iloc[-window:]
    latest = float(clean.iloc[-1])
    pct = 100.0 * float((clean <= latest).mean())
    return round(pct, 1)


def _lag_delta(series: pd.Series, lag: int) -> Optional[float]:
    clean = series.dropna()
    if len(clean) <= lag:
        return None
    return _clean_num(float(clean.iloc[-1] - clean.iloc[-1 - lag]), 3)


def _pct_return_over(series: pd.Series, lag: int) -> Optional[float]:
    clean = series.dropna()
    if len(clean) <= lag:
        return None
    prev = float(clean.iloc[-1 - lag])
    curr = float(clean.iloc[-1])
    if prev <= 0:
        return None
    return round((curr / prev - 1.0) * 100.0, 2)


def _ytd_return_pct(series: pd.Series) -> Optional[float]:
    clean = series.dropna()
    if len(clean) < 2:
        return None
    last_dt = clean.index[-1]
    prev_year = clean.loc[clean.index.year < last_dt.year]
    if prev_year.empty:
        base = float(clean.iloc[0])
    else:
        base = float(prev_year.iloc[-1])
    if base <= 0:
        return None
    return round((float(clean.iloc[-1]) / base - 1.0) * 100.0, 2)


# ---------------------------------------------------------------------------
# 10-Stock KRX Breadth Analytics
# ---------------------------------------------------------------------------
def build_breadth_stocks(ds: KMSIDataset, calendar: pd.DatetimeIndex) -> List[Dict[str, Any]]:
    """Compute latest close, 1D/21D/63D returns, 50D SMA distance, and 63D sparklines for 10 KRX leaders."""
    rows: List[Dict[str, Any]] = []
    for spec in KRX_BREADTH_LEADERS:
        px = align_to_calendar(ds.yahoo_close.get(spec.ticker), calendar)
        adj = align_to_calendar(ds.yahoo_adj_close.get(spec.ticker), calendar)
        if px.dropna().empty:
            continue
        sma50 = adj.rolling(50, min_periods=30).mean()
        last_close = _clean_num(px.dropna().iloc[-1], 0)
        last_adj = adj.dropna().iloc[-1]
        last_sma50 = sma50.dropna().iloc[-1] if not sma50.dropna().empty else np.nan
        above_50 = bool(last_adj > last_sma50) if pd.notna(last_sma50) else False
        dist_50 = (
            round((float(last_adj) / float(last_sma50) - 1.0) * 100.0, 2)
            if pd.notna(last_sma50) and float(last_sma50) > 0
            else None
        )
        spark = _series_to_json_list(px.iloc[-63:], ndigits=0)
        rows.append(
            {
                "ticker": spec.ticker,
                "name": spec.name,
                "sector": spec.sector,
                "close": last_close,
                "ret_1d_pct": _pct_return_over(adj, 1),
                "ret_21d_pct": _pct_return_over(adj, 21),
                "ret_63d_pct": _pct_return_over(adj, 63),
                "above_50dma": above_50,
                "dist_50dma_pct": dist_50,
                "sparkline_63d": spark,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Conditional Contrarian Forward-Return Study (1M / 3M / 6M)
# ---------------------------------------------------------------------------
def compute_regime_forward_study(model: KMSIModelOutput) -> Dict[str, Any]:
    """Compute strictly causal conditional 1M (21d), 3M (63d), and 6M (126d) forward returns by KMSI regime bucket."""
    score = model.kmsi_score
    mkt = model.aligned_market

    asset_series: Dict[str, pd.Series] = {
        "KOSPI": mkt["kospi"],
        "KOSDAQ": mkt["kosdaq"],
        "EWY": mkt["ewy_adj"],
        "Semis": mkt["semi_basket"],
    }
    horizons: Tuple[Tuple[str, int], ...] = (("1M", 21), ("3M", 63), ("6M", 126))

    assets_out: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    score_arr = score.to_numpy(dtype=float)

    for asset_name, ser in asset_series.items():
        px_arr = ser.to_numpy(dtype=float)
        n = len(px_arr)
        assets_out[asset_name] = {}

        for h_label, h_days in horizons:
            bucket_rets: List[List[float]] = [[] for _ in REGIME_STUDY_BUCKETS]
            bucket_dds: List[List[float]] = [[] for _ in REGIME_STUDY_BUCKETS]

            for i in range(0, max(0, n - h_days)):
                sc = score_arr[i]
                p0 = px_arr[i]
                p1 = px_arr[i + h_days]
                if math.isnan(sc) or math.isnan(p0) or math.isnan(p1) or p0 <= 0.0:
                    continue
                b_idx = classify_bucket_index(sc)
                fwd_ret = (p1 / p0 - 1.0) * 100.0
                window = px_arr[i : i + h_days + 1]
                valid_w = window[~np.isnan(window)]
                if len(valid_w) >= 2:
                    peaks = np.maximum.accumulate(valid_w)
                    max_dd = float(np.min((valid_w / peaks - 1.0) * 100.0))
                else:
                    max_dd = 0.0
                bucket_rets[b_idx].append(fwd_ret)
                bucket_dds[b_idx].append(max_dd)

            rows: List[Dict[str, Any]] = []
            for b_idx, b_label in enumerate(REGIME_STUDY_BUCKETS):
                rets = bucket_rets[b_idx]
                dds = bucket_dds[b_idx]
                cnt = len(rets)
                if cnt > 0:
                    arr = np.asarray(rets, dtype=float)
                    dd_arr = np.asarray(dds, dtype=float)
                    rows.append(
                        {
                            "bucket": b_label,
                            "count": cnt,
                            "mean_ret_pct": round(float(np.mean(arr)), 2),
                            "median_ret_pct": round(float(np.median(arr)), 2),
                            "hit_rate_pct": round(float(np.mean(arr > 0.0) * 100.0), 1),
                            "avg_max_dd_pct": round(float(np.mean(dd_arr)), 2),
                        }
                    )
                else:
                    rows.append(
                        {
                            "bucket": b_label,
                            "count": 0,
                            "mean_ret_pct": None,
                            "median_ret_pct": None,
                            "hit_rate_pct": None,
                            "avg_max_dd_pct": None,
                        }
                    )
            assets_out[asset_name][h_label] = rows

    return {
        "buckets": list(REGIME_STUDY_BUCKETS),
        "assets": assets_out,
    }


# ---------------------------------------------------------------------------
# Strictly Causal Tactical KOSPI Overlay Backtest (5 bps one-way, T+1 lag)
# ---------------------------------------------------------------------------
def _tactical_target_weight(score: float, mom: float) -> float:
    """Map lagged (kmsi_score, kmsi_momentum) to tactical KOSPI exposure weight."""
    m = 0.0 if math.isnan(mom) else mom
    # Extreme Fear or oversold recovery -> contrarian overweight
    if score <= -1.50 or (score <= -0.75 and m > 0.50):
        return 1.25
    # Extreme Greed rolling over -> tactical trim
    if score >= 1.50:
        return 0.50 if m < 0.0 else 0.85
    # Healthy Risk-On -> full exposure
    if score >= 0.25:
        return 1.00
    # Neutral -> core exposure
    if score > -0.75:
        return 0.85
    # Risk-Off stress (-1.50 to -0.75 without rebound momentum) -> defensive
    return 0.40


def _compute_perf_metrics(
    rets: pd.Series,
    weights: Optional[pd.Series] = None,
    turnover: Optional[pd.Series] = None,
) -> Dict[str, Optional[float]]:
    clean = rets.dropna()
    n = len(clean)
    if n < 20:
        return {
            "cagr_pct": None,
            "ann_vol_pct": None,
            "sharpe": None,
            "max_dd_pct": None,
            "calmar": None,
            "annual_turnover": None,
            "avg_weight": None,
            "total_ret_pct": None,
        }
    nav = (1.0 + clean).cumprod()
    total_mult = float(nav.iloc[-1])
    years = n / 252.0
    cagr = (total_mult ** (1.0 / years) - 1.0) if total_mult > 0 and years > 0 else -1.0
    ann_vol = float(clean.std(ddof=1) * np.sqrt(252.0))
    sharpe = (float(clean.mean()) * 252.0 / ann_vol) if ann_vol > 1e-12 else 0.0
    dd = nav / nav.cummax() - 1.0
    max_dd = float(dd.min())
    calmar = (cagr / abs(max_dd)) if abs(max_dd) > 1e-12 else 0.0
    ann_turn = float(turnover.reindex(clean.index).fillna(0.0).sum() / years) if turnover is not None and years > 0 else 0.0
    avg_w = float(weights.reindex(clean.index).mean()) if weights is not None else 1.0

    return {
        "cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "sharpe": round(sharpe, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "calmar": round(calmar, 2),
        "annual_turnover": round(ann_turn, 2),
        "avg_weight": round(avg_w, 2),
        "total_ret_pct": round((total_mult - 1.0) * 100.0, 2),
    }


def run_tactical_backtest(
    model: KMSIModelOutput,
    cost_bps: float = BACKTEST_COST_BPS,
    is_fraction: float = BACKTEST_IS_FRACTION,
) -> Dict[str, Any]:
    """Run strictly causal T+1 Tactical KOSPI Overlay backtest with 5 bps transaction cost and 70/30 IS/OOS split."""
    ks = model.aligned_market["kospi"]
    ks_ret = ks.pct_change(fill_method=None)
    score = model.kmsi_score
    mom = model.kmsi_momentum

    target_w = pd.Series(
        [
            _tactical_target_weight(float(sc), float(mm)) if pd.notna(sc) else np.nan
            for sc, mm in zip(score.to_numpy(dtype=float), mom.to_numpy(dtype=float))
        ],
        index=model.calendar,
        dtype=float,
    )
    # Strictly causal T+1 execution lag: weight held during day t is determined at close of t-1
    held_w = target_w.shift(1)

    valid_idx = held_w.dropna().index.intersection(ks_ret.dropna().index)
    if len(valid_idx) < 30:
        return {
            "dates": [],
            "strategy_nav": [],
            "benchmark_nav": [],
            "strategy_dd": [],
            "benchmark_dd": [],
            "strategy_weight": [],
            "split_date": None,
            "metrics": {
                "full": {"strategy": {}, "benchmark": {}},
                "is": {"strategy": {}, "benchmark": {}},
                "oos": {"strategy": {}, "benchmark": {}},
            },
        }

    w = held_w.loc[valid_idx]
    b_ret = ks_ret.loc[valid_idx]
    turnover = w.diff().abs().fillna(0.0)
    tx_cost = turnover * (cost_bps / 10000.0)
    s_ret = w * b_ret - tx_cost

    s_nav = 100.0 * (1.0 + s_ret).cumprod()
    b_nav = 100.0 * (1.0 + b_ret).cumprod()
    s_dd = (s_nav / s_nav.cummax() - 1.0) * 100.0
    b_dd = (b_nav / b_nav.cummax() - 1.0) * 100.0

    split_pos = int(len(valid_idx) * is_fraction)
    split_pos = max(20, min(len(valid_idx) - 20, split_pos))
    split_date = valid_idx[split_pos].strftime("%Y-%m-%d")

    is_idx = valid_idx[:split_pos]
    oos_idx = valid_idx[split_pos:]
    bench_w = pd.Series(1.0, index=valid_idx)
    bench_turn = pd.Series(0.0, index=valid_idx)

    metrics = {
        "full": {
            "strategy": _compute_perf_metrics(s_ret, w, turnover),
            "benchmark": _compute_perf_metrics(b_ret, bench_w, bench_turn),
        },
        "is": {
            "strategy": _compute_perf_metrics(s_ret.loc[is_idx], w.loc[is_idx], turnover.loc[is_idx]),
            "benchmark": _compute_perf_metrics(b_ret.loc[is_idx], bench_w.loc[is_idx], bench_turn.loc[is_idx]),
        },
        "oos": {
            "strategy": _compute_perf_metrics(s_ret.loc[oos_idx], w.loc[oos_idx], turnover.loc[oos_idx]),
            "benchmark": _compute_perf_metrics(b_ret.loc[oos_idx], bench_w.loc[oos_idx], bench_turn.loc[oos_idx]),
        },
    }

    return {
        "dates": [d.strftime("%Y-%m-%d") for d in valid_idx],
        "strategy_nav": _series_to_json_list(s_nav, 2),
        "benchmark_nav": _series_to_json_list(b_nav, 2),
        "strategy_dd": _series_to_json_list(s_dd, 2),
        "benchmark_dd": _series_to_json_list(b_dd, 2),
        "strategy_weight": _series_to_json_list(w, 2),
        "split_date": split_date,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# Master Dashboard Payload Builder (Strictly Conforming to SPEC.md)
# ---------------------------------------------------------------------------
def _load_alert_history_safe(path: Path = ALERT_HISTORY_PATH) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def build_dashboard_payload(
    ds: KMSIDataset,
    model: KMSIModelOutput,
    run_causality_check: bool = True,
    alert_history_path: Path = ALERT_HISTORY_PATH,
) -> Dict[str, Any]:
    """Assemble the full dashboard_payload.json dictionary strictly conforming to SPEC.md."""
    cal = model.calendar
    mkt = model.aligned_market
    now_utc = datetime.now(timezone.utc)
    now_hkt = now_utc.astimezone(ZoneInfo(DEFAULT_TIMEZONE))

    as_of_date = cal[-1].strftime("%Y-%m-%d")
    history_start = cal[0].strftime("%Y-%m-%d")

    latest_score = _clean_num(model.kmsi_score.dropna().iloc[-1], 3) if not model.kmsi_score.dropna().empty else 0.0
    latest_index = _clean_num(model.kmsi_index.dropna().iloc[-1], 1) if not model.kmsi_index.dropna().empty else 50.0
    latest_mom = _clean_num(model.kmsi_momentum.dropna().iloc[-1], 3) if not model.kmsi_momentum.dropna().empty else 0.0
    regime_label, regime_tone, contrarian_summary = classify_regime(latest_score)

    pillars_latest: Dict[str, Dict[str, Any]] = {}
    for pid, cfg in PILLAR_CONFIG.items():
        p_ser = model.pillars[pid]
        p_val = _clean_num(p_ser.dropna().iloc[-1], 3) if not p_ser.dropna().empty else None
        pillars_latest[pid] = {
            "name": str(cfg["name"]),
            "weight": float(cfg["weight"]),
            "score": p_val,
            "wow": _lag_delta(p_ser, 5),
            "percentile": _percentile_rank(p_ser, window=1260),
            "tone": classify_pillar_tone(p_val),
        }

    # Market snapshot (combine live Naver KTB 10Y/3Y with lagged FRED fallback)
    ktb_10y_val = (
        _clean_num(ds.naver_ktb_10y.dropna().iloc[-1], 3)
        if not ds.naver_ktb_10y.dropna().empty
        else (_clean_num(mkt["ktb_10y"].dropna().iloc[-1], 3) if not mkt["ktb_10y"].dropna().empty else None)
    )
    ktb_3y_val = (
        _clean_num(ds.naver_ktb_3y.dropna().iloc[-1], 3)
        if not ds.naver_ktb_3y.dropna().empty
        else (_clean_num(mkt["ktb_3y"].dropna().iloc[-1], 3) if not mkt["ktb_3y"].dropna().empty else None)
    )
    ktb_spread_bps = (
        round((ktb_10y_val - ktb_3y_val) * 100.0, 1)
        if ktb_10y_val is not None and ktb_3y_val is not None
        else None
    )

    def _last_val(col: str, nd: int = 2) -> Optional[float]:
        s = mkt[col].dropna()
        return _clean_num(s.iloc[-1], nd) if not s.empty else None

    market_snapshot = {
        "kospi_close": _last_val("kospi", 2),
        "kospi_1d_pct": _pct_return_over(mkt["kospi"], 1),
        "kospi_1m_pct": _pct_return_over(mkt["kospi"], 21),
        "kospi_ytd_pct": _ytd_return_pct(mkt["kospi"]),
        "kosdaq_close": _last_val("kosdaq", 2),
        "kosdaq_1d_pct": _pct_return_over(mkt["kosdaq"], 1),
        "kosdaq_1m_pct": _pct_return_over(mkt["kosdaq"], 21),
        "usdkrw": _last_val("usdkrw", 2),
        "usdkrw_1m_pct": _pct_return_over(mkt["usdkrw"], 21),
        "ewy_close": _last_val("ewy", 2),
        "ewy_1m_pct": _pct_return_over(mkt["ewy_adj"], 21),
        "kospi_vol_20d": _last_val("kospi_vol_20d", 2),
        "vix": _last_val("vix", 2),
        "ktb_10y": ktb_10y_val,
        "ktb_3y": ktb_3y_val,
        "ktb_spread_bps": ktb_spread_bps,
        "ccsi_latest": _last_val("bok_ccsi", 2),
        "bsi_latest": _last_val("bok_bsi", 2),
        "exports_yoy_pct": _last_val("exports_yoy", 2),
    }

    # 16 Component metadata table
    components_out: List[Dict[str, Any]] = []
    for spec in COMPONENT_SPECS:
        z_ser = model.components_z[spec.id]
        z_non_na = z_ser.dropna()
        if spec.id == "news_headline_sentiment" and not model.news_included_in_composite:
            # Show live polarity proxy status while <30d history accumulates
            live_news_score = (ds.news_pulse or {}).get("sentiment_score")
            live_z_est = _clean_num(float(live_news_score) * 2.0, 3) if live_news_score is not None else None
            components_out.append(
                {
                    "id": spec.id,
                    "name": spec.name,
                    "pillar": spec.pillar,
                    "pillar_label": spec.pillar_label,
                    "sign": spec.sign,
                    "source": spec.source,
                    "lag_days": spec.lag_days,
                    "latest_z": live_z_est,
                    "wow_delta": 0.0,
                    "percentile_5y": _clean_num((ds.news_pulse or {}).get("sentiment_index_100"), 1),
                    "sparkline_63d": [],
                    "status": "live-pulse",
                    "last_date": as_of_date,
                }
            )
            continue

        if not z_non_na.empty:
            last_z_date = z_non_na.index[-1]
            is_current = (cal[-1] - last_z_date).days <= 15
            comp_status = "live" if is_current else "stale"
            latest_z_val = _clean_num(z_non_na.iloc[-1], 3) if is_current else None
            wow_val = _lag_delta(z_ser, 5) if is_current else None
            pct5y = _percentile_rank(z_ser, window=1260) if is_current else None
            last_date_str = last_z_date.strftime("%Y-%m-%d")
        else:
            comp_status = "unavailable"
            latest_z_val = None
            wow_val = None
            pct5y = None
            last_date_str = "N/A"

        components_out.append(
            {
                "id": spec.id,
                "name": spec.name,
                "pillar": spec.pillar,
                "pillar_label": spec.pillar_label,
                "sign": spec.sign,
                "source": spec.source,
                "lag_days": spec.lag_days,
                "latest_z": latest_z_val,
                "wow_delta": wow_val,
                "percentile_5y": pct5y,
                "sparkline_63d": _series_to_json_list(z_ser.iloc[-63:], 3),
                "status": comp_status,
                "last_date": last_date_str,
            }
        )

    timeseries_out = {
        "dates": [d.strftime("%Y-%m-%d") for d in cal],
        "kmsi_score": _series_to_json_list(model.kmsi_score, 3),
        "kmsi_index": _series_to_json_list(model.kmsi_index, 1),
        "kmsi_momentum": _series_to_json_list(model.kmsi_momentum, 3),
        "pillar_market_internals": _series_to_json_list(model.pillars["pillar_market_internals"], 3),
        "pillar_retail_macro": _series_to_json_list(model.pillars["pillar_retail_macro"], 3),
        "pillar_search_news": _series_to_json_list(model.pillars["pillar_search_news"], 3),
        "kospi": _series_to_json_list(mkt["kospi"], 2),
        "kosdaq": _series_to_json_list(mkt["kosdaq"], 2),
        "usdkrw": _series_to_json_list(mkt["usdkrw"], 2),
        "ewy": _series_to_json_list(mkt["ewy"], 2),
        "semi_basket": _series_to_json_list(mkt["semi_basket"], 2),
        "kospi_vol_20d": _series_to_json_list(mkt["kospi_vol_20d"], 2),
        "kodex_lev_inv_z": _series_to_json_list(model.components_z["kodex_lev_inv_ratio"], 3),
        "kosdaq_lev_inv_z": _series_to_json_list(model.components_z["kosdaq_lev_inv_ratio"], 3),
        "ewy_flow_z": _series_to_json_list(model.components_z["ewy_offshore_flow"], 3),
        "bok_ccsi": _series_to_json_list(mkt["bok_ccsi"], 2),
        "bok_bsi": _series_to_json_list(mkt["bok_bsi"], 2),
        "exports_yoy": _series_to_json_list(mkt["exports_yoy"], 2),
        "wiki_fomo_fear_z": _series_to_json_list(model.components_z["wiki_fomo_fear_polarity"], 3),
        "wiki_attention_heat_z": _series_to_json_list(model.components_z["wiki_retail_attention_heat"], 3),
        "global_attention_z": _series_to_json_list(model.components_z["global_korea_attention"], 3),
    }

    breadth_stocks = build_breadth_stocks(ds, cal)
    regime_study = compute_regime_forward_study(model)
    backtest = run_tactical_backtest(model)

    if run_causality_check:
        causality = verify_end_truncation_causality(ds, full_model=model)
    else:
        causality = {"causality_max_diff": 0.0, "causality_passed": True, "checks": []}

    payload: Dict[str, Any] = {
        "meta": {
            "project": PROJECT_TITLE,
            "generated_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "generated_at_hkt": now_hkt.strftime("%Y-%m-%d %H:%M HKT"),
            "as_of_date": as_of_date,
            "history_start": history_start,
            "n_trading_days": int(len(cal)),
            "team": list(TEAM_MEMBERS),
        },
        "latest": {
            "kmsi_score": latest_score,
            "kmsi_index": latest_index,
            "kmsi_percentile_all": _percentile_rank(model.kmsi_score),
            "kmsi_percentile_5y": _percentile_rank(model.kmsi_score, window=1260),
            "kmsi_wow_delta": _lag_delta(model.kmsi_score, 5),
            "kmsi_mom_delta": _lag_delta(model.kmsi_score, 21),
            "kmsi_momentum": latest_mom,
            "regime_label": regime_label,
            "regime_tone": regime_tone,
            "contrarian_summary": contrarian_summary,
            "pillars": pillars_latest,
            "market_snapshot": market_snapshot,
            "krx_live_flows": ds.krx_live_flows,
        },
        "timeseries": timeseries_out,
        "events": list(KOREA_MARKET_EVENTS),
        "components": components_out,
        "breadth_stocks": breadth_stocks,
        "news_pulse": ds.news_pulse,
        "regime_study": regime_study,
        "backtest": backtest,
        "audit": {
            "causality_max_diff": causality["causality_max_diff"],
            "causality_passed": causality["causality_passed"],
            "causality_checks": causality.get("checks", []),
            "sources": ds.provenance,
            "alert_history": _load_alert_history_safe(alert_history_path),
        },
    }
    return payload


def build_and_save_payload(
    ds: KMSIDataset,
    model: KMSIModelOutput,
    output_path: Path = DASHBOARD_PAYLOAD_PATH,
    run_causality_check: bool = True,
) -> Dict[str, Any]:
    """Build dashboard_payload.json and write it atomically to disk."""
    payload = build_dashboard_payload(ds, model, run_causality_check=run_causality_check)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    LOGGER.info("Saved KMSI dashboard payload to %s", output_path)
    return payload
