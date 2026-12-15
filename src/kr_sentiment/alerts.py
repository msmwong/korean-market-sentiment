"""Event-driven alert trigger engine, SHA-256 deduplication, Jinja2 email rendering, and SMTP/Gmail dispatch for KMSI."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import shutil
import smtplib
import ssl
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape

from kr_sentiment.config import (
    ALERT_EXTREME_HIGH,
    ALERT_EXTREME_LOW,
    ALERT_HISTORY_PATH,
    ALERT_MOMENTUM_ABS,
    ALERT_PILLAR_DIV_ABS,
    ALERT_PILLAR_EXTREME_ABS,
    ALERT_PREVIEW_PATH,
    DEFAULT_DASHBOARD_URL,
    DEFAULT_RECIPIENT_EMAIL,
    DEFAULT_TIMEZONE,
    PILLAR_CONFIG,
    PROJECT_TITLE,
    SENTIMENT_STATE_PATH,
    TEMPLATES_DIR,
    WEEKLY_PREVIEW_PATH,
    classify_bucket_index,
)

LOGGER = logging.getLogger(__name__)

MAX_ALERT_HISTORY_ENTRIES = 100
VALID_MODES = ("dry-run", "draft", "send", "smtp")


@dataclass
class RenderedEmail:
    """Rendered HTML email container for dry-run preview or live dispatch."""

    email_type: str  # "weekly" or "alert"
    as_of_date: str
    subject: str
    headline: str
    severity: str    # "CRITICAL", "WARNING", "INFO"
    html: str
    triggers: List[Dict[str, Any]]
    fingerprint: str
    should_send: bool


def _now_hkt_str() -> str:
    return datetime.now(timezone.utc).astimezone(ZoneInfo(DEFAULT_TIMEZONE)).strftime(
        "%Y-%m-%d %H:%M HKT"
    )


def _jinja_env(templates_dir: Path = TEMPLATES_DIR) -> Environment:
    return Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )


def load_json_state(path: Path, default: Any) -> Any:
    if not path.exists():
        return copy.deepcopy(default)
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_json_state(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)


def _snapshot_state(payload: Dict[str, Any]) -> Dict[str, Any]:
    latest = payload["latest"]
    meta = payload["meta"]
    pillars = latest.get("pillars") or {}
    return {
        "as_of_date": str(meta["as_of_date"]),
        "updated_at_hkt": _now_hkt_str(),
        "kmsi_score": latest.get("kmsi_score"),
        "kmsi_index": latest.get("kmsi_index"),
        "kmsi_momentum": latest.get("kmsi_momentum"),
        "regime_label": latest.get("regime_label"),
        "regime_tone": latest.get("regime_tone"),
        "pillars": {pid: pdata.get("score") for pid, pdata in pillars.items()},
    }


# ---------------------------------------------------------------------------
# Event-Driven Trigger Engine (SPEC.md Section 3)
# ---------------------------------------------------------------------------
def detect_kmsi_triggers(
    payload: Dict[str, Any],
    prev_state: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Evaluate all 4 KMSI alert rules: Extreme Breaches, Regime Transition, Momentum Shock, Pillar Divergence/Extreme."""
    latest = payload["latest"]
    score = latest.get("kmsi_score")
    mom = latest.get("kmsi_momentum")
    regime = str(latest.get("regime_label") or "Neutral / Balanced")
    pillars = latest.get("pillars") or {}

    triggers: List[Dict[str, Any]] = []

    # 1. Headline KMSI extreme breach (>= +1.50σ or <= -1.50σ)
    if score is not None:
        s_val = float(score)
        if s_val <= ALERT_EXTREME_LOW:
            sev = "CRITICAL" if s_val <= -2.00 else "WARNING"
            triggers.append(
                {
                    "code": "KMSI_EXTREME_FEAR",
                    "title": f"Extreme Fear / Capitulation Breach (KMSI {s_val:+.2f}σ)",
                    "detail": (
                        f"Headline KMSI dropped to {s_val:+.2f}σ (Index {latest.get('kmsi_index')}), "
                        f"breaching the {ALERT_EXTREME_LOW:+.2f}σ capitulation threshold. "
                        "Historically linked to elevated 3M-6M contrarian KOSPI rebound setups."
                    ),
                    "severity": sev,
                    "direction": "BELOW",
                    "threshold": float(ALERT_EXTREME_LOW),
                }
            )
        elif s_val >= ALERT_EXTREME_HIGH:
            sev = "CRITICAL" if s_val >= 2.00 else "WARNING"
            triggers.append(
                {
                    "code": "KMSI_EXTREME_GREED",
                    "title": f"Extreme Greed / Euphoria Breach (KMSI {s_val:+.2f}σ)",
                    "detail": (
                        f"Headline KMSI surged to {s_val:+.2f}σ (Index {latest.get('kmsi_index')}), "
                        f"exceeding the {ALERT_EXTREME_HIGH:+.2f}σ euphoria threshold. "
                        "Crowded bullish positioning elevates near-term pullback risk."
                    ),
                    "severity": sev,
                    "direction": "ABOVE",
                    "threshold": float(ALERT_EXTREME_HIGH),
                }
            )

    # 2. Regime transition across any of the 5 regime boundaries
    prev_regime = (prev_state or {}).get("regime_label")
    if prev_regime and str(prev_regime) != regime:
        prev_score = (prev_state or {}).get("kmsi_score")
        prev_s_str = f"{float(prev_score):+.2f}σ" if prev_score is not None else "N/A"
        curr_s_str = f"{float(score):+.2f}σ" if score is not None else "N/A"
        sev = "CRITICAL" if "Extreme" in regime else "WARNING"
        triggers.append(
            {
                "code": "KMSI_REGIME_TRANSITION",
                "title": f"Regime Shift: {prev_regime} -> {regime}",
                "detail": (
                    f"KMSI crossed a regime boundary from {prev_regime} ({prev_s_str}) "
                    f"into {regime} ({curr_s_str})."
                ),
                "severity": sev,
                "direction": f"{prev_regime}->{regime}",
                "threshold": 0.0,
            }
        )

    # 3. Sentiment Momentum shock: |kmsi_momentum| >= 1.75σ
    if mom is not None and abs(float(mom)) >= ALERT_MOMENTUM_ABS:
        m_val = float(mom)
        is_pos = m_val > 0
        sev = "CRITICAL" if abs(m_val) >= 2.25 else "WARNING"
        triggers.append(
            {
                "code": "KMSI_MOMENTUM_SHOCK",
                "title": f"Sentiment Momentum {'Surge' if is_pos else 'Washout'} ({m_val:+.2f}σ)",
                "detail": (
                    f"21-day KMSI sentiment velocity reached {m_val:+.2f}σ "
                    f"(threshold ±{ALERT_MOMENTUM_ABS:.2f}σ), flagging a rapid positioning repricing."
                ),
                "severity": sev,
                "direction": "ABOVE" if is_pos else "BELOW",
                "threshold": float(ALERT_MOMENTUM_ABS if is_pos else -ALERT_MOMENTUM_ABS),
            }
        )

    # 4a. Pillar divergence alert: |P1 - P2| >= 2.0σ
    p1_score = (pillars.get("pillar_market_internals") or {}).get("score")
    p2_score = (pillars.get("pillar_retail_macro") or {}).get("score")
    if p1_score is not None and p2_score is not None:
        div = float(p1_score) - float(p2_score)
        if abs(div) >= ALERT_PILLAR_DIV_ABS:
            if div < 0:
                interp = "Retail/Macro optimism diverging sharply above Market Internals"
            else:
                interp = "Market Internals outperforming cautious Retail/Macro positioning"
            triggers.append(
                {
                    "code": "PILLAR_DIVERGENCE",
                    "title": f"Pillar 1 vs Pillar 2 Divergence ({div:+.2f}σ)",
                    "detail": (
                        f"Market Internals ({float(p1_score):+.2f}σ) vs Retail & Macro ({float(p2_score):+.2f}σ) "
                        f"spread reached {abs(div):.2f}σ (threshold {ALERT_PILLAR_DIV_ABS:.2f}σ): {interp}."
                    ),
                    "severity": "WARNING",
                    "direction": "P1_ABOVE_P2" if div > 0 else "P2_ABOVE_P1",
                    "threshold": float(ALERT_PILLAR_DIV_ABS),
                }
            )

    # 4b. Any single Pillar |score| >= 2.0σ
    for pid, pdata in pillars.items():
        ps = pdata.get("score")
        if ps is not None and abs(float(ps)) >= ALERT_PILLAR_EXTREME_ABS:
            ps_val = float(ps)
            is_pos = ps_val > 0
            sev = "CRITICAL" if abs(ps_val) >= 2.50 else "WARNING"
            pname = pdata.get("name") or pid
            triggers.append(
                {
                    "code": f"{pid.upper()}_EXTREME",
                    "title": f"{pname} Extreme ({ps_val:+.2f}σ)",
                    "detail": (
                        f"{pname} hit {ps_val:+.2f}σ "
                        f"({pdata.get('percentile', 'N/A')}th 5Y pct), breaching ±{ALERT_PILLAR_EXTREME_ABS:.2f}σ."
                    ),
                    "severity": sev,
                    "direction": "ABOVE" if is_pos else "BELOW",
                    "threshold": float(ALERT_PILLAR_EXTREME_ABS if is_pos else -ALERT_PILLAR_EXTREME_ABS),
                }
            )

    return triggers


