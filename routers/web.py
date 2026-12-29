from __future__ import annotations

from urllib.parse import urlencode

from fastapi import Request
from fastapi.templating import Jinja2Templates

from core import config
from services.formatting import format_brl, format_brl_compact, format_pct

templates = Jinja2Templates(directory=str(config.TEMPLATES_DIR))
templates.env.filters["brl"] = format_brl
templates.env.filters["brl_compact"] = format_brl_compact
templates.env.filters["pct"] = format_pct
templates.env.globals["asset_version"] = config.ASSET_VERSION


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
