"""
Sara Express LLC - Driver Settlement Software
Main FastAPI Application.
Production-ready settlement management system replacing Excel workflows.
Complete with Role-Based Access Control (Admin vs Staff), session auth,
CSRF & double-submit protection, input validation, and audit logging.
"""

import io
import os
import calendar
import re
from datetime import datetime, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import FastAPI, Request, Form, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from database import init_db, get_db, quantize_money, verify_password, hash_password
from calculations import (
    calculate_settlement_totals,
    calculate_load_earnings,
    to_decimal,
    format_currency,
    format_miles,
    CATEGORIES
)
import csv
import socket
from calculations_1099 import calculate_1099_summaries
from pdf_generator import generate_settlement_pdf, generate_yearly_report_pdf, generate_1099_draft_pdf, generate_1099_single_week_pdf
from email_sender import send_pdf_email, EmailNotConfigured, EmailSendError
from urllib.parse import quote
from auth import create_session_token, verify_session_token, generate_csrf_token, verify_csrf_token

app = FastAPI(title="Sara Express LLC Settlement Software")

import sys

if getattr(sys, 'frozen', False):
    BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)

def format_num(val):
    if val is None or val == "":
        return "0.00"
    try:
        f = float(val)
        return f"{f:,.2f}"
    except Exception:
        return str(val)

def format_neg(val):
    if val is None or val == "":
        return "-0.00"
    try:
        f = abs(float(val))
        return f"-{f:,.2f}"
    except Exception:
        return f"-{val}"

def format_us_date(d):
    if not d or str(d).upper() in ("NONE", "N/A", ""):
        return "N/A"
    try:
        dt = datetime.strptime(str(d)[:10], "%Y-%m-%d")
        return dt.strftime("%m/%d/%Y")
    except Exception:
        return str(d)

templates.env.filters["num"] = format_num
templates.env.filters["neg"] = format_neg
templates.env.filters["us_date"] = format_us_date

# Initialize database on startup
@app.on_event("startup")
def on_startup():
    init_db()

# Safe Global Exception Handler preventing raw stack trace disclosure
@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    import logging
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from fastapi.exceptions import RequestValidationError

    if isinstance(exc, (HTTPException, StarletteHTTPException)):
        if exc.status_code in (301, 302, 303, 307, 308) and "Location" in getattr(exc, "headers", {}):
            return RedirectResponse(url=exc.headers["Location"], status_code=exc.status_code)
        return HTMLResponse(
            status_code=exc.status_code,
            content=f"<!DOCTYPE html><html><body style='font-family:sans-serif;padding:2rem;text-align:center;'><h2>Error {exc.status_code}</h2><p>{exc.detail}</p><p><a href='/'>Return to Dashboard</a></p></body></html>"
        )
    if isinstance(exc, RequestValidationError):
        err_msg = "; ".join([f"{e.get('loc', [''])[ -1]}: {e.get('msg', '')}" for e in exc.errors()])
        return HTMLResponse(
            status_code=422,
            content=f"<!DOCTYPE html><html><body style='font-family:sans-serif;padding:2rem;text-align:center;'><h2>Invalid Input</h2><p>{err_msg}</p><p><a href='javascript:history.back()'>Go Back</a></p></body></html>"
        )
    logging.getLogger("uvicorn.error").error(f"Internal error on {request.url.path}: {exc}", exc_info=True)
    return HTMLResponse(
        status_code=500,
        content=f"<!DOCTYPE html><html><body style='font-family:sans-serif;padding:2rem;text-align:center;'><h2>An unexpected error occurred</h2><p>{str(exc)}</p><p><a href='/'>Return to Dashboard</a></p></body></html>"
    )

# -------------------------------------------------------------
# Security & Permissions Dependencies
# -------------------------------------------------------------

def get_current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get("session_token")
    if not token:
        return None
    return verify_session_token(token)

def require_auth(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        # Browser page requests get redirected to the login page seamlessly
        accept = request.headers.get("accept", "")
        if "text/html" in accept:
            raise HTTPException(
                status_code=303,
                headers={"Location": f"/login?next={request.url.path}"}
            )
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    return user

def require_admin(request: Request) -> dict:
    user = require_auth(request)
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Forbidden: Administrator permissions required.")
    return user

def log_audit(conn, settlement_id: Optional[int], action: str, details: str):
    conn.execute(
        "INSERT INTO audit_logs (settlement_id, action, details) VALUES (?, ?, ?)",
        (settlement_id, action, details)
    )

def validate_date_str(val: str) -> str:
    try:
        datetime.strptime(val.strip(), "%Y-%m-%d")
        return val.strip()
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail=f"Invalid date format: '{val}'. Expected YYYY-MM-DD.")

def validate_positive_number(val: float, name: str) -> Decimal:
    if val is None or val < 0:
        raise HTTPException(status_code=400, detail=f"{name} must be a non-negative number.")
    return to_decimal(val)

def validate_percentage(val: float) -> Decimal:
    if val is None or val < 0 or val > 100:
        raise HTTPException(status_code=400, detail="Percentage must be between 0.00 and 100.00.")
    return Decimal(str(val))

def validate_text_length(val: Optional[str], name: str, max_len: int = 500) -> Optional[str]:
    if val is None:
        return None
    s = val.strip()
    if len(s) > max_len:
        raise HTTPException(status_code=400, detail=f"{name} exceeds maximum allowed length of {max_len} characters.")
    return s

def sync_settlement_financials(conn, settlement_id: int):
    """
    Authoritative server-side calculations.
    """
    cur = conn.cursor()
    cur.execute("""
        SELECT s.*, 
               d.operator_type AS driver_op_type,
               d.operator_percentage AS driver_op_pct
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle_row = cur.fetchone()
    if not settle_row:
        return
    
    s_op_type = (settle_row["operator_type"] or "").strip()
    s_op_pct = float(settle_row["operator_percentage"] or 0.0)
    d_op_type = (settle_row["driver_op_type"] or "").strip()
    d_op_pct = float(settle_row["driver_op_pct"] or 0.0)

    # Resolution logic:
    # 1. If settlement specifically specifies 'Percentage Operator'
    if s_op_type == "Percentage Operator":
        op_type = "Percentage Operator"
        op_pct = s_op_pct if s_op_pct > 0 else (d_op_pct if d_op_pct > 0 else 0.0)
    # 2. If driver is 'Percentage Operator' and settlement was defaulted to Owner Operator or has 0% rate
    elif d_op_type == "Percentage Operator":
        op_type = "Percentage Operator"
        op_pct = s_op_pct if s_op_pct > 0 else (d_op_pct if d_op_pct > 0 else 0.0)
    else:
        op_type = s_op_type or d_op_type or "Owner Operator"
        op_pct = s_op_pct if s_op_pct > 0 else 0.0

    cur.execute("SELECT * FROM settlement_loads WHERE settlement_id = ?", (settlement_id,))
    load_rows = [dict(r) for r in cur.fetchall()]
    
    cur.execute("SELECT * FROM settlement_deductions WHERE settlement_id = ?", (settlement_id,))
    ded_rows = [dict(r) for r in cur.fetchall()]

    calcs = calculate_settlement_totals(load_rows, ded_rows, op_type, op_pct)

    for cl in calcs["calculated_loads"]:
        cur.execute(
            "UPDATE settlement_loads SET driver_percentage = ?, driver_earnings = ? WHERE id = ?",
            (cl["driver_percentage"], cl["driver_earnings"], cl["id"])
        )

    # Persist recalculated amounts and base amounts for deductions
    for cd in calcs["calculated_deductions"]:
        cur.execute(
            "UPDATE settlement_deductions SET base_amount = ?, amount = ? WHERE id = ?",
            (cd["base_amount"], cd["amount"], cd["id"])
        )

    cur.execute("""
        UPDATE settlements
        SET total_loads = ?,
            total_miles = ?,
            gross_freight = ?,
            gross_driver_earnings = ?,
            total_deductions = ?,
            net_settlement = ?,
            operator_type = ?,
            operator_percentage = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        calcs["total_loads"],
        calcs["total_miles"],
        calcs["gross_freight"],
        calcs["gross_driver_earnings"],
        calcs["total_deductions"],
        calcs["net_settlement"],
        calcs["operator_type"],
        calcs["operator_percentage"],
        settlement_id
    ))
    conn.commit()

def compute_driver_ytd(conn, driver_id: int, up_to_date_str: str, year: int, current_settlement_id: int = None):
    """
    Isolated YTD Calculation: ONLY considers settlements belonging to this driver_id.
    Accumulates all weekly income (net_settlement) for the driver for one year.
    """
    cur = conn.cursor()
    if current_settlement_id:
        cur.execute("""
            SELECT total_loads, total_miles, gross_freight, gross_driver_earnings, total_deductions, net_settlement
            FROM settlements
            WHERE driver_id = ?
              AND SUBSTR(settlement_date, 1, 4) = ?
              AND status != 'Void'
              AND (settlement_date <= ? OR id = ?)
        """, (driver_id, str(year), up_to_date_str, current_settlement_id))
    else:
        cur.execute("""
            SELECT total_loads, total_miles, gross_freight, gross_driver_earnings, total_deductions, net_settlement
            FROM settlements
            WHERE driver_id = ?
              AND SUBSTR(settlement_date, 1, 4) = ?
              AND status != 'Void'
              AND settlement_date <= ?
        """, (driver_id, str(year), up_to_date_str))
    rows = cur.fetchall()

    total_loads = sum(r["total_loads"] for r in rows)
    total_miles = sum(r["total_miles"] for r in rows)
    gross_freight = sum(to_decimal(r["gross_freight"]) for r in rows)
    gross_earnings = sum(to_decimal(r["gross_driver_earnings"]) for r in rows)
    deductions = sum(to_decimal(r["total_deductions"]) for r in rows)
    net = sum(to_decimal(r["net_settlement"]) for r in rows)

    next_year = year + 1
    ytd_label = f"Grand Total ({year}–{next_year})"

    return {
        "total_loads": total_loads,
        "total_miles": total_miles,
        "gross_freight": str(gross_freight),
        "gross_driver_earnings": str(gross_earnings),
        "total_deductions": str(deductions),
        "net_settlement": str(net),
        "ytd_year": year,
        "ytd_label": ytd_label,
    }

def get_yearly_report_data(conn, driver_id: int, year: int):
    """
    Builds the January-December report strictly isolated to driver_id.
    """
    cur = conn.cursor()
    cur.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver = cur.fetchone()
    if not driver:
        return None

    months_data = []
    annual_settlements_count = 0
    annual_loads = 0
    annual_miles = 0
    annual_gross_freight = Decimal("0.00")
    annual_driver_earnings = Decimal("0.00")
    annual_deductions_total = Decimal("0.00")
    annual_net_settlement = Decimal("0.00")

    annual_cat_deductions = {cat: Decimal("0.00") for cat in CATEGORIES}

    for m in range(1, 13):
        m_str = f"{year}-{m:02d}"
        month_name = calendar.month_name[m]

        cur.execute("""
            SELECT id, total_loads, total_miles, gross_freight, gross_driver_earnings, total_deductions, net_settlement
            FROM settlements
            WHERE driver_id = ?
              AND SUBSTR(settlement_date, 1, 7) = ?
              AND status IN ('Finalized', 'Paid')
        """, (driver_id, m_str))
        s_rows = cur.fetchall()

        settle_ids = [r["id"] for r in s_rows]
        m_settle_count = len(s_rows)
        m_loads = sum(r["total_loads"] for r in s_rows)
        m_miles = sum(r["total_miles"] for r in s_rows)
        m_freight = sum(to_decimal(r["gross_freight"]) for r in s_rows)
        m_earnings = sum(to_decimal(r["gross_driver_earnings"]) for r in s_rows)
        m_deductions = sum(to_decimal(r["total_deductions"]) for r in s_rows)
        m_net = sum(to_decimal(r["net_settlement"]) for r in s_rows)

        m_cats = {cat: Decimal("0.00") for cat in CATEGORIES}
        if settle_ids:
            placeholders = ",".join("?" for _ in settle_ids)
            cur.execute(f"""
                SELECT category, amount FROM settlement_deductions
                WHERE settlement_id IN ({placeholders})
            """, settle_ids)
            for d in cur.fetchall():
                c = d["category"]
                amt = to_decimal(d["amount"])
                if c in m_cats:
                    m_cats[c] += amt
                else:
                    m_cats["Other Deductions"] += amt
                if c in annual_cat_deductions:
                    annual_cat_deductions[c] += amt
                else:
                    annual_cat_deductions["Other Deductions"] += amt

        months_data.append({
            "month_num": m,
            "month_name": month_name,
            "settlements_count": m_settle_count,
            "loads": m_loads,
            "miles": m_miles,
            "gross_freight": str(m_freight),
            "driver_earnings": str(m_earnings),
            "deductions": str(m_deductions),
            "net_settlement": str(m_net),
            "deductions_by_cat": {k: str(v) for k, v in m_cats.items()}
        })

        annual_settlements_count += m_settle_count
        annual_loads += m_loads
        annual_miles += m_miles
        annual_gross_freight += m_freight
        annual_driver_earnings += m_earnings
        annual_deductions_total += m_deductions
        annual_net_settlement += m_net

    return {
        "driver_id": driver["id"],
        "driver_name": driver["full_name"],
        "driver_code": driver["driver_code"] or f"DRV-{driver['id']}",
        "tractor_number": driver["tractor_number"] or "",
        "year": year,
        "months": months_data,
        "annual_deductions": {k: str(v) for k, v in annual_cat_deductions.items()},
        "annual_totals": {
            "settlements_count": annual_settlements_count,
            "loads": annual_loads,
            "miles": annual_miles,
            "gross_freight": str(annual_gross_freight),
            "driver_earnings": str(annual_driver_earnings),
            "deductions": str(annual_deductions_total),
            "net_settlement": str(annual_net_settlement)
        }
    }


