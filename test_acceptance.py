"""
Acceptance Test Suite for Sara Express LLC Driver Settlement Software
"""

import os
import unittest
from decimal import Decimal
from fastapi.testclient import TestClient

TEST_DB = os.path.join(os.path.dirname(__file__), "test_settlements.db")
if os.path.exists(TEST_DB):
    try:
        os.remove(TEST_DB)
    except Exception:
        pass

import database
database.DB_PATH = TEST_DB
database.init_db()

from app import app
from calculations import to_decimal, calculate_settlement_totals, calculate_load_earnings
from auth import create_session_token

admin_tok = create_session_token(1, "admin", "admin")
client = TestClient(app, cookies={"session_token": admin_tok})

class TestChristiyanSettlements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.DB_PATH = TEST_DB
        database.init_db()

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TEST_DB):
            try:
                os.remove(TEST_DB)
            except Exception:
                pass

    def setUp(self):
        database.DB_PATH = TEST_DB

    def test_01_calculation_precision(self):
        gross_1 = Decimal("4000.00")
        pct = Decimal("88.0")
        earn_1 = calculate_load_earnings(gross_1, pct)
        self.assertEqual(earn_1, Decimal("3520.00"))

    def test_02_settlement_flow_and_labels(self):
        # 1. Create Driver
        d_resp = client.post("/drivers/new", data={
            "driver_code": "DRV-MAC-01",
            "full_name": "Test Driver Mac",
            "tractor_number": "101",
            "default_percentage": "88.0",
            "payment_method": "ACH"
        }, follow_redirects=False)
        self.assertEqual(d_resp.status_code, 303)

        conn = database.get_db()
        cur = conn.cursor()
        cur.execute("SELECT id FROM drivers WHERE driver_code = 'DRV-MAC-01'")
        driver_id = cur.fetchone()[0]

        # 2. Create Settlement
        s_resp = client.post("/settlements/new", data={
            "driver_id": driver_id,
            "settlement_number": "SET-MAC-001",
            "period_start_date": "2026-10-01",
            "period_end_date": "2026-10-07",
            "settlement_date": "2026-10-08",
            "settlement_percentage": "88.0",
            "payment_method": "ACH"
        }, follow_redirects=False)
        self.assertEqual(s_resp.status_code, 303)

        cur.execute("SELECT id FROM settlements WHERE driver_id = ?", (driver_id,))
        settle_id = cur.fetchone()[0]

        # 3. Add Load
        l_resp = client.post(f"/settlements/{settle_id}/loads/add", data={
            "load_number": "LD-1001",
            "origin": "Denver, CO",
            "destination": "Dallas, TX",
            "miles": 800,
            "tractor": "101",
            "ship_date": "2026-10-02",
            "gross_freight": "3000.00",
            "driver_percentage": "88.0"
        }, follow_redirects=False)
        self.assertEqual(l_resp.status_code, 303)

        # 4. Add Deduction
        ded_resp = client.post(f"/settlements/{settle_id}/deductions/add", data={
            "description": "ELD Weekly",
            "category": "ELD",
            "amount": "35.00",
            "deduction_date": "2026-10-08"
        }, follow_redirects=False)
        self.assertEqual(ded_resp.status_code, 303)

        # 5. Check Print View Labels
        p_resp = client.get(f"/settlements/{settle_id}/print")
        self.assertEqual(p_resp.status_code, 200)
        p_html = p_resp.text
        self.assertTrue("Grand Total" in p_html or "GRAND TOTAL" in p_html)
        self.assertNotIn("/ NET SETTLEMENT", p_html)
        self.assertNotIn("Gross Driver Earnings", p_html)
        self.assertNotIn("Owner Gross Earnings", p_html)

        # 6. Check Detail View
        det_resp = client.get(f"/settlements/{settle_id}")
        self.assertEqual(det_resp.status_code, 200)
        det_html = det_resp.text
        self.assertTrue("Grand Total" in det_html or "GRAND TOTAL" in det_html)
        self.assertNotIn("/ NET SETTLEMENT", det_html)

        # 7. Check PDF Generation
        pdf_resp = client.get(f"/settlements/{settle_id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.content.startswith(b"%PDF"))

        conn.close()

    def test_03_edit_and_delete_actions(self):
        conn = database.get_db()
        cur = conn.cursor()
        cur.execute("SELECT id FROM drivers LIMIT 1")
        driver_id = cur.fetchone()[0]

        # 1. Create a draft settlement
        s_resp = client.post("/settlements/new", data={
            "driver_id": driver_id,
            "settlement_number": "SET-EDIT-TEST",
            "period_start_date": "2026-10-01",
            "period_end_date": "2026-10-07",
            "settlement_date": "2026-10-08",
            "settlement_percentage": "88.0",
            "payment_method": "ACH"
        }, follow_redirects=False)
        self.assertEqual(s_resp.status_code, 303)

        cur.execute("SELECT id FROM settlements WHERE settlement_number = 'SET-EDIT-TEST'")
        s_id = cur.fetchone()[0]

        # 2. Add and Edit Load
        l_resp = client.post(f"/settlements/{s_id}/loads/add", data={
            "load_number": "LOAD-INIT",
            "origin": "Dallas, TX",
            "destination": "Houston, TX",
            "miles": 240,
            "tractor": "101",
            "ship_date": "2026-10-02",
            "gross_freight": "1000.00",
            "driver_percentage": "88.0"
        }, follow_redirects=False)
        self.assertEqual(l_resp.status_code, 303)

        cur.execute("SELECT id FROM settlement_loads WHERE settlement_id = ?", (s_id,))
        load_id = cur.fetchone()[0]

        edit_l_resp = client.post(f"/settlements/{s_id}/loads/{load_id}/edit", data={
            "load_number": "LOAD-MODIFIED",
            "origin": "Dallas, TX",
            "destination": "Austin, TX",
            "miles": 200,
            "tractor": "102",
            "ship_date": "2026-10-03",
            "gross_freight": "1200.00",
            "driver_percentage": "88.0"
        }, follow_redirects=False)
        self.assertEqual(edit_l_resp.status_code, 303)

        cur.execute("SELECT load_number, driver_earnings FROM settlement_loads WHERE id = ?", (load_id,))
        l_row = cur.fetchone()
        self.assertEqual(l_row[0], "LOAD-MODIFIED")
        self.assertEqual(l_row[1], "1056.00")

        # 3. Add and Edit Deduction
        ded_resp = client.post(f"/settlements/{s_id}/deductions/add", data={
            "description": "ELD",
            "category": "ELD",
            "amount": "35.00",
            "deduction_date": "2026-10-08"
        }, follow_redirects=False)
        self.assertEqual(ded_resp.status_code, 303)

        cur.execute("SELECT id FROM settlement_deductions WHERE settlement_id = ?", (s_id,))
        ded_id = cur.fetchone()[0]

        edit_d_resp = client.post(f"/settlements/{s_id}/deductions/{ded_id}/edit", data={
            "description": "ELD Adjusted",
            "category": "ELD",
            "amount": "40.00",
            "deduction_date": "2026-10-08",
            "note": "Adjusted fee"
        }, follow_redirects=False)
        self.assertEqual(edit_d_resp.status_code, 303)

        cur.execute("SELECT description, amount FROM settlement_deductions WHERE id = ?", (ded_id,))
        d_row = cur.fetchone()
        self.assertEqual(d_row[0], "ELD Adjusted")
        self.assertEqual(d_row[1], "40.00")

        # 4. Add and Edit 1099 Payment
        p_resp = client.post("/drafts-1099/payment/new", data={
            "driver_id": driver_id,
            "payment_date": "2026-10-08",
            "tractor_number": "101",
            "base_payment": "2500.00",
            "bonus": "100.00",
            "amount_paid": "2600.00",
            "notes": "Original note",
            "year": 2026
        }, follow_redirects=False)
        self.assertEqual(p_resp.status_code, 303)

        cur.execute("SELECT id FROM settlement_1099_payments WHERE driver_id = ?", (driver_id,))
        p_id = cur.fetchone()[0]

        edit_p_resp = client.post(f"/drafts-1099/payment/{p_id}/edit", data={
            "driver_id": driver_id,
            "payment_date": "2026-10-09",
            "tractor_number": "102",
            "base_payment": "2700.00",
            "bonus": "150.00",
            "amount_paid": "2850.00",
            "notes": "Updated payment note",
            "year": 2026
        }, follow_redirects=False)
        self.assertEqual(edit_p_resp.status_code, 303)

        cur.execute("SELECT amount_paid, notes FROM settlement_1099_payments WHERE id = ?", (p_id,))
        p_row = cur.fetchone()
        self.assertEqual(p_row[0], "2850.00")
        self.assertEqual(p_row[1], "Updated payment note")

        # 5. Delete settlement
        del_resp = client.post(f"/settlements/{s_id}/delete", follow_redirects=False)
        self.assertEqual(del_resp.status_code, 303)
        cur.execute("SELECT id FROM settlements WHERE id = ?", (s_id,))
        self.assertIsNone(cur.fetchone())

        conn.close()

if __name__ == "__main__":
    unittest.main()
