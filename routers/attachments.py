from __future__ import annotations

import html
import logging
import re
import uuid
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from core import config
from repositories.attachments import (
    VALID_ENTITY_TYPES,
    create_attachment,
    delete_attachment,
    fetch_attachment,
    fetch_attachments,
)
from repositories.connection import db_session
from services.undo import make_toast_header

logger = logging.getLogger("nossas_financas.attachments")

router = APIRouter()

MAX_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_DIM = 2000

EXT_TO_MIME: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
ALLOWED_EXTENSIONS: frozenset[str] = frozenset(EXT_TO_MIME.keys())
ALLOWED_MIME_TYPES: frozenset[str] = frozenset(EXT_TO_MIME.values())

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_DATE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _extract_extension(filename: str) -> str:
    base = PureWindowsPath(PurePosixPath(filename).name).name
    return Path(base).suffix.lower()


def _sanitize_original_name(raw_name: str | None, fallback_ext: str) -> str:
    text = str(raw_name or "").replace("\x00", "")
    text = PureWindowsPath(text).name
    text = PurePosixPath(text).name
    text = _CTRL_CHARS_RE.sub(" ", text).strip()
    if not text or text in (".", ".."):
        return f"anexo{fallback_ext}"
    if len(text) > 160:
        stem = Path(text).stem[: max(1, 160 - len(fallback_ext))]
        text = f"{stem}{fallback_ext}"
    return text


def _build_content_disposition(original_name: str, mime_type: str, *, inline: bool) -> str:
    disp = "inline" if (inline and mime_type in ALLOWED_MIME_TYPES) else "attachment"
    safe_utf8 = _CTRL_CHARS_RE.sub("", original_name).replace('"', "").replace(";", "").strip()
    if not safe_utf8:
        safe_utf8 = "anexo"
    ascii_fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", safe_utf8).strip() or "anexo"
    encoded = quote(safe_utf8, safe="")
    return f'{disp}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


def _validate_magic_bytes(data: bytes, ext: str) -> bool:
    if not data:
        return False
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def _maybe_resize_image(data: bytes, ext: str) -> bytes:
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        return data
    try:
        from PIL import Image, ImageOps

        Image.MAX_IMAGE_PIXELS = 40_000_000
        with Image.open(BytesIO(data)) as img:
            if max(img.size) <= MAX_IMAGE_DIM:
                return data
            transposed = ImageOps.exif_transpose(img)
            transposed.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)
            fmt_map = {
                ".png": "PNG",
                ".jpg": "JPEG",
                ".jpeg": "JPEG",
                ".webp": "WEBP",
            }
            fmt = fmt_map[ext]
            kwargs: dict[str, Any] = {}
            if fmt == "JPEG":
                if transposed.mode not in ("RGB", "L"):
                    transposed = transposed.convert("RGB")
                kwargs["quality"] = 85
                kwargs["optimize"] = True
            elif fmt == "WEBP":
                kwargs["quality"] = 85
            elif fmt == "PNG":
                kwargs["optimize"] = True
            buf = BytesIO()
            transposed.save(buf, format=fmt, **kwargs)
            resized = buf.getvalue()
            if resized and len(resized) <= len(data) and _validate_magic_bytes(resized, ext):
                return resized
    except Exception:
        pass
    return data


def _resolve_safe_attachment_path(stored_name: str) -> Path | None:
    if not stored_name or "/" in stored_name or "\\" in stored_name or "\x00" in stored_name:
        return None
    base_dir = Path(config.ATTACHMENTS_DIR).resolve()
    candidate = (base_dir / stored_name).resolve()
    try:
        candidate.relative_to(base_dir)
    except ValueError:
        return None
    if candidate == base_dir:
        return None
    return candidate


def _format_size(size_bytes: int) -> str:
    size = max(0, int(size_bytes))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB".replace(".", ",")
    return f"{size / (1024 * 1024):.2f} MB".replace(".", ",")