# ==========================================
# 0. AUTHENTICATION & SESSION MANAGEMENT
# ==========================================

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if get_current_user(request):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})

@app.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next: Optional[str] = Query(None)
):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM users WHERE username = ? AND is_active = 1", (username.strip(),))
    user = cur.fetchone()
    conn.close()

    if not user or not verify_password(password, user["password_hash"]):
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={"error": "Invalid username or password."},
            status_code=401
        )

    target_url = next if (next and next.startswith("/") and not next.startswith("//")) else "/"
    token = create_session_token(user["id"], user["username"], user["role"])
    resp = RedirectResponse(url=target_url, status_code=303)
    resp.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=86400
    )
    return resp

@app.get("/logout")
def logout():
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie("session_token")
    return resp


# ==========================================
# 1. MAIN NAVIGATION & DASHBOARD
# ==========================================

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT COUNT(*) FROM drivers WHERE is_active = 1")
    active_drivers_count = cur.fetchone()[0]

    today = date.today()
    start_week = (today - timedelta(days=today.weekday())).isoformat()
    end_week = (today + timedelta(days=6 - today.weekday())).isoformat()

    cur.execute("SELECT COUNT(*) FROM settlements WHERE settlement_date >= ? AND settlement_date <= ?", (start_week, end_week))
    settlements_this_week_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM settlements WHERE status = 'Draft'")
    draft_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM settlements WHERE status = 'Finalized'")
    finalized_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM settlements WHERE status = 'Paid'")
    paid_count = cur.fetchone()[0]

    cur.execute("""
        SELECT net_settlement FROM settlements
        WHERE settlement_date >= ? AND settlement_date <= ?
          AND status IN ('Finalized', 'Paid')
    """, (start_week, end_week))
    week_pays = [to_decimal(r["net_settlement"]) for r in cur.fetchall()]
    total_driver_pay_this_week = float(sum(week_pays))

    cur.execute("""
        SELECT s.*, d.full_name as driver_name
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        ORDER BY s.id DESC LIMIT 10
    """)
    recent = [dict(r) for r in cur.fetchall()]
    conn.close()

    return templates.TemplateResponse(request=request, name="dashboard.html", context={
        "request": request,
        "active_tab": "dashboard",
        "current_user": user,
        "active_drivers_count": active_drivers_count,
        "settlements_this_week_count": settlements_this_week_count,
        "draft_count": draft_count,
        "finalized_count": finalized_count,
        "paid_count": paid_count,
        "total_driver_pay_this_week": total_driver_pay_this_week,
        "recent_settlements": recent
    })


# ==========================================
# 2. DRIVER MANAGEMENT
# ==========================================

