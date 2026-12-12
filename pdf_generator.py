"""
Sara Express LLC - Driver Settlement Software
PDF Generator using ReportLab.
Produces professional, pixel-perfect 8.5 x 11 inch US Letter settlement sheets and yearly reports
matching the Sara Express LLC brand and template layout.
"""

import os
from decimal import Decimal
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether, HRFlowable
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch

from calculations import format_currency, format_miles, to_decimal, CATEGORIES

# Brand Colors
NAVY = colors.HexColor("#0B2545")
DARK_BLUE = colors.HexColor("#133C55")
LIGHT_NAVY = colors.HexColor("#1D4E89")
ICE_BLUE = colors.HexColor("#EBF2FA")
SLATE_GRAY = colors.HexColor("#556B82")
BORDER_GRAY = colors.HexColor("#C0C7D0")
HEADER_BG = colors.HexColor("#E2E8F0")
ALT_ROW_BG = colors.HexColor("#F8FAFC")
WHITE = colors.white
TEXT_DARK = colors.HexColor("#1E293B")
GREEN_NET = colors.HexColor("#065F46")
GREEN_BG = colors.HexColor("#D1FAE5")

def get_logo_path():
    p = os.path.join(os.path.dirname(__file__), "static", "logo.png")
    if os.path.exists(p):
        return p
    return None

def fmt_amount(val):
    if val is None or val == "":
        return "0.00"
    try:
        f = float(val)
        return f"{f:,.2f}"
    except Exception:
        return str(val)

def fmt_neg(val):
    if val is None or val == "":
        return "-0.00"
    try:
        f = abs(float(val))
        return f"-{f:,.2f}"
    except Exception:
        return f"-{val}"

def fmt_date(d):
    if not d or str(d).upper() in ("NONE", "N/A", ""):
        return "N/A"
    try:
        from datetime import datetime
        dt = datetime.strptime(str(d)[:10], "%Y-%m-%d")
        return dt.strftime("%m/%d/%Y")
    except Exception:
        return str(d)

