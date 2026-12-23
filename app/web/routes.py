"""Thin server-rendered HTML routes (Jinja2 + HTMX + PWA). Zero business logic."""

from __future__ import annotations

import secrets
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.auth import (
    CSRF_COOKIE_NAME,
    AuthenticatedSession,
    AuthService,
    clear_session_cookie,
    get_client_ip,
    get_field_cipher,
    get_optional_session,
    rotate_csrf_cookie,
    set_session_cookie,
    verify_csrf_token,
)
from app.backup import BackupStatus, get_last_backup_status
from app.ledger import LedgerService, TransactionFilters
from app.platform import (
    AppError,
    Clock,
    Conflict,
    FieldCipher,
    Settings,
    get_clock,
    get_db_session,
    get_settings,
)
from app.recurring import RecurringService, preview_backfill_count

from .formatting import format_inr, format_rupees_plain, parse_inr_to_paise

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["inr"] = format_inr
templates.env.filters["inr_signed"] = lambda v: format_inr(v, show_sign=True)
templates.env.filters["rupees_plain"] = format_rupees_plain

web_router = APIRouter(tags=["web"])

_FLASH_MESSAGES: dict[str, str] = {
    "entry_saved": "Entry recorded.",
    "transfer_saved": "Transfer recorded.",
    "reversed": "Entry reversed. You can now record the corrected entry.",
    "rule_created": "Recurring credit rule saved.",
    "rule_updated": "Recurring credit rule updated (applies to future months).",
    "rule_stopped": "Recurring credit rule stopped.",
    "account_created": "Account created.",
    "account_renamed": "Account renamed.",
    "account_archived": "Account archived.",
    "category_created": "Category created.",
    "category_renamed": "Category renamed.",
    "password_changed": "Password updated. Other sessions have been signed out.",
    "logged_out": "You have been signed out.",
}

_ERROR_MESSAGES: dict[str, str] = {
    "reverse_failed": "Could not reverse that entry. It may already be reversed.",
    "rule_update_failed": "Could not update that recurring rule. Check the amount and day (1-28).",
    "rule_stop_failed": "Could not stop that recurring rule.",
    "account_rename_failed": "Could not rename account. The name may already be in use.",
    "account_archive_failed": "Could not archive that account.",
    "category_rename_failed": "Could not rename category. The name may already be in use.",
}


def _render(
    request: Request,
    template_name: str,
    context: dict[str, Any],
    settings: Settings,
    *,
    status_code: int = 200,
) -> HTMLResponse:
    existing_csrf = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_token = existing_csrf if existing_csrf and len(existing_csrf) >= 32 else secrets.token_urlsafe(32)
    full_ctx = {
        "app_name": settings.app_name,
        "csrf_token": csrf_token,
        "active_path": request.url.path,
        "flash": None,
        "error": None,
        **context,
    }
    response = templates.TemplateResponse(
        request=request,
        name=template_name,
        context=full_ctx,
        status_code=status_code,
    )
    if csrf_token != existing_csrf:
        response.set_cookie(
            key=CSRF_COOKIE_NAME,
            value=csrf_token,
            max_age=settings.session_ttl_seconds,
            httponly=False,
            secure=bool(settings.cookie_secure),
            samesite="lax",
            path="/",
        )
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def _redirect_login() -> RedirectResponse:
    return RedirectResponse(url="/login", status_code=303)


