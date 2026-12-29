from __future__ import annotations

from urllib.parse import urlencode

from fastapi import Request
from fastapi.templating import Jinja2Templates

from core import config
from core.customization import DEFAULT_LABELS, DEFAULT_LISTS, build_customization_context
from repositories.connection import db_session
from repositories.settings import get_settings, parse_enabled_modules
from services.alerts import count_active_alerts
from services.formatting import (
    current_month_str,
    format_brl,
    format_brl_compact,
    format_pct,
    month_label,
    month_label_short,
    shift_month,
)

templates = Jinja2Templates(directory=str(config.TEMPLATES_DIR))
templates.env.filters["brl"] = format_brl
templates.env.filters["brl_compact"] = format_brl_compact
templates.env.filters["pct"] = format_pct
templates.env.globals["asset_version"] = config.ASSET_VERSION
templates.env.globals["default_labels"] = DEFAULT_LABELS
templates.env.globals["default_lists"] = DEFAULT_LISTS


def build_shell_context(active_tab: str, month: str | None = None, *, show_month_nav: bool | None = None) -> dict:
    cur_m = current_month_str()
    target_m = month or cur_m
    with db_session() as conn:
        st = get_settings(conn)
    cust = build_customization_context(st)
    eff_show_nav = (active_tab in ("financas", "agenda")) if show_month_nav is None else show_month_nav
    return {
        "active_tab": active_tab,
        "show_month_nav": eff_show_nav,
        "month": target_m,
        "month_label": month_label(target_m),
        "month_label_short": month_label_short(target_m),
        "prev_month": shift_month(target_m, -1),
        "next_month": shift_month(target_m, 1),
        "current_month": cur_m,
        "is_current_month": target_m == cur_m,
        "filter_mode": "all",
        "macro_filter": "",
        "status_filter": "all",
        "search_q": "",
        "history_months": 6,
        "selected_day": 1,
        "settings": st,
        "enabled_modules": parse_enabled_modules(st.get("enabled_modules_json")),
        "alerts_count": count_active_alerts(target_m),
        "db_filename": config.DB_PATH.name,
        "db_in_onedrive": config.is_onedrive_path(),
        **cust,
    }


def parse_history_months(raw: str | int | None) -> int:
    return 12 if str(raw or "").strip() == "12" else 6


def build_push_url(
    month: str,
    filter_mode: str = "all",
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
    h: int = 6,
    day: int | None = None,
) -> str:
    params: dict[str, str] = {"month": month}
    if filter_mode and filter_mode != "all":
        params["filter"] = filter_mode
    if macro_filter:
        params["macro"] = macro_filter
    if status_filter and status_filter != "all":
        params["status"] = status_filter
    if search_q:
        params["q"] = search_q
    if h == 12:
        params["h"] = "12"
    if day is not None and 1 <= int(day) <= 31:
        params["day"] = str(int(day))
    return "/?" + urlencode(params)


def maybe_set_push_url(request: Request, response, ctx: dict) -> None:
    if request.headers.get("hx-request") == "true" and request.headers.get("hx-target") == "workspace":
        h_val = ctx.get("history_months")
        if h_val is None and isinstance(ctx.get("history"), dict):
            h_val = ctx["history"].get("months_count", 6)
        day_param = request.query_params.get("day")
        day_val = ctx.get("selected_day") if day_param is not None else None
        response.headers["HX-Push-Url"] = build_push_url(
            ctx["month"],
            ctx.get("filter_mode", "all"),
            ctx.get("macro_filter", ""),
            ctx.get("status_filter", "all"),
            ctx.get("search_q", ""),
            h=parse_history_months(h_val),
            day=day_val,
        )
