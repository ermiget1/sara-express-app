import os
import sqlite3
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

DB_PATH = os.path.join(os.path.dirname(__file__), "settlements.db")

def create_master_excel(output_path=None):
    if output_path is None:
        output_path = os.path.join(os.path.dirname(__file__), "SARA_EXPRESS_LLC_1099_Settlements_2026.xlsx")
    
    wb = openpyxl.Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    # Styles
    navy_header_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    gold_accent_fill = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")
    gray_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    total_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    font_title = Font(name="Calibri", size=16, bold=True, color="1B365D")
    font_subtitle = Font(name="Calibri", size=11, bold=True, color="475569")
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=11, bold=True, color="0F172A")
    font_regular = Font(name="Calibri", size=11, color="1E293B")
    font_currency = Font(name="Calibri", size=11, color="0F172A")
    font_currency_bold = Font(name="Calibri", size=11, bold=True, color="0F172A")

    thin_border_side = Side(style='thin', color="CBD5E1")
    thick_bottom_side = Side(style='medium', color="1B365D")
    double_bottom_side = Side(style='double', color="0F172A")

    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    total_border = Border(top=thin_border_side, bottom=double_bottom_side)

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # ==========================================
    # SHEET 1: COMPANY SUMMARY
    # ==========================================
    ws_sum = wb.create_sheet(title="Company Summary")
    ws_sum.views.sheetView[0].showGridLines = True

    ws_sum["A1"] = "Sara Express LLC - TRUCKING & TRANSPORTATION"
    ws_sum["A1"].font = font_title
    ws_sum["A2"] = "Company Street Address, City, State ZIP"
    ws_sum["A2"].font = font_subtitle
    ws_sum["A3"] = "1099 DRIVER SETTLEMENT & PAYMENT MASTER SUMMARY - 2026"
    ws_sum["A3"].font = Font(name="Calibri", size=12, bold=True, color="0F172A")

    headers_sum = ["Driver Name", "Tractor #", "Pay Frequency", "Address", "Total Payments", "Total Amount Paid"]
    for col_idx, h in enumerate(headers_sum, 1):
        cell = ws_sum.cell(row=5, column=col_idx, value=h)
        cell.fill = navy_header_fill
        cell.font = font_header
        cell.alignment = align_center

    c.execute("""
        SELECT d.id, d.full_name, d.tractor_number, d.payment_method, d.address, d.city, d.state, d.zip_code,
               COUNT(p.id) as payment_count,
               COALESCE(SUM(CAST(p.amount_paid AS REAL)), 0) as total_paid
        FROM drivers d
        LEFT JOIN settlement_1099_payments p ON d.id = p.driver_id
        GROUP BY d.id
        ORDER BY d.id
    """)
    drivers_summary = c.fetchall()

    row_cursor = 6
    for d in drivers_summary:
        parts = [str(p) for p in [d[4], d[5], d[6], d[7]] if p and str(p) != 'None']
        addr = ", ".join(parts) if parts else "Denver / Aurora, CO"
        ws_sum.cell(row=row_cursor, column=1, value=d[1]).font = font_bold
        ws_sum.cell(row=row_cursor, column=2, value=d[2] or "17").alignment = align_center
        ws_sum.cell(row=row_cursor, column=3, value="Weekly").alignment = align_center
        ws_sum.cell(row=row_cursor, column=4, value=addr)
        
        c_count = ws_sum.cell(row=row_cursor, column=5, value=d[8])
        c_count.alignment = align_center
        c_count.font = font_regular

        c_paid = ws_sum.cell(row=row_cursor, column=6, value=d[9])
        c_paid.number_format = "$#,##0.00"
        c_paid.font = font_currency_bold
        c_paid.alignment = align_right

        for c_idx in range(1, 7):
            ws_sum.cell(row=row_cursor, column=c_idx).border = cell_border
        row_cursor += 1

    # Total row
    ws_sum.cell(row=row_cursor, column=1, value="TOTAL ALL DRIVERS").font = font_bold
    ws_sum.cell(row=row_cursor, column=5, value=f"=SUM(E6:E{row_cursor-1})").alignment = align_center
    ws_sum.cell(row=row_cursor, column=5).font = font_bold

    total_cell = ws_sum.cell(row=row_cursor, column=6, value=f"=SUM(F6:F{row_cursor-1})")
    total_cell.number_format = "$#,##0.00"
    total_cell.font = Font(name="Calibri", size=12, bold=True, color="1B365D")
    total_cell.alignment = align_right

    for c_idx in range(1, 7):
        ws_sum.cell(row=row_cursor, column=c_idx).border = total_border
        ws_sum.cell(row=row_cursor, column=c_idx).fill = total_fill

    # ==========================================
    # HELPER FUNCTION FOR DRIVER 1099 DRAFT
    # ==========================================
    def build_driver_draft_sheet(driver_name, sheet_title):
        ws = wb.create_sheet(title=sheet_title)
        ws.views.sheetView[0].showGridLines = True

        c.execute("SELECT id, full_name, tractor_number, address, city, state, zip_code FROM drivers WHERE full_name LIKE ?", (f"%{driver_name}%",))
        driver_row = c.fetchone()
        if not driver_row:
            return

        drv_id, drv_name, tractor, addr, city, state, zip_c = driver_row
        full_addr = f"{addr or ''} {city or ''}, {state or ''} {zip_c or ''}".strip()

        # Company Header
        ws["A1"] = "Sara Express LLC"
        ws["A1"].font = font_title
        ws["E1"] = "1099 Settlement Draft"
        ws["E1"].font = Font(name="Calibri", size=14, bold=True, color="1B365D")
        ws["E1"].alignment = align_right

        ws["A2"] = "Company Street Address"
        ws["A2"].font = font_regular
        ws["A3"] = "City, State ZIP"
        ws["A3"].font = font_regular

        # Driver Information Block
        ws["A5"] = "Driver Information"
        ws["A5"].font = font_subtitle
        ws["D5"] = "Payment Information"
        ws["D5"].font = font_subtitle

        ws["A6"] = "Name:"
        ws["A6"].font = font_bold
        ws["B6"] = drv_name
        ws["B6"].font = font_bold

        ws["D6"] = "Pay Frequency:"
        ws["D6"].font = font_bold
        ws["E6"] = "Weekly"

        ws["A7"] = "Address:"
        ws["A7"].font = font_bold
        ws["B7"] = full_addr if full_addr else "Denver / Aurora, CO"

        ws["D7"] = "Payment Method:"
        ws["D7"].font = font_bold
        ws["E7"] = "ACH Direct Deposit"

        # Table Header
        table_headers = ["Date", "Tractor", "Bonus", "Base Payment", "Amount Paid", "Notes"]
        for c_idx, th in enumerate(table_headers, 1):
            cell = ws.cell(row=9, column=c_idx, value=th)
            cell.fill = navy_header_fill
            cell.font = font_header
            cell.alignment = align_center

        c.execute("""
            SELECT payment_date, tractor_number, bonus, base_payment, amount_paid, notes
            FROM settlement_1099_payments
            WHERE driver_id = ?
            ORDER BY payment_date
        """, (drv_id,))
        payments = c.fetchall()

        curr_row = 10
        start_row = curr_row
        for p in payments:
            p_date, p_trac, p_bonus, p_base, p_amt, p_notes = p
            ws.cell(row=curr_row, column=1, value=p_date).alignment = align_center
            ws.cell(row=curr_row, column=2, value=p_trac or "17").alignment = align_center
            
            c_bon = ws.cell(row=curr_row, column=3, value=float(p_bonus or 0))
            c_bon.number_format = "$#,##0.00"
            c_bon.alignment = align_right

            c_bas = ws.cell(row=curr_row, column=4, value=float(p_base or 0))
            c_bas.number_format = "$#,##0.00"
            c_bas.alignment = align_right

            c_amt = ws.cell(row=curr_row, column=5, value=f"=C{curr_row}+D{curr_row}")
            c_amt.number_format = "$#,##0.00"
            c_amt.alignment = align_right
            c_amt.font = font_currency_bold

            ws.cell(row=curr_row, column=6, value=p_notes or "")

            for c_idx in range(1, 7):
                ws.cell(row=curr_row, column=c_idx).border = cell_border
            curr_row += 1

        end_row = curr_row - 1 if curr_row > start_row else start_row

        # Total row
        ws.cell(row=curr_row, column=1, value="TOTAL ALL PAYMENTS").font = font_bold
        ws.cell(row=curr_row, column=3, value=f"=SUM(C{start_row}:C{end_row})").number_format = "$#,##0.00"
        ws.cell(row=curr_row, column=3).alignment = align_right
        ws.cell(row=curr_row, column=3).font = font_bold

        ws.cell(row=curr_row, column=4, value=f"=SUM(D{start_row}:D{end_row})").number_format = "$#,##0.00"
        ws.cell(row=curr_row, column=4).alignment = align_right
        ws.cell(row=curr_row, column=4).font = font_bold

        total_paid_cell = ws.cell(row=curr_row, column=5, value=f"=SUM(E{start_row}:E{end_row})")
        total_paid_cell.number_format = "$#,##0.00"
        total_paid_cell.alignment = align_right
        total_paid_cell.font = Font(name="Calibri", size=12, bold=True, color="1B365D")

        for c_idx in range(1, 7):
            ws.cell(row=curr_row, column=c_idx).border = total_border
            ws.cell(row=curr_row, column=c_idx).fill = total_fill

        # Footnote
        curr_row += 2
        ws.cell(row=curr_row, column=1, value="Notice: This payment does not include Truck expenses.").font = Font(name="Calibri", size=10, italic=True, color="64748B")

        # Auto-fit columns
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

    # Dynamically build sheets for any active drivers in the database
    c.execute("SELECT id, full_name, tractor_number, address, city, state, zip_code FROM drivers WHERE is_active = 1")
    active_drivers = c.fetchall()
    for d_row in active_drivers:
        d_name = d_row[1]
        sheet_title = f"{d_name[:20]} 1099 Draft"
        build_driver_draft_sheet(d_name, sheet_title)

    # ==========================================
    # HELPER FUNCTION FOR 52-WEEK SUMMARY
    # ==========================================
    def build_weekly_sheet(driver_name, sheet_title, start_date_str):
        from datetime import datetime, timedelta
        ws = wb.create_sheet(title=sheet_title)
        ws.views.sheetView[0].showGridLines = True

        ws["A1"] = f"{driver_name.upper()} — WEEKLY PAYMENT SUMMARY"
        ws["A1"].font = font_title
        ws["A2"] = "Pay Year: 2026 | Weekly Cycle (52 Weeks)"
        ws["A2"].font = font_subtitle

        headers_wk = ["Week #", "Week Start", "Week End", "Total Paid", "Cumulative (YTD)"]
        for c_idx, h in enumerate(headers_wk, 1):
            cell = ws.cell(row=4, column=c_idx, value=h)
            cell.fill = navy_header_fill
            cell.font = font_header
            cell.alignment = align_center

        # Fetch payments mapped to week
        c.execute("SELECT id FROM drivers WHERE full_name LIKE ?", (f"%{driver_name}%",))
        d_row = c.fetchone()
        drv_id = d_row[0] if d_row else None

        payments_dict = {}
        if drv_id:
            c.execute("SELECT payment_date, amount_paid FROM settlement_1099_payments WHERE driver_id = ?", (drv_id,))
            for p_d, p_a in c.fetchall():
                payments_dict[p_d] = float(p_a)

        cur_start = datetime.strptime(start_date_str, "%Y-%m-%d")
        r = 5
        start_r = r
        for wk in range(1, 53):
            cur_end = cur_start + timedelta(days=6)
            ws.cell(row=r, column=1, value=wk).alignment = align_center
            ws.cell(row=r, column=2, value=cur_start.strftime("%Y-%m-%d")).alignment = align_center
            ws.cell(row=r, column=3, value=cur_end.strftime("%Y-%m-%d")).alignment = align_center

            # Find matching payment
            wk_paid = 0.0
            for d_str, amt in payments_dict.items():
                p_dt = datetime.strptime(d_str, "%Y-%m-%d")
                if cur_start <= p_dt <= cur_end:
                    wk_paid += amt

            cell_paid = ws.cell(row=r, column=4, value=wk_paid)
            cell_paid.number_format = "$#,##0.00"
            cell_paid.alignment = align_right

            if r == start_r:
                cell_ytd = ws.cell(row=r, column=5, value=f"=D{r}")
            else:
                cell_ytd = ws.cell(row=r, column=5, value=f"=E{r-1}+D{r}")
            cell_ytd.number_format = "$#,##0.00"
            cell_ytd.alignment = align_right

            for c_idx in range(1, 6):
                ws.cell(row=r, column=c_idx).border = cell_border

            cur_start = cur_start + timedelta(days=7)
            r += 1

        end_r = r - 1
        # Total Row
        ws.cell(row=r, column=1, value="TOTAL FOR YEAR").font = font_bold
        total_wk = ws.cell(row=r, column=4, value=f"=SUM(D{start_r}:D{end_r})")
        total_wk.number_format = "$#,##0.00"
        total_wk.alignment = align_right
        total_wk.font = Font(name="Calibri", size=11, bold=True, color="1B365D")

        ytd_final = ws.cell(row=r, column=5, value=f"=E{end_r}")
        ytd_final.number_format = "$#,##0.00"
        ytd_final.alignment = align_right
        ytd_final.font = Font(name="Calibri", size=11, bold=True, color="1B365D")

        for c_idx in range(1, 6):
            ws.cell(row=r, column=c_idx).border = total_border
            ws.cell(row=r, column=c_idx).fill = total_fill

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 15)

    build_weekly_sheet("Selamu Desalegn", "Selamu Weekly Summary", "2026-06-13")
    build_weekly_sheet("Ermyas", "Ermyas Weekly Summary", "2026-01-05")

    # ==========================================
    # HELPER FUNCTION FOR MONTHLY/YEARLY REPORT
    # ==========================================
    def build_yearly_sheet(driver_name, sheet_title):
        ws = wb.create_sheet(title=sheet_title)
        ws.views.sheetView[0].showGridLines = True

        ws["A1"] = f"{driver_name.upper()} — YEARLY REPORT"
        ws["A1"].font = font_title
        ws["A2"] = "Pay Year: 2026 | Monthly Aggregation"
        ws["A2"].font = font_subtitle

        ws.cell(row=4, column=1, value="Month").fill = navy_header_fill
        ws.cell(row=4, column=1).font = font_header
        ws.cell(row=4, column=1).alignment = align_left

        ws.cell(row=4, column=2, value="Total Paid").fill = navy_header_fill
        ws.cell(row=4, column=2).font = font_header
        ws.cell(row=4, column=2).alignment = align_right

        months = [
            ("January", "01"), ("February", "02"), ("March", "03"),
            ("April", "04"), ("May", "05"), ("June", "06"),
            ("July", "07"), ("August", "08"), ("September", "09"),
            ("October", "10"), ("November", "11"), ("December", "12")
        ]

        c.execute("SELECT id FROM drivers WHERE full_name LIKE ?", (f"%{driver_name}%",))
        d_row = c.fetchone()
        drv_id = d_row[0] if d_row else None

        month_totals = {m[1]: 0.0 for m in months}
        if drv_id:
            c.execute("""
                SELECT SUBSTR(payment_date, 6, 2) as mth, SUM(CAST(amount_paid AS REAL))
                FROM settlement_1099_payments
                WHERE driver_id = ?
                GROUP BY mth
            """, (drv_id,))
            for m_str, amt in c.fetchall():
                if m_str in month_totals:
                    month_totals[m_str] = float(amt)

        r = 5
        start_r = r
        for m_name, m_num in months:
            ws.cell(row=r, column=1, value=m_name).font = font_regular
            amt_cell = ws.cell(row=r, column=2, value=month_totals[m_num])
            amt_cell.number_format = "$#,##0.00"
            amt_cell.font = font_regular
            amt_cell.alignment = align_right

            ws.cell(row=r, column=1).border = cell_border
            ws.cell(row=r, column=2).border = cell_border
            r += 1

        end_r = r - 1
        ws.cell(row=r, column=1, value="TOTAL FOR YEAR").font = font_bold
        total_cell = ws.cell(row=r, column=2, value=f"=SUM(B{start_r}:B{end_r})")
        total_cell.number_format = "$#,##0.00"
        total_cell.font = Font(name="Calibri", size=12, bold=True, color="1B365D")
        total_cell.alignment = align_right

        ws.cell(row=r, column=1).border = total_border
        ws.cell(row=r, column=2).border = total_border
        ws.cell(row=r, column=1).fill = total_fill
        ws.cell(row=r, column=2).fill = total_fill

        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 20

    for d_row in active_drivers:
        d_name = d_row[1]
        build_weekly_sheet(d_name, f"{d_name[:18]} Weekly", None)
        build_yearly_sheet(d_name, f"{d_name[:18]} Yearly")

    # Auto-adjust column widths for company summary sheet
    for col in ws_sum.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = get_column_letter(col[0].column)
        ws_sum.column_dimensions[col_letter].width = max(max_len + 3, 16)

    conn.close()

    wb.save(output_path)
    print(f"Master Excel generated successfully: {output_path}")
    return output_path