def generate_settlement_pdf(settlement_data: dict, output_stream):
    """
    Builds a professional 8.5x11 inch US Letter settlement statement PDF
    matching the TransportPro industry layout.
    """
    doc = SimpleDocTemplate(
        output_stream,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        textColor=colors.black,
        alignment=1 # Center
    )
    title_sub_style = ParagraphStyle(
        'DocTitleSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12,
        leading=15,
        textColor=colors.black,
        alignment=1
    )
    company_style = ParagraphStyle(
        'CompanyInfo',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.black
    )
    company_bold = ParagraphStyle(
        'CompanyBold',
        parent=company_style,
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=12.5,
        textColor=colors.black
    )
    box_header_style = ParagraphStyle(
        'BoxHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        textColor=colors.black
    )
    cell_text = ParagraphStyle(
        'CellTxt',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.8,
        leading=10,
        textColor=colors.black
    )
    cell_bold = ParagraphStyle(
        'CellBold',
        parent=cell_text,
        fontName='Helvetica-Bold'
    )
    cell_right = ParagraphStyle(
        'CellRight',
        parent=cell_text,
        alignment=2
    )
    cell_right_bold = ParagraphStyle(
        'CellRightBold',
        parent=cell_bold,
        alignment=2
    )
    cell_center = ParagraphStyle(
        'CellCenter',
        parent=cell_text,
        alignment=1
    )

    elements = []
    s = settlement_data

    # 1. Header: Company Info (left), Title (center), Logo (right)
    logo_path = get_logo_path()
    logo_img = Image(logo_path, width=1.75*inch, height=0.55*inch) if logo_path else Paragraph("", cell_text)

    comp_info = [
        Paragraph("<b>Sara Express LLC</b>", company_bold),
        Paragraph("Company Street Address", company_style),
        Paragraph("City, State ZIP", company_style),
    ]

    status_str = str(s.get("status", "DRAFT")).upper()
    header_title = [
        Paragraph(f"<b>{s.get('operator_type', 'Owner Operator')} Settlement -</b>", title_style),
        Paragraph(f"<b>{status_str}</b>", title_sub_style),
    ]

    header_table = Table([[comp_info, header_title, logo_img]], colWidths=[2.3*inch, 3.2*inch, 2.0*inch])
    header_table.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (2,0), (2,0), 'RIGHT'),
    ]))
    elements.append(header_table)
    elements.append(Spacer(1, 10))

    # 2. Driver & Settlement Info (Two outer/inner boxes)
    driver_name = str(s.get("driver_name") or "").upper()
    driver_addr = str(s.get("driver_address") or "").upper()
    city_st = f"{s.get('driver_city') or ''}, {s.get('driver_state') or ''} {s.get('driver_zip') or ''}".strip(", ").upper()

    driver_inner = Table([
        [Paragraph(f"<b>{driver_name}</b>", cell_text)],
        [Paragraph(driver_addr, cell_text)],
        [Paragraph(city_st, cell_text)]
    ], colWidths=[3.4*inch])
    driver_inner.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#777777")),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
    ]))

    driver_outer = Table([
        [Paragraph(f"<b>{s.get('operator_type', 'Owner Operator')}</b>", box_header_style)],
        [driver_inner]
    ], colWidths=[3.6*inch])
    driver_outer.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))

    settle_num = str(s.get("settlement_number", ""))
    settle_date = fmt_date(s.get("settlement_date"))
    pay_method = str(s.get("payment_method", "ACH"))

    settle_inner = Table([
        [Paragraph(f"Settlement #: <b>{settle_num}</b>", cell_text)],
        [Paragraph(f"Settlement Date: {settle_date}", cell_text)],
        [Paragraph(f"Payment Method: {pay_method}", cell_text)]
    ], colWidths=[3.4*inch])
    settle_inner.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 0.5, colors.HexColor("#777777")),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
    ]))

    settle_outer = Table([
        [Paragraph("<b>Settlement Information</b>", box_header_style)],
        [settle_inner]
    ], colWidths=[3.6*inch])
    settle_outer.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))

    top_section = Table([[driver_outer, settle_outer]], colWidths=[3.75*inch, 3.75*inch])
    top_section.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(top_section)
    elements.append(Spacer(1, 12))

    # 3. Loads Table
    loads = s.get("loads", [])
    load_headers = ["Load #", "Origin", "Destination", "Miles", "Tractor", "Ship Date", "", ""]
    load_rows = [[Paragraph(f"<b>{h}</b>", cell_bold if i < 3 else (cell_center if i in [3,4] else cell_bold)) for i, h in enumerate(load_headers)]]

    for l in loads:
        row = [
            Paragraph(str(l.get("load_number","")), cell_text),
            Paragraph(str(l.get("origin") or ""), cell_text),
            Paragraph(str(l.get("destination") or ""), cell_text),
            Paragraph(str(l.get("miles", 0)), cell_center),
            Paragraph(str(l.get("tractor") or ""), cell_center),
            Paragraph(fmt_date(l.get("ship_date")), cell_text),
            Paragraph(f"Freight Earning {fmt_amount(l.get('gross_freight', 0))} @ {l.get('driver_percentage', 88.0)}%", cell_text),
            Paragraph(fmt_amount(l.get("driver_earnings", 0)), cell_right),
        ]
        load_rows.append(row)

    if not loads:
        load_rows.append([Paragraph("No loads entered for this settlement period.", cell_text)] + [Paragraph("", cell_text)]*7)

    # Loads total row
    loads_total_row = [
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("<b>Total:</b>", cell_right_bold),
        Paragraph(f"<b>{fmt_amount(s.get('gross_driver_earnings', 0))}</b>", cell_right_bold),
    ]
    load_rows.append(loads_total_row)

    loads_table = Table(load_rows, colWidths=[0.7*inch, 1.25*inch, 1.25*inch, 0.55*inch, 0.6*inch, 0.75*inch, 1.6*inch, 0.8*inch])
    loads_table.setStyle(TableStyle([
        ('LINEABOVE', (0,0), (-1,0), 1, colors.black),
        ('LINEBELOW', (0,0), (-1,0), 1, colors.black),
        ('LINEABOVE', (0,-1), (-1,-1), 1, colors.black),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
    ]))
    elements.append(loads_table)
    elements.append(Spacer(1, 10))

    # 4. Deductions Section
    ded_header_table = Table([[Paragraph("<b>Deductions</b>", ParagraphStyle('DedH', parent=cell_bold, alignment=1))]], colWidths=[7.5*inch])
    ded_header_table.setStyle(TableStyle([
        ('LINEABOVE', (0,0), (-1,-1), 1, colors.black),
        ('LINEBELOW', (0,0), (-1,-1), 1, colors.black),
        ('TOPPADDING', (0,0), (-1,-1), 2),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2),
    ]))
    elements.append(ded_header_table)

    deductions = s.get("deductions", [])
    ded_rows = []
    for d in deductions:
        desc = str(d.get("description", ""))
        try:
            pct = float(d.get("percentage") or 0)
        except Exception:
            pct = 0.0
        if pct > 0:
            if str(d.get("category", "")).strip() == "Dispatch Fee":
                desc += f" ({pct:g}% of gross)"
            else:
                base = float(d.get("base_amount") or d.get("amount") or 0)
                desc += f" ({pct:g}% of ${base:,.2f})"
        cat_txt = str(d.get("category", ""))
        if d.get("deduct_from_driver_income"):
            cat_txt += " (Direct)"
        note_txt = str(d.get("note") or "").strip()
        ded_rows.append([
            Paragraph(desc, cell_text),
            Paragraph(cat_txt, cell_text),
            Paragraph(note_txt, cell_text),
            Paragraph(fmt_date(d.get("deduction_date")), cell_text),
            Paragraph(fmt_neg(d.get("amount", 0)), cell_right)
        ])

    if not deductions:
        ded_rows.append([Paragraph("No deductions recorded for this settlement period.", cell_text)] + [Paragraph("", cell_text)]*4)

    # Deductions total row
    ded_rows.append([
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("", cell_text),
        Paragraph("<b>Total:</b>", cell_right_bold),
        Paragraph(f"<b>{fmt_neg(s.get('total_deductions', 0))}</b>", cell_right_bold)
    ])

    ded_table = Table(ded_rows, colWidths=[3.2*inch, 1.4*inch, 1.1*inch, 0.9*inch, 0.9*inch])
    ded_table.setStyle(TableStyle([
        ('LINEABOVE', (0,-1), (-1,-1), 1, colors.black),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
    ]))
    elements.append(ded_table)
    elements.append(Spacer(1, 12))

    # 5. Settlement Summary Box
    ytd = s.get("ytd", {})
    total_loads = s.get("total_loads", 0)
    total_miles = f"{int(s.get('total_miles', 0)):,}"

    summary_rows = [
        [
            Paragraph("<b>Settlement Summary</b>", box_header_style),
            Paragraph("", cell_text),
            Paragraph("", cell_text)
        ],
        [
            Paragraph(f"Total Loads: {total_loads} | Total Miles: {total_miles}", cell_text),
            Paragraph("", cell_text),
            Paragraph("", cell_text)
        ],
        [
            Paragraph("<b>Earnings</b>", cell_bold),
            Paragraph("<b>Current Settlement</b>", cell_right_bold),
            Paragraph("<b>Year to Date</b>", cell_right_bold)
        ],
        [
            Paragraph("Total Load Earnings:", cell_text),
            Paragraph(fmt_amount(s.get("gross_driver_earnings", 0)), cell_right),
            Paragraph(fmt_amount(ytd.get("gross_driver_earnings", 0)), cell_right)
        ],
        [
            Paragraph("Gross Earnings:", cell_text),
            Paragraph(fmt_amount(s.get("gross_driver_earnings", 0)), cell_right),
            Paragraph(fmt_amount(ytd.get("gross_driver_earnings", 0)), cell_right)
        ],
        [
            Paragraph("<b>Deductions</b>", cell_bold),
            Paragraph("", cell_text),
            Paragraph("", cell_text)
        ],
        [
            Paragraph("Total Other Deductions:", cell_text),
            Paragraph(fmt_neg(s.get("total_deductions", 0)), cell_right),
            Paragraph(fmt_neg(ytd.get("total_deductions", 0)), cell_right)
        ],
        [
            Paragraph("Total Deductions:", cell_text),
            Paragraph(fmt_neg(s.get("total_deductions", 0)), cell_right),
            Paragraph(fmt_neg(ytd.get("total_deductions", 0)), cell_right)
        ]
    ]

    direct_ded = to_decimal(s.get("direct_driver_deductions", 0))
    shared_ded = to_decimal(s.get("shared_deductions", s.get("total_deductions", 0))) if direct_ded > 0 else to_decimal(s.get("total_deductions", 0))

    if s.get("operator_type") == "Percentage Operator":
        net_base = s.get("net_before_operator")
        if net_base is None:
            net_base = to_decimal(s.get("gross_driver_earnings", 0)) - shared_ded
        op_pct = s.get("operator_percentage", 0)
        op_share_amt = s.get("operator_share_earnings", s.get("net_settlement", 0))
        summary_rows.append([
            Paragraph("Total Load Earnings − Shared Deductions:" if direct_ded > 0 else "Total Load Earnings − Total Deductions:", cell_text),
            Paragraph(fmt_amount(net_base), cell_right),
            Paragraph("", cell_right)
        ])
        summary_rows.append([
            Paragraph(f"Operator Share Rate ({op_pct}%):", cell_text),
            Paragraph(fmt_amount(op_share_amt), cell_right),
            Paragraph("", cell_right)
        ])
        if direct_ded > 0:
            summary_rows.append([
                Paragraph("<b>Direct Deduction from Driver Income:</b>", cell_bold),
                Paragraph(f"<b>{fmt_neg(direct_ded)}</b>", cell_right_bold),
                Paragraph("", cell_right)
            ])
        grand_total_label = f"<b>Grand Total driver earning ({op_pct}%):</b>"
    else:
        if direct_ded > 0:
            summary_rows.append([
                Paragraph("<b>Direct Deduction from Driver Income (incl. above):</b>", cell_bold),
                Paragraph(f"<b>{fmt_neg(direct_ded)}</b>", cell_right_bold),
                Paragraph("", cell_right)
            ])
        grand_total_label = "<b>Grand Total:</b>"

    summary_rows.append([
        Paragraph(grand_total_label, cell_bold),
        Paragraph(f"<b>{fmt_amount(s.get('net_settlement', 0))}</b>", cell_right_bold),
        Paragraph("", cell_right_bold)
    ])

    summary_table = Table(summary_rows, colWidths=[3.5*inch, 2.0*inch, 2.0*inch])
    summary_table.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, colors.black),
        ('SPAN', (0,0), (2,0)),
        ('SPAN', (0,1), (2,1)),
        ('SPAN', (0,5), (2,5)),
        ('LINEABOVE', (0,2), (-1,2), 1, colors.black),
        ('LINEBELOW', (0,2), (-1,2), 1, colors.black),
        ('LINEABOVE', (0,8), (-1,8), 1, colors.black),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 2),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    elements.append(summary_table)

    doc.build(elements)