@app.get("/drivers", response_class=HTMLResponse)
def list_drivers(request: Request, q: Optional[str] = None, status: Optional[str] = None, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()

    query_str = "SELECT * FROM drivers WHERE 1=1"
    params = []

    if q:
        query_str += " AND (full_name LIKE ? OR driver_code LIKE ? OR phone LIKE ? OR tractor_number LIKE ?)"
        term = f"%{q.strip()}%"
        params.extend([term, term, term, term])

    if status == "active":
        query_str += " AND is_active = 1"
    elif status == "inactive":
        query_str += " AND is_active = 0"

    query_str += " ORDER BY full_name ASC"
    cur.execute(query_str, params)
    drivers = [dict(r) for r in cur.fetchall()]
    conn.close()

    return templates.TemplateResponse(request=request, name="drivers_list.html", context={
        "request": request,
        "active_tab": "drivers",
        "current_user": user,
        "drivers": drivers,
        "query": q or "",
        "status_filter": status or ""
    })

@app.get("/drivers/new", response_class=HTMLResponse)
def new_driver_form(request: Request, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM drivers")
    next_id = cur.fetchone()[0] + 1
    conn.close()

    return templates.TemplateResponse(request=request, name="driver_form.html", context={
        "request": request,
        "active_tab": "drivers",
        "current_user": user,
        "driver": None,
        "default_driver_code": f"DRV-{next_id:03d}",
        "today_str": date.today().isoformat()
    })

@app.post("/drivers/new")
def create_driver(
    driver_code: str = Form(...),
    full_name: str = Form(...),
    address: Optional[str] = Form(None),
    city: Optional[str] = Form(None),
    state: Optional[str] = Form("CO"),
    zip_code: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    email: Optional[str] = Form(None),
    tractor_number: Optional[str] = Form(None),
    default_percentage: float = Form(88.0),
    payment_method: str = Form("ACH"),
    payment_frequency: str = Form("Weekly"),
    recurring_payment_amount: float = Form(0.00),
    recurring_eld_frequency: str = Form("None"),
    recurring_eld_amount: float = Form(0.00),
    recurring_ifta_frequency: str = Form("None"),
    recurring_ifta_amount: float = Form(0.00),
    recurring_insurance_frequency: str = Form("None"),
    recurring_insurance_amount: float = Form(0.00),
    start_date: Optional[str] = Form(None),
    operator_type: str = Form("Owner Operator"),
    operator_percentage: float = Form(0.0),
    user: dict = Depends(require_auth)
):
    code_clean = validate_text_length(driver_code, "Driver Code", 50)
    name_clean = validate_text_length(full_name, "Driver Name", 100)
    pct_clean = validate_percentage(default_percentage)
    if start_date:
        start_date = validate_date_str(start_date)

    pay_freq = payment_frequency if payment_frequency in ("Weekly", "Bi-Weekly", "Monthly") else "Weekly"
    pay_amt = max(0.0, float(recurring_payment_amount or 0.0))
    eld_freq = recurring_eld_frequency if recurring_eld_frequency in ("None", "Weekly", "Monthly") else "None"
    eld_amt = max(0.0, float(recurring_eld_amount or 0.0))
    ifta_freq = recurring_ifta_frequency if recurring_ifta_frequency in ("None", "Weekly", "Monthly") else "None"
    ifta_amt = max(0.0, float(recurring_ifta_amount or 0.0))
    ins_freq = recurring_insurance_frequency if recurring_insurance_frequency in ("None", "Weekly", "Monthly") else "None"
    ins_amt = max(0.0, float(recurring_insurance_amount or 0.0))

    op_type_clean = "Percentage Operator" if (operator_type or "").strip() == "Percentage Operator" else "Owner Operator"
    try:
        op_pct_clean = float(operator_percentage) if operator_percentage else 0.0
        if op_pct_clean < 0:
            op_pct_clean = 0.0
        elif op_pct_clean > 100:
            op_pct_clean = 100.0
    except (ValueError, TypeError):
        op_pct_clean = 0.0

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO drivers (
            driver_code, full_name, address, city, state, zip_code, phone, email,
            tractor_number, default_percentage, payment_method,
            payment_frequency, recurring_payment_amount,
            recurring_eld_frequency, recurring_eld_amount,
            recurring_ifta_frequency, recurring_ifta_amount,
            recurring_insurance_frequency, recurring_insurance_amount,
            operator_type, operator_percentage,
            start_date, is_active
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
    """, (
        code_clean,
        name_clean,
        validate_text_length(address, "Address", 200),
        validate_text_length(city, "City", 100),
        validate_text_length(state, "State", 50),
        validate_text_length(zip_code, "ZIP Code", 20),
        validate_text_length(phone, "Phone", 50),
        validate_text_length(email, "Email", 100),
        validate_text_length(tractor_number, "Tractor Number", 50),
        float(pct_clean),
        payment_method,
        pay_freq,
        pay_amt,
        eld_freq,
        eld_amt,
        ifta_freq,
        ifta_amt,
        ins_freq,
        ins_amt,
        op_type_clean,
        op_pct_clean,
        start_date
    ))
    driver_id = cur.lastrowid
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drivers/{driver_id}", status_code=303)

@app.get("/drivers/{driver_id}", response_class=HTMLResponse)
def view_driver(request: Request, driver_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver = cur.fetchone()
    if not driver:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")

    cur.execute("""
        SELECT * FROM settlements
        WHERE driver_id = ?
        ORDER BY settlement_date DESC, id DESC
    """, (driver_id,))
    settlements = [dict(r) for r in cur.fetchall()]
    conn.close()

    # Driver settlement history statistics
    lifetime_earnings = Decimal("0.00")
    paid_count = 0
    draft_count = 0
    finalized_count = 0
    last_settle_date = None
    last_settle_num = None

    for s in settlements:
        st = s.get("status")
        net_val = to_decimal(s.get("net_settlement"))
        if st == "Paid":
            paid_count += 1
            lifetime_earnings += net_val
        elif st == "Finalized":
            finalized_count += 1
            lifetime_earnings += net_val
        elif st == "Draft":
            draft_count += 1

        if not last_settle_date and s.get("settlement_date"):
            last_settle_date = s.get("settlement_date")
            last_settle_num = s.get("settlement_number")

    driver_stats = {
        "lifetime_earnings": float(lifetime_earnings),
        "paid_count": paid_count,
        "draft_count": draft_count,
        "finalized_count": finalized_count,
        "total_count": len(settlements),
        "last_settlement_date": last_settle_date,
        "last_settlement_number": last_settle_num
    }

    return templates.TemplateResponse(request=request, name="driver_detail.html", context={
        "request": request,
        "active_tab": "drivers",
        "current_user": user,
        "driver": dict(driver),
        "settlements": settlements,
        "driver_stats": driver_stats
    })

@app.get("/drivers/{driver_id}/edit", response_class=HTMLResponse)
def edit_driver_form(request: Request, driver_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver = cur.fetchone()
    conn.close()
    if not driver:
        raise HTTPException(status_code=404, detail="Driver not found")

    return templates.TemplateResponse(request=request, name="driver_form.html", context={
        "request": request,
        "active_tab": "drivers",
        "current_user": user,
        "driver": dict(driver),
        "today_str": date.today().isoformat()
    })

@app.post("/drivers/{driver_id}/edit")
def update_driver(
    driver_id: int,
    driver_code: str = Form(...),
    full_name: str = Form(...),
    address: Optional[str] = Form(None),
    city: Optional[str] = Form(None),
    state: Optional[str] = Form(None),
    zip_code: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    email: Optional[str] = Form(None),
    tractor_number: Optional[str] = Form(None),
    default_percentage: float = Form(88.0),
    payment_method: str = Form("ACH"),
    payment_frequency: str = Form("Weekly"),
    recurring_payment_amount: float = Form(0.00),
    recurring_eld_frequency: str = Form("None"),
    recurring_eld_amount: float = Form(0.00),
    recurring_ifta_frequency: str = Form("None"),
    recurring_ifta_amount: float = Form(0.00),
    recurring_insurance_frequency: str = Form("None"),
    recurring_insurance_amount: float = Form(0.00),
    operator_type: str = Form("Owner Operator"),
    operator_percentage: float = Form(0.0),
    start_date: Optional[str] = Form(None),
    is_active: int = Form(1),
    user: dict = Depends(require_auth)
):
    code_clean = validate_text_length(driver_code, "Driver Code", 50)
    name_clean = validate_text_length(full_name, "Driver Name", 100)
    pct_clean = validate_percentage(default_percentage)
    if start_date:
        start_date = validate_date_str(start_date)

    pay_freq = payment_frequency if payment_frequency in ("Weekly", "Bi-Weekly", "Monthly") else "Weekly"
    pay_amt = max(0.0, float(recurring_payment_amount or 0.0))
    eld_freq = recurring_eld_frequency if recurring_eld_frequency in ("None", "Weekly", "Monthly") else "None"
    eld_amt = max(0.0, float(recurring_eld_amount or 0.0))
    ifta_freq = recurring_ifta_frequency if recurring_ifta_frequency in ("None", "Weekly", "Monthly") else "None"
    ifta_amt = max(0.0, float(recurring_ifta_amount or 0.0))
    ins_freq = recurring_insurance_frequency if recurring_insurance_frequency in ("None", "Weekly", "Monthly") else "None"
    ins_amt = max(0.0, float(recurring_insurance_amount or 0.0))

    op_type_clean = "Percentage Operator" if (operator_type or "").strip() == "Percentage Operator" else "Owner Operator"
    try:
        op_pct_clean = float(operator_percentage) if operator_percentage else 0.0
        if op_pct_clean < 0:
            op_pct_clean = 0.0
        elif op_pct_clean > 100:
            op_pct_clean = 100.0
    except (ValueError, TypeError):
        op_pct_clean = 0.0

    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        UPDATE drivers
        SET driver_code = ?,
            full_name = ?,
            address = ?,
            city = ?,
            state = ?,
            zip_code = ?,
            phone = ?,
            email = ?,
            tractor_number = ?,
            default_percentage = ?,
            payment_method = ?,
            payment_frequency = ?,
            recurring_payment_amount = ?,
            recurring_eld_frequency = ?,
            recurring_eld_amount = ?,
            recurring_ifta_frequency = ?,
            recurring_ifta_amount = ?,
            recurring_insurance_frequency = ?,
            recurring_insurance_amount = ?,
            operator_type = ?,
            operator_percentage = ?,
            start_date = ?,
            is_active = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        code_clean,
        name_clean,
        validate_text_length(address, "Address", 200),
        validate_text_length(city, "City", 100),
        validate_text_length(state, "State", 50),
        validate_text_length(zip_code, "ZIP Code", 20),
        validate_text_length(phone, "Phone", 50),
        validate_text_length(email, "Email", 100),
        validate_text_length(tractor_number, "Tractor Number", 50),
        float(pct_clean),
        payment_method,
        pay_freq,
        pay_amt,
        eld_freq,
        eld_amt,
        ifta_freq,
        ifta_amt,
        ins_freq,
        ins_amt,
        op_type_clean,
        op_pct_clean,
        start_date,
        1 if is_active else 0,
        driver_id
    ))
    # Propagate operator type & percentage to existing Draft settlements for this driver
    cur.execute("SELECT id FROM settlements WHERE driver_id = ? AND status = 'Draft'", (driver_id,))
    draft_rows = cur.fetchall()
    for d_settle in draft_rows:
        cur.execute("""
            UPDATE settlements 
            SET operator_type = ?,
                operator_percentage = ?,
                settlement_percentage = CASE WHEN ? = 'Percentage Operator' THEN 100.0 ELSE settlement_percentage END,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (op_type_clean, op_pct_clean, op_type_clean, d_settle["id"]))
        sync_settlement_financials(conn, d_settle["id"])

    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drivers/{driver_id}", status_code=303)

@app.post("/drivers/{driver_id}/toggle-status")
def toggle_driver_status(driver_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT is_active FROM drivers WHERE id = ?", (driver_id,))
    r = cur.fetchone()
    if r:
        new_status = 0 if r["is_active"] == 1 else 1
        cur.execute("UPDATE drivers SET is_active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, driver_id))
        conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drivers/{driver_id}", status_code=303)


# ==========================================
# 3. WEEKLY SETTLEMENTS & LOAD ENTRY
# ==========================================

@app.get("/settlements", response_class=HTMLResponse)
def list_settlements(
    request: Request,
    driver_id: Optional[str] = None,
    status: Optional[str] = None,
    year: Optional[str] = None,
    q: Optional[str] = None,
    user: dict = Depends(require_auth)
):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT id, full_name FROM drivers ORDER BY full_name ASC")
    drivers = [dict(r) for r in cur.fetchall()]

    query_str = """
        SELECT s.*, d.full_name as driver_name
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE 1=1
    """
    params = []

    if driver_id and driver_id.isdigit():
        query_str += " AND s.driver_id = ?"
        params.append(int(driver_id))

    if status:
        query_str += " AND s.status = ?"
        params.append(status)

    if year and year.isdigit():
        query_str += " AND SUBSTR(s.settlement_date, 1, 4) = ?"
        params.append(year)

    if q:
        query_str += " AND (s.settlement_number LIKE ? OR d.full_name LIKE ?)"
        t = f"%{q.strip()}%"
        params.extend([t, t])

    query_str += " ORDER BY s.settlement_date DESC, s.id DESC"
    cur.execute(query_str, params)
    settlements = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT DISTINCT SUBSTR(settlement_date, 1, 4) as yr FROM settlements WHERE settlement_date IS NOT NULL ORDER BY yr DESC")
    available_years = [r["yr"] for r in cur.fetchall() if r["yr"]]
    if str(date.today().year) not in available_years:
        available_years.insert(0, str(date.today().year))

    conn.close()

    return templates.TemplateResponse(request=request, name="settlements_list.html", context={
        "request": request,
        "active_tab": "settlements",
        "current_user": user,
        "settlements": settlements,
        "drivers": drivers,
        "selected_driver_id": driver_id or "",
        "selected_status": status or "",
        "selected_year": year or "",
        "available_years": available_years,
        "query": q or ""
    })

@app.get("/settlements/new", response_class=HTMLResponse)
def new_settlement_form(request: Request, driver_id: Optional[int] = None, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT * FROM drivers WHERE is_active = 1 ORDER BY full_name ASC")
    drivers = [dict(r) for r in cur.fetchall()]

    today = date.today()
    start_date = today - timedelta(days=today.weekday() + 7)
    end_date = start_date + timedelta(days=6)
    suggested_settle_date = today.isoformat()

    cur.execute("SELECT MAX(id) FROM settlements")
    _max_r = cur.fetchone()
    seq = (_max_r[0] or 0) + 1
    suggested_num = f"SET-{today.year}-{seq:04d}"

    conn.close()

    return templates.TemplateResponse(request=request, name="settlement_new.html", context={
        "request": request,
        "active_tab": "settlements",
        "current_user": user,
        "drivers": drivers,
        "preselected_driver_id": driver_id,
        "suggested_settlement_number": suggested_num,
        "period_start": start_date.isoformat(),
        "period_end": end_date.isoformat(),
        "today_str": suggested_settle_date
    })

@app.post("/settlements/new")
def create_settlement(
    driver_id: int = Form(...),
    settlement_number: str = Form(...),
    period_start_date: str = Form(...),
    period_end_date: str = Form(...),
    settlement_date: str = Form(...),
    payment_method: str = Form("ACH"),
    tractor_number: Optional[str] = Form(None),
    settlement_percentage: float = Form(88.0),
    driver_address: Optional[str] = Form(None),
    driver_city: Optional[str] = Form(None),
    driver_state: Optional[str] = Form(None),
    driver_zip: Optional[str] = Form(None),
    apply_driver_deductions: Optional[str] = Form("1"),
    auto_weekly_deductions: Optional[str] = Form(None),
    operator_type: Optional[str] = Form(None),
    operator_percentage: Optional[float] = Form(None),
    user: dict = Depends(require_auth)
):
    start_clean = validate_date_str(period_start_date)
    end_clean = validate_date_str(period_end_date)
    settle_date_clean = validate_date_str(settlement_date)
    pct_clean = validate_percentage(settlement_percentage)
    settle_num_clean = validate_text_length(settlement_number, "Settlement Number", 50)

    conn = get_db()
    cur = conn.cursor()

    # Verify driver existence and active status
    cur.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = cur.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=400, detail="Specified driver does not exist.")
    if driver_row["is_active"] != 1:
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot create new settlements for inactive drivers.")

    # Duplicate settlement number prevention
    cur.execute("SELECT id FROM settlements WHERE settlement_number = ?", (settle_num_clean,))
    if cur.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail="Settlement number already exists. Must be unique.")

    if operator_type and (operator_type or "").strip().lower() == "percentage operator":
        driver_op_type = "Percentage Operator"
    elif (driver_row["operator_type"] or "").strip().lower() == "percentage operator":
        driver_op_type = "Percentage Operator"
    else:
        driver_op_type = "Owner Operator"

    if operator_percentage is not None and float(operator_percentage or 0.0) > 0:
        try:
            driver_op_pct = max(0.0, min(100.0, float(operator_percentage)))
        except (ValueError, TypeError):
            driver_op_pct = float(driver_row["operator_percentage"] or 0.0)
    else:
        driver_op_pct = float(driver_row["operator_percentage"] or 0.0)

    effective_settle_pct = 100.0 if driver_op_type == "Percentage Operator" else float(pct_clean)

    cur.execute("""
        INSERT INTO settlements (
            settlement_number, driver_id, period_start_date, period_end_date, settlement_date,
            payment_method, driver_address, driver_city, driver_state, driver_zip,
            tractor_number, settlement_percentage, operator_type, operator_percentage, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Draft')
    """, (
        settle_num_clean,
        driver_id,
        start_clean,
        end_clean,
        settle_date_clean,
        payment_method,
        validate_text_length(driver_address, "Driver Address", 200),
        validate_text_length(driver_city, "Driver City", 100),
        validate_text_length(driver_state, "Driver State", 50),
        validate_text_length(driver_zip, "Driver ZIP", 20),
        validate_text_length(tractor_number, "Tractor Number", 50),
        effective_settle_pct,
        driver_op_type,
        driver_op_pct
    ))
    settle_id = cur.lastrowid
    log_audit(conn, settle_id, "CREATED", f"Draft created by {user['username']} for driver ID {driver_id}")

    # Auto-populate configured recurring deductions for this specific driver
    should_apply = (apply_driver_deductions == "1") or (auto_weekly_deductions == "1")
    if should_apply and driver_row:
        # ELD
        eld_freq = (driver_row["recurring_eld_frequency"] or "None").strip()
        eld_amt = float(driver_row["recurring_eld_amount"] or 0.0)
        if eld_freq in ("Weekly", "Monthly") and eld_amt > 0:
            cur.execute("""
                INSERT INTO settlement_deductions (settlement_id, description, category, deduction_date, base_amount, amount, note, percentage)
                VALUES (?, 'ELD', 'ELD', ?, ?, ?, ?, 0.0)
            """, (settle_id, settle_date_clean, f"{eld_amt:.2f}", f"{eld_amt:.2f}", f"Driver recurring {eld_freq.lower()} ELD deduction"))

        # IFTA
        ifta_freq = (driver_row["recurring_ifta_frequency"] or "None").strip()
        ifta_amt = float(driver_row["recurring_ifta_amount"] or 0.0)
        if ifta_freq in ("Weekly", "Monthly") and ifta_amt > 0:
            cur.execute("""
                INSERT INTO settlement_deductions (settlement_id, description, category, deduction_date, base_amount, amount, note, percentage)
                VALUES (?, 'IFTA', 'IFTA', ?, ?, ?, ?, 0.0)
            """, (settle_id, settle_date_clean, f"{ifta_amt:.2f}", f"{ifta_amt:.2f}", f"Driver recurring {ifta_freq.lower()} IFTA deduction"))

        # Insurance
        ins_freq = (driver_row["recurring_insurance_frequency"] or "None").strip()
        ins_amt = float(driver_row["recurring_insurance_amount"] or 0.0)
        if ins_freq in ("Weekly", "Monthly") and ins_amt > 0:
            cur.execute("""
                INSERT INTO settlement_deductions (settlement_id, description, category, deduction_date, base_amount, amount, note, percentage)
                VALUES (?, 'Insurance', 'Insurance', ?, ?, ?, ?, 0.0)
            """, (settle_id, settle_date_clean, f"{ins_amt:.2f}", f"{ins_amt:.2f}", f"Driver recurring {ins_freq.lower()} Insurance deduction"))

    conn.commit()
    sync_settlement_financials(conn, settle_id)
    conn.close()

    return RedirectResponse(url=f"/settlements/{settle_id}", status_code=303)


@app.get("/settlements/export-excel")
def export_weekly_settlements_excel(
    driver_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user: dict = Depends(require_auth)
):
    conn = get_db()
    cur = conn.cursor()
    query = """
        SELECT s.*, d.full_name as driver_name, d.driver_code
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE 1=1
    """
    params = []
    if driver_id:
        query += " AND s.driver_id = ?"
        params.append(int(driver_id))
    if status:
        query += " AND s.status = ?"
        params.append(status)
    if start_date:
        query += " AND s.settlement_date >= ?"
        params.append(start_date)
    if end_date:
        query += " AND s.settlement_date <= ?"
        params.append(end_date)

    query += " ORDER BY s.settlement_date DESC, s.id DESC"
    cur.execute(query, tuple(params))
    settle_rows = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT value FROM settings WHERE key = 'company_name'")
    comp_row = cur.fetchone()
    company_name = comp_row["value"] if comp_row else "Msell Transport LLC"
    conn.close()

    from excel_generator import create_weekly_settlements_excel
    buf = io.BytesIO()
    create_weekly_settlements_excel(settle_rows, company_name=company_name, output_stream=buf)
    buf.seek(0)

    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", company_name)
    filename = f"{safe_name}_Settlements_{date.today().isoformat()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@app.get("/settlements/{settlement_id}", response_class=HTMLResponse)
def view_settlement(
    request: Request,
    settlement_id: int,
    alert_msg: Optional[str] = None,
    error_msg: Optional[str] = None,
    user: dict = Depends(require_auth)
):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        SELECT s.*, d.full_name as driver_name, d.email as driver_email, d.phone as driver_phone
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle = cur.fetchone()
    if not settle:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")

    sync_settlement_financials(conn, settlement_id)

    cur.execute("""
        SELECT s.*, d.full_name as driver_name, d.email as driver_email, d.phone as driver_phone
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle = cur.fetchone()

    cur.execute("SELECT * FROM settlement_loads WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    loads = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM settlement_deductions WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    deductions = [dict(r) for r in cur.fetchall()]

    settle_year = datetime.strptime(settle["settlement_date"], "%Y-%m-%d").year if settle["settlement_date"] else date.today().year
    ytd = compute_driver_ytd(conn, settle["driver_id"], settle["settlement_date"], settle_year, current_settlement_id=settle["id"])

    calcs = calculate_settlement_totals(loads, deductions, settle["operator_type"], settle["operator_percentage"])
    net_before_operator = calcs["net_before_operator"]

    conn.close()

    return templates.TemplateResponse(request=request, name="settlement_detail.html", context={
        "request": request,
        "active_tab": "settlements",
        "current_user": user,
        "settlement": dict(settle),
        "loads": loads,
        "deductions": deductions,
        "net_before_operator": net_before_operator,
        "shared_deductions": calcs["shared_deductions"],
        "direct_driver_deductions": calcs["direct_driver_deductions"],
        "operator_share_earnings": calcs["operator_share_earnings"],
        "ytd": ytd,
        "today_str": date.today().isoformat(),
        "alert_msg": alert_msg,
        "error_msg": error_msg
    })

@app.post("/settlements/{settlement_id}/loads/add")
def add_load(
    settlement_id: int,
    load_number: str = Form(...),
    origin: Optional[str] = Form(None),
    destination: Optional[str] = Form(None),
    miles: int = Form(0),
    tractor: Optional[str] = Form(None),
    ship_date: Optional[str] = Form(None),
    gross_freight: float = Form(...),
    driver_percentage: float = Form(...),
    user: dict = Depends(require_auth)
):
    if miles < 0:
        raise HTTPException(status_code=400, detail="Miles cannot be negative.")
    gross_dec = validate_positive_number(gross_freight, "Gross Freight")
    pct_dec = validate_percentage(driver_percentage)
    if ship_date:
        ship_date = validate_date_str(ship_date)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot add loads to finalized or paid settlement")

    earnings = calculate_load_earnings(gross_dec, pct_dec)

    cur.execute("""
        INSERT INTO settlement_loads (settlement_id, load_number, origin, destination, miles, tractor, ship_date, gross_freight, driver_percentage, driver_earnings)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        settlement_id,
        validate_text_length(load_number, "Load Number", 50),
        validate_text_length(origin, "Origin", 100),
        validate_text_length(destination, "Destination", 100),
        miles,
        validate_text_length(tractor, "Tractor", 50),
        ship_date,
        str(gross_dec),
        float(pct_dec),
        str(earnings)
    ))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/loads/{load_id}/edit")
def edit_load(
    settlement_id: int,
    load_id: int,
    load_number: str = Form(...),
    origin: Optional[str] = Form(None),
    destination: Optional[str] = Form(None),
    miles: int = Form(0),
    tractor: Optional[str] = Form(None),
    ship_date: Optional[str] = Form(None),
    gross_freight: float = Form(...),
    driver_percentage: float = Form(...),
    user: dict = Depends(require_auth)
):
    if miles < 0:
        raise HTTPException(status_code=400, detail="Miles cannot be negative.")
    gross_dec = validate_positive_number(gross_freight, "Gross Freight")
    pct_dec = validate_percentage(driver_percentage)
    if ship_date:
        ship_date = validate_date_str(ship_date)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot edit loads on finalized or paid settlement")

    earnings = calculate_load_earnings(gross_dec, pct_dec)

    cur.execute("""
        UPDATE settlement_loads
        SET load_number = ?, origin = ?, destination = ?, miles = ?, tractor = ?,
            ship_date = ?, gross_freight = ?, driver_percentage = ?, driver_earnings = ?
        WHERE id = ? AND settlement_id = ?
    """, (
        validate_text_length(load_number, "Load Number", 50),
        validate_text_length(origin, "Origin", 100),
        validate_text_length(destination, "Destination", 100),
        miles,
        validate_text_length(tractor, "Tractor", 50),
        ship_date,
        str(gross_dec),
        float(pct_dec),
        str(earnings),
        load_id,
        settlement_id
    ))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/loads/{load_id}/delete")
def delete_load(settlement_id: int, load_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot delete loads on finalized or paid settlement")

    cur.execute("DELETE FROM settlement_loads WHERE id = ? AND settlement_id = ?", (load_id, settlement_id))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/deductions/add")
def add_deduction(
    settlement_id: int,
    description: str = Form(...),
    category: str = Form(...),
    amount: Optional[str] = Form(None),
    deduction_date: Optional[str] = Form(None),
    note: Optional[str] = Form(None),
    percentage: Optional[str] = Form(None),
    deduct_from_driver_income: Optional[str] = Form(None),
    user: dict = Depends(require_auth)
):
    try:
        pct_f = float(percentage) if percentage not in (None, "") else 0.0
        amt_f = float(amount) if amount not in (None, "") else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid number entered for amount or percentage.")

    cat_clean = category.strip()
    is_dispatch = (cat_clean == "Dispatch Fee")

    if is_dispatch:
        if pct_f > 0:
            pct_dec = validate_percentage(pct_f)
            base_dec = to_decimal(amt_f) if amt_f is not None else Decimal("0.00")
            amt_dec = Decimal("0.00")  # Will be calculated from gross freight during sync
        else:
            if amt_f is None:
                raise HTTPException(status_code=400, detail="Enter a deduction amount or percentage of gross freight for Dispatch Fee.")
            pct_dec = Decimal("0")
            base_dec = validate_positive_number(amt_f, "Deduction Amount")
            amt_dec = base_dec
    else:
        if amt_f is None:
            raise HTTPException(status_code=400, detail="Enter the total bill / deduction amount.")
        base_dec = validate_positive_number(amt_f, "Bill Amount")
        if pct_f > 0:
            pct_dec = validate_percentage(pct_f)
            amt_dec = (base_dec * (pct_dec / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            pct_dec = Decimal("0")
            amt_dec = base_dec

    if deduction_date:
        deduction_date = validate_date_str(deduction_date)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot add deductions to finalized or paid settlement")

    direct_flag = 1 if (cat_clean == "Other Deductions" and str(deduct_from_driver_income or "").strip().lower() in ("1", "true", "on", "yes")) else 0
    cur.execute("""
        INSERT INTO settlement_deductions (settlement_id, description, category, deduction_date, base_amount, amount, note, percentage, deduct_from_driver_income)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        settlement_id,
        validate_text_length(description, "Description", 100),
        cat_clean,
        deduction_date,
        str(base_dec),
        str(amt_dec),
        validate_text_length(note, "Note", 200),
        float(pct_dec),
        direct_flag
    ))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/deductions/{deduction_id}/edit")
def edit_deduction(
    settlement_id: int,
    deduction_id: int,
    description: str = Form(...),
    category: str = Form(...),
    amount: Optional[str] = Form(None),
    deduction_date: Optional[str] = Form(None),
    note: Optional[str] = Form(None),
    percentage: Optional[str] = Form(None),
    deduct_from_driver_income: Optional[str] = Form(None),
    user: dict = Depends(require_auth)
):
    try:
        pct_f = float(percentage) if percentage not in (None, "") else 0.0
        amt_f = float(amount) if amount not in (None, "") else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid number entered for amount or percentage.")

    cat_clean = category.strip()
    is_dispatch = (cat_clean == "Dispatch Fee")

    if is_dispatch:
        if pct_f > 0:
            pct_dec = validate_percentage(pct_f)
            base_dec = to_decimal(amt_f) if amt_f is not None else Decimal("0.00")
            amt_dec = Decimal("0.00")  # Will be calculated from gross freight during sync
        else:
            if amt_f is None:
                raise HTTPException(status_code=400, detail="Enter a deduction amount or percentage of gross freight for Dispatch Fee.")
            pct_dec = Decimal("0")
            base_dec = validate_positive_number(amt_f, "Deduction Amount")
            amt_dec = base_dec
    else:
        if amt_f is None:
            raise HTTPException(status_code=400, detail="Enter the total bill / deduction amount.")
        base_dec = validate_positive_number(amt_f, "Bill Amount")
        if pct_f > 0:
            pct_dec = validate_percentage(pct_f)
            amt_dec = (base_dec * (pct_dec / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            pct_dec = Decimal("0")
            amt_dec = base_dec

    if deduction_date:
        deduction_date = validate_date_str(deduction_date)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot edit deductions on finalized or paid settlement")

    direct_flag = 1 if (cat_clean == "Other Deductions" and str(deduct_from_driver_income or "").strip().lower() in ("1", "true", "on", "yes")) else 0
    cur.execute("""
        UPDATE settlement_deductions
        SET description = ?, category = ?, deduction_date = ?, base_amount = ?, amount = ?, note = ?, percentage = ?, deduct_from_driver_income = ?
        WHERE id = ? AND settlement_id = ?
    """, (
        validate_text_length(description, "Description", 100),
        validate_text_length(cat_clean, "Category", 50),
        deduction_date,
        str(base_dec),
        str(amt_dec),
        validate_text_length(note, "Note", 200),
        float(pct_dec),
        direct_flag,
        deduction_id,
        settlement_id
    ))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/deductions/{deduction_id}/delete")
def delete_deduction(settlement_id: int, deduction_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot delete deductions on finalized or paid settlement")

    cur.execute("DELETE FROM settlement_deductions WHERE id = ? AND settlement_id = ?", (deduction_id, settlement_id))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/edit")
def edit_settlement_info(
    settlement_id: int,
    settlement_number: str = Form(...),
    period_start_date: str = Form(...),
    period_end_date: str = Form(...),
    settlement_date: str = Form(...),
    settlement_percentage: float = Form(...),
    payment_method: str = Form("ACH"),
    tractor_number: Optional[str] = Form(None),
    operator_type: Optional[str] = Form(None),
    operator_percentage: Optional[float] = Form(None),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT s.*, d.operator_type as driver_op_type, d.operator_percentage as driver_op_pct 
        FROM settlements s 
        JOIN drivers d ON s.driver_id = d.id 
        WHERE s.id = ?
    """, (settlement_id,))
    s = cur.fetchone()
    if not s or s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail="Cannot edit settlement info unless status is Draft.")

    p_start = validate_date_str(period_start_date)
    p_end = validate_date_str(period_end_date)
    s_date = validate_date_str(settlement_date)
    pct = validate_percentage(settlement_percentage)

    op_type_input = (operator_type or "").strip()
    if op_type_input:
        op_type_clean = "Percentage Operator" if op_type_input == "Percentage Operator" else "Owner Operator"
    else:
        op_type_clean = s["operator_type"] or s["driver_op_type"] or "Owner Operator"

    if operator_percentage is not None:
        try:
            op_pct_clean = max(0.0, min(100.0, float(operator_percentage)))
        except (ValueError, TypeError):
            op_pct_clean = 0.0
    else:
        op_pct_clean = float(s["operator_percentage"] or s["driver_op_pct"] or 0.0)

    settle_pct_val = float(pct)
    if op_type_clean == "Percentage Operator" and (settle_pct_val == 88.0 or settle_pct_val == 0.0):
        settle_pct_val = 100.0

    cur.execute("""
        UPDATE settlements
        SET settlement_number = ?,
            period_start_date = ?,
            period_end_date = ?,
            settlement_date = ?,
            settlement_percentage = ?,
            payment_method = ?,
            tractor_number = ?,
            operator_type = ?,
            operator_percentage = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        validate_text_length(settlement_number, "Settlement #", 50),
        p_start,
        p_end,
        s_date,
        settle_pct_val,
        payment_method,
        validate_text_length(tractor_number, "Tractor", 50),
        op_type_clean,
        op_pct_clean,
        settlement_id
    ))
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/delete")
def delete_settlement(settlement_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")
    if s["status"] != "Draft" and user.get("role") != "admin":
        conn.close()
        raise HTTPException(status_code=400, detail="Only Draft settlements can be deleted (or by Administrator).")

    cur.execute("DELETE FROM settlement_loads WHERE settlement_id = ?", (settlement_id,))
    cur.execute("DELETE FROM settlement_deductions WHERE settlement_id = ?", (settlement_id,))
    cur.execute("DELETE FROM settlements WHERE id = ?", (settlement_id,))
    log_audit(conn, settlement_id, "DELETED", f"Settlement {settlement_id} deleted by {user['username']}")
    conn.commit()
    conn.close()
    return RedirectResponse(url="/settlements", status_code=303)


# ==========================================
# 4. STATUS ACTIONS & PERMISSIONS
# ==========================================

@app.post("/settlements/{settlement_id}/finalize")
def finalize_settlement(settlement_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")
    if s["status"] != "Draft":
        conn.close()
        raise HTTPException(status_code=400, detail=f"Cannot finalize settlement currently in '{s['status']}' status.")

    cur.close()
    conn.commit()
    sync_settlement_financials(conn, settlement_id)
    cur = conn.cursor()
    cur.execute("""
        UPDATE settlements
        SET status = 'Finalized',
            finalized_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (settlement_id,))
    log_audit(conn, settlement_id, "FINALIZED", f"Settlement locked by {user['username']}")
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/pay")
def mark_settlement_paid(
    settlement_id: int,
    payment_date: str = Form(...),
    payment_method: str = Form("ACH"),
    payment_reference: Optional[str] = Form(None),
    user: dict = Depends(require_auth)
):
    p_date = validate_date_str(payment_date)
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")
    if s["status"] == "Paid":
        conn.close()
        raise HTTPException(status_code=400, detail="Settlement is already paid. Duplicate payment prevented.")
    if s["status"] != "Finalized":
        conn.close()
        raise HTTPException(status_code=400, detail="Only finalized settlements can be paid.")

    cur.execute("""
        UPDATE settlements
        SET status = 'Paid',
            payment_date = ?,
            payment_method = ?,
            payment_reference = ?,
            paid_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (p_date, payment_method, validate_text_length(payment_reference, "Ref", 100), settlement_id))
    log_audit(conn, settlement_id, "PAID", f"Marked paid by {user['username']} via {payment_method}. Ref: {payment_reference or 'N/A'}")
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)

@app.post("/settlements/{settlement_id}/reopen")
def reopen_settlement(settlement_id: int, admin_user: dict = Depends(require_admin)):
    """
    STRICT ADMIN PRIVILEGE: Reopening locked/paid settlements requires Administrator permissions.
    """
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status FROM settlements WHERE id = ?", (settlement_id,))
    s = cur.fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")

    old_status = s["status"]
    cur.execute("UPDATE settlements SET status = 'Draft', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (settlement_id,))
    log_audit(conn, settlement_id, "REOPENED", f"Authorized edit by Admin '{admin_user['username']}': Reopened from {old_status} to Draft.")
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/settlements/{settlement_id}", status_code=303)


# ==========================================
# 5. PRINT VIEWS & PDF GENERATION
# ==========================================

@app.get("/settlements/{settlement_id}/print", response_class=HTMLResponse)
def print_settlement_view(request: Request, settlement_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT s.*, d.full_name as driver_name
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle = cur.fetchone()
    if not settle:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")

    cur.execute("SELECT * FROM settlement_loads WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    loads = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM settlement_deductions WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    deductions = [dict(r) for r in cur.fetchall()]

    settle_year = datetime.strptime(settle["settlement_date"], "%Y-%m-%d").year if settle["settlement_date"] else date.today().year
    ytd = compute_driver_ytd(conn, settle["driver_id"], settle["settlement_date"], settle_year, current_settlement_id=settle["id"])

    calcs = calculate_settlement_totals(loads, deductions, settle["operator_type"], settle["operator_percentage"])
    net_before_operator = calcs["net_before_operator"]
    conn.close()

    return templates.TemplateResponse(request=request, name="settlement_print.html", context={
        "request": request,
        "current_user": user,
        "settlement": dict(settle),
        "loads": loads,
        "deductions": deductions,
        "net_before_operator": net_before_operator,
        "shared_deductions": calcs["shared_deductions"],
        "direct_driver_deductions": calcs["direct_driver_deductions"],
        "operator_share_earnings": calcs["operator_share_earnings"],
        "ytd": ytd
    })

@app.get("/settlements/{settlement_id}/pdf")
def download_settlement_pdf(settlement_id: int, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT s.*, d.full_name as driver_name
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle = cur.fetchone()
    if not settle:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")

    cur.execute("SELECT * FROM settlement_loads WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    loads = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT * FROM settlement_deductions WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    deductions = [dict(r) for r in cur.fetchall()]

    settle_year = datetime.strptime(settle["settlement_date"], "%Y-%m-%d").year if settle["settlement_date"] else date.today().year
    ytd = compute_driver_ytd(conn, settle["driver_id"], settle["settlement_date"], settle_year, current_settlement_id=settle["id"])

    calcs = calculate_settlement_totals(loads, deductions, settle["operator_type"], settle["operator_percentage"])
    net_before_operator = calcs["net_before_operator"]
    conn.close()

    settlement_dict = dict(settle)
    settlement_dict["loads"] = loads
    settlement_dict["deductions"] = deductions
    settlement_dict["net_before_operator"] = net_before_operator
    settlement_dict["shared_deductions"] = calcs["shared_deductions"]
    settlement_dict["direct_driver_deductions"] = calcs["direct_driver_deductions"]
    settlement_dict["operator_share_earnings"] = calcs["operator_share_earnings"]
    settlement_dict["ytd"] = ytd

    pdf_buffer = io.BytesIO()
    generate_settlement_pdf(settlement_dict, pdf_buffer)
    pdf_buffer.seek(0)

    filename = f"Settlement_{settlement_dict['settlement_number']}.pdf"
    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename={filename}"}
    )


@app.post("/settlements/{settlement_id}/email")
def email_settlement(
    settlement_id: int,
    request: Request,
    user: dict = Depends(require_auth)
):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT s.*, d.full_name as driver_name, d.email as driver_email, d.phone as driver_phone
        FROM settlements s
        JOIN drivers d ON s.driver_id = d.id
        WHERE s.id = ?
    """, (settlement_id,))
    settle = cur.fetchone()
    if not settle:
        conn.close()
        raise HTTPException(status_code=404, detail="Settlement not found")

    driver_email = (settle["driver_email"] or "").strip()
    if not driver_email:
        conn.close()
        err = f"Driver {settle['driver_name']} does not have an email address configured. Please edit the driver profile to add their email."
        return RedirectResponse(url=f"/settlements/{settlement_id}?error_msg={quote(err)}", status_code=303)

    cur.execute("SELECT key, value FROM settings")
    settings_dict = {r["key"]: r["value"] for r in cur.fetchall()}
    company_name = settings_dict.get("company_name", "Sara Express LLC")
    company_email = settings_dict.get("email", "info@saraexpress.com")

    cur.execute("SELECT * FROM settlement_loads WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    loads = [dict(r) for r in cur.fetchall()]
    cur.execute("SELECT * FROM settlement_deductions WHERE settlement_id = ? ORDER BY id ASC", (settlement_id,))
    deductions = [dict(r) for r in cur.fetchall()]
    settle_year = datetime.strptime(settle["settlement_date"], "%Y-%m-%d").year if settle["settlement_date"] else date.today().year
    ytd = compute_driver_ytd(conn, settle["driver_id"], settle["settlement_date"], settle_year, current_settlement_id=settle["id"])

    settlement_dict = dict(settle)
    settlement_dict["loads"] = loads
    settlement_dict["deductions"] = deductions
    settlement_dict["ytd"] = ytd
    settlement_dict["company_name"] = company_name

    pdf_buffer = io.BytesIO()
    generate_settlement_pdf(settlement_dict, pdf_buffer)
    pdf_bytes = pdf_buffer.getvalue()
    filename = f"Settlement_{settle['settlement_number']}.pdf"

    subject = f"{company_name} - Settlement #{settle['settlement_number']} - {settle['driver_name']}"
    body = (
        f"Dear {settle['driver_name']},\n\n"
        f"Please find attached your official settlement statement #{settle['settlement_number']} "
        f"for the period ending {settlement_dict.get('settlement_date') or 'N/A'}.\n\n"
        f"Net Settlement Amount: ${float(settlement_dict.get('net_settlement') or 0):,.2f}\n\n"
        f"If you have any questions regarding this statement, please contact {company_name}.\n\n"
        f"Best regards,\n"
        f"{company_name}\n"
    )

    try:
        method = send_pdf_email(
            to_addr=driver_email,
            to_name=settle["driver_name"],
            subject=subject,
            body=body,
            pdf_bytes=pdf_bytes,
            filename=filename,
            from_name=company_name,
            reply_to=company_email
        )
        log_audit(
            conn, settlement_id, "EMAIL_SENT",
            f"Settlement #{settle['settlement_number']} emailed to {driver_email} via {method}"
        )
        conn.commit()
        conn.close()
        msg = f"Settlement PDF successfully emailed to {driver_email}!"
        return RedirectResponse(url=f"/settlements/{settlement_id}?alert_msg={quote(msg)}", status_code=303)
    except EmailNotConfigured as e:
        conn.close()
        err = f"Email not configured: {str(e)}. Set BREVO_API_KEY or SMTP_PASSWORD in your environment."
        return RedirectResponse(url=f"/settlements/{settlement_id}?error_msg={quote(err)}", status_code=303)
    except Exception as e:
        conn.close()
        err = f"Failed to send email to {driver_email}: {str(e)}"
        return RedirectResponse(url=f"/settlements/{settlement_id}?error_msg={quote(err)}", status_code=303)


# ==========================================
# 6. YEARLY REPORTS & PDF
# ==========================================

@app.get("/yearly-reports", response_class=HTMLResponse)
def yearly_reports_page(request: Request, driver_id: Optional[int] = None, year: Optional[int] = None, user: dict = Depends(require_auth)):
    conn = get_db()
    cur = conn.cursor()

    cur.execute("SELECT * FROM drivers ORDER BY full_name ASC")
    drivers = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT DISTINCT SUBSTR(settlement_date, 1, 4) as yr FROM settlements WHERE settlement_date IS NOT NULL ORDER BY yr DESC")
    available_years = [int(r["yr"]) for r in cur.fetchall() if r["yr"]]
    curr_yr = date.today().year
    if curr_yr not in available_years:
        available_years.insert(0, curr_yr)

    report_year = year or curr_yr
    selected_driver = None
    report_data = None

    if driver_id:
        cur.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
        drv_row = cur.fetchone()
        if drv_row:
            selected_driver = dict(drv_row)
            report_data = get_yearly_report_data(conn, driver_id, report_year)

    conn.close()

    return templates.TemplateResponse(request=request, name="yearly_reports.html", context={
        "request": request,
        "active_tab": "yearly",
        "current_user": user,
        "drivers": drivers,
        "available_years": available_years,
        "selected_driver": selected_driver,
        "selected_year": report_year,
        "report": report_data
    })

@app.get("/yearly-reports/print", response_class=HTMLResponse)
def print_yearly_report(request: Request, driver_id: int, year: int, user: dict = Depends(require_auth)):
    conn = get_db()
    report_data = get_yearly_report_data(conn, driver_id, year)
    conn.close()
    if not report_data:
        raise HTTPException(status_code=404, detail="Driver report not found")

    return templates.TemplateResponse(request=request, name="yearly_report_print.html", context={
        "request": request,
        "current_user": user,
        "report": report_data
    })

@app.get("/yearly-reports/pdf")
def download_yearly_report_pdf(driver_id: int, year: int, user: dict = Depends(require_auth)):
    conn = get_db()
    report_data = get_yearly_report_data(conn, driver_id, year)
    conn.close()
    if not report_data:
        raise HTTPException(status_code=404, detail="Driver report not found")

    pdf_buffer = io.BytesIO()
    generate_yearly_report_pdf(report_data, pdf_buffer)
    pdf_buffer.seek(0)

    filename = f"Annual_Report_{report_data['driver_code']}_{year}.pdf"
    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"inline; filename={filename}"}
    )


# ==========================================
# 7. SETTINGS & AUDIT LOGS (ADMIN ONLY)
# ==========================================

@app.get("/settings", response_class=HTMLResponse)
def settings_page(
    request: Request,
    alert_msg: Optional[str] = None,
    error_msg: Optional[str] = None,
    admin_user: dict = Depends(require_admin)
):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT key, value FROM settings")
    settings = {r["key"]: r["value"] for r in cur.fetchall()}

    cur.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 50")
    audit_logs = [dict(r) for r in cur.fetchall()]
    conn.close()

    return templates.TemplateResponse(request=request, name="settings.html", context={
        "request": request,
        "active_tab": "settings",
        "current_user": admin_user,
        "settings": settings,
        "audit_logs": audit_logs
    })

@app.post("/settings")
def save_settings(
    company_name: str = Form(...),
    address_line: str = Form(...),
    city_state_zip: str = Form(...),
    default_percentage: float = Form(88.0),
    default_payment_method: str = Form("ACH"),
    admin_user: dict = Depends(require_admin)
):
    pct_clean = validate_percentage(default_percentage)
    conn = get_db()
    cur = conn.cursor()
    pairs = [
        ("company_name", validate_text_length(company_name, "Company Name", 100)),
        ("address_line", validate_text_length(address_line, "Address", 200)),
        ("city_state_zip", validate_text_length(city_state_zip, "City/State/Zip", 100)),
        ("default_percentage", str(pct_clean)),
        ("default_payment_method", default_payment_method.strip())
    ]
    for k, v in pairs:
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
    log_audit(conn, None, "SETTINGS_UPDATED", f"Company profile settings updated by Admin {admin_user['username']}")
    conn.commit()
    conn.close()
    msg = "Company profile settings saved successfully!"
    return RedirectResponse(url=f"/settings?alert_msg={quote(msg)}", status_code=303)


@app.post("/settings/change-password")
def change_password(
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    admin_user: dict = Depends(require_admin)
):
    if len(new_password) < 6:
        err = "New password must be at least 6 characters long."
        return RedirectResponse(url=f"/settings?error_msg={quote(err)}", status_code=303)

    if new_password != confirm_password:
        err = "New password and confirmation do not match."
        return RedirectResponse(url=f"/settings?error_msg={quote(err)}", status_code=303)

    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT password_hash FROM users WHERE id = ?", (admin_user["id"],))
    row = cur.fetchone()
    if not row or not verify_password(current_password, row["password_hash"]):
        conn.close()
        err = "Current password is incorrect."
        return RedirectResponse(url=f"/settings?error_msg={quote(err)}", status_code=303)

    new_hash = hash_password(new_password)
    cur.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, admin_user["id"]))
    log_audit(conn, None, "PASSWORD_CHANGED", f"Password changed for user {admin_user['username']}")
    conn.commit()
    conn.close()

    msg = "Password updated successfully!"
    return RedirectResponse(url=f"/settings?alert_msg={quote(msg)}", status_code=303)



# -------------------------------------------------------------
# 1099 Settlement Draft & Mobile / Multi-Device Endpoints
# -------------------------------------------------------------

@app.get("/api/network-info")
def get_network_info():
    """
    Returns the local Wi-Fi / LAN IP so MacBooks or phones on the same network can connect.
    """
    ip = "127.0.0.1"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass
    return {
        "ip": ip,
        "port": 8000,
        "mobile_url": f"http://{ip}:8000"
    }


@app.get("/drafts-1099")
def get_drafts_1099(
    request: Request,
    driver_id: Optional[int] = Query(None),
    year: int = Query(2026),
    alert_msg: Optional[str] = Query(None),
    error_msg: Optional[str] = Query(None),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()

    c.execute("SELECT * FROM drivers WHERE is_active = 1 ORDER BY full_name ASC")
    all_drivers = [dict(r) for r in c.fetchall()]

    if not all_drivers:
        conn.close()
        return templates.TemplateResponse(
            request=request,
            name="drafts_1099.html",
            context={
                "active_tab": "drafts_1099",
                "current_user": user,
                "all_drivers": [],
                "driver": None,
                "year": year,
                "payments": [],
                "total_base": "0.00",
                "total_bonus": "0.00",
                "total_amount_paid": "0.00",
                "first_week_start": "-",
                "weeks": [],
                "months": [],
                "alert_msg": alert_msg,
                "error_msg": error_msg
            }
        )

    sel_driver = None
    if driver_id:
        for d in all_drivers:
            if d["id"] == driver_id:
                sel_driver = d
                break

    if not sel_driver:
        sel_driver = all_drivers[0]

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (sel_driver["id"], year))
    payments = [dict(r) for r in c.fetchall()]

    first_start = sel_driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)

    conn.close()
    return templates.TemplateResponse(
        request=request,
        name="drafts_1099.html",
        context={
            "active_tab": "drafts_1099",
            "current_user": user,
            "all_drivers": all_drivers,
            "driver": sel_driver,
            "year": year,
            "payments": payments,
            "total_base": summary_data["total_base"],
            "total_bonus": summary_data["total_bonus"],
            "total_amount_paid": summary_data["total_amount_paid"],
            "first_week_start": summary_data["first_week_start"],
            "weeks": summary_data["weeks"],
            "months": summary_data["months"],
            "alert_msg": alert_msg,
            "error_msg": error_msg
        }
    )