def create_weekly_settlements_excel(settlements_list, company_name="Msell Transport LLC", output_stream=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Weekly Settlements"

    try:
        ws.views.sheetView[0].showGridLines = True
    except Exception:
        pass

    navy_fill = PatternFill(start_color="0B2545", end_color="0B2545", fill_type="solid")
    total_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    font_title = Font(name="Calibri", size=15, bold=True, color="0B2545")
    font_sub = Font(name="Calibri", size=10, italic=True, color="64748B")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True)
    font_data = Font(name="Calibri", size=10)
    thin_border = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )

    ws.merge_cells("A1:O1")
    ws["A1"] = f"{company_name.upper()} - WEEKLY SETTLEMENTS REPORT"
    ws["A1"].font = font_title
    ws["A1"].alignment = Alignment(vertical="center")

    ws.merge_cells("A2:O2")
    from datetime import date
    ws["A2"] = f"Generated on {date.today().strftime('%B %d, %Y')} | Total Settlements: {len(settlements_list)}"
    ws["A2"].font = font_sub
    ws["A2"].alignment = Alignment(vertical="center")

    headers = [
        "Settlement #", "Driver Name", "Operator Type", "Share / Rate %", "Tractor #",
        "Period Start", "Period End", "Settlement Date", "Loads",
        "Gross Freight", "Deductions", "Net Driver Pay", "Status", "Payment Date", "Ref / Check #"
    ]

    header_row = 4
    for col_idx, h in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=col_idx, value=h)
        c.fill = navy_fill
        c.font = font_hdr
        c.alignment = Alignment(horizontal="center" if "Date" in h or h in ("Settlement #", "Tractor #", "Status", "Loads", "Share / Rate %") else "left", vertical="center")
        c.border = thin_border
    ws.row_dimensions[header_row].height = 24

    r = 5
    tot_loads = 0
    tot_gross = 0.0
    tot_ded = 0.0
    tot_net = 0.0

    for s in settlements_list:
        gross_val = float(s.get("gross_freight") or 0.0)
        ded_val = float(s.get("total_deductions") or 0.0)
        net_val = float(s.get("net_settlement") or 0.0)
        loads_val = int(s.get("total_loads") or 0)

        tot_loads += loads_val
        tot_gross += gross_val
        tot_ded += ded_val
        tot_net += net_val

        op_type = s.get("operator_type") or "Owner Operator"
        rate_str = f"{s.get('operator_percentage')}%" if op_type == "Percentage Operator" else f"{s.get('settlement_percentage')}%"

        row_vals = [
            s.get("settlement_number") or "",
            s.get("driver_name") or "",
            op_type,
            rate_str,
            s.get("tractor_number") or "-",
            s.get("period_start_date") or "",
            s.get("period_end_date") or "",
            s.get("settlement_date") or "",
            loads_val,
            gross_val,
            ded_val,
            net_val,
            (s.get("status") or "Draft").upper(),
            s.get("payment_date") or "-",
            s.get("payment_reference") or "-"
        ]

        for col_idx, val in enumerate(row_vals, 1):
            cell = ws.cell(row=r, column=col_idx, value=val)
            cell.font = font_data
            cell.border = thin_border
            if col_idx in (10, 11, 12):
                cell.number_format = "$#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_idx == 9:
                cell.alignment = Alignment(horizontal="right")
            elif col_idx in (1, 3, 4, 5, 6, 7, 8, 13, 14, 15):
                cell.alignment = Alignment(horizontal="center")
            else:
                cell.alignment = Alignment(horizontal="left")

        ws.row_dimensions[r].height = 20
        r += 1

    # Totals Row
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    tot_label = ws.cell(row=r, column=1, value="TOTALS")
    tot_label.font = font_bold
    tot_label.alignment = Alignment(horizontal="right", vertical="center")

    tot_loads_cell = ws.cell(row=r, column=9, value=tot_loads)
    tot_loads_cell.font = font_bold
    tot_loads_cell.alignment = Alignment(horizontal="right")

    tot_gross_cell = ws.cell(row=r, column=10, value=tot_gross)
    tot_gross_cell.font = font_bold
    tot_gross_cell.number_format = "$#,##0.00"
    tot_gross_cell.alignment = Alignment(horizontal="right")

    tot_ded_cell = ws.cell(row=r, column=11, value=tot_ded)
    tot_ded_cell.font = font_bold
    tot_ded_cell.number_format = "$#,##0.00"
    tot_ded_cell.alignment = Alignment(horizontal="right")

    tot_net_cell = ws.cell(row=r, column=12, value=tot_net)
    tot_net_cell.font = font_bold
    tot_net_cell.number_format = "$#,##0.00"
    tot_net_cell.alignment = Alignment(horizontal="right")

    for c_i in range(1, 16):
        cell = ws.cell(row=r, column=c_i)
        cell.fill = total_fill
        cell.border = thin_border
    ws.row_dimensions[r].height = 22

    for col in ws.columns:
        max_len = max(len(str(c.value or '')) for c in col)
        col_letter = get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    if output_stream:
        wb.save(output_stream)
        return output_stream
    return wb

if __name__ == "__main__":
    create_master_excel()