def _backup_badge(status: BackupStatus | None, clock: Clock) -> dict[str, str]:
    if status is None:
        return {"state": "muted", "text": "Backup not set up"}
    if status.status == "failed":
        return {"state": "danger", "text": "Last backup failed"}
    if status.status == "running":
        return {"state": "muted", "text": "Backup running"}
    age = clock.now() - status.started_at
    if age > timedelta(hours=48):
        hours = int(age.total_seconds() // 3600)
        return {"state": "warn", "text": f"Backup stale ({hours}h ago)"}
    hours = int(age.total_seconds() // 3600)
    label = "Backup < 1h ago" if hours < 1 else f"Backup {hours}h ago"
    return {"state": "ok", "text": label}


def _parse_optional_uuid(raw: str | None) -> UUID | None:
    if not raw or not raw.strip():
        return None
    try:
        return UUID(raw.strip())
    except ValueError:
        return None


def _parse_optional_date(raw: str | None) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def _shift_months(d: date, delta: int) -> date:
    total = d.year * 12 + (d.month - 1) + delta
    y, m_zero = divmod(total, 12)
    return date(y, m_zero + 1, 1)


# --- PWA root-scoped files ---
@web_router.get("/manifest.webmanifest", include_in_schema=False)
def manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")


@web_router.get("/sw.js", include_in_schema=False)
def service_worker() -> FileResponse:
    resp = FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# --- Auth pages ---
@web_router.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    msg: str | None = None,
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is not None:
        return RedirectResponse(url="/", status_code=303)
    return _render(
        request,
        "login.html",
        {
            "user": None,
            "flash": _FLASH_MESSAGES.get(msg or ""),
            "error": None,
            "username": "",
        },
        settings,
    )


@web_router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    csrf_token: str = Form(""),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        verify_csrf_token(request, csrf_token)
        auth = AuthService(session, settings)
        authed = auth.authenticate(username, password, get_client_ip(request))
    except AppError as exc:
        return _render(
            request,
            "login.html",
            {"user": None, "flash": None, "error": exc.message, "username": username},
            settings,
            status_code=exc.http_status if exc.http_status in (401, 422, 429) else 400,
        )
    resp = RedirectResponse(url="/", status_code=303)
    set_session_cookie(resp, authed.cookie_token, settings)
    rotate_csrf_cookie(resp, settings)
    return resp


@web_router.post("/logout")
def logout_submit(
    request: Request,
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is not None:
        verify_csrf_token(request, csrf_token)
        AuthService(session, settings).logout(auth_session.user.user_id)
    resp = RedirectResponse(url="/login?msg=logged_out", status_code=303)
    clear_session_cookie(resp, settings)
    return resp


# --- Dashboard ---
@web_router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    msg: str | None = None,
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    uid = auth_session.user.user_id
    cipher = get_field_cipher(auth_session)
    ledger = LedgerService(session, cipher, settings=settings, clock=clock)
    recurring = RecurringService(session, LedgerService(session, None, settings=settings, clock=clock), clock)

    # Lazy catch-up on dashboard load (isolates per-rule failures — FR-24)
    catch_up_report = recurring.catch_up_with_report(uid)

    accounts = ledger.list_accounts(uid, include_archived=False)
    account_balances = [
        {"account": acc, "balance_paise": ledger.get_balance(uid, account_id=acc.id)} for acc in accounts
    ]
    total_balance = ledger.get_balance(uid)

    today = clock.today()
    month_start = today.replace(day=1)
    all_cat_summary = ledger.summarize(uid, month_start, today, group_by="category")
    cat_summary = [r for r in all_cat_summary if r.expense_paise > 0]
    six_months_start = _shift_months(today, -5)
    month_summary = ledger.summarize(uid, six_months_start, today, group_by="month")
    month_spend_total = sum(r.expense_paise for r in cat_summary)
    month_income_total = sum(r.income_paise for r in all_cat_summary)

    backup_badge = _backup_badge(get_last_backup_status(session), clock)

    return _render(
        request,
        "dashboard.html",
        {
            "user": auth_session,
            "flash": _FLASH_MESSAGES.get(msg or ""),
            "posted_recurring_count": len(catch_up_report.posted),
            "failed_recurring_labels": catch_up_report.failed_rule_labels,
            "total_balance": total_balance,
            "account_balances": account_balances,
            "month_label": today.strftime("%B %Y"),
            "month_spend_total": month_spend_total,
            "month_income_total": month_income_total,
            "cat_summary": cat_summary,
            "cat_chart_data": {
                "labels": [r.label for r in cat_summary],
                "values": [r.expense_paise / 100 for r in cat_summary],
            },
            "month_chart_data": {
                "labels": [r.label for r in month_summary],
                "expenses": [r.expense_paise / 100 for r in month_summary],
                "income": [r.income_paise / 100 for r in month_summary],
            },
            "backup_badge": backup_badge,
        },
        settings,
    )


# --- Add entry (expense / credit / transfer) ---
def _add_page_context(
    ledger: LedgerService,
    uid: UUID,
    clock: Clock,
    *,
    form_data: dict[str, str] | None = None,
    error: str | None = None,
    flash: str | None = None,
    new_balance_paise: int | None = None,
) -> dict[str, Any]:
    defaults = {
        "kind": "expense",
        "amount": "",
        "account_id": "",
        "to_account_id": "",
        "category_id": "",
        "occurred_on": clock.today().isoformat(),
        "payee": "",
        "note": "",
        "idempotency_key": str(uuid4()),
    }
    if form_data:
        defaults.update(form_data)
    return {
        "accounts": ledger.list_accounts(uid, include_archived=False),
        "expense_categories": ledger.list_categories(uid, kind="expense"),
        "income_categories": ledger.list_categories(uid, kind="income"),
        "form": defaults,
        "error": error,
        "flash": flash,
        "new_balance_paise": new_balance_paise,
    }


@web_router.get("/add", response_class=HTMLResponse)
def add_page(
    request: Request,
    msg: str | None = None,
    kind: str = "expense",
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    valid_kind = kind if kind in ("expense", "credit", "transfer") else "expense"
    ctx = _add_page_context(
        ledger,
        auth_session.user.user_id,
        clock,
        form_data={"kind": valid_kind},
        flash=_FLASH_MESSAGES.get(msg or ""),
    )
    ctx["user"] = auth_session
    return _render(request, "add.html", ctx, settings)


@web_router.post("/add", response_class=HTMLResponse)
def add_submit(
    request: Request,
    kind: str = Form("expense"),
    amount: str = Form(""),
    account_id: str = Form(""),
    to_account_id: str = Form(""),
    category_id: str = Form(""),
    occurred_on: str = Form(""),
    payee: str = Form(""),
    note: str = Form(""),
    idempotency_key: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    uid = auth_session.user.user_id
    cipher: FieldCipher = get_field_cipher(auth_session)
    ledger = LedgerService(session, cipher, settings=settings, clock=clock)
    idem = idempotency_key.strip() or str(uuid4())
    preserved = {
        "kind": kind if kind in ("expense", "credit", "transfer") else "expense",
        "amount": amount,
        "account_id": account_id,
        "to_account_id": to_account_id,
        "category_id": category_id,
        "occurred_on": occurred_on or clock.today().isoformat(),
        "payee": payee,
        "note": note,
        "idempotency_key": idem,
    }
    try:
        verify_csrf_token(request, csrf_token)
        amount_paise = parse_inr_to_paise(amount, allow_zero=False)
        tx_date = _parse_optional_date(occurred_on)
        if tx_date is None:
            raise ValueError("Enter a valid date.")
        acc_uuid = _parse_optional_uuid(account_id)
        if acc_uuid is None:
            raise ValueError("Select an account.")

        if kind == "transfer":
            to_uuid = _parse_optional_uuid(to_account_id)
            if to_uuid is None:
                raise ValueError("Select a destination account.")
            ledger.record_transfer(uid, acc_uuid, to_uuid, amount_paise, tx_date, idem, note=note or None)
            flash_key = "transfer_saved"
        elif kind == "credit":
            ledger.record_credit(
                uid,
                acc_uuid,
                amount_paise,
                tx_date,
                idem,
                source="manual",
                category_id=_parse_optional_uuid(category_id),
                note=note or None,
                payee=payee or None,
            )
            flash_key = "entry_saved"
        else:
            ledger.record_expense(
                uid,
                acc_uuid,
                amount_paise,
                tx_date,
                idem,
                category_id=_parse_optional_uuid(category_id),
                note=note or None,
                payee=payee or None,
            )
            flash_key = "entry_saved"

        return RedirectResponse(url=f"/?msg={flash_key}", status_code=303)
    except (ValueError, AppError) as exc:
        err_msg = exc.message if isinstance(exc, AppError) else str(exc)
        if isinstance(exc, Conflict):
            preserved["idempotency_key"] = str(uuid4())
        ctx = _add_page_context(ledger, uid, clock, form_data=preserved, error=err_msg)
        ctx["user"] = auth_session
        return _render(request, "add.html", ctx, settings, status_code=422)


# --- Transactions history ---
@web_router.get("/transactions", response_class=HTMLResponse)
def transactions_page(
    request: Request,
    account_id: str | None = None,
    category_id: str | None = None,
    direction: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    cursor: str | None = None,
    msg: str | None = None,
    err: str | None = None,
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    uid = auth_session.user.user_id
    ledger = LedgerService(session, get_field_cipher(auth_session), settings=settings, clock=clock)

    valid_dir = direction if direction in ("in", "out") else None
    filters = TransactionFilters(
        account_id=_parse_optional_uuid(account_id),
        category_id=_parse_optional_uuid(category_id),
        direction=valid_dir,  # type: ignore[arg-type]
        start_date=_parse_optional_date(start_date),
        end_date=_parse_optional_date(end_date),
    )
    page = ledger.list_transactions(uid, filters=filters, cursor=cursor or None, limit=25)
    accounts = ledger.list_accounts(uid, include_archived=True)
    categories = ledger.list_categories(uid)
    account_map = {a.id: a.name for a in accounts}
    category_map = {c.id: c.name for c in categories}

    next_url: str | None = None
    if page.next_cursor:
        params = {
            k: v
            for k, v in {
                "account_id": account_id,
                "category_id": category_id,
                "direction": valid_dir,
                "start_date": start_date,
                "end_date": end_date,
                "cursor": page.next_cursor,
            }.items()
            if v
        }
        next_url = f"/transactions?{urlencode(params)}"

    return _render(
        request,
        "transactions.html",
        {
            "user": auth_session,
            "flash": _FLASH_MESSAGES.get(msg or ""),
            "error": _ERROR_MESSAGES.get(err or ""),
            "items": page.items,
            "next_url": next_url,
            "accounts": accounts,
            "categories": categories,
            "account_map": account_map,
            "category_map": category_map,
            "filters": {
                "account_id": account_id or "",
                "category_id": category_id or "",
                "direction": valid_dir or "",
                "start_date": start_date or "",
                "end_date": end_date or "",
            },
            "rev_keys": {str(tx.id): f"rev:{tx.id}:{uuid4().hex[:8]}" for tx in page.items},
        },
        settings,
    )


@web_router.post("/transactions/{transaction_id}/reverse")
def reverse_transaction_submit(
    transaction_id: UUID,
    request: Request,
    idempotency_key: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, get_field_cipher(auth_session), settings=settings, clock=clock)
    idem = idempotency_key.strip() or f"rev:{transaction_id}:{uuid4().hex}"
    try:
        ledger.reverse(auth_session.user.user_id, transaction_id, idem)
    except AppError:
        return RedirectResponse(url="/transactions?err=reverse_failed", status_code=303)
    return RedirectResponse(url="/transactions?msg=reversed", status_code=303)


# --- Recurring rules ---
@web_router.get("/recurring", response_class=HTMLResponse)
def recurring_page(
    request: Request,
    msg: str | None = None,
    err: str | None = None,
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    uid = auth_session.user.user_id
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    recurring = RecurringService(session, ledger, clock)
    accounts = ledger.list_accounts(uid, include_archived=False)
    all_accounts = {a.id: a.name for a in ledger.list_accounts(uid, include_archived=True)}
    income_categories = ledger.list_categories(uid, kind="income")
    return _render(
        request,
        "recurring.html",
        {
            "user": auth_session,
            "flash": _FLASH_MESSAGES.get(msg or ""),
            "error": _ERROR_MESSAGES.get(err or ""),
            "rules": recurring.list_rules(uid, active_only=False),
            "accounts": accounts,
            "account_map": all_accounts,
            "income_categories": income_categories,
            "form": {
                "label": "",
                "amount": "",
                "account_id": "",
                "category_id": "",
                "day_of_month": "1",
                "start_date": clock.today().replace(day=1).isoformat(),
                "end_date": "",
            },
        },
        settings,
    )


@web_router.get("/recurring/preview", response_class=HTMLResponse)
def recurring_preview(
    request: Request,
    day_of_month: int = 1,
    start_date: str = "",
    end_date: str = "",
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    clock: Clock = Depends(get_clock),
) -> Response:
    if auth_session is None:
        return HTMLResponse("", status_code=401)
    sd = _parse_optional_date(start_date)
    ed = _parse_optional_date(end_date)
    count = 0
    if sd is not None and 1 <= day_of_month <= 28:
        count = preview_backfill_count(day_of_month=day_of_month, start_date=sd, end_date=ed, today=clock.today())
    return templates.TemplateResponse(
        request=request,
        name="partials/backfill_preview.html",
        context={"count": count},
    )


@web_router.post("/recurring", response_class=HTMLResponse)
def recurring_create(
    request: Request,
    label: str = Form(""),
    amount: str = Form(""),
    account_id: str = Form(""),
    category_id: str = Form(""),
    day_of_month: str = Form("1"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    uid = auth_session.user.user_id
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    recurring = RecurringService(session, ledger, clock)
    preserved = {
        "label": label,
        "amount": amount,
        "account_id": account_id,
        "category_id": category_id,
        "day_of_month": day_of_month,
        "start_date": start_date,
        "end_date": end_date,
    }
    try:
        verify_csrf_token(request, csrf_token)
        acc_uuid = _parse_optional_uuid(account_id)
        if acc_uuid is None:
            raise ValueError("Select an account.")
        sd = _parse_optional_date(start_date)
        if sd is None:
            raise ValueError("Enter a valid start date.")
        amount_paise = parse_inr_to_paise(amount, allow_zero=False)
        dom = int(day_of_month)
        recurring.create_rule(
            user_id=uid,
            account_id=acc_uuid,
            label=label,
            amount_paise=amount_paise,
            day_of_month=dom,
            start_date=sd,
            end_date=_parse_optional_date(end_date),
            category_id=_parse_optional_uuid(category_id),
        )
        recurring.catch_up(uid)
        return RedirectResponse(url="/recurring?msg=rule_created", status_code=303)
    except (ValueError, AppError) as exc:
        err_msg = exc.message if isinstance(exc, AppError) else str(exc)
        return _render(
            request,
            "recurring.html",
            {
                "user": auth_session,
                "flash": None,
                "error": err_msg,
                "rules": recurring.list_rules(uid, active_only=False),
                "accounts": ledger.list_accounts(uid, include_archived=False),
                "account_map": {a.id: a.name for a in ledger.list_accounts(uid, include_archived=True)},
                "income_categories": ledger.list_categories(uid, kind="income"),
                "form": preserved,
            },
            settings,
            status_code=422,
        )


@web_router.post("/recurring/{rule_id}/update")
def recurring_update(
    rule_id: UUID,
    request: Request,
    amount: str = Form(""),
    day_of_month: str = Form(""),
    label: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    recurring = RecurringService(session, ledger, clock)
    try:
        recurring.update_rule(
            auth_session.user.user_id,
            rule_id,
            label=label.strip() or None,
            amount_paise=parse_inr_to_paise(amount) if amount.strip() else None,
            day_of_month=int(day_of_month) if day_of_month.strip() else None,
        )
    except (ValueError, AppError):
        return RedirectResponse(url="/recurring?err=rule_update_failed", status_code=303)
    return RedirectResponse(url="/recurring?msg=rule_updated", status_code=303)


@web_router.post("/recurring/{rule_id}/deactivate")
def recurring_deactivate(
    rule_id: UUID,
    request: Request,
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    recurring = RecurringService(session, ledger, clock)
    try:
        recurring.deactivate_rule(auth_session.user.user_id, rule_id)
    except AppError:
        return RedirectResponse(url="/recurring?err=rule_stop_failed", status_code=303)
    return RedirectResponse(url="/recurring?msg=rule_stopped", status_code=303)


# --- Settings ---
def _settings_ctx(
    ledger: LedgerService,
    auth_session: AuthenticatedSession,
    clock: Clock,
    *,
    flash: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    uid = auth_session.user.user_id
    return {
        "user": auth_session,
        "flash": flash,
        "error": error,
        "accounts": ledger.list_accounts(uid, include_archived=True),
        "categories": ledger.list_categories(uid),
        "acc_idem_key": str(uuid4()),
        "today": clock.today().isoformat(),
    }


@web_router.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    msg: str | None = None,
    err: str | None = None,
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    return _render(
        request,
        "settings.html",
        _settings_ctx(
            ledger,
            auth_session,
            clock,
            flash=_FLASH_MESSAGES.get(msg or ""),
            error=_ERROR_MESSAGES.get(err or ""),
        ),
        settings,
    )


@web_router.post("/settings/accounts", response_class=HTMLResponse)
def settings_create_account(
    request: Request,
    name: str = Form(""),
    type: str = Form("bank"),
    opening_balance: str = Form("0"),
    opened_on: str = Form(""),
    idempotency_key: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        verify_csrf_token(request, csrf_token)
        opening_paise = parse_inr_to_paise(opening_balance or "0", allow_zero=True)
        ledger.create_account(
            auth_session.user.user_id,
            name,
            type,  # type: ignore[arg-type]
            idempotency_key.strip() or str(uuid4()),
            opening_balance_paise=opening_paise,
            opened_on=_parse_optional_date(opened_on),
        )
        return RedirectResponse(url="/settings?msg=account_created", status_code=303)
    except (ValueError, AppError) as exc:
        err_msg = exc.message if isinstance(exc, AppError) else str(exc)
        return _render(
            request,
            "settings.html",
            _settings_ctx(ledger, auth_session, clock, error=err_msg),
            settings,
            status_code=422,
        )


@web_router.post("/settings/accounts/{account_id}/rename")
def settings_rename_account(
    account_id: UUID,
    request: Request,
    name: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        ledger.rename_account(auth_session.user.user_id, account_id, name)
    except AppError:
        return RedirectResponse(url="/settings?err=account_rename_failed", status_code=303)
    return RedirectResponse(url="/settings?msg=account_renamed", status_code=303)


@web_router.post("/settings/accounts/{account_id}/archive")
def settings_archive_account(
    account_id: UUID,
    request: Request,
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        ledger.archive_account(auth_session.user.user_id, account_id)
    except AppError:
        return RedirectResponse(url="/settings?err=account_archive_failed", status_code=303)
    return RedirectResponse(url="/settings?msg=account_archived", status_code=303)


@web_router.post("/settings/categories", response_class=HTMLResponse)
def settings_create_category(
    request: Request,
    name: str = Form(""),
    kind: str = Form("expense"),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        verify_csrf_token(request, csrf_token)
        ledger.create_category(auth_session.user.user_id, name, kind)  # type: ignore[arg-type]
        return RedirectResponse(url="/settings?msg=category_created", status_code=303)
    except AppError as exc:
        return _render(
            request,
            "settings.html",
            _settings_ctx(ledger, auth_session, clock, error=exc.message),
            settings,
            status_code=422,
        )


@web_router.post("/settings/categories/{category_id}/rename")
def settings_rename_category(
    category_id: UUID,
    request: Request,
    name: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    if auth_session is None:
        return _redirect_login()
    verify_csrf_token(request, csrf_token)
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        ledger.rename_category(auth_session.user.user_id, category_id, name)
    except AppError:
        return RedirectResponse(url="/settings?err=category_rename_failed", status_code=303)
    return RedirectResponse(url="/settings?msg=category_renamed", status_code=303)


@web_router.post("/settings/password", response_class=HTMLResponse)
def settings_change_password(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    confirm_password: str = Form(""),
    csrf_token: str = Form(""),
    auth_session: AuthenticatedSession | None = Depends(get_optional_session),
    session: Session = Depends(get_db_session),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    if auth_session is None:
        return _redirect_login()
    ledger = LedgerService(session, None, settings=settings, clock=clock)
    try:
        verify_csrf_token(request, csrf_token)
        if new_password != confirm_password:
            raise ValueError("New passwords do not match.")
        updated = AuthService(session, settings).change_password(
            auth_session.user.user_id, current_password, new_password
        )
        resp = RedirectResponse(url="/settings?msg=password_changed", status_code=303)
        set_session_cookie(resp, updated.cookie_token, settings)
        rotate_csrf_cookie(resp, settings)
        return resp
    except (ValueError, AppError) as exc:
        err_msg = exc.message if isinstance(exc, AppError) else str(exc)
        return _render(
            request,
            "settings.html",
            _settings_ctx(ledger, auth_session, clock, error=err_msg),
            settings,
            status_code=422,
        )