def _format_date_br(iso_date: str | None) -> str:
    if not iso_date:
        return ""
    text = str(iso_date).strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return f"{text[8:10]}/{text[5:7]}/{text[0:4]}"
    return text


def _icon_paperclip() -> str:
    return (
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" '
        'style="flex-shrink:0;">'
        '<path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66'
        'l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"></path></svg>'
    )


def _icon_doc() -> str:
    return (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" '
        'style="flex-shrink:0;">'
        '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>'
        '<polyline points="14 2 14 8 20 8"></polyline></svg>'
    )


def _icon_image() -> str:
    return (
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" '
        'style="flex-shrink:0;">'
        '<rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect>'
        '<circle cx="8.5" cy="8.5" r="1.5"></circle>'
        '<polyline points="21 15 16 10 5 21"></polyline></svg>'
    )


def _icon_download() -> str:
    return (
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>'
        '<polyline points="7 10 12 15 17 10"></polyline>'
        '<line x1="12" y1="15" x2="12" y2="3"></line></svg>'
    )


def _icon_trash() -> str:
    return (
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<polyline points="3 6 5 6 21 6"></polyline>'
        '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path>'
        '<path d="M10 11v6"></path><path d="M14 11v6"></path>'
        '<path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path></svg>'
    )


def _icon_upload() -> str:
    return (
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>'
        '<polyline points="17 8 12 3 7 8"></polyline>'
        '<line x1="12" y1="3" x2="12" y2="15"></line></svg>'
    )


def _render_error_box(message: str) -> str:
    safe_msg = html.escape(message, quote=True)
    return (
        '<div class="att-box" role="alert" '
        'style="background:var(--red-tint,#fcebed);border:1px solid var(--red-border,#e6b3b9);'
        'color:var(--red-dark,#921b2b);border-radius:12px;padding:10px 12px;'
        'font-family:var(--font-sans,\'DM Sans\',sans-serif);font-size:0.875rem;">'
        f"{safe_msg}</div>"
    )


