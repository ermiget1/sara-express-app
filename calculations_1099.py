"""
Sara Express LLC - 1099 Settlement Draft Calculations
Handles weekly summary breakdowns (Weeks 1 to 52) and monthly yearly reports.
"""

from datetime import datetime, timedelta, date
from decimal import Decimal, ROUND_HALF_UP
import calendar

def quantize_currency(val) -> Decimal:
    if val is None:
        return Decimal("0.00")
    if not isinstance(val, Decimal):
        val = Decimal(str(val))
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def calculate_1099_summaries(payments: list, first_week_start: str = None, year: int = 2026):
    """
    Computes:
    1. Total Base, Total Bonus, Total Paid across payments
    2. 52-week Weekly Payment Summary with Week #, Week Start, Week End, Total Paid, Cumulative YTD
    3. 12-month Yearly Report (January to December)
    """
    total_base = Decimal("0.00")
    total_bonus = Decimal("0.00")
    total_amount_paid = Decimal("0.00")

    for p in payments:
        total_base += quantize_currency(p.get("base_payment", 0))
        total_bonus += quantize_currency(p.get("bonus", 0))
        total_amount_paid += quantize_currency(p.get("amount_paid", 0))

    if not first_week_start:
        if payments:
            first_p = min(p["payment_date"] for p in payments)
            first_week_start = first_p
        else:
            first_week_start = f"{year}-01-01"

    try:
        start_dt = datetime.strptime(first_week_start, "%Y-%m-%d").date()
    except Exception:
        start_dt = date(year, 1, 1)

    weeks = []
    cumulative = Decimal("0.00")

    for w_idx in range(1, 53):
        w_start = start_dt + timedelta(days=(w_idx - 1) * 7)
        w_end = w_start + timedelta(days=6)
        w_start_str = w_start.strftime("%Y-%m-%d")
        w_end_str = w_end.strftime("%Y-%m-%d")

        week_paid = Decimal("0.00")
        week_payments = []
        for p in payments:
            p_date_str = str(p.get("payment_date", ""))
            if w_start_str <= p_date_str <= w_end_str:
                week_paid += quantize_currency(p.get("amount_paid", 0))
                week_payments.append(p)

        cumulative += week_paid
        weeks.append({
            "week_num": w_idx,
            "week_start": w_start_str,
            "week_end": w_end_str,
            "total_paid": week_paid,
            "cumulative": cumulative,
            "payments": week_payments,
            "has_payment": len(week_payments) > 0,
            "first_payment": week_payments[0] if week_payments else None
        })

    months = []
    for m in range(1, 13):
        m_name = calendar.month_name[m]
        m_total = Decimal("0.00")
        for p in payments:
            p_date_str = str(p.get("payment_date", ""))
            if p_date_str.startswith(f"{year}-{m:02d}"):
                m_total += quantize_currency(p.get("amount_paid", 0))
        months.append({
            "month_num": m,
            "month_name": m_name,
            "total_paid": m_total
        })

    return {
        "total_base": total_base,
        "total_bonus": total_bonus,
        "total_amount_paid": total_amount_paid,
        "first_week_start": first_week_start,
        "weeks": weeks,
        "months": months,
        "total_for_year": total_amount_paid
    }
