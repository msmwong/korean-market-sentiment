"""Command-line interface (`kr-sentiment`) for the Korean Market Sentiment Monitor (KMSI)."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import List, Optional

from kr_sentiment.alerts import (
    dispatch_email,
    load_json_state,
    render_alert_email,
    render_weekly_email,
)
from kr_sentiment.analytics import build_and_save_payload
from kr_sentiment.config import (
    DASHBOARD_PAYLOAD_PATH,
    DEFAULT_RECIPIENT_EMAIL,
    SENTIMENT_STATE_PATH,
)
from kr_sentiment.dashboard_builder import build_dashboard
from kr_sentiment.data_loader import load_all_kmsi_data
from kr_sentiment.models import compute_kmsi_model

LOGGER = logging.getLogger(__name__)


def _load_payload(path: Path = DASHBOARD_PAYLOAD_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"Payload not found at {path}. Run `kr-sentiment run` first to generate KMSI outputs."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_run(args: argparse.Namespace) -> int:
    ds = load_all_kmsi_data(refresh=args.refresh)
    model = compute_kmsi_model(ds)
    payload = build_and_save_payload(ds, model, run_causality_check=True)

    out_html = build_dashboard(missing_template_ok=True)
    out_html_msg = str(out_html) if out_html is not None else "(skipped: templates/dashboard.html not yet present)"

    meta = payload["meta"]
    latest = payload["latest"]
    audit = payload["audit"]
    mkt = latest["market_snapshot"]
    news = payload["news_pulse"]

    print(f"Korean Market Sentiment Monitor (KMSI) Complete ({meta['as_of_date']})")
    print(
        f"  Headline KMSI  : {latest['kmsi_score']:+.3f}σ | Index {latest['kmsi_index']:.1f}/100 "
        f"({latest['regime_label']})"
    )
    wow_str = f"{latest['kmsi_wow_delta']:+.3f}" if latest["kmsi_wow_delta"] is not None else "N/A"
    mom_str = f"{latest['kmsi_momentum']:+.3f}σ" if latest["kmsi_momentum"] is not None else "N/A"
    p5_str = f"{latest['kmsi_percentile_5y']:.1f}%" if latest["kmsi_percentile_5y"] is not None else "N/A"
    print(f"  WoW Delta      : {wow_str} | Momentum: {mom_str} | 5Y Pct: {p5_str}")
    print("  3-Pillar Breakdown:")
    for pid, pdata in latest["pillars"].items():
        sc = f"{pdata['score']:+.2f}σ" if pdata["score"] is not None else "  N/A"
        w_pct = int(round(pdata["weight"] * 100))
        print(f"    [{w_pct:2d}%] {pdata['name']:32s}: {sc} (5Y pct {pdata['percentile']}%)")
    print(
        f"  Market Snapshot: KOSPI {mkt['kospi_close']} ({mkt['kospi_1d_pct']}% 1D) | "
        f"KOSDAQ {mkt['kosdaq_close']} | USD/KRW {mkt['usdkrw']} | "
        f"KTB 10Y {mkt['ktb_10y']}% / 3Y {mkt['ktb_3y']}%"
    )
    print(
        f"  News Pulse     : {news['headline_count']} headlines "
        f"(KR {news['kr_count']} / EN {news['en_count']}) | "
        f"Score {news['sentiment_score']:+.3f} ({news['sentiment_label']})"
    )
    print(
        f"  Causality Audit: passed={audit['causality_passed']} | "
        f"max_abs_diff={audit['causality_max_diff']:.2e}"
    )
    print(f"  Payload JSON   : {DASHBOARD_PAYLOAD_PATH}")
    print(f"  Dashboard HTML : {out_html_msg}")
    return 0


def cmd_dashboard(_args: argparse.Namespace) -> int:
    out_html = build_dashboard(missing_template_ok=True)
    if out_html is None:
        print("Dashboard build skipped: src/kr_sentiment/templates/dashboard.html is not yet present.")
        return 0
    print(f"Rebuilt interactive dashboard: {out_html} ({out_html.stat().st_size / 1024:.1f} KB)")
    return 0


def cmd_audit(_args: argparse.Namespace) -> int:
    payload = _load_payload()
    meta = payload["meta"]
    audit = payload["audit"]
    bt = payload["backtest"]["metrics"]

    print(f"=== KMSI QUANTITATIVE & CAUSALITY AUDIT (as of {meta['as_of_date']}) ===")
    print(
        f"  History Window : {meta['history_start']} to {meta['as_of_date']} "
        f"({meta['n_trading_days']} KOSPI trading days)"
    )
    print(
        f"  Causality Check: {'PASS' if audit['causality_passed'] else 'FAIL'} "
        f"(max_abs_diff={audit['causality_max_diff']:.3e}, tol=1.000e-12)"
    )
    for chk in audit.get("causality_checks", []):
        print(
            f"    - Trunc T-{chk['offset_days']:2d} ({chk['cutoff_date']}): "
            f"compared={chk['compared_days']}d | max_diff={chk['max_abs_diff']:.3e} | "
            f"{'PASS' if chk['passed'] else 'FAIL'}"
        )

    print("\n  Data Provenance:")
    for src in audit.get("sources", []):
        print(
            f"    - {src['name']:32s}: status={src['status']:11s} | "
            f"series={src['series_count']:2d} | last={src['last_date']} | lag={src['lag_days']}d"
        )

    print("\n  16 Components Status:")
    for c in payload.get("components", []):
        z_str = f"{c['latest_z']:+6.2f}σ" if c["latest_z"] is not None else "   N/A "
        print(
            f"    - {c['id']:28s} [{c['pillar_label']:16s}] z={z_str} "
            f"lag={c['lag_days']:2d}d status={c['status']:10s} last={c['last_date']}"
        )

    print("\n  Tactical KOSPI Overlay Backtest (5 bps one-way, T+1 lag):")
    print(f"    IS/OOS Split Date: {payload['backtest'].get('split_date')}")
    for split_key, label in (("full", "Full Sample"), ("is", "In-Sample (70%)"), ("oos", "Out-of-Sample (30%)")):
        s = bt[split_key]["strategy"]
        b = bt[split_key]["benchmark"]
        if not s:
            continue
        print(
            f"    {label:19s} | Strat CAGR={s['cagr_pct']:+6.2f}% Vol={s['ann_vol_pct']:5.2f}% "
            f"Sharpe={s['sharpe']:+5.2f} MaxDD={s['max_dd_pct']:+6.2f}% | "
            f"KOSPI CAGR={b['cagr_pct']:+6.2f}% Sharpe={b['sharpe']:+5.2f} MaxDD={b['max_dd_pct']:+6.2f}%"
        )
    return 0 if audit.get("causality_passed") else 1


def cmd_weekly(args: argparse.Namespace) -> int:
    payload = _load_payload()
    rendered = render_weekly_email(payload)
    rec = dispatch_email(
        rendered=rendered,
        payload=payload,
        mode=args.mode,
        recipient=args.to or DEFAULT_RECIPIENT_EMAIL,
        force=args.force,
    )
    print(f"[weekly] status={rec['status']} | subject={rec['subject']} | preview={rec['preview_file']}")
    return 0


def cmd_alert(args: argparse.Namespace) -> int:
    payload = _load_payload()
    prev_state = load_json_state(SENTIMENT_STATE_PATH, None)
    rendered = render_alert_email(payload, prev_state=prev_state, force=args.force)
    rec = dispatch_email(
        rendered=rendered,
        payload=payload,
        mode=args.mode,
        recipient=args.to or DEFAULT_RECIPIENT_EMAIL,
        force=args.force,
    )
    print(
        f"[alert] status={rec['status']} | severity={rec['severity']} | triggers={rec['trigger_count']} | "
        f"subject={rec['subject']} | preview={rec['preview_file']}"
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kr-sentiment",
        description="Korean Market Sentiment Monitor (KMSI): Strictly Causal 3-Pillar Sentiment Engine",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable verbose logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Ingest public feeds, compute KMSI model & analytics, and bundle dashboard")
    p_run.add_argument("--refresh", action="store_true", help="Force fresh download from public APIs (ignore cache)")
    p_run.set_defaults(func=cmd_run)

    p_dash = sub.add_parser("dashboard", help="Rebuild standalone interactive HTML dashboard from cached payload")
    p_dash.set_defaults(func=cmd_dashboard)

    p_audit = sub.add_parser("audit", help="Print causality audit, provenance scorecard, and backtest diagnostics")
    p_audit.set_defaults(func=cmd_audit)

    for name, fn, help_txt in (
        ("weekly", cmd_weekly, "Render or dispatch Monday Weekly Korean Market Sentiment Briefing"),
        ("alert", cmd_alert, "Check KMSI extreme/regime/momentum/divergence alerts and render/dispatch"),
    ):
        p = sub.add_parser(name, help=help_txt)
        p.add_argument("--mode", choices=["dry-run", "draft", "send", "smtp"], default="dry-run")
        p.add_argument("--to", default=DEFAULT_RECIPIENT_EMAIL, help="Recipient email address(es), comma-separated")
        p.add_argument("--force", action="store_true", help="Bypass trigger checks and deduplication")
        p.set_defaults(func=fn)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
