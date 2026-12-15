"""Strictly causal 3-pillar, 16-component Korean Market Sentiment Index (KMSI) model."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy.stats import norm

from kr_sentiment.config import (
    COMPONENT_CLIP,
    COMPONENT_SPECS,
    FRED_PUBLICATION_LAGS,
    HISTORY_START_DATE,
    KMSI_CLIP,
    KMSI_INDEX_SCALE,
    KRX_BREADTH_LEADERS,
    MOMENTUM_DELTA_DAYS,
    MOMENTUM_ZSCORE_WINDOW,
    NEWS_HISTORY_MIN_COMPOSITE_OBS,
    PILLAR_CLIP,
    PILLAR_CONFIG,
    ZSCORE_MIN_PERIODS,
    ZSCORE_WINDOW,
)
from kr_sentiment.data_loader import KMSIDataset

LOGGER = logging.getLogger(__name__)


@dataclass
class KMSIModelOutput:
    """Computed daily KMSI time series, pillars, components, and aligned market series."""

    calendar: pd.DatetimeIndex
    components_z: pd.DataFrame          # 16 columns, clipped [-3, +3]
    components_raw: pd.DataFrame        # 16 columns, pre-zscore raw signals
    pillars: pd.DataFrame               # 3 columns: pillar_market_internals, pillar_retail_macro, pillar_search_news
    raw_composite: pd.Series
    kmsi_score: pd.Series
    kmsi_index: pd.Series
    kmsi_momentum: pd.Series
    aligned_market: pd.DataFrame        # kospi, kosdaq, usdkrw, ewy, semi_basket, kospi_vol_20d, vix, bok_ccsi, bok_bsi, exports_yoy, ktb_10y, ktb_3y
    news_included_in_composite: bool = False
    diagnostics: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Strictly causal time-series primitives
# ---------------------------------------------------------------------------
def align_to_calendar(
    ser: Optional[pd.Series],
    calendar: pd.DatetimeIndex,
    ffill_limit: Optional[int] = None,
) -> pd.Series:
    """Strictly causal forward-fill alignment onto the KOSPI trading calendar."""
    if ser is None or ser.empty:
        return pd.Series(np.nan, index=calendar, dtype=float)
    clean = ser.dropna().astype(float)
    if clean.empty:
        return pd.Series(np.nan, index=calendar, dtype=float)
    clean = clean[~clean.index.duplicated(keep="last")].sort_index()
    # Union guarantees off-holiday observations (e.g., US trading days or weekends) propagate causally
    union_idx = calendar.union(clean.index).sort_values()
    aligned = clean.reindex(union_idx).ffill(limit=ffill_limit).reindex(calendar)
    return aligned.astype(float)


def apply_publication_lag(
    ser: Optional[pd.Series],
    lag_days: int,
    calendar: pd.DatetimeIndex,
) -> pd.Series:
    """Shift observation timestamps forward by real-world publication lag (calendar days), then align causally."""
    if ser is None or ser.empty:
        return pd.Series(np.nan, index=calendar, dtype=float)
    clean = ser.dropna().astype(float)
    if clean.empty:
        return pd.Series(np.nan, index=calendar, dtype=float)
    lagged = clean.copy()
    lagged.index = pd.DatetimeIndex(lagged.index) + pd.Timedelta(days=int(lag_days))
    return align_to_calendar(lagged, calendar)


def rolling_zscore(
    ser: pd.Series,
    window: int = ZSCORE_WINDOW,
    min_periods: int = ZSCORE_MIN_PERIODS,
    clip: Optional[float] = COMPONENT_CLIP,
) -> pd.Series:
    """Strictly causal rolling z-score (ddof=1) guarding against zero-variance stale series."""
    s = ser.astype(float)
    mu = s.rolling(window=window, min_periods=min_periods).mean()
    sd = s.rolling(window=window, min_periods=min_periods).std(ddof=1)
    safe_sd = sd.where(sd > 1e-12)
    z = (s - mu) / safe_sd
    if clip is not None:
        z = z.clip(-float(clip), float(clip))
    return z


def _causal_blend_subsignals(
    subsignals: Sequence[pd.Series],
    window: int = ZSCORE_WINDOW,
    min_periods: int = ZSCORE_MIN_PERIODS,
) -> pd.Series:
    """Standardize heterogeneous sub-signals causally (unclipped) and average available values."""
    valid = [rolling_zscore(s, window=window, min_periods=min_periods, clip=None) for s in subsignals if not s.dropna().empty]
    if not valid:
        idx = subsignals[0].index if subsignals else pd.DatetimeIndex([])
        return pd.Series(np.nan, index=idx, dtype=float)
    df = pd.concat(valid, axis=1)
    return df.mean(axis=1, skipna=True)


def _safe_log_return(ser: pd.Series, periods: int) -> pd.Series:
    pos = ser.where(ser > 0.0)
    return np.log(pos / pos.shift(periods))


def _wiki_daily_sum(df: pd.DataFrame) -> pd.Series:
    if df is None or df.empty:
        return pd.Series(dtype=float)
    daily_idx = pd.date_range(df.index.min(), df.index.max(), freq="D")
    re = df.reindex(daily_idx)
    return re.sum(axis=1, min_count=1).astype(float)


# ---------------------------------------------------------------------------
# Core KMSI Model Engine
# ---------------------------------------------------------------------------
def compute_kmsi_model(
    ds: KMSIDataset,
    history_start: str = HISTORY_START_DATE,
) -> KMSIModelOutput:
    """Compute all 16 causal components, 3 pillars, headline KMSI score, index, and momentum."""
    ks_raw = ds.yahoo_close.get("^KS11")
    if ks_raw is None or ks_raw.dropna().empty:
        raise ValueError("KOSPI (^KS11) price history is required to build the KMSI trading calendar.")

    full_cal = ks_raw.dropna().sort_index().index.unique()

    def _px(sym: str, use_adj: bool = False) -> pd.Series:
        store = ds.yahoo_adj_close if use_adj else ds.yahoo_close
        return align_to_calendar(store.get(sym), full_cal)

    def _vol(sym: str) -> pd.Series:
        return align_to_calendar(ds.yahoo_volume.get(sym), full_cal, ffill_limit=5)

    # Aligned core market series
    ks = _px("^KS11", use_adj=False)
    kq = _px("^KQ11", use_adj=False)
    vix = _px("^VIX", use_adj=False)
    krw = _px("KRW=X", use_adj=False)
    ewy_adj = _px("EWY", use_adj=True)
    ewy_close = _px("EWY", use_adj=False)
    ewy_vol = _vol("EWY")
    eem_adj = _px("EEM", use_adj=True)
    soxx_adj = _px("SOXX", use_adj=True)
    ktb_etf = _px("148070.KS", use_adj=True)

    sam = _px("005930.KS", use_adj=True)
    hyn = _px("000660.KS", use_adj=True)

    # Semi basket normalized to 100 at first valid date >= history_start (display only, causal)
    sam_ret1 = sam.pct_change(fill_method=None).fillna(0.0)
    hyn_ret1 = hyn.pct_change(fill_method=None).fillna(0.0)
    semi_ew_ret1 = 0.5 * sam_ret1 + 0.5 * hyn_ret1
    semi_basket_raw = 100.0 * (1.0 + semi_ew_ret1).cumprod()

    ks_ret1 = ks.pct_change(fill_method=None)
    ks_vol20 = ks_ret1.rolling(20, min_periods=15).std(ddof=1) * np.sqrt(252.0) * 100.0
    ks_log_ret1 = _safe_log_return(ks, 1)
    kq_log_ret1 = _safe_log_return(kq, 1)
    ks_down_vol20 = (
        np.sqrt((ks_log_ret1.clip(upper=0.0) ** 2).rolling(20, min_periods=10).mean() * 252.0)
        * 100.0
    )
    kq_down_vol20 = (
        np.sqrt((kq_log_ret1.clip(upper=0.0) ** 2).rolling(20, min_periods=10).mean() * 252.0)
        * 100.0
    )

    # Lagged FRED macro series (strictly causal)
    ccsi_native = ds.fred_series.get("CSCICP03KRM665S", pd.Series(dtype=float))
    bsi_native = ds.fred_series.get("BSCICP03KRM665S", pd.Series(dtype=float))
    exp_native = ds.fred_series.get("XTEXVA01KRM667S", pd.Series(dtype=float))
    ktb10_native = ds.fred_series.get("IRLTLT01KRM156N", pd.Series(dtype=float))
    kr3m_native = ds.fred_series.get("IR3TIB01KRM156N", pd.Series(dtype=float))
    em_oas_native = ds.fred_series.get("BAMLEMCBPIOAS", pd.Series(dtype=float))

    ccsi_lagged = apply_publication_lag(ccsi_native, FRED_PUBLICATION_LAGS["CSCICP03KRM665S"], full_cal)
    bsi_lagged = apply_publication_lag(bsi_native, FRED_PUBLICATION_LAGS["BSCICP03KRM665S"], full_cal)
    exports_yoy = apply_publication_lag(
        exp_native.pct_change(12, fill_method=None) * 100.0,
        FRED_PUBLICATION_LAGS["XTEXVA01KRM667S"],
        full_cal,
    )
    ktb10_fred_lagged = apply_publication_lag(ktb10_native, FRED_PUBLICATION_LAGS["IRLTLT01KRM156N"], full_cal)
    kr3m_fred_lagged = apply_publication_lag(kr3m_native, FRED_PUBLICATION_LAGS["IR3TIB01KRM156N"], full_cal)
    ktb_curve_lagged = ktb10_fred_lagged - kr3m_fred_lagged
    em_oas_lagged = apply_publication_lag(em_oas_native, FRED_PUBLICATION_LAGS["BAMLEMCBPIOAS"], full_cal)

    # -----------------------------------------------------------------------
    # Pillar 1: Market Internals & Cross-Asset (7 components)
    # -----------------------------------------------------------------------
    # 1. kospi_trend
    ks_ema126 = ks.ewm(span=126, adjust=False, min_periods=63).mean()
    raw_kospi_trend = 0.5 * _safe_log_return(ks, 63) + 0.5 * (ks / ks_ema126 - 1.0)

    # 2. kosdaq_risk_appetite (70% absolute KOSDAQ trend + 30% relative KOSDAQ/KOSPI)
    kq_ema126 = kq.ewm(span=126, adjust=False, min_periods=63).mean()
    kq_abs_trend = 0.5 * _safe_log_return(kq, 63) + 0.5 * (kq / kq_ema126 - 1.0)
    kq_rel_ks = _safe_log_return(kq, 63) - _safe_log_return(ks, 63)
    raw_kosdaq_risk = 0.70 * kq_abs_trend + 0.30 * kq_rel_ks

    # 3. semi_bellwether (65% Samsung/SK Hynix absolute 63D log-return + 35% SOXX 63D log-return)
    semi_ret63 = 0.5 * (_safe_log_return(sam, 63) + _safe_log_return(hyn, 63))
    soxx_ret63 = _safe_log_return(soxx_adj, 63)
    raw_semi_bellwether = 0.65 * semi_ret63 + 0.35 * soxx_ret63

    # 4. krx_breadth (10 liquid KRX leaders)
    breadth_prices = pd.DataFrame(
        {spec.ticker: _px(spec.ticker, use_adj=True) for spec in KRX_BREADTH_LEADERS},
        index=full_cal,
    )
    sma50 = breadth_prices.rolling(50, min_periods=30).mean()
    valid_mask = breadth_prices.notna() & sma50.notna()
    above_50 = (breadth_prices > sma50).where(valid_mask)
    frac_above_50 = above_50.mean(axis=1)
    med_ret21 = breadth_prices.pct_change(21, fill_method=None).median(axis=1)
    raw_krx_breadth = _causal_blend_subsignals([frac_above_50, med_ret21])

    # 5. kr_vol_regime (inverted downside semi-volatility blended with VIX via 1260D causal z-scores)
    raw_kr_vol_regime = -1.0 * _causal_blend_subsignals([ks_down_vol20, kq_down_vol20, vix])

    # 6. usdkrw_fx_risk (inverted: KRW appreciation = positive sentiment)
    raw_usdkrw_fx_risk = -1.0 * _safe_log_return(krw, 63)

    # 7. ktb_em_risk
    ewy_eem_rel63 = _safe_log_return(ewy_adj, 63) - _safe_log_return(eem_adj, 63)
    inv_em_oas = -1.0 * em_oas_lagged
    ktb_etf_ret63 = _safe_log_return(ktb_etf, 63)
    ktb_bond_mom = _causal_blend_subsignals([ktb_etf_ret63, ktb_curve_lagged])
    raw_ktb_em_risk = _causal_blend_subsignals([ewy_eem_rel63, inv_em_oas, ktb_bond_mom])

    # -----------------------------------------------------------------------
    # Pillar 2: KRX Retail Flows & Macro Surveys (5 components)
    # -----------------------------------------------------------------------
    # 8. kodex_lev_inv_ratio (122630.KS vs 252670.KS)
    c122 = _px("122630.KS", use_adj=False)
    v122 = _vol("122630.KS")
    r122 = c122.pct_change(fill_method=None)
    dvol122 = (c122 * v122).where(v122 > 0)

    c252 = _px("252670.KS", use_adj=False)
    v252 = _vol("252670.KS")
    r252 = c252.pct_change(fill_method=None)
    dvol252 = (c252 * v252).where(v252 > 0)

    avg20_122 = dvol122.rolling(20, min_periods=10).mean()
    avg20_252 = dvol252.rolling(20, min_periods=10).mean()
    kodex_ratio = np.log((avg20_122 + 1.0) / (avg20_252 + 1.0))

    imp122 = (np.sign(r122) * dvol122 / (dvol122.rolling(63, min_periods=20).mean() + 1.0)).rolling(20, min_periods=10).mean()
    imp252 = (np.sign(r252) * dvol252 / (dvol252.rolling(63, min_periods=20).mean() + 1.0)).rolling(20, min_periods=10).mean()
    kodex_impulse = imp122 - imp252.fillna(0.0)
    raw_kodex_lev_inv = _causal_blend_subsignals([kodex_ratio, kodex_impulse])

    # 9. kosdaq_lev_inv_ratio (233740.KS vs 251340.KS)
    c233 = _px("233740.KS", use_adj=False)
    v233 = _vol("233740.KS")
    dvol233 = (c233 * v233).where(v233 > 0)

    c251 = _px("251340.KS", use_adj=False)
    v251 = _vol("251340.KS")
    dvol251 = (c251 * v251).where(v251 > 0)

    raw_kosdaq_lev_inv = np.log(
        (dvol233.rolling(20, min_periods=10).mean() + 1.0)
        / (dvol251.rolling(20, min_periods=10).mean() + 1.0)
    )

    # 10. ewy_offshore_flow
    ewy_ret1 = ewy_adj.pct_change(fill_method=None)
    ewy_dvol = (ewy_close * ewy_vol).where(ewy_vol > 0)
    ewy_signed_flow = (
        np.sign(ewy_ret1) * ewy_dvol / (ewy_dvol.rolling(63, min_periods=20).mean() + 1.0)
    ).rolling(20, min_periods=10).mean()
    ks_usd = ks / krw.where(krw > 0)
    ewy_basis_chg = _safe_log_return(ewy_adj, 20) - _safe_log_return(ks_usd, 20)
    raw_ewy_offshore_flow = _causal_blend_subsignals([ewy_signed_flow, ewy_basis_chg])

    # 11. bok_ccsi_bsi (anchored around neutral 100.0 level, standardized over 1260D cycle)
    raw_bok_ccsi_bsi = pd.concat([ccsi_lagged - 100.0, bsi_lagged - 100.0], axis=1).mean(axis=1, skipna=True)

    # 12. korea_exports_macro
    raw_korea_exports = exports_yoy

    # -----------------------------------------------------------------------
    # Pillar 3: Search Attention & News Pulse (4 components)
    # -----------------------------------------------------------------------
    # Compute calendar-day rolling Wikipedia aggregates first so weekend retail surges are captured causally
    ko_bull_daily = _wiki_daily_sum(ds.wiki_ko_bullish)
    ko_fear_daily = _wiki_daily_sum(ds.wiki_ko_fear)
    en_glob_daily = _wiki_daily_sum(ds.wiki_en_global)

    # 13. wiki_fomo_fear_polarity
    if not ko_bull_daily.empty and not ko_fear_daily.empty:
        bull_20 = ko_bull_daily.rolling(20, min_periods=10).mean()
        fear_20 = ko_fear_daily.rolling(20, min_periods=10).mean()
        polarity_daily = np.log((1.0 + bull_20) / (1.0 + fear_20))
        raw_wiki_polarity = align_to_calendar(polarity_daily, full_cal, ffill_limit=5)
    else:
        raw_wiki_polarity = pd.Series(np.nan, index=full_cal, dtype=float)

    # 14. wiki_retail_attention_heat (126D baseline with smooth tanh directional scaling)
    if not ko_bull_daily.empty or not ko_fear_daily.empty:
        ko_total_daily = ko_bull_daily.add(ko_fear_daily, fill_value=0.0)
        ko_ratio_daily = (
            ko_total_daily.rolling(20, min_periods=10).mean()
            / ko_total_daily.rolling(126, min_periods=63).mean().where(lambda x: x > 0)
            - 1.0
        )
        ko_ratio_cal = align_to_calendar(ko_ratio_daily, full_cal, ffill_limit=5)
        raw_wiki_heat = ko_ratio_cal * np.tanh(_safe_log_return(ks, 21) / 0.05)
    else:
        raw_wiki_heat = pd.Series(np.nan, index=full_cal, dtype=float)

    # 15. global_korea_attention (126D baseline with smooth tanh directional scaling)
    if not en_glob_daily.empty:
        en_ratio_daily = (
            en_glob_daily.rolling(20, min_periods=10).mean()
            / en_glob_daily.rolling(126, min_periods=63).mean().where(lambda x: x > 0)
            - 1.0
        )
        en_ratio_cal = align_to_calendar(en_ratio_daily, full_cal, ffill_limit=5)
        raw_global_attention = en_ratio_cal * np.tanh(_safe_log_return(ewy_adj, 21) / 0.05)
    else:
        raw_global_attention = pd.Series(np.nan, index=full_cal, dtype=float)

    # 16. news_headline_sentiment (included in historical composite once >= 30 daily observations exist)
    news_hist = (ds.news_pulse or {}).get("history") or []
    news_dates: List[pd.Timestamp] = []
    news_vals: List[float] = []
    for row in news_hist:
        if "date" in row and row.get("sentiment_score") is not None:
            try:
                news_dates.append(pd.Timestamp(row["date"]))
                news_vals.append(float(row["sentiment_score"]))
            except Exception:
                continue

    if news_dates:
        news_ser_native = pd.Series(news_vals, index=pd.DatetimeIndex(news_dates)).sort_index()
        news_ser_native = news_ser_native[~news_ser_native.index.duplicated(keep="last")]
        raw_news_sentiment = align_to_calendar(news_ser_native, full_cal, ffill_limit=5)
        native_obs_count = pd.Series(
            np.arange(1, len(news_ser_native) + 1, dtype=float),
            index=news_ser_native.index,
        )
        news_obs_count_cal = align_to_calendar(native_obs_count, full_cal)
        news_included = bool((news_obs_count_cal >= NEWS_HISTORY_MIN_COMPOSITE_OBS).any())
    else:
        raw_news_sentiment = pd.Series(np.nan, index=full_cal, dtype=float)
        news_obs_count_cal = pd.Series(0.0, index=full_cal, dtype=float)
        news_included = False

    # -----------------------------------------------------------------------
    # Assemble raw & standardized (1260D / 5Y causal rolling z-score, clipped [-3, +3]) components
    # -----------------------------------------------------------------------
    raw_map: Dict[str, pd.Series] = {
        "kospi_trend": raw_kospi_trend,
        "kosdaq_risk_appetite": raw_kosdaq_risk,
        "semi_bellwether": raw_semi_bellwether,
        "krx_breadth": raw_krx_breadth,
        "kr_vol_regime": raw_kr_vol_regime,
        "usdkrw_fx_risk": raw_usdkrw_fx_risk,
        "ktb_em_risk": raw_ktb_em_risk,
        "kodex_lev_inv_ratio": raw_kodex_lev_inv,
        "kosdaq_lev_inv_ratio": raw_kosdaq_lev_inv,
        "ewy_offshore_flow": raw_ewy_offshore_flow,
        "bok_ccsi_bsi": raw_bok_ccsi_bsi,
        "korea_exports_macro": raw_korea_exports,
        "wiki_fomo_fear_polarity": raw_wiki_polarity,
        "wiki_retail_attention_heat": raw_wiki_heat,
        "global_korea_attention": raw_global_attention,
        "news_headline_sentiment": raw_news_sentiment,
    }

    components_raw = pd.DataFrame(raw_map, index=full_cal)

    z_map: Dict[str, pd.Series] = {}
    for spec in COMPONENT_SPECS:
        cid = spec.id
        if cid == "news_headline_sentiment":
            z_news = rolling_zscore(
                components_raw[cid], window=ZSCORE_WINDOW, min_periods=20, clip=COMPONENT_CLIP
            )
            z_map[cid] = z_news.where(news_obs_count_cal >= NEWS_HISTORY_MIN_COMPOSITE_OBS)
        else:
            z_map[cid] = rolling_zscore(
                components_raw[cid],
                window=ZSCORE_WINDOW,
                min_periods=ZSCORE_MIN_PERIODS,
                clip=COMPONENT_CLIP,
            )

    components_z = pd.DataFrame(z_map, index=full_cal)

    # -----------------------------------------------------------------------
    # 3 Pillar Composites & Headline KMSI
    # -----------------------------------------------------------------------
    pillar_frames: Dict[str, pd.Series] = {}
    for pid in PILLAR_CONFIG:
        p_cols = [spec.id for spec in COMPONENT_SPECS if spec.pillar == pid]
        pillar_frames[pid] = components_z[p_cols].mean(axis=1, skipna=True).clip(-PILLAR_CLIP, PILLAR_CLIP)
    pillars_df = pd.DataFrame(pillar_frames, index=full_cal)

    # Dynamically reweighted composite when early-sample pillars are unavailable
    weights = pd.Series({pid: float(cfg["weight"]) for pid, cfg in PILLAR_CONFIG.items()})
    weighted_sum = pd.Series(0.0, index=full_cal, dtype=float)
    active_weight = pd.Series(0.0, index=full_cal, dtype=float)
    for pid, w in weights.items():
        col = pillars_df[pid]
        mask = col.notna()
        weighted_sum = weighted_sum + col.fillna(0.0) * w
        active_weight = active_weight + mask.astype(float) * w

    raw_composite = weighted_sum / active_weight.where(active_weight > 0.0)
    # Zero-mean-shift causal 5Y RMS scaling: preserves exact sign(kmsi_score) == sign(raw_composite)
    composite_rms = np.sqrt(
        (raw_composite ** 2).rolling(window=ZSCORE_WINDOW, min_periods=ZSCORE_MIN_PERIODS).mean()
    )
    safe_rms = composite_rms.where(composite_rms > 1e-12)
    kmsi_score = (raw_composite / safe_rms).clip(-KMSI_CLIP, KMSI_CLIP)

    kmsi_index = pd.Series(
        100.0 * norm.cdf(kmsi_score.to_numpy(dtype=float) / KMSI_INDEX_SCALE),
        index=full_cal,
        dtype=float,
    )
    kmsi_index = kmsi_index.where(kmsi_score.notna())

    kmsi_delta_21 = kmsi_score - kmsi_score.shift(MOMENTUM_DELTA_DAYS)
    kmsi_momentum = rolling_zscore(
        kmsi_delta_21,
        window=MOMENTUM_ZSCORE_WINDOW,
        min_periods=ZSCORE_MIN_PERIODS,
        clip=KMSI_CLIP,
    )

    # Aligned market display frame (combine Naver live KTB yields with lagged FRED KTB where available)
    naver_10y = align_to_calendar(ds.naver_ktb_10y, full_cal, ffill_limit=5)
    naver_3y = align_to_calendar(ds.naver_ktb_3y, full_cal, ffill_limit=5)
    ktb_10y_disp = naver_10y.combine_first(ktb10_fred_lagged)
    ktb_3y_disp = naver_3y.combine_first(kr3m_fred_lagged)

    aligned_market = pd.DataFrame(
        {
            "kospi": ks,
            "kosdaq": kq,
            "usdkrw": krw,
            "ewy": ewy_close,
            "ewy_adj": ewy_adj,
            "semi_basket": semi_basket_raw,
            "kospi_vol_20d": ks_vol20,
            "vix": vix,
            "bok_ccsi": ccsi_lagged,
            "bok_bsi": bsi_lagged,
            "exports_yoy": exports_yoy,
            "ktb_10y": ktb_10y_disp,
            "ktb_3y": ktb_3y_disp,
        },
        index=full_cal,
    )

    # Slice output cleanly to >= history_start (2015-07-01) where warmup is complete
    start_ts = pd.Timestamp(history_start)
    valid_mask_out = full_cal >= start_ts
    out_cal = full_cal[valid_mask_out]

    # Re-base semi_basket cleanly to 100 at out_cal[0] without touching any causal signal
    aligned_out = aligned_market.loc[out_cal].copy()
    first_semi = aligned_out["semi_basket"].dropna()
    if not first_semi.empty and first_semi.iloc[0] > 0:
        aligned_out["semi_basket"] = 100.0 * aligned_out["semi_basket"] / float(first_semi.iloc[0])

    return KMSIModelOutput(
        calendar=out_cal,
        components_z=components_z.loc[out_cal].copy(),
        components_raw=components_raw.loc[out_cal].copy(),
        pillars=pillars_df.loc[out_cal].copy(),
        raw_composite=raw_composite.loc[out_cal].copy(),
        kmsi_score=kmsi_score.loc[out_cal].copy(),
        kmsi_index=kmsi_index.loc[out_cal].copy(),
        kmsi_momentum=kmsi_momentum.loc[out_cal].copy(),
        aligned_market=aligned_out,
        news_included_in_composite=news_included,
        diagnostics={
            "full_calendar_start": full_cal.min().strftime("%Y-%m-%d"),
            "output_start": out_cal.min().strftime("%Y-%m-%d") if len(out_cal) else "N/A",
            "output_end": out_cal.max().strftime("%Y-%m-%d") if len(out_cal) else "N/A",
            "n_trading_days": int(len(out_cal)),
            "valid_kmsi_days": int(kmsi_score.loc[out_cal].notna().sum()),
        },
    )


# ---------------------------------------------------------------------------
# Strict End-Truncation Causality Invariance Verification (<= 1e-12)
# ---------------------------------------------------------------------------
def truncate_dataset(ds: KMSIDataset, cutoff_date: pd.Timestamp) -> KMSIDataset:
    """Create a deep truncated copy of KMSIDataset containing strictly observations <= cutoff_date."""
    cut = pd.Timestamp(cutoff_date)

    def _trunc_ser_dict(d: Dict[str, pd.Series]) -> Dict[str, pd.Series]:
        return {k: s.loc[s.index <= cut].copy() for k, s in d.items()}

    def _trunc_df(df: pd.DataFrame) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame()
        return df.loc[df.index <= cut].copy()

    news_hist = (ds.news_pulse or {}).get("history") or []
    cut_str = cut.strftime("%Y-%m-%d")
    trunc_news_hist = [row for row in news_hist if str(row.get("date", "")) <= cut_str]

    return KMSIDataset(
        yahoo_close=_trunc_ser_dict(ds.yahoo_close),
        yahoo_adj_close=_trunc_ser_dict(ds.yahoo_adj_close),
        yahoo_volume=_trunc_ser_dict(ds.yahoo_volume),
        fred_series=_trunc_ser_dict(ds.fred_series),
        wiki_ko_bullish=_trunc_df(ds.wiki_ko_bullish),
        wiki_ko_fear=_trunc_df(ds.wiki_ko_fear),
        wiki_en_global=_trunc_df(ds.wiki_en_global),
        naver_ktb_10y=ds.naver_ktb_10y.loc[ds.naver_ktb_10y.index <= cut].copy() if not ds.naver_ktb_10y.empty else pd.Series(dtype=float),
        naver_ktb_3y=ds.naver_ktb_3y.loc[ds.naver_ktb_3y.index <= cut].copy() if not ds.naver_ktb_3y.empty else pd.Series(dtype=float),
        krx_live_flows=ds.krx_live_flows,
        news_pulse={"history": trunc_news_hist},
        provenance=ds.provenance,
        series_status=ds.series_status,
    )


def verify_end_truncation_causality(
    ds: KMSIDataset,
    full_model: Optional[KMSIModelOutput] = None,
    truncation_offsets: Tuple[int, ...] = (21, 63),
    tol: float = 1e-12,
) -> Dict[str, Any]:
    """Verify end-truncation invariance across all KMSI outputs to within `tol` (1e-12)."""
    base = full_model if full_model is not None else compute_kmsi_model(ds)
    cal = base.calendar
    max_diff = 0.0
    details: List[Dict[str, Any]] = []

    for k in truncation_offsets:
        if len(cal) <= k + 150:
            continue
        cutoff = cal[-1 - k]
        trunc_ds = truncate_dataset(ds, cutoff)
        trunc_model = compute_kmsi_model(trunc_ds)
        common = trunc_model.calendar.intersection(base.calendar)

        k_max = 0.0
        for label, s_full, s_trunc in (
            ("kmsi_score", base.kmsi_score.loc[common], trunc_model.kmsi_score.loc[common]),
            ("kmsi_index", base.kmsi_index.loc[common], trunc_model.kmsi_index.loc[common]),
            ("kmsi_momentum", base.kmsi_momentum.loc[common], trunc_model.kmsi_momentum.loc[common]),
        ):
            diff = (s_full - s_trunc).abs().dropna()
            if not diff.empty:
                k_max = max(k_max, float(diff.max()))
            # Also verify identical NaN masks
            if not (s_full.isna() == s_trunc.isna()).all():
                k_max = max(k_max, 1.0)

        for col in base.pillars.columns:
            diff = (base.pillars.loc[common, col] - trunc_model.pillars.loc[common, col]).abs().dropna()
            if not diff.empty:
                k_max = max(k_max, float(diff.max()))

        for col in base.components_z.columns:
            diff = (base.components_z.loc[common, col] - trunc_model.components_z.loc[common, col]).abs().dropna()
            if not diff.empty:
                k_max = max(k_max, float(diff.max()))

        max_diff = max(max_diff, k_max)
        details.append(
            {
                "offset_days": int(k),
                "cutoff_date": cutoff.strftime("%Y-%m-%d"),
                "compared_days": int(len(common)),
                "max_abs_diff": float(k_max),
                "passed": bool(k_max <= tol),
            }
        )

    return {
        "causality_max_diff": float(max_diff),
        "causality_passed": bool(max_diff <= tol),
        "tolerance": float(tol),
        "checks": details,
    }