def generate_yearly_report_pdf(report_data: dict, output_stream):
    """
    Builds a professional 8.5x11 inch Driver Annual Settlement Report PDF.
    """
    doc = SimpleDocTemplate(
        output_stream,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'DocTitle', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=15, leading=18, textColor=NAVY, alignment=1
    )
    subtitle_style = ParagraphStyle(
        'DocSub', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10, leading=13, textColor=LIGHT_NAVY, alignment=1
    )
    company_style = ParagraphStyle('Comp', parent=styles['Normal'], fontName='Helvetica', fontSize=8, leading=11, textColor=TEXT_DARK)
    company_bold = ParagraphStyle('CompB', parent=company_style, fontName='Helvetica-Bold', fontSize=11, leading=13, textColor=NAVY)
    section_heading = ParagraphStyle('Sec', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10, leading=13, textColor=NAVY)
    cell_text = ParagraphStyle('Cell', parent=styles['Normal'], fontName='Helvetica', fontSize=7.5, leading=9.5, textColor=TEXT_DARK)
    cell_bold = ParagraphStyle('CellB', parent=cell_text, fontName='Helvetica-Bold')
    cell_right = ParagraphStyle('CellR', parent=cell_text, alignment=2)
    cell_right_bold = ParagraphStyle('CellRB', parent=cell_bold, alignment=2)

    elements = []

    # Header
    logo_path = get_logo_path()
    logo_img = Image(logo_path, width=1.95*inch, height=0.65*inch) if logo_path else Paragraph("", cell_text)

    comp_info = [
        Paragraph("<b>Sara Express LLC</b>", company_bold),
        Paragraph("Company Street Address", company_style),
        Paragraph("City, State ZIP", company_style),
    ]

    header_title = [
        Paragraph("DRIVER ANNUAL SETTLEMENT REPORT", title_style),
        Paragraph(f"ANNUAL FINANCIAL STATEMENT - {report_data.get('year')}", subtitle_style),
    ]

    hdr_table = Table([[comp_info, header_title, logo_img]], colWidths=[2.2*inch, 3.4*inch, 1.9*inch])
    hdr_table.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (2,0), (2,0), 'RIGHT'),
    ]))
    elements.append(hdr_table)
    elements.append(Spacer(1, 8))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=8))

    # Driver & Year banner
    driver_banner = Table([
        [
            Paragraph(f"<b>Driver:</b> {report_data.get('driver_name','')}", cell_bold),
            Paragraph(f"<b>Driver ID:</b> {report_data.get('driver_code','')}", cell_bold),
            Paragraph(f"<b>Tractor #:</b> {report_data.get('tractor_number','')}", cell_bold),
            Paragraph(f"<b>Report Year:</b> {report_data.get('year','')}", cell_bold),
        ]
    ], colWidths=[2.5*inch, 1.6*inch, 1.7*inch, 1.7*inch])
    driver_banner.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
    ]))
    elements.append(driver_banner)
    elements.append(Spacer(1, 10))

    # Monthly Breakdown Table
    elements.append(Paragraph("<b>MONTHLY BREAKDOWN (JANUARY - DECEMBER)</b>", section_heading))
    elements.append(Spacer(1, 3))

    month_headers = ["Month", "Settlements", "Loads", "Miles", "Gross Freight", "Driver Earnings", "Total Deductions", "Net Settlement"]
    month_rows = [[Paragraph(f"<b>{h}</b>", cell_bold if i==0 else cell_right_bold) for i, h in enumerate(month_headers)]]

    for m in report_data.get("months", []):
        month_rows.append([
            Paragraph(m.get("month_name",""), cell_text),
            Paragraph(str(m.get("settlements_count",0)), cell_right),
            Paragraph(str(m.get("loads",0)), cell_right),
            Paragraph(format_miles(m.get("miles",0)), cell_right),
            Paragraph(format_currency(m.get("gross_freight",0)), cell_right),
            Paragraph(format_currency(m.get("driver_earnings",0)), cell_right),
            Paragraph(format_currency(m.get("deductions",0)), cell_right),
            Paragraph(format_currency(m.get("net_settlement",0)), cell_right),
        ])

    totals = report_data.get("annual_totals", {})
    month_rows.append([
        Paragraph("<b>ANNUAL TOTAL</b>", cell_bold),
        Paragraph(f"<b>{totals.get('settlements_count', 0)}</b>", cell_right_bold),
        Paragraph(f"<b>{totals.get('loads', 0)}</b>", cell_right_bold),
        Paragraph(f"<b>{format_miles(totals.get('miles', 0))}</b>", cell_right_bold),
        Paragraph(f"<b>{format_currency(totals.get('gross_freight', 0))}</b>", cell_right_bold),
        Paragraph(f"<b>{format_currency(totals.get('driver_earnings', 0))}</b>", cell_right_bold),
        Paragraph(f"<b>{format_currency(totals.get('deductions', 0))}</b>", cell_right_bold),
        Paragraph(f"<b>{format_currency(totals.get('net_settlement', 0))}</b>", cell_right_bold),
    ])

    m_table = Table(month_rows, colWidths=[1.1*inch, 0.8*inch, 0.7*inch, 0.8*inch, 1.0*inch, 1.05*inch, 1.05*inch, 1.0*inch])
    m_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#ECEFF1")),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
        ('BACKGROUND', (0,-1), (-1,-1), colors.HexColor("#E2E8F0")),
    ]))
    elements.append(m_table)
    elements.append(Spacer(1, 10))

    # Annual Deductions Breakdown + Summary Totals (Side by side)
    elements.append(Paragraph("<b>ANNUAL DEDUCTIONS & FINANCIAL SUMMARY</b>", section_heading))
    elements.append(Spacer(1, 3))

    ded_data = report_data.get("annual_deductions", {})
    ded_grid = [
        [Paragraph("<b>Deduction Category</b>", cell_bold), Paragraph("<b>Annual Amount</b>", cell_right_bold)],
        [Paragraph("ELD", cell_text), Paragraph(format_currency(ded_data.get("ELD", 0)), cell_right)],
        [Paragraph("IFTA", cell_text), Paragraph(format_currency(ded_data.get("IFTA", 0)), cell_right)],
        [Paragraph("Insurance", cell_text), Paragraph(format_currency(ded_data.get("Insurance", 0)), cell_right)],
        [Paragraph("Trailer Rental", cell_text), Paragraph(format_currency(ded_data.get("Trailer Rental", 0)), cell_right)],
        [Paragraph("Fuel", cell_text), Paragraph(format_currency(ded_data.get("Fuel", 0)), cell_right)],
        [Paragraph("Advances", cell_text), Paragraph(format_currency(ded_data.get("Advances", 0)), cell_right)],
        [Paragraph("Maintenance", cell_text), Paragraph(format_currency(ded_data.get("Maintenance", 0)), cell_right)],
        [Paragraph("Other Deductions", cell_text), Paragraph(format_currency(ded_data.get("Other Deductions", 0)), cell_right)],
        [Paragraph("<b>Total Deductions</b>", cell_bold), Paragraph(f"<b>{format_currency(totals.get('deductions', 0))}</b>", cell_right_bold)]
    ]
    ded_table = Table(ded_grid, colWidths=[2.2*inch, 1.4*inch])
    ded_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#ECEFF1")),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
        ('BACKGROUND', (0,-1), (-1,-1), colors.HexColor("#F1F5F9")),
    ]))

    fin_grid = [
        [Paragraph("<b>Annual Metric</b>", cell_bold), Paragraph("<b>Total Amount</b>", cell_right_bold)],
        [Paragraph("Total Completed Settlements", cell_text), Paragraph(str(totals.get("settlements_count", 0)), cell_right)],
        [Paragraph("Total Completed Loads", cell_text), Paragraph(str(totals.get("loads", 0)), cell_right)],
        [Paragraph("Total OTR Miles", cell_text), Paragraph(format_miles(totals.get("miles", 0)), cell_right)],
        [Paragraph("Total Annual Gross Freight", cell_text), Paragraph(format_currency(totals.get("gross_freight", 0)), cell_right)],
        [Paragraph("<b>Total Annual Gross Earnings</b>", cell_bold), Paragraph(f"<b>{format_currency(totals.get('driver_earnings', 0))}</b>", cell_right_bold)],
        [Paragraph("<b>Total Annual Deductions</b>", cell_bold), Paragraph(f"<b>{format_currency(totals.get('deductions', 0))}</b>", cell_right_bold)],
        [
            Paragraph("<font size=9 color='#065F46'><b>TOTAL ANNUAL NET SETTLEMENT</b></font>", cell_bold),
            Paragraph(f"<font size=9 color='#065F46'><b>{format_currency(totals.get('net_settlement', 0))}</b></font>", cell_right_bold)
        ]
    ]
    fin_table = Table(fin_grid, colWidths=[2.3*inch, 1.4*inch])
    fin_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 1, NAVY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#ECEFF1")),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('BACKGROUND', (0,-1), (-1,-1), GREEN_BG),
    ]))

    side_by_side = Table([[ded_table, fin_table]], colWidths=[3.75*inch, 3.75*inch])
    side_by_side.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(side_by_side)

    doc.build(elements)