@app.post("/drafts-1099/payment/new")
def add_draft_1099_payment(
    driver_id: int = Form(...),
    payment_date: str = Form(...),
    tractor_number: str = Form("17"),
    base_payment: float = Form(0.0),
    bonus: float = Form(0.0),
    amount_paid: float = Form(0.0),
    notes: str = Form("This payment is not include Truck expenses"),
    year: int = Form(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        INSERT INTO settlement_1099_payments (
            driver_id, payment_date, tractor_number, base_payment, bonus, amount_paid, notes, pay_year
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (driver_id, payment_date, tractor_number, f"{base_payment:.2f}", f"{bonus:.2f}", f"{amount_paid:.2f}", notes, year))
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}", status_code=303)


@app.post("/drafts-1099/payment/{payment_id}/edit")
def edit_draft_1099_payment(
    payment_id: int,
    driver_id: int = Form(...),
    payment_date: str = Form(...),
    tractor_number: str = Form("17"),
    base_payment: float = Form(0.0),
    bonus: float = Form(0.0),
    amount_paid: float = Form(0.0),
    notes: str = Form("This payment is not include Truck expenses"),
    year: int = Form(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        UPDATE settlement_1099_payments
        SET payment_date = ?,
            tractor_number = ?,
            base_payment = ?,
            bonus = ?,
            amount_paid = ?,
            notes = ?,
            pay_year = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (payment_date, tractor_number, f"{base_payment:.2f}", f"{bonus:.2f}", f"{amount_paid:.2f}", notes, year, payment_id))
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}", status_code=303)


@app.post("/drafts-1099/payment/{payment_id}/delete")
def delete_draft_1099_payment(
    payment_id: int,
    driver_id: int = Form(...),
    year: int = Form(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("DELETE FROM settlement_1099_payments WHERE id = ?", (payment_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}", status_code=303)


@app.get("/drafts-1099/{driver_id}/print")
def print_draft_1099(
    driver_id: int,
    request: Request,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)
    conn.close()

    return templates.TemplateResponse(
        request=request,
        name="draft_1099_print.html",
        context={
            "driver": driver,
            "year": year,
            "payments": payments,
            "total_base": summary_data["total_base"],
            "total_bonus": summary_data["total_bonus"],
            "total_amount_paid": summary_data["total_amount_paid"],
            "first_week_start": summary_data["first_week_start"],
            "weeks": summary_data["weeks"],
            "months": summary_data["months"]
        }
    )


@app.get("/drafts-1099/{driver_id}/print-weekly")
def print_draft_1099_weekly(
    driver_id: int,
    request: Request,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)
    conn.close()

    return templates.TemplateResponse(
        request=request,
        name="draft_1099_weekly_print.html",
        context={
            "driver": driver,
            "year": year,
            "payments": payments,
            "total_base": summary_data["total_base"],
            "total_bonus": summary_data["total_bonus"],
            "total_amount_paid": summary_data["total_amount_paid"],
            "first_week_start": summary_data["first_week_start"],
            "weeks": summary_data["weeks"],
            "months": summary_data["months"]
        }
    )


@app.get("/drafts-1099/{driver_id}/print-week/{week_num}")
def print_draft_1099_single_week(
    driver_id: int,
    week_num: int,
    request: Request,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)
    conn.close()

    selected_week = next((w for w in summary_data["weeks"] if w["week_num"] == week_num), None)
    if not selected_week:
        raise HTTPException(status_code=404, detail="Week not found")

    week_payments = [
        p for p in payments 
        if selected_week["week_start"] <= str(p.get("payment_date", "")) <= selected_week["week_end"]
    ]
    week_base = sum(float(p.get("base_payment", 0)) for p in week_payments)
    week_bonus = sum(float(p.get("bonus", 0)) for p in week_payments)

    return templates.TemplateResponse(
        request=request,
        name="draft_1099_single_week_print.html",
        context={
            "driver": driver,
            "year": year,
            "selected_week": selected_week,
            "week_payments": week_payments,
            "week_base": week_base,
            "week_bonus": week_bonus,
            "total_amount_paid": summary_data["total_amount_paid"]
        }
    )


@app.get("/drafts-1099/payment/{payment_id}/print")
def print_draft_1099_payment_voucher(
    payment_id: int,
    request: Request,
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM settlement_1099_payments WHERE id = ?", (payment_id,))
    pay_row = c.fetchone()
    if not pay_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Payment not found")
    payment = dict(pay_row)
    conn.close()

    driver_id = payment["driver_id"]
    year = payment.get("pay_year", 2026)

    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver = dict(c.fetchone())
    c.execute("SELECT * FROM settlement_1099_payments WHERE driver_id = ? AND pay_year = ?", (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    conn.close()

    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)

    target_week_num = 1
    p_date = payment["payment_date"]
    for w in summary_data["weeks"]:
        if w["week_start"] <= p_date <= w["week_end"]:
            target_week_num = w["week_num"]
            break

    return print_draft_1099_single_week(driver_id, target_week_num, request, year, user)


@app.get("/drafts-1099/{driver_id}/pdf")
def pdf_draft_1099(
    driver_id: int,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)

    c.execute("SELECT key, value FROM settings")
    settings_dict = {r["key"]: r["value"] for r in c.fetchall()}
    conn.close()
    company_name = settings_dict.get("company_name", "Sara Express LLC")
    company_addr = settings_dict.get("address_line", "Company Street Address")
    company_city_zip = settings_dict.get("city_state_zip", "City, State ZIP")

    payload = {
        "company_name": company_name,
        "company_address": company_addr,
        "company_city_state_zip": company_city_zip,
        "driver": driver,
        "year": year,
        "payments": payments,
        "total_base": summary_data["total_base"],
        "total_bonus": summary_data["total_bonus"],
        "total_amount_paid": summary_data["total_amount_paid"],
        "months": summary_data["months"],
        "weeks": summary_data["weeks"]
    }

    buffer = io.BytesIO()
    generate_1099_draft_pdf(payload, buffer)
    buffer.seek(0)

    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', driver["full_name"])
    safe_company = re.sub(r'[^a-zA-Z0-9_-]', '_', company_name)
    filename = f"{safe_company}_1099_Statement_{safe_name}_{year}.pdf"
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.post("/drafts-1099/{driver_id}/email-statement")
def email_draft_1099_statement(
    driver_id: int,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    driver_email = (driver.get("email") or "").strip()
    if not driver_email:
        conn.close()
        err = f"Driver {driver['full_name']} does not have an email address configured. Please edit the driver profile to add their email."
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)

    c.execute("SELECT key, value FROM settings")
    settings_dict = {r["key"]: r["value"] for r in c.fetchall()}
    company_name = settings_dict.get("company_name", "Sara Express LLC")
    company_email = settings_dict.get("email", "info@saraexpress.com")
    company_addr = settings_dict.get("address_line", "Company Street Address")
    company_city_zip = settings_dict.get("city_state_zip", "City, State ZIP")

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)

    payload = {
        "company_name": company_name,
        "company_address": company_addr,
        "company_city_state_zip": company_city_zip,
        "driver": driver,
        "year": year,
        "payments": payments,
        "total_base": summary_data["total_base"],
        "total_bonus": summary_data["total_bonus"],
        "total_amount_paid": summary_data["total_amount_paid"],
        "months": summary_data["months"],
        "weeks": summary_data["weeks"]
    }

    buffer = io.BytesIO()
    generate_1099_draft_pdf(payload, buffer)
    pdf_bytes = buffer.getvalue()

    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', driver["full_name"])
    safe_company = re.sub(r'[^a-zA-Z0-9_-]', '_', company_name)
    filename = f"{safe_company}_1099_Statement_{safe_name}_{year}.pdf"

    subject = f"{company_name} - {year} 1099 Settlement Statement - {driver['full_name']}"
    body = (
        f"Dear {driver['full_name']},\n\n"
        f"Please find attached your official {year} 1099 Independent Contractor Settlement Statement "
        f"from {company_name}.\n\n"
        f"Total Amount Paid: ${float(summary_data['total_amount_paid']):,.2f}\n\n"
        f"If you have any questions regarding this statement, please contact {company_name}.\n\n"
        f"Best regards,\n"
        f"{company_name}\n"
    )

    try:
        method = send_pdf_email(
            to_addr=driver_email,
            to_name=driver["full_name"],
            subject=subject,
            body=body,
            pdf_bytes=pdf_bytes,
            filename=filename,
            from_name=company_name,
            reply_to=company_email
        )
        log_audit(
            conn, None, "EMAIL_SENT",
            f"1099 Statement ({year}) emailed to {driver_email} via {method}"
        )
        conn.commit()
        conn.close()
        msg = f"1099 Statement PDF ({year}) successfully emailed to {driver_email}!"
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&alert_msg={quote(msg)}", status_code=303)
    except EmailNotConfigured as e:
        conn.close()
        err = f"Email not configured: {str(e)}. Set BREVO_API_KEY or SMTP_PASSWORD in your environment."
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)
    except Exception as e:
        conn.close()
        err = f"Failed to send email to {driver_email}: {str(e)}"
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)


@app.get("/drafts-1099/{driver_id}/pdf-week/{week_num}")
def pdf_draft_1099_single_week(
    driver_id: int,
    week_num: int,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("SELECT key, value FROM settings")
    settings_dict = {r["key"]: r["value"] for r in c.fetchall()}
    company_name = settings_dict.get("company_name", "Sara Express LLC")
    company_addr = settings_dict.get("address_line", "Company Street Address")
    company_city_zip = settings_dict.get("city_state_zip", "City, State ZIP")

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)
    conn.close()

    selected_week = next((w for w in summary_data["weeks"] if w["week_num"] == week_num), None)
    if not selected_week:
        raise HTTPException(status_code=404, detail="Week not found")

    week_payments = [
        p for p in payments 
        if selected_week["week_start"] <= str(p.get("payment_date", "")) <= selected_week["week_end"]
    ]
    week_base = sum(float(p.get("base_payment", 0)) for p in week_payments)
    week_bonus = sum(float(p.get("bonus", 0)) for p in week_payments)

    payload = {
        "company_name": company_name,
        "company_address": company_addr,
        "company_city_state_zip": company_city_zip,
        "driver": driver,
        "year": year,
        "selected_week": selected_week,
        "week_payments": week_payments,
        "week_base": week_base,
        "week_bonus": week_bonus,
        "total_amount_paid": summary_data["total_amount_paid"]
    }

    buffer = io.BytesIO()
    generate_1099_single_week_pdf(payload, buffer)
    buffer.seek(0)

    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', driver["full_name"])
    safe_company = re.sub(r'[^a-zA-Z0-9_-]', '_', company_name)
    filename = f"{safe_company}_1099_Voucher_Week_{week_num}_{safe_name}_{year}.pdf"
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.post("/drafts-1099/{driver_id}/email-week/{week_num}")
def email_draft_1099_single_week(
    driver_id: int,
    week_num: int,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    driver_email = (driver.get("email") or "").strip()
    if not driver_email:
        conn.close()
        err = f"Driver {driver['full_name']} does not have an email address configured. Please edit the driver profile to add their email."
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)

    c.execute("SELECT key, value FROM settings")
    settings_dict = {r["key"]: r["value"] for r in c.fetchall()}
    company_name = settings_dict.get("company_name", "Sara Express LLC")
    company_email = settings_dict.get("email", "info@saraexpress.com")
    company_addr = settings_dict.get("address_line", "Company Street Address")
    company_city_zip = settings_dict.get("city_state_zip", "City, State ZIP")

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    first_start = driver.get("start_date") or None
    summary_data = calculate_1099_summaries(payments, first_start, year)

    selected_week = next((w for w in summary_data["weeks"] if w["week_num"] == week_num), None)
    if not selected_week:
        conn.close()
        raise HTTPException(status_code=404, detail="Week not found")

    week_payments = [
        p for p in payments 
        if selected_week["week_start"] <= str(p.get("payment_date", "")) <= selected_week["week_end"]
    ]
    week_base = sum(float(p.get("base_payment", 0)) for p in week_payments)
    week_bonus = sum(float(p.get("bonus", 0)) for p in week_payments)
    week_paid = float(selected_week.get("amount_paid", selected_week.get("total_paid", 0)))

    payload = {
        "company_name": company_name,
        "company_address": company_addr,
        "company_city_state_zip": company_city_zip,
        "driver": driver,
        "year": year,
        "selected_week": selected_week,
        "week_payments": week_payments,
        "week_base": week_base,
        "week_bonus": week_bonus,
        "total_amount_paid": summary_data["total_amount_paid"]
    }

    buffer = io.BytesIO()
    generate_1099_single_week_pdf(payload, buffer)
    pdf_bytes = buffer.getvalue()

    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', driver["full_name"])
    safe_company = re.sub(r'[^a-zA-Z0-9_-]', '_', company_name)
    filename = f"{safe_company}_1099_Voucher_Week_{week_num}_{safe_name}_{year}.pdf"

    subject = f"{company_name} - Week {week_num} Settlement Voucher - {driver['full_name']}"
    body = (
        f"Dear {driver['full_name']},\n\n"
        f"Please find attached your official 1099 payment voucher for Week {week_num} "
        f"({selected_week.get('week_start')} - {selected_week.get('week_end')}) from {company_name}.\n\n"
        f"Total Paid for Week: ${week_paid:,.2f}\n"
        f"YTD Total Earnings: ${float(summary_data['total_amount_paid']):,.2f}\n\n"
        f"If you have any questions regarding this voucher, please contact {company_name}.\n\n"
        f"Best regards,\n"
        f"{company_name}\n"
    )

    try:
        method = send_pdf_email(
            to_addr=driver_email,
            to_name=driver["full_name"],
            subject=subject,
            body=body,
            pdf_bytes=pdf_bytes,
            filename=filename,
            from_name=company_name,
            reply_to=company_email
        )
        log_audit(
            conn, None, "EMAIL_SENT",
            f"Week {week_num} Voucher ({year}) emailed to {driver_email} via {method}"
        )
        conn.commit()
        conn.close()
        msg = f"Week {week_num} Voucher PDF successfully emailed to {driver_email}!"
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&alert_msg={quote(msg)}", status_code=303)
    except EmailNotConfigured as e:
        conn.close()
        err = f"Email not configured: {str(e)}. Set BREVO_API_KEY or SMTP_PASSWORD in your environment."
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)
    except Exception as e:
        conn.close()
        err = f"Failed to send email to {driver_email}: {str(e)}"
        return RedirectResponse(url=f"/drafts-1099?driver_id={driver_id}&year={year}&error_msg={quote(err)}", status_code=303)


@app.get("/drafts-1099/{driver_id}/csv")
def csv_draft_1099(
    driver_id: int,
    year: int = Query(2026),
    user: dict = Depends(require_auth)
):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM drivers WHERE id = ?", (driver_id,))
    driver_row = c.fetchone()
    if not driver_row:
        conn.close()
        raise HTTPException(status_code=404, detail="Driver not found")
    driver = dict(driver_row)

    c.execute("""
        SELECT * FROM settlement_1099_payments 
        WHERE driver_id = ? AND pay_year = ?
        ORDER BY payment_date ASC
    """, (driver_id, year))
    payments = [dict(r) for r in c.fetchall()]
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Sara Express LLC", "", "", "", "1099 Settlement Draft"])
    writer.writerow(["Company Street Address"])
    writer.writerow(["City, State ZIP"])
    writer.writerow([])
    writer.writerow(["Driver", "", "", "Payment Information"])
    writer.writerow(["Name:", driver["full_name"], "", "Pay Frequency:", driver.get("pay_frequency", "Weekly")])
    writer.writerow(["Address:", f"{driver.get('address', '')} {driver.get('city', '')} {driver.get('state', '')} {driver.get('zip_code', '')}".strip(), "", "Payment Method:", driver.get("payment_method", "ACH")])
    writer.writerow([])
    writer.writerow(["Date", "Tractor", "Bonus", "payment", "Amount Paid"])
    total = 0.0
    for p in payments:
        amt = float(p.get("amount_paid", 0))
        total += amt
        writer.writerow([p.get("payment_date"), p.get("tractor_number"), p.get("bonus"), p.get("base_payment"), amt])
    writer.writerow(["TOTAL ALL PAYMENTS", "", "", "", total])
    writer.writerow([])
    writer.writerow(["This payment is not include Truck expenses"])

    output.seek(0)
    safe_name = re.sub(r'[^a-zA-Z0-9_-]', '_', driver["full_name"])
    filename = f"SARA_EXPRESS_LLC_1099_Draft_{safe_name}_{year}.csv"
    return StreamingResponse(
        io.BytesIO(output.getvalue().encode('utf-8')),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@app.get("/drafts-1099/export-excel")
def export_master_excel(user: dict = Depends(require_auth)):
    try:
        from excel_generator import create_master_excel
        excel_path = os.path.join(BASE_DIR, "SARA_EXPRESS_LLC_1099_Settlements_2026.xlsx")
        create_master_excel(excel_path)
        return FileResponse(
            excel_path,
            filename="SARA_EXPRESS_LLC_1099_Settlements_2026.xlsx",
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate Excel file: {str(e)}")


@app.get("/drafts-1099/{driver_id}/excel")
def export_driver_excel(driver_id: int, user: dict = Depends(require_auth)):
    return export_master_excel(user)


@app.get("/api/sync-data")
def api_sync_data(user: dict = Depends(require_auth)):
    conn = get_db()
    with conn:
        settings_rows = conn.execute("SELECT key, value FROM settings").fetchall()
        settings_dict = {row["key"]: row["value"] for row in settings_rows}

        drivers_rows = conn.execute("SELECT * FROM drivers").fetchall()
        drivers_list = [dict(row) for row in drivers_rows]

        settlements_rows = conn.execute("SELECT * FROM settlements").fetchall()
        settlements_list = [dict(row) for row in settlements_rows]

        loads_rows = conn.execute("SELECT * FROM settlement_loads").fetchall()
        loads_list = [dict(row) for row in loads_rows]

        deductions_rows = conn.execute("SELECT * FROM settlement_deductions").fetchall()
        deductions_list = [dict(row) for row in deductions_rows]

        payments_rows = conn.execute("SELECT * FROM settlement_1099_payments").fetchall()
        payments_list = [dict(row) for row in payments_rows]

        logs_rows = conn.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT 50").fetchall()
        logs_list = [dict(row) for row in logs_rows]

    import datetime
    return {
        "status": "success",
        "company_name": settings_dict.get("company_name", "Sara Express LLC"),
        "synced_at": datetime.datetime.utcnow().isoformat() + "Z",
        "settings": settings_dict,
        "drivers": drivers_list,
        "settlements": settlements_list,
        "settlement_loads": loads_list,
        "settlement_deductions": deductions_list,
        "payments_1099": payments_list,
        "audit_logs": logs_list
    }


@app.post("/api/restore-from-device")
async def api_restore_from_device(request: Request, user: dict = Depends(require_auth)):
    try:
        from database import USE_POSTGRES
        payload = await request.json()
        drivers = payload.get("drivers", [])
        settlements = payload.get("settlements", [])
        loads = payload.get("settlement_loads", [])
        deductions = payload.get("settlement_deductions", [])
        payments = payload.get("payments_1099", [])
        settings = payload.get("settings", {})

        conn = get_db()
        with conn:
            col_cache = {}

            def _get_cols(tbl):
                if tbl in col_cache:
                    return col_cache[tbl]
                if USE_POSTGRES:
                    rows = conn.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = ?",
                        (tbl,)
                    ).fetchall()
                    cols = {r["column_name"] for r in rows}
                else:
                    rows = conn.execute(f"PRAGMA table_info({tbl})").fetchall()
                    cols = {r["name"] for r in rows}
                col_cache[tbl] = cols
                return cols

            def _upsert_row(tbl, row_dict, defaults=None):
                cols = _get_cols(tbl)
                merged = {}
                for k, v in (defaults or {}).items():
                    if k in cols:
                        merged[k] = v
                for k, v in (row_dict or {}).items():
                    if k in cols:
                        merged[k] = v
                if not merged:
                    return
                use_cols = list(merged.keys())
                placeholders = ", ".join(["?"] * len(use_cols))
                col_list = ", ".join(use_cols)
                vals = tuple(merged[c] for c in use_cols)
                if USE_POSTGRES:
                    conflict_col = "key" if tbl == "settings" else "id"
                    update_cols = [c for c in use_cols if c != conflict_col]
                    if update_cols:
                        set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
                        sql = f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders}) ON CONFLICT ({conflict_col}) DO UPDATE SET {set_clause}"
                    else:
                        sql = f"INSERT INTO {tbl} ({col_list}) VALUES ({placeholders}) ON CONFLICT ({conflict_col}) DO NOTHING"
                    conn.execute(sql, vals)
                else:
                    conn.execute(f"INSERT OR REPLACE INTO {tbl} ({col_list}) VALUES ({placeholders})", vals)

            for k, v in settings.items():
                if USE_POSTGRES:
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                        (k, str(v))
                    )
                else:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))

            for d in drivers:
                _upsert_row("drivers", d, {
                    "default_percentage": 88.0,
                    "payment_method": "ACH",
                    "is_active": 1,
                    "operator_type": "Owner Operator",
                    "operator_percentage": 0.0,
                })

            for s in settlements:
                _upsert_row("settlements", s, {
                    "payment_method": "ACH",
                    "settlement_percentage": 88.0,
                    "status": "Draft",
                    "total_loads": 0,
                    "total_miles": 0,
                    "gross_freight": "0.00",
                    "gross_driver_earnings": "0.00",
                    "total_deductions": "0.00",
                    "net_settlement": "0.00",
                    "operator_type": "Owner Operator",
                    "operator_percentage": 0.0,
                })

            for l in loads:
                _upsert_row("settlement_loads", l, {
                    "miles": 0,
                    "gross_freight": "0.00",
                    "driver_percentage": 88.0,
                    "driver_earnings": "0.00",
                })

            for ded in deductions:
                _upsert_row("settlement_deductions", ded, {
                    "amount": "0.00",
                    "percentage": 0.0,
                    "base_amount": ded.get("amount", "0.00"),
                    "deduct_from_driver_income": 0,
                })

            for p in payments:
                _upsert_row("settlement_1099_payments", p, {
                    "base_payment": "0.00",
                    "bonus": "0.00",
                    "amount_paid": "0.00",
                    "pay_year": 2026,
                })

            if USE_POSTGRES:
                for tbl in ("drivers", "settlements", "settlement_loads", "settlement_deductions", "settlement_1099_payments"):
                    conn.execute(
                        f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), COALESCE((SELECT MAX(id) FROM {tbl}), 1), true)"
                    )

            conn.execute(
                "INSERT INTO audit_logs (action, details) VALUES (?, ?)",
                ("DEVICE_RESTORE", f"Restored {len(drivers)} drivers, {len(settlements)} settlements from device backup")
            )

        return {"status": "success", "message": f"Successfully restored data ({len(drivers)} drivers, {len(settlements)} settlements) into server"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/offline-sync")
async def api_offline_sync(request: Request, user: dict = Depends(require_auth)):
    """
    Sync queued offline actions (e.g. draft settlements with loads & deductions created while offline)
    from iPhone/device IndexedDB into the authoritative server database.
    """
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    actions = payload.get("actions", [])
    if not isinstance(actions, list):
        raise HTTPException(status_code=400, detail="actions must be a list")

    conn = get_db()
    cur = conn.cursor()
    synced = []
    errors = []

    try:
        for idx, act in enumerate(actions):
            act_type = act.get("type", "create_settlement")
            local_id = act.get("local_id")
            if act_type != "create_settlement":
                errors.append({"index": idx, "local_id": local_id, "error": f"Unsupported action type: {act_type}"})
                continue

            driver_id = act.get("driver_id")
            if not driver_id:
                errors.append({"index": idx, "local_id": local_id, "error": "Missing driver_id"})
                continue

            cur.execute("SELECT * FROM drivers WHERE id = ?", (int(driver_id),))
            driver_row = cur.fetchone()
            if not driver_row:
                errors.append({"index": idx, "local_id": local_id, "error": f"Driver ID {driver_id} not found"})
                continue

            start_clean = validate_date_str(str(act.get("period_start_date") or datetime.date.today().isoformat()))
            end_clean = validate_date_str(str(act.get("period_end_date") or datetime.date.today().isoformat()))
            settle_date_clean = validate_date_str(str(act.get("settlement_date") or datetime.date.today().isoformat()))
            payment_method = validate_text_length(str(act.get("payment_method") or driver_row["payment_method"] or "ACH"), "Payment Method", 50)
            tractor_number = validate_text_length(str(act.get("tractor_number") or driver_row["tractor_number"] or ""), "Tractor Number", 50)

            d_op_type = (driver_row["operator_type"] or "Owner Operator").strip()
            s_op_type = (act.get("operator_type") or d_op_type).strip()
            if s_op_type not in ("Owner Operator", "Percentage Operator"):
                s_op_type = d_op_type if d_op_type in ("Owner Operator", "Percentage Operator") else "Owner Operator"

            try:
                s_op_pct = float(act.get("operator_percentage") if act.get("operator_percentage") is not None else (driver_row["operator_percentage"] or 0.0))
            except (ValueError, TypeError):
                s_op_pct = float(driver_row["operator_percentage"] or 0.0)
            s_op_pct = max(0.0, min(100.0, s_op_pct))

            try:
                pct_clean = validate_percentage(float(act.get("settlement_percentage") if act.get("settlement_percentage") is not None else (driver_row["default_percentage"] or 88.0)))
            except (ValueError, TypeError):
                pct_clean = 88.0

            effective_settle_pct = 100.0 if s_op_type == "Percentage Operator" else float(pct_clean)

            # Determine unique settlement number
            req_num = str(act.get("settlement_number") or "").strip()
            if req_num and not req_num.startswith("OFFLINE-"):
                cur.execute("SELECT id FROM settlements WHERE settlement_number = ?", (req_num,))
                if cur.fetchone():
                    req_num = ""

            if not req_num or req_num.startswith("OFFLINE-"):
                year_str = settle_date_clean[:4]
                prefix = f"SET-{year_str}-"
                cur.execute("SELECT settlement_number FROM settlements WHERE settlement_number LIKE ? ORDER BY id DESC LIMIT 50", (prefix + "%",))
                existing_nums = [r["settlement_number"] for r in cur.fetchall()]
                max_seq = 0
                for en in existing_nums:
                    try:
                        seq = int(en.split("-")[-1])
                        if seq > max_seq:
                            max_seq = seq
                    except Exception:
                        pass
                seq_num = max_seq + 1
                while True:
                    candidate = f"{prefix}{seq_num:04d}"
                    cur.execute("SELECT id FROM settlements WHERE settlement_number = ?", (candidate,))
                    if not cur.fetchone():
                        req_num = candidate
                        break
                    seq_num += 1

            cur.execute("""
                INSERT INTO settlements (
                    settlement_number, driver_id, period_start_date, period_end_date, settlement_date,
                    payment_method, driver_address, driver_city, driver_state, driver_zip,
                    tractor_number, settlement_percentage, operator_type, operator_percentage, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Draft')
            """, (
                req_num,
                int(driver_id),
                start_clean,
                end_clean,
                settle_date_clean,
                payment_method,
                validate_text_length(str(driver_row["address"] or ""), "Driver Address", 200),
                validate_text_length(str(driver_row["city"] or ""), "Driver City", 100),
                validate_text_length(str(driver_row["state"] or ""), "Driver State", 50),
                validate_text_length(str(driver_row["zip_code"] or ""), "Driver ZIP", 20),
                tractor_number,
                effective_settle_pct,
                s_op_type,
                s_op_pct
            ))
            settle_id = cur.lastrowid

            # Insert offline loads
            for l in (act.get("loads") or []):
                try:
                    gf = to_decimal(l.get("gross_freight", "0"))
                except Exception:
                    gf = to_decimal("0")
                try:
                    miles = int(l.get("miles") or 0)
                except (ValueError, TypeError):
                    miles = 0
                load_num = validate_text_length(str(l.get("load_number") or "OFFLINE-LOAD"), "Load Number", 50)
                origin = validate_text_length(str(l.get("origin") or ""), "Origin", 100)
                dest = validate_text_length(str(l.get("destination") or ""), "Destination", 100)
                l_tractor = validate_text_length(str(l.get("tractor") or tractor_number or ""), "Tractor", 50)
                ship_date = str(l.get("ship_date") or settle_date_clean)
                cur.execute("""
                    INSERT INTO settlement_loads (
                        settlement_id, load_number, origin, destination, miles, tractor,
                        ship_date, gross_freight, driver_percentage, driver_earnings
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    settle_id, load_num, origin, dest, miles, l_tractor,
                    ship_date, f"{gf:.2f}", effective_settle_pct, f"{gf:.2f}"
                ))

            # Insert offline deductions
            for d in (act.get("deductions") or []):
                try:
                    amt = to_decimal(d.get("amount", "0"))
                except Exception:
                    amt = to_decimal("0")
                try:
                    dpct = float(d.get("percentage") or 0.0)
                except (ValueError, TypeError):
                    dpct = 0.0
                desc = validate_text_length(str(d.get("description") or "Deduction"), "Description", 150)
                cat = validate_text_length(str(d.get("category") or "Other"), "Category", 50)
                ddate = str(d.get("deduction_date") or settle_date_clean)
                note = validate_text_length(str(d.get("note") or "Created offline"), "Note", 200)
                ddirect = 1 if (cat == "Other Deductions" and str(d.get("deduct_from_driver_income") or "").strip().lower() in ("1", "true", "on", "yes")) else 0
                cur.execute("""
                    INSERT INTO settlement_deductions (
                        settlement_id, description, category, deduction_date, base_amount, amount, note, percentage, deduct_from_driver_income
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    settle_id, desc, cat, ddate, f"{amt:.2f}", f"{amt:.2f}", note, dpct, ddirect
                ))

            conn.commit()
            sync_settlement_financials(conn, settle_id)
            log_audit(conn, settle_id, "OFFLINE_SYNCED", f"Synced offline draft {req_num} by {user['username']}")
            synced.append({"local_id": local_id, "settlement_id": settle_id, "settlement_number": req_num})

        return {
            "status": "success",
            "synced_count": len(synced),
            "synced": synced,
            "errors": errors
        }
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e), "synced": synced, "errors": errors}
    finally:
        conn.close()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)