def _render_attachments_html(
    entity_type: str,
    entity_id: int,
    items: list[dict[str, Any]],
    *,
    month: str = "",
    error: str = "",
) -> str:
    safe_entity = html.escape(entity_type, quote=True)
    box_id = f"att-box-{safe_entity}-{int(entity_id)}"
    safe_month = html.escape(month, quote=True)

    error_html = ""
    if error:
        safe_err = html.escape(error, quote=True)
        error_html = (
            '<div role="alert" '
            'style="background:var(--red-tint,#fcebed);border:1px solid var(--red-border,#e6b3b9);'
            'color:var(--red-dark,#921b2b);border-radius:8px;padding:8px 10px;'
            'font-size:0.8125rem;margin-bottom:8px;">'
            f"{safe_err}</div>"
        )

    if items:
        rows: list[str] = []
        for item in items:
            att_id = int(item["id"])
            orig = str(item.get("original_name") or "anexo")
            safe_name = html.escape(orig, quote=True)
            mime = str(item.get("mime_type") or "")
            is_pdf = mime == "application/pdf"
            icon_svg = _icon_doc() if is_pdf else _icon_image()
            icon_color = "var(--red,#ae2335)" if is_pdf else "var(--green,#1b664a)"
            size_label = html.escape(_format_size(int(item.get("size_bytes") or 0)), quote=True)
            meta_parts = [size_label]
            item_month = str(item.get("month") or "").strip()
            if item_month:
                meta_parts.append(html.escape(item_month, quote=True))
            warranty = _format_date_br(item.get("warranty_until"))
            if warranty:
                meta_parts.append(f"Garantia até {html.escape(warranty, quote=True)}")
            meta_html = " &middot; ".join(meta_parts)

            rows.append(
                '<li style="display:flex;align-items:center;justify-content:space-between;gap:8px;'
                'padding:6px 8px;background:var(--surface,#fffcfb);'
                'border:1px solid var(--border,#e3c8c5);border-radius:10px;min-width:0;">'
                '<div style="display:flex;align-items:center;gap:8px;min-width:0;flex:1;">'
                f'<span style="color:{icon_color};display:inline-flex;">{icon_svg}</span>'
                '<div style="min-width:0;flex:1;">'
                f'<div style="font-size:0.85rem;font-weight:500;color:var(--ink,#2a191c);'
                'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" '
                f'title="{safe_name}">{safe_name}</div>'
                f'<div class="tabular" style="font-size:0.75rem;color:var(--ink-muted,#63464b);">'
                f"{meta_html}</div></div></div>"
                '<div style="display:inline-flex;align-items:center;gap:4px;flex-shrink:0;">'
                f'<a href="/attachments/{att_id}" '
                f'aria-label="Baixar {safe_name}" title="Baixar" '
                'style="display:inline-flex;align-items:center;justify-content:center;'
                'min-width:44px;min-height:44px;border-radius:8px;'
                'border:1px solid var(--border,#e3c8c5);background:var(--surface-soft,#f8ecea);'
                'color:var(--ink,#2a191c);text-decoration:none;">'
                f"{_icon_download()}</a>"
                f'<button type="button" '
                f'hx-delete="/attachments/{att_id}" '
                'hx-params="none" '
                f'hx-target="#{box_id}" '
                'hx-swap="outerHTML" '
                f'hx-confirm="Remover o anexo {safe_name}?" '
                f'aria-label="Remover {safe_name}" title="Remover" '
                'style="display:inline-flex;align-items:center;justify-content:center;'
                'min-width:44px;min-height:44px;border-radius:8px;cursor:pointer;'
                'border:1px solid var(--red-border,#e6b3b9);background:var(--red-tint,#fcebed);'
                'color:var(--red-dark,#921b2b);">'
                f"{_icon_trash()}</button>"
                "</div></li>"
            )
        list_html = (
            '<ul style="list-style:none;margin:0 0 10px 0;padding:0;'
            'display:flex;flex-direction:column;gap:6px;">'
            + "".join(rows)
            + "</ul>"
        )
    else:
        list_html = (
            '<p style="margin:0 0 10px 0;font-size:0.8125rem;color:var(--ink-muted,#63464b);">'
            "Nenhum comprovante anexado ainda.</p>"
        )

    warranty_field = ""
    if entity_type in ("asset", "repair"):
        warranty_field = (
            '<label style="display:flex;flex-direction:column;gap:2px;font-size:0.75rem;'
            'color:var(--ink-muted,#63464b);min-width:130px;flex:1 1 130px;">'
            'Garantia até'
            '<input type="date" name="warranty_until" '
            'style="min-height:44px;padding:6px 8px;border-radius:8px;'
            'border:1px solid var(--border,#e3c8c5);background:var(--surface,#fffcfb);'
            'color:var(--ink,#2a191c);font-size:0.8125rem;">'
            "</label>"
        )

    return (
        f'<section id="{box_id}" class="att-box" '
        'style="background:var(--surface-soft,#f8ecea);border:1px solid var(--border,#e3c8c5);'
        'border-radius:12px;padding:10px 12px;font-family:var(--font-sans,\'DM Sans\',sans-serif);'
        'max-width:100%;box-sizing:border-box;">'
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;'
        'margin-bottom:8px;">'
        '<span style="display:inline-flex;align-items:center;gap:6px;font-size:0.875rem;'
        'font-weight:600;color:var(--ink,#2a191c);">'
        f'<span style="color:var(--rose,#b5305e);display:inline-flex;">{_icon_paperclip()}</span>'
        f'Anexos e comprovantes <span class="tabular" '
        f'style="font-weight:500;color:var(--ink-muted,#63464b);">({len(items)})</span></span>'
        '<span style="font-size:0.72rem;color:var(--ink-muted,#63464b);">'
        "PDF, PNG, JPG, WEBP (máx. 5 MB)</span>"
        "</div>"
        f"{error_html}"
        f"{list_html}"
        '<form hx-post="/attachments" '
        'hx-encoding="multipart/form-data" '
        f'hx-target="#{box_id}" '
        'hx-swap="outerHTML" '
        'style="display:flex;flex-wrap:wrap;align-items:flex-end;gap:8px;margin:0;">'
        f'<input type="hidden" name="entity_type" value="{safe_entity}">'
        f'<input type="hidden" name="entity_id" value="{int(entity_id)}">'
        f'<input type="hidden" name="month" value="{safe_month}">'
        '<label style="display:flex;flex-direction:column;gap:2px;font-size:0.75rem;'
        'color:var(--ink-muted,#63464b);min-width:0;flex:2 1 180px;">'
        'Arquivo'
        '<input type="file" name="file" required '
        'accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp" '
        'style="min-height:44px;padding:6px;border-radius:8px;'
        'border:1px dashed var(--border-strong,#9e6b68);background:var(--surface,#fffcfb);'
        'color:var(--ink,#2a191c);font-size:0.8rem;max-width:100%;">'
        "</label>"
        f"{warranty_field}"
        '<button type="submit" '
        'style="display:inline-flex;align-items:center;justify-content:center;gap:6px;'
        'min-height:44px;padding:0 14px;border-radius:8px;border:none;cursor:pointer;'
        'background:var(--rose,#b5305e);color:#fffcfb;font-weight:600;font-size:0.85rem;'
        'flex:0 0 auto;">'
        f"{_icon_upload()}<span>Anexar</span></button>"
        "</form>"
        "</section>"
    )