def generate_1099_draft_pdf(data: dict, output_stream):
    """
    Builds a professional 1099 Settlement Draft PDF matching the Sara Express LLC spreadsheet layout.
    """
    doc = SimpleDocTemplate(
        output_stream,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('T1', fontName='Helvetica-Bold', fontSize=15, leading=18, textColor=NAVY)
    sub_style = ParagraphStyle('T2', fontName='Helvetica', fontSize=8.5, leading=12, textColor=SLATE_GRAY)
    hdr_right = ParagraphStyle('HR', fontName='Helvetica-Bold', fontSize=14, leading=16, textColor=NAVY, alignment=2)
    hdr_right_sub = ParagraphStyle('HRS', fontName='Helvetica', fontSize=8.5, leading=11, textColor=SLATE_GRAY, alignment=2)
    sec_heading = ParagraphStyle('SH', fontName='Helvetica-Bold', fontSize=10, leading=13, textColor=NAVY)
    cell_hdr = ParagraphStyle('CH', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=DARK_BLUE)
    cell_hdr_r = ParagraphStyle('CHR', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=DARK_BLUE, alignment=2)
    cell_txt = ParagraphStyle('CT', fontName='Helvetica', fontSize=8, leading=10, textColor=TEXT_DARK)
    cell_r = ParagraphStyle('CR', fontName='Helvetica', fontSize=8, leading=10, textColor=TEXT_DARK, alignment=2)
    cell_b = ParagraphStyle('CB', fontName='Helvetica-Bold', fontSize=8.5, leading=11, textColor=NAVY)
    cell_br = ParagraphStyle('CBR', fontName='Helvetica-Bold', fontSize=8.5, leading=11, textColor=NAVY, alignment=2)

    elements = []

    # Header Row
    logo = get_logo_path()
    if logo:
        try:
            logo_img = Image(logo, width=1.8*inch, height=0.6*inch)
        except Exception:
            logo_img = Paragraph("<b>Sara Express LLC</b>", title_style)
    else:
        logo_img = Paragraph("<b>Sara Express LLC</b>", title_style)

    co_info = [
        Paragraph("<b>Sara Express LLC</b>", title_style),
        Paragraph("Company Street Address", sub_style),
        Paragraph("City, State ZIP", sub_style)
    ]
    co_table = Table([[logo_img, co_info]], colWidths=[1.9*inch, 2.3*inch])
    co_table.setStyle(TableStyle([('VALIGN', (0,0), (-1,-1), 'MIDDLE')]))

    title_block = [
        Paragraph("1099 SETTLEMENT DRAFT", hdr_right),
        Paragraph(f"Tax Year: {data.get('year', 2026)}", hdr_right_sub),
        Paragraph("Independent Contractor Settlement Statement", hdr_right_sub)
    ]
    top_table = Table([[co_table, title_block]], colWidths=[4.2*inch, 3.3*inch])
    top_table.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(top_table)
    elements.append(Spacer(1, 8))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=8, spaceBefore=0))

    # Driver & Payment Information Box
    driver = data.get("driver", {})
    driver_box = [
        [Paragraph("<b>DRIVER INFORMATION</b>", cell_hdr), Paragraph("<b>PAYMENT INFORMATION</b>", cell_hdr)],
        [
            Paragraph(f"<b>Name:</b> {driver.get('full_name', '')}", cell_txt),
            Paragraph(f"<b>Pay Frequency:</b> {driver.get('pay_frequency', 'Weekly')}", cell_txt)
        ],
        [
            Paragraph(f"<b>Address:</b> {driver.get('address', '')} {driver.get('city', '')} {driver.get('state', '')} {driver.get('zip_code', '')}".strip(), cell_txt),
            Paragraph(f"<b>Payment Method:</b> {driver.get('payment_method', 'ACH')}", cell_txt)
        ],
        [
            Paragraph(f"<b>Tractor #:</b> {driver.get('tractor_number', '-')}", cell_txt),
            Paragraph(f"<b>Total YTD Paid:</b> <font color='#065F46'><b>${data.get('total_amount_paid', '0.00')}</b></font>", cell_txt)
        ]
    ]
    drv_table = Table(driver_box, colWidths=[3.75*inch, 3.75*inch])
    drv_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('LEFTPADDING', (0,0), (-1,-1), 6),
        ('RIGHTPADDING', (0,0), (-1,-1), 6),
    ]))
    elements.append(drv_table)
    elements.append(Spacer(1, 10))

    # Payments Draft Table
    elements.append(Paragraph("<b>1099 PAYMENT SETTLEMENT DETAILS</b>", sec_heading))
    elements.append(Spacer(1, 4))

    pay_rows = [
        [
            Paragraph("<b>Date</b>", cell_hdr),
            Paragraph("<b>Tractor</b>", cell_hdr),
            Paragraph("<b>Bonus</b>", cell_hdr_r),
            Paragraph("<b>Base Payment</b>", cell_hdr_r),
            Paragraph("<b>Amount Paid</b>", cell_hdr_r),
            Paragraph("<b>Notes / Expenses</b>", cell_hdr)
        ]
    ]

    for p in data.get("payments", []):
        pay_rows.append([
            Paragraph(p.get("payment_date", ""), cell_txt),
            Paragraph(str(p.get("tractor_number", "-")), cell_txt),
            Paragraph(f"${float(p.get('bonus', 0)):,.2f}", cell_r),
            Paragraph(f"${float(p.get('base_payment', 0)):,.2f}", cell_r),
            Paragraph(f"<b>${float(p.get('amount_paid', 0)):,.2f}</b>", cell_r),
            Paragraph(p.get("notes", "") or "This payment is not include Truck expenses", cell_txt)
        ])

    pay_rows.append([
        Paragraph("<b>TOTAL ALL PAYMENTS</b>", cell_b),
        Paragraph("", cell_txt),
        Paragraph(f"<b>${float(data.get('total_bonus', 0)):,.2f}</b>", cell_br),
        Paragraph(f"<b>${float(data.get('total_base', 0)):,.2f}</b>", cell_br),
        Paragraph(f"<b><font color='#065F46'>${float(data.get('total_amount_paid', 0)):,.2f}</font></b>", cell_br),
        Paragraph("<b>This payment is not include Truck expenses</b>", cell_b)
    ])

    pay_table = Table(pay_rows, colWidths=[1.0*inch, 0.7*inch, 1.0*inch, 1.1*inch, 1.2*inch, 2.5*inch])
    pay_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('ROWBACKGROUNDS', (0,1), (-1,-2), [WHITE, ALT_ROW_BG]),
        ('BACKGROUND', (0,-1), (-1,-1), GREEN_BG),
        ('TOPPADDING', (0,0), (-1,-1), 2.5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
    ]))
    elements.append(pay_table)
    elements.append(Spacer(1, 10))

    # Monthly Summary Table
    months = data.get("months", [])
    m_active = [m for m in months if float(m.get("total_paid", 0)) > 0]
    if m_active:
        elements.append(Paragraph("<b>YEARLY PAYMENT REPORT SUMMARY</b>", sec_heading))
        elements.append(Spacer(1, 4))
        m_rows = [[Paragraph("<b>Month</b>", cell_hdr), Paragraph("<b>Total Paid</b>", cell_hdr_r)]]
        for m in m_active:
            m_rows.append([
                Paragraph(m.get("month_name", ""), cell_txt),
                Paragraph(f"${float(m.get('total_paid', 0)):,.2f}", cell_r)
            ])
        m_rows.append([
            Paragraph("<b>TOTAL FOR YEAR</b>", cell_b),
            Paragraph(f"<b><font color='#065F46'>${float(data.get('total_amount_paid', 0)):,.2f}</font></b>", cell_br)
        ])
        m_table = Table(m_rows, colWidths=[2.5*inch, 2.0*inch])
        m_table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
            ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
            ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
            ('BACKGROUND', (0,-1), (-1,-1), GREEN_BG),
            ('TOPPADDING', (0,0), (-1,-1), 2.5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 2.5),
        ]))
        elements.append(m_table)
        elements.append(Spacer(1, 10))

    cert_text = Paragraph(
        "<i>This settlement draft reflects actual payments issued to the contractor for services rendered. Contractor is an independent 1099 contractor responsible for all self-employment taxes, vehicle operations, and truck expenses.</i>",
        sub_style
    )
    elements.append(cert_text)
    elements.append(Spacer(1, 15))

    sig_table = Table([
        [
            Paragraph("____________________________________________<br/><b>Sara Express LLC Authorized Signature</b>", cell_txt),
            Paragraph("____________________________________________<br/><b>Contractor Acknowledgment Signature</b>", cell_txt)
        ]
    ], colWidths=[3.75*inch, 3.75*inch])
    elements.append(sig_table)

    doc.build(elements)


