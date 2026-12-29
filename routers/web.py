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


def build_push_url(
    month: str,
    filter_mode: str = "all",
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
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
    return "/?" + urlencode(params)


def maybe_set_push_url(request: Request, response, ctx: dict) -> None:
    if request.headers.get("hx-request") == "true" and request.headers.get("hx-target") == "workspace":
        response.headers["HX-Push-Url"] = build_push_url(
            ctx["month"],
            ctx.get("filter_mode", "all"),
            ctx.get("macro_filter", ""),
            ctx.get("status_filter", "all"),
            ctx.get("search_q", ""),
        )