def _validate_target(entity_type: str, entity_id: int) -> tuple[str, int] | None:
    clean = str(entity_type or "").strip()
    if clean not in VALID_ENTITY_TYPES or int(entity_id) <= 0:
        return None
    return clean, int(entity_id)


@router.get("/attachments/list", response_class=HTMLResponse)
def list_attachments_route(
    entity_type: str = Query(...),
    entity_id: int = Query(...),
    month: str = Query(""),
) -> HTMLResponse:
    target = _validate_target(entity_type, entity_id)
    if target is None:
        return HTMLResponse(_render_error_box("Entidade ou ID inválido para anexos."), status_code=422)
    clean_entity, clean_id = target
    clean_month = month.strip() if _MONTH_RE.match(month.strip()) else ""
    with db_session() as conn:
        items = fetch_attachments(conn, clean_entity, clean_id)
    return HTMLResponse(
        _render_attachments_html(clean_entity, clean_id, items, month=clean_month)
    )


@router.post("/attachments", response_class=HTMLResponse)
async def upload_attachment_route(
    file: UploadFile = File(...),
    entity_type: str = Form(...),
    entity_id: int = Form(...),
    month: str = Form(""),
    warranty_until: str = Form(""),
) -> HTMLResponse:
    target = _validate_target(entity_type, entity_id)
    if target is None:
        return HTMLResponse(_render_error_box("Entidade ou ID inválido para anexos."), status_code=422)
    clean_entity, clean_id = target

    clean_month = month.strip()
    if clean_month and not _MONTH_RE.match(clean_month):
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity, clean_id, items, error="Mês inválido (use AAAA-MM)."
            ),
            status_code=422,
        )

    clean_warranty = warranty_until.strip()
    if clean_warranty and not _DATE_RE.match(clean_warranty):
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="Data de garantia inválida (use AAAA-MM-DD).",
            ),
            status_code=422,
        )

    raw_filename = str(file.filename or "")
    ext = _extract_extension(raw_filename)
    if ext not in ALLOWED_EXTENSIONS:
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="Formato não permitido. Envie apenas PDF, PNG, JPG, JPEG ou WEBP.",
            ),
            status_code=422,
        )

    data = await file.read(MAX_BYTES + 1)
    await file.close()

    if not data:
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="O arquivo enviado está vazio.",
            ),
            status_code=422,
        )

    if len(data) > MAX_BYTES:
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="Arquivo maior que o limite de 5 MB.",
            ),
            status_code=422,
        )

    if not _validate_magic_bytes(data, ext):
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="Conteúdo do arquivo não corresponde ao formato informado.",
            ),
            status_code=422,
        )

    data = _maybe_resize_image(data, ext)
    if len(data) > MAX_BYTES:
        with db_session() as conn:
            items = fetch_attachments(conn, clean_entity, clean_id)
        return HTMLResponse(
            _render_attachments_html(
                clean_entity,
                clean_id,
                items,
                month=clean_month,
                error="Arquivo maior que o limite de 5 MB.",
            ),
            status_code=422,
        )

    mime_type = EXT_TO_MIME[ext]
    original_name = _sanitize_original_name(raw_filename, ext)
    stored_name = f"{uuid.uuid4().hex}{ext}"

    attach_dir = Path(config.ATTACHMENTS_DIR).resolve()
    attach_dir.mkdir(parents=True, exist_ok=True)
    dest = _resolve_safe_attachment_path(stored_name)
    if dest is None:
        raise HTTPException(status_code=500, detail="Falha ao resolver caminho de armazenamento.")

    dest.write_bytes(data)
    try:
        create_attachment(
            entity_type=clean_entity,
            entity_id=clean_id,
            month=clean_month or None,
            original_name=original_name,
            stored_name=stored_name,
            mime_type=mime_type,
            size_bytes=len(data),
            warranty_until=clean_warranty or None,
        )
    except Exception:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    with db_session() as conn:
        items = fetch_attachments(conn, clean_entity, clean_id)
    resp = HTMLResponse(
        _render_attachments_html(clean_entity, clean_id, items, month=clean_month)
    )
    resp.headers["HX-Trigger"] = make_toast_header("Comprovante anexado.", level="ok")
    return resp


