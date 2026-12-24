"""Bundle KMSI dashboard_payload.json into Agito's standalone interactive HTML dashboard."""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from kr_sentiment.config import (
    ALERT_HISTORY_PATH,
    DASHBOARD_DIST_PAYLOAD_PATH,
    DASHBOARD_HTML_PATH,
    DASHBOARD_INDEX_PATH,
    DASHBOARD_PAYLOAD_PATH,
    TEMPLATES_DIR,
)

LOGGER = logging.getLogger(__name__)

TEMPLATE_PATH = TEMPLATES_DIR / "dashboard.html"
PLACEHOLDERS = ("/*__KMSI_PAYLOAD__*/", "__KMSI_PAYLOAD__")


def _sanitize_json_values(obj: Any) -> Any:
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_json_values(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json_values(v) for v in obj]
    return obj


def _load_alert_history(path: Optional[Path]) -> List[Dict[str, Any]]:
    if path is None or not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _serialize_for_inline_script(data: Dict[str, Any]) -> str:
    clean = _sanitize_json_values(data)
    dumped = json.dumps(clean, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return dumped.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_dashboard(
    payload_path: Union[str, Path] = DASHBOARD_PAYLOAD_PATH,
    output_path: Union[str, Path] = DASHBOARD_HTML_PATH,
    alert_history_path: Optional[Union[str, Path]] = ALERT_HISTORY_PATH,
    template_path: Union[str, Path] = TEMPLATE_PATH,
    missing_template_ok: bool = True,
) -> Optional[Path]:
    """Inject dashboard_payload.json into dashboard.html and emit dist HTML + dist/index.html + dist/dashboard_payload.json.

    If `dashboard.html` does not exist yet and `missing_template_ok=True`, logs a clear message
    and returns None without crashing the pipeline.
    """
    payload_file = Path(payload_path)
    out_file = Path(output_path)
    tpl_file = Path(template_path)
    hist_file = Path(alert_history_path) if alert_history_path is not None else None

    if not payload_file.exists():
        raise FileNotFoundError(f"Dashboard payload not found: {payload_file}")

    if not tpl_file.exists():
        msg = f"Dashboard template not yet present at {tpl_file}; skipping HTML bundle."
        if missing_template_ok:
            LOGGER.info(msg)
            return None
        raise FileNotFoundError(msg)

    payload: Dict[str, Any] = json.loads(payload_file.read_text(encoding="utf-8"))
    if hist_file is not None and hist_file.exists():
        payload.setdefault("audit", {})["alert_history"] = _load_alert_history(hist_file)

    template_html = tpl_file.read_text(encoding="utf-8")
    matched_placeholder = next((p for p in PLACEHOLDERS if p in template_html), None)
    if matched_placeholder is None:
        raise ValueError(
            f"Template {tpl_file} missing payload placeholder (expected one of {PLACEHOLDERS})"
        )

    compact_json = _serialize_for_inline_script(payload)
    rendered = template_html.replace(matched_placeholder, compact_json, 1)

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(rendered, encoding="utf-8")

    if out_file.resolve() == DASHBOARD_HTML_PATH.resolve():
        DASHBOARD_INDEX_PATH.write_text(rendered, encoding="utf-8")
    elif out_file.name == "korean_market_sentiment_dashboard.html":
        (out_file.parent / "index.html").write_text(rendered, encoding="utf-8")

    dist_payload_path = (
        DASHBOARD_DIST_PAYLOAD_PATH
        if out_file.resolve() == DASHBOARD_HTML_PATH.resolve()
        else out_file.parent / "dashboard_payload.json"
    )
    sanitized_json = json.dumps(
        _sanitize_json_values(payload),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    dist_payload_path.write_text(sanitized_json, encoding="utf-8")

    LOGGER.info(
        "Built KMSI dashboard HTML at %s (%.1f KB) and payload JSON at %s (%.1f KB)",
        out_file,
        out_file.stat().st_size / 1024.0,
        dist_payload_path,
        dist_payload_path.stat().st_size / 1024.0,
    )
    return out_file.resolve()