def _compute_fingerprint(email_type: str, as_of_date: str, triggers: List[Dict[str, Any]]) -> str:
    canonical_trigs = sorted(
        [
            {
                "code": str(t.get("code") or ""),
                "direction": str(t.get("direction") or ""),
                "threshold": t.get("threshold"),
            }
            for t in triggers
        ],
        key=lambda x: x["code"],
    )
    raw = json.dumps({"type": email_type, "date": as_of_date, "triggers": canonical_trigs}, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Shared Jinja2 Email Context Builder (Exact Contract with Kiva)
# ---------------------------------------------------------------------------
def build_shared_email_context(
    payload: Dict[str, Any],
    dashboard_url: str = DEFAULT_DASHBOARD_URL,
) -> Dict[str, Any]:
    """Build the exact shared Jinja2 context dictionary expected by email_weekly.html and email_alert.html."""
    meta = payload["meta"]
    latest = payload["latest"]
    pillars_dict = latest.get("pillars") or {}

    pillars_list: List[Dict[str, Any]] = []
    for pid in PILLAR_CONFIG:
        p = pillars_dict.get(pid) or {}
        weight = float(p.get("weight", PILLAR_CONFIG[pid]["weight"]))
        pillars_list.append(
            {
                "id": pid,
                "name": p.get("name", PILLAR_CONFIG[pid]["name"]),
                "weight_pct": int(round(weight * 100)),
                "score": p.get("score"),
                "wow": p.get("wow"),
                "percentile": p.get("percentile"),
                "tone": p.get("tone", "neutral"),
            }
        )

    # Top 6 components by |latest_z|
    valid_comps = [c for c in payload.get("components", []) if c.get("latest_z") is not None]
    valid_comps.sort(key=lambda c: abs(float(c["latest_z"])), reverse=True)
    top_components = [
        {
            "name": c["name"],
            "pillar_label": c["pillar_label"],
            "latest_z": c["latest_z"],
            "wow_delta": c.get("wow_delta"),
            "percentile_5y": c.get("percentile_5y"),
        }
        for c in valid_comps[:6]
    ]

    # News pulse with top_headlines (up to 5)
    raw_news = copy.deepcopy(payload.get("news_pulse") or {})
    raw_headlines = raw_news.get("headlines") or []
    # Prioritize non-neutral scored headlines, then newest
    ranked_hl = sorted(
        raw_headlines,
        key=lambda h: (abs(float(h.get("score") or 0.0)), str(h.get("published") or "")),
        reverse=True,
    )
    raw_news["top_headlines"] = [
        {
            "title": h.get("title", ""),
            "source": h.get("source", ""),
            "lang": h.get("lang", "en"),
            "score": h.get("score", 0.0),
            "tone": h.get("tone", "neutral"),
            "url": h.get("url", ""),
        }
        for h in ranked_hl[:5]
    ]

    # Contrarian context for the current kmsi_score bucket
    score = latest.get("kmsi_score")
    b_idx = classify_bucket_index(float(score)) if score is not None else 2
    reg_study = payload.get("regime_study") or {}
    buckets = reg_study.get("buckets") or []
    assets = reg_study.get("assets") or {}

    def _bucket_row(asset_key: str, horizon: str) -> Dict[str, Any]:
        rows = (assets.get(asset_key) or {}).get(horizon) or []
        if 0 <= b_idx < len(rows):
            return rows[b_idx]
        return {}

    kp_1m = _bucket_row("KOSPI", "1M")
    kp_3m = _bucket_row("KOSPI", "3M")
    kq_3m = _bucket_row("KOSDAQ", "3M")
    sm_3m = _bucket_row("Semis", "3M")

    contrarian_context = {
        "bucket_label": buckets[b_idx] if 0 <= b_idx < len(buckets) else latest.get("regime_label", "Neutral"),
        "kospi_1m_mean": kp_1m.get("mean_ret_pct"),
        "kospi_3m_mean": kp_3m.get("mean_ret_pct"),
        "kospi_3m_hit_rate": kp_3m.get("hit_rate_pct"),
        "kosdaq_3m_mean": kq_3m.get("mean_ret_pct"),
        "semi_3m_mean": sm_3m.get("mean_ret_pct"),
        "sample_count": kp_3m.get("count", 0),
    }

    return {
        "project_title": meta.get("project", PROJECT_TITLE),
        "as_of_date": str(meta["as_of_date"]),
        "generated_at_hkt": meta.get("generated_at_hkt") or _now_hkt_str(),
        "dashboard_url": dashboard_url,
        "kmsi_score": latest.get("kmsi_score"),
        "kmsi_index": latest.get("kmsi_index"),
        "kmsi_percentile_all": latest.get("kmsi_percentile_all"),
        "kmsi_percentile_5y": latest.get("kmsi_percentile_5y"),
        "kmsi_wow_delta": latest.get("kmsi_wow_delta"),
        "kmsi_mom_delta": latest.get("kmsi_mom_delta"),
        "kmsi_momentum": latest.get("kmsi_momentum"),
        "regime_label": latest.get("regime_label"),
        "regime_tone": latest.get("regime_tone"),
        "contrarian_summary": latest.get("contrarian_summary"),
        "pillars": pillars_list,
        "market_snapshot": latest.get("market_snapshot") or {},
        "krx_live_flows": latest.get("krx_live_flows") or {},
        "top_components": top_components,
        "news_pulse": raw_news,
        "contrarian_context": contrarian_context,
    }


def render_weekly_email(
    payload: Dict[str, Any],
    templates_dir: Path = TEMPLATES_DIR,
    dashboard_url: str = DEFAULT_DASHBOARD_URL,
) -> RenderedEmail:
    """Render Monday Weekly Korean Market Sentiment Briefing using Kiva's email_weekly.html."""
    ctx = build_shared_email_context(payload, dashboard_url=dashboard_url)
    as_of = ctx["as_of_date"]
    sc = ctx["kmsi_score"]
    sc_str = f"{float(sc):+.2f}σ" if sc is not None else "N/A"
    idx_str = f"{float(ctx['kmsi_index']):.1f}/100" if ctx["kmsi_index"] is not None else "N/A"
    reg_label = ctx["regime_label"] or "Neutral / Balanced"

    subject = f"[KMSI Weekly] {sc_str} ({idx_str} · {reg_label}) — {as_of}"
    headline = f"Korean Market Sentiment sits at {sc_str} ({reg_label})"

    env = _jinja_env(templates_dir)
    tpl = env.get_template("email_weekly.html")
    html = tpl.render(**ctx)

    fp = _compute_fingerprint("weekly", as_of, [{"code": "WEEKLY", "direction": reg_label, "threshold": sc}])
    return RenderedEmail(
        email_type="weekly",
        as_of_date=as_of,
        subject=subject,
        headline=headline,
        severity="INFO",
        html=html,
        triggers=[],
        fingerprint=fp,
        should_send=True,
    )


def render_alert_email(
    payload: Dict[str, Any],
    prev_state: Optional[Dict[str, Any]] = None,
    force: bool = False,
    templates_dir: Path = TEMPLATES_DIR,
    dashboard_url: str = DEFAULT_DASHBOARD_URL,
) -> RenderedEmail:
    """Render Event-Driven Extreme Sentiment Alert using Kiva's email_alert.html."""
    ctx = build_shared_email_context(payload, dashboard_url=dashboard_url)
    as_of = ctx["as_of_date"]
    triggers = detect_kmsi_triggers(payload, prev_state=prev_state)
    should_send = bool(triggers) or force

    if any(t.get("severity") == "CRITICAL" for t in triggers):
        severity = "CRITICAL"
    elif triggers:
        severity = "WARNING"
    else:
        severity = "INFO"

    if triggers:
        alert_headline = triggers[0]["title"]
    else:
        sc = ctx["kmsi_score"]
        sc_str = f"{float(sc):+.2f}σ" if sc is not None else "N/A"
        alert_headline = f"Routine KMSI Check: {sc_str} ({ctx['regime_label']})"

    subject = f"[KMSI {severity}] {alert_headline} — {as_of}"

    alert_ctx = dict(ctx)
    alert_ctx.update(
        {
            "alert_severity": severity,
            "alert_headline": alert_headline,
            "triggers": [
                {
                    "code": t["code"],
                    "title": t["title"],
                    "detail": t["detail"],
                    "severity": t["severity"],
                }
                for t in triggers
            ],
            "previous_regime": (prev_state or {}).get("regime_label"),
            "previous_kmsi_score": (prev_state or {}).get("kmsi_score"),
        }
    )

    env = _jinja_env(templates_dir)
    tpl = env.get_template("email_alert.html")
    html = tpl.render(**alert_ctx)

    fp = _compute_fingerprint("alert", as_of, triggers)
    return RenderedEmail(
        email_type="alert",
        as_of_date=as_of,
        subject=subject,
        headline=alert_headline,
        severity=severity,
        html=html,
        triggers=triggers,
        fingerprint=fp,
        should_send=should_send,
    )


# ---------------------------------------------------------------------------
# SMTP & Gmail CLI Dispatch + Deduplication State Persistence
# ---------------------------------------------------------------------------
def _send_via_smtp(recipient: str, subject: str, html: str) -> None:
    host = (os.environ.get("SMTP_HOST") or "").strip() or "smtp.gmail.com"
    port_raw = (os.environ.get("SMTP_PORT") or "").strip()
    port = int(port_raw) if port_raw else 465
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = (os.environ.get("SMTP_PASS") or os.environ.get("GMAIL_APP_PASSWORD") or "").strip()
    recipients = [r.strip() for r in str(recipient or "").split(",") if r.strip()]
    if not (user and password and recipients):
        raise RuntimeError("SMTP dispatch requires SMTP_USER, SMTP_PASS (or GMAIL_APP_PASSWORD), and recipient.")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = ", ".join(recipients)
    msg.set_content(
        "This email requires an HTML-capable client. Open the Korean Market Sentiment Monitor (KMSI) dashboard for full details."
    )
    msg.add_alternative(html, subtype="html")

    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as srv:
            srv.login(user, password)
            srv.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=20) as srv:
            srv.starttls(context=ctx)
            srv.login(user, password)
            srv.send_message(msg)