@router.get("/attachments/{att_id}")
def download_attachment_route(
    att_id: int,
    inline: int = Query(0),
) -> FileResponse:
    row = fetch_attachment(att_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")

    stored_name = str(row.get("stored_name") or "")
    safe_path = _resolve_safe_attachment_path(stored_name)
    if safe_path is None:
        raise HTTPException(status_code=403, detail="Caminho de anexo inválido.")
    if not safe_path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo de anexo não encontrado em disco.")

    db_mime = str(row.get("mime_type") or "")
    safe_mime = db_mime if db_mime in ALLOWED_MIME_TYPES else "application/octet-stream"
    orig_name = str(row.get("original_name") or "anexo")
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Content-Disposition": _build_content_disposition(
            orig_name,
            safe_mime,
            inline=(inline == 1),
        ),
    }
    return FileResponse(path=safe_path, media_type=safe_mime, headers=headers)


@router.delete("/attachments/{att_id}", response_class=HTMLResponse)
def delete_attachment_route(att_id: int) -> HTMLResponse:
    deleted = delete_attachment(att_id)
    if deleted is None:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")

    stored_name = str(deleted.get("stored_name") or "")
    safe_path = _resolve_safe_attachment_path(stored_name)
    if safe_path is not None and safe_path.is_file():
        try:
            safe_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Não foi possível remover anexo do disco: %s (%s)", safe_path, exc)

    entity_type = str(deleted["entity_type"])
    entity_id = int(deleted["entity_id"])
    with db_session() as conn:
        items = fetch_attachments(conn, entity_type, entity_id)
    resp = HTMLResponse(_render_attachments_html(entity_type, entity_id, items))
    resp.headers["HX-Trigger"] = make_toast_header("Anexo removido.", level="ok")
    return resp