def generate_1099_single_week_pdf(data: dict, output_stream):
    """
    Builds a professional 1099 Single-Week Settlement Voucher PDF matching company branding.
    """
    doc = SimpleDocTemplate(
        output_stream,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('SW_T1', fontName='Helvetica-Bold', fontSize=15, leading=18, textColor=NAVY)
    sub_style = ParagraphStyle('SW_T2', fontName='Helvetica', fontSize=8.5, leading=12, textColor=SLATE_GRAY)
    hdr_right = ParagraphStyle('SW_HR', fontName='Helvetica-Bold', fontSize=14, leading=16, textColor=NAVY, alignment=2)
    hdr_right_sub = ParagraphStyle('SW_HRS', fontName='Helvetica', fontSize=8.5, leading=11, textColor=SLATE_GRAY, alignment=2)
    sec_heading = ParagraphStyle('SW_SH', fontName='Helvetica-Bold', fontSize=10, leading=13, textColor=NAVY)
    cell_hdr = ParagraphStyle('SW_CH', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=DARK_BLUE)
    cell_hdr_r = ParagraphStyle('SW_CHR', fontName='Helvetica-Bold', fontSize=8, leading=10, textColor=DARK_BLUE, alignment=2)
    cell_txt = ParagraphStyle('SW_CT', fontName='Helvetica', fontSize=8, leading=10, textColor=TEXT_DARK)
    cell_r = ParagraphStyle('SW_CR', fontName='Helvetica', fontSize=8, leading=10, textColor=TEXT_DARK, alignment=2)
    cell_b = ParagraphStyle('SW_CB', fontName='Helvetica-Bold', fontSize=8.5, leading=11, textColor=NAVY)
    cell_br = ParagraphStyle('SW_CBR', fontName='Helvetica-Bold', fontSize=8.5, leading=11, textColor=NAVY, alignment=2)

    elements = []

    # Company & Logo Header
    logo = get_logo_path()
    company_name = data.get("company_name", "Sara Express LLC")
    addr1 = data.get("company_address", "Company Street Address")
    city_st = data.get("company_city_state_zip", "City, State ZIP")

    if logo:
        try:
            logo_img = Image(logo, width=1.8*inch, height=0.6*inch)
        except Exception:
            logo_img = Paragraph(f"<b>{company_name}</b>", title_style)
    else:
        logo_img = Paragraph(f"<b>{company_name}</b>", title_style)

    co_info = [
        Paragraph(f"<b>{company_name}</b>", title_style),
        Paragraph(addr1, sub_style),
        Paragraph(city_st, sub_style)
    ]
    co_table = Table([[logo_img, co_info]], colWidths=[1.9*inch, 2.3*inch])
    co_table.setStyle(TableStyle([('VALIGN', (0,0), (-1,-1), 'MIDDLE')]))

    driver = data.get("driver", {})
    selected_week = data.get("selected_week", {})
    week_num = selected_week.get("week_num", "-")
    year = data.get("year", 2026)

    title_block = [
        Paragraph("1099 PAYMENT VOUCHER", hdr_right),
        Paragraph(f"Tax Year: {year} | <b>Week {week_num}</b>", hdr_right_sub),
        Paragraph(f"Period: {selected_week.get('week_start', '')} - {selected_week.get('week_end', '')}", hdr_right_sub)
    ]
    top_table = Table([[co_table, title_block]], colWidths=[4.2*inch, 3.3*inch])
    top_table.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(top_table)
    elements.append(Spacer(1, 8))
    elements.append(HRFlowable(width="100%", thickness=1.5, color=NAVY, spaceAfter=8, spaceBefore=0))

    # Driver & Pay Period Box
    d_name = driver.get("full_name", "-")
    d_addr = driver.get("address_line1", "") or driver.get("address", "") or "-"
    d_city = f"{driver.get('city', '')}, {driver.get('state', '')} {driver.get('zip_code', '')}".strip(", ") or "-"
    d_phone = driver.get("phone", "") or "-"
    d_email = driver.get("email", "") or "-"
    tractor = selected_week.get("tractor_number") or driver.get("truck_number") or driver.get("tractor_number") or "-"

    info_left = [
        Paragraph("<b>CONTRACTOR / PAYEE</b>", sec_heading),
        Spacer(1, 2),
        Paragraph(f"<b>Name:</b> {d_name}", cell_txt),
        Paragraph(f"<b>Address:</b> {d_addr}, {d_city}", cell_txt),
        Paragraph(f"<b>Phone:</b> {d_phone} &nbsp;|&nbsp; <b>Email:</b> {d_email}", cell_txt),
    ]
    info_right = [
        Paragraph("<b>PAYMENT PERIOD DETAILS</b>", sec_heading),
        Spacer(1, 2),
        Paragraph(f"<b>Pay Period:</b> Week {week_num} ({selected_week.get('week_start', '')} - {selected_week.get('week_end', '')})", cell_txt),
        Paragraph(f"<b>Tractor / Truck #:</b> {tractor}", cell_txt),
        Paragraph("<b>Classification:</b> Independent 1099 Contractor", cell_txt),
    ]
    meta_table = Table([[info_left, info_right]], colWidths=[4.0*inch, 3.5*inch])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F8FAFC")),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
    ]))
    elements.append(meta_table)
    elements.append(Spacer(1, 10))

    # Payment Breakdown Table
    elements.append(Paragraph(f"<b>WEEK {week_num} PAYMENT BREAKDOWN</b>", sec_heading))
    elements.append(Spacer(1, 4))

    pay_hdr = [
        Paragraph("<b>Payment Date</b>", cell_hdr),
        Paragraph("<b>Tractor #</b>", cell_hdr),
        Paragraph("<b>Bonus</b>", cell_hdr_r),
        Paragraph("<b>Base Payment</b>", cell_hdr_r),
        Paragraph("<b>Amount Paid</b>", cell_hdr_r),
        Paragraph("<b>Notes / Remarks</b>", cell_hdr)
    ]
    pay_rows = [pay_hdr]

    week_payments = data.get("week_payments", [])
    if not week_payments and selected_week:
        week_payments = [{
            "payment_date": selected_week.get("week_end", "-"),
            "tractor_number": selected_week.get("tractor_number", tractor),
            "bonus": selected_week.get("bonus", 0),
            "base_payment": selected_week.get("base_payment", 0),
            "amount_paid": selected_week.get("amount_paid", selected_week.get("total_paid", 0)),
            "notes": "Weekly settlement payment"
        }]

    for p in week_payments:
        pay_rows.append([
            Paragraph(fmt_date(p.get("payment_date", "")), cell_txt),
            Paragraph(str(p.get("tractor_number", tractor)), cell_txt),
            Paragraph(f"${float(p.get('bonus', 0)):,.2f}", cell_r),
            Paragraph(f"${float(p.get('base_payment', 0)):,.2f}", cell_r),
            Paragraph(f"<b>${float(p.get('amount_paid', 0)):,.2f}</b>", cell_r),
            Paragraph(p.get("notes", "") or "This payment is not include Truck expenses", cell_txt)
        ])

    tot_bonus = data.get("week_bonus", sum(float(p.get("bonus", 0)) for p in week_payments))
    tot_base = data.get("week_base", sum(float(p.get("base_payment", 0)) for p in week_payments))
    tot_paid = selected_week.get("amount_paid", selected_week.get("total_paid", sum(float(p.get("amount_paid", 0)) for p in week_payments)))

    pay_rows.append([
        Paragraph(f"<b>TOTAL WEEK {week_num} PAID</b>", cell_b),
        Paragraph("", cell_txt),
        Paragraph(f"<b>${float(tot_bonus):,.2f}</b>", cell_br),
        Paragraph(f"<b>${float(tot_base):,.2f}</b>", cell_br),
        Paragraph(f"<b><font color='#065F46'>${float(tot_paid):,.2f}</font></b>", cell_br),
        Paragraph("<b>This payment is not include Truck expenses</b>", cell_b)
    ])

    pay_table = Table(pay_rows, colWidths=[1.1*inch, 0.8*inch, 1.0*inch, 1.1*inch, 1.2*inch, 2.3*inch])
    pay_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), HEADER_BG),
        ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('ROWBACKGROUNDS', (0,1), (-1,-2), [WHITE, ALT_ROW_BG]),
        ('BACKGROUND', (0,-1), (-1,-1), GREEN_BG),
        ('TOPPADDING', (0,0), (-1,-1), 3),
        ('BOTTOMPADDING', (0,0), (-1,-1), 3),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
    ]))
    elements.append(pay_table)
    elements.append(Spacer(1, 10))

    # YTD Summary Box
    ytd_paid = data.get("total_amount_paid", 0)
    if ytd_paid:
        ytd_grid = [
            [Paragraph("<b>Year-to-Date (YTD) Total Paid to Contractor:</b>", cell_txt),
             Paragraph(f"<b><font color='#065F46'>${float(ytd_paid):,.2f}</font></b>", cell_br)]
        ]
        ytd_table = Table(ytd_grid, colWidths=[5.5*inch, 2.0*inch])
        ytd_table.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#F1F5F9")),
            ('BOX', (0,0), (-1,-1), 0.5, BORDER_GRAY),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('LEFTPADDING', (0,0), (-1,-1), 8),
            ('RIGHTPADDING', (0,0), (-1,-1), 8),
        ]))
        elements.append(ytd_table)
        elements.append(Spacer(1, 12))

    cert_text = Paragraph(
        "<i>This settlement voucher reflects actual payments issued to the contractor for services rendered. Contractor is an independent 1099 contractor responsible for all self-employment taxes, vehicle operations, and truck expenses.</i>",
        sub_style
    )
    elements.append(cert_text)
    elements.append(Spacer(1, 20))

    sig_table = Table([
        [
            Paragraph(f"____________________________________________<br/><b>{company_name} Authorized Signature</b>", cell_txt),
            Paragraph("____________________________________________<br/><b>Contractor Acknowledgment Signature</b>", cell_txt)
        ]
    ], colWidths=[3.75*inch, 3.75*inch])
    elements.append(sig_table)

    doc.build(elements)