def _send_via_gmail_cli(recipient: str, subject: str, html: str, draft_only: bool = False) -> None:
    gmail_bin = shutil.which("gmail")
    if not gmail_bin:
        raise RuntimeError("`gmail` CLI binary not found on PATH.")
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html)
        html_path = tmp.name
    try:
        cmd = [
            gmail_bin,
            "drafts" if draft_only else "send",
            "create" if draft_only else "",
            "--to",
            recipient,
            "--subject",
            subject,
            "--html-file",
            html_path,
        ]
        cmd = [c for c in cmd if c]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    finally:
        try:
            os.unlink(html_path)
        except OSError:
            pass


def dispatch_email(
    rendered: RenderedEmail,
    payload: Dict[str, Any],
    mode: str = "dry-run",
    recipient: str = DEFAULT_RECIPIENT_EMAIL,
    force: bool = False,
    state_path: Path = SENTIMENT_STATE_PATH,
    history_path: Path = ALERT_HISTORY_PATH,
    preview_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Write HTML preview, enforce SHA-256 deduplication, dispatch if requested, and persist state."""
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode '{mode}'. Choose from {VALID_MODES}.")

    out_preview = preview_path or (WEEKLY_PREVIEW_PATH if rendered.email_type == "weekly" else ALERT_PREVIEW_PATH)
    out_preview.parent.mkdir(parents=True, exist_ok=True)
    out_preview.write_text(rendered.html, encoding="utf-8")

    history: List[Dict[str, Any]] = load_json_state(history_path, [])
    already_sent = any(
        h.get("fingerprint") == rendered.fingerprint and h.get("status") in ("SENT", "DRAFT_CREATED")
        for h in history
    )

    if not rendered.should_send and not force:
        status = "SKIPPED_NO_TRIGGER"
    elif already_sent and not force and mode != "dry-run":
        status = "SKIPPED_DUPLICATE"
    elif mode == "dry-run":
        status = "DRY_RUN_SAVED"
    elif mode == "smtp":
        _send_via_smtp(recipient=recipient, subject=rendered.subject, html=rendered.html)
        status = "SENT"
    elif mode == "send":
        _send_via_gmail_cli(recipient=recipient, subject=rendered.subject, html=rendered.html, draft_only=False)
        status = "SENT"
    elif mode == "draft":
        _send_via_gmail_cli(recipient=recipient, subject=rendered.subject, html=rendered.html, draft_only=True)
        status = "DRAFT_CREATED"
    else:
        status = "PREVIEW_ONLY"

    record = {
        "timestamp_hkt": _now_hkt_str(),
        "as_of_date": rendered.as_of_date,
        "email_type": rendered.email_type,
        "severity": rendered.severity,
        "mode": mode,
        "status": status,
        "subject": rendered.subject,
        "headline": rendered.headline,
        "trigger_count": len(rendered.triggers),
        "trigger_codes": [t.get("code") for t in rendered.triggers],
        "fingerprint": rendered.fingerprint,
        "preview_file": str(out_preview),
    }

    if mode != "dry-run" or not history_path.exists():
        history.insert(0, record)
        save_json_state(history_path, history[:MAX_ALERT_HISTORY_ENTRIES])
        save_json_state(state_path, _snapshot_state(payload))

    return record
