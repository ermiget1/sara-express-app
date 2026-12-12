"""
Sara Express LLC - Driver Settlement Software
Financial calculations engine with exact Decimal precision.
Prevents floating-point rounding errors and enforces server-side authority.
"""

from decimal import Decimal, ROUND_HALF_UP
from typing import List, Dict, Any

CATEGORIES = [
    "Dispatch Fee",
    "ELD",
    "IFTA",
    "Insurance",
    "Trailer Rental",
    "Fuel",
    "Advances",
    "Maintenance",
    "Other Deductions"
]

def to_decimal(val) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00")
    if isinstance(val, (int, float)):
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if isinstance(val, str):
        # clean currency formatting if present
        clean = val.replace("$", "").replace(",", "").strip()
        if not clean:
            return Decimal("0.00")
        return Decimal(clean).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Decimal("0.00")

def format_currency(val) -> str:
    dec = to_decimal(val)
    return f"${dec:,.2f}"

def format_miles(val) -> str:
    try:
        m = int(val)
        return f"{m:,}"
    except (ValueError, TypeError):
        return "0"

def calculate_load_earnings(gross_freight: Any, driver_percentage: Any, operator_type: str = "Owner Operator") -> Decimal:
    """
    If operator_type is 'Percentage Operator', driver cannot have % taken from Gross Freight:
    Load earnings = 100% of Gross Freight.
    Otherwise (Owner Operator):
    Driver Earnings = Gross Freight * (Driver Percentage / 100)
    """
    gross = to_decimal(gross_freight)
    if (operator_type or "").strip().lower() == "percentage operator":
        return gross
    pct = Decimal(str(driver_percentage or 88.0))
    earnings = (gross * (pct / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return earnings

def calculate_settlement_totals(
    loads: List[Dict[str, Any]],
    deductions: List[Dict[str, Any]],
    operator_type: str = "Owner Operator",
    operator_percentage: Any = 0.0
):
    """
    Calculates total loads, total miles, total gross freight, total driver earnings,
    total deductions, category subtotals, and net settlement.
    For Percentage Operator:
      - Total Load Earnings = 100% of Gross Freight
      - Net Balance = Total Load Earnings - Total Deductions
      - GRAND TOTAL driver earning = Net Balance * (operator_percentage / 100)
    For Owner Operator:
      - Total Load Earnings = Gross Freight * driver_percentage
      - GRAND TOTAL driver earning = Total Load Earnings - Total Deductions
    """
    is_percentage_operator = ((operator_type or "").strip().lower() == "percentage operator")
    total_loads = len(loads)
    total_miles = sum(int(l.get("miles") or 0) for l in loads)
    total_gross_freight = Decimal("0.00")
    total_driver_earnings = Decimal("0.00")

    calculated_loads = []
    for l in loads:
        gross = to_decimal(l.get("gross_freight"))
        if is_percentage_operator:
            pct = Decimal("100.0")
            earnings = gross
        else:
            pct = Decimal(str(l.get("driver_percentage") or 88.0))
            earnings = calculate_load_earnings(gross, pct, operator_type)
        total_gross_freight += gross
        total_driver_earnings += earnings
        calculated_loads.append({
            **l,
            "gross_freight": str(gross),
            "driver_percentage": float(pct),
            "driver_earnings": str(earnings)
        })

    category_subtotals = {cat: Decimal("0.00") for cat in CATEGORIES}
    total_deductions = Decimal("0.00")
    shared_deductions = Decimal("0.00")
    direct_driver_deductions = Decimal("0.00")
    calculated_deductions = []

    for d in deductions:
        pct_val = d.get("percentage")
        try:
            pct_dec = Decimal(str(pct_val)) if pct_val not in (None, "") else Decimal("0")
        except Exception:
            pct_dec = Decimal("0")
        cat = d.get("category") or "Other Deductions"

        raw_direct = d.get("deduct_from_driver_income")
        is_direct_driver = (
            raw_direct is True
            or str(raw_direct or "").strip().lower() in ("1", "true", "on", "yes")
        )

        base_amt = to_decimal(d.get("base_amount"))
        if base_amt <= Decimal("0.00") and d.get("amount"):
            base_amt = to_decimal(d.get("amount"))

        if cat == "Dispatch Fee":
            if pct_dec > Decimal("0"):
                amt = (total_gross_freight * (pct_dec / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                amt = to_decimal(d.get("amount"))
                base_amt = amt
        else:
            if pct_dec > Decimal("0"):
                amt = (base_amt * (pct_dec / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                amt = base_amt

        if cat not in category_subtotals:
            cat = "Other Deductions"
        category_subtotals[cat] += amt
        total_deductions += amt
        if is_direct_driver:
            direct_driver_deductions += amt
        else:
            shared_deductions += amt
        calculated_deductions.append({
            **d,
            "category": cat,
            "base_amount": str(base_amt),
            "percentage": float(pct_dec),
            "amount": str(amt),
            "deduct_from_driver_income": 1 if is_direct_driver else 0
        })

    net_before_operator = (total_driver_earnings - shared_deductions).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if is_percentage_operator:
        try:
            op_pct = Decimal(str(operator_percentage or 0.0))
        except Exception:
            op_pct = Decimal("0.0")
        operator_share_earnings = (net_before_operator * (op_pct / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net_settlement = (operator_share_earnings - direct_driver_deductions).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    else:
        op_pct = Decimal("0.0")
        operator_share_earnings = net_before_operator
        net_settlement = (net_before_operator - direct_driver_deductions).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "total_loads": total_loads,
        "total_miles": total_miles,
        "gross_freight": str(total_gross_freight),
        "gross_driver_earnings": str(total_driver_earnings),
        "shared_deductions": str(shared_deductions),
        "direct_driver_deductions": str(direct_driver_deductions),
        "total_deductions": str(total_deductions),
        "net_before_operator": str(net_before_operator),
        "operator_share_earnings": str(operator_share_earnings),
        "operator_type": "Percentage Operator" if is_percentage_operator else "Owner Operator",
        "operator_percentage": float(op_pct),
        "net_settlement": str(net_settlement),
        "category_subtotals": {k: str(v) for k, v in category_subtotals.items()},
        "calculated_loads": calculated_loads,
        "calculated_deductions": calculated_deductions
    }
