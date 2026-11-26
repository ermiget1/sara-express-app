import sys
import os
from fastapi.testclient import TestClient

from app import app
from database import get_db

client = TestClient(app)

def run_tests():
    print("=== Testing Sara Express LLC 1099 Settlement & Cross-Platform Features ===")

    # 1. Test Network Info API
    res = client.get("/api/network-info")
    assert res.status_code == 200, f"Network info failed: {res.status_code}"
    data = res.json()
    print(f"Network Info: IP={data['ip']}, URL={data['mobile_url']}")
    assert "mobile_url" in data

    # 2. Test Login flow
    login_res = client.post("/login", data={"username": "admin", "password": "Admin@Sara2026"}, follow_redirects=False)
    assert login_res.status_code == 303, f"Login failed: {login_res.status_code}"
    session_cookie = login_res.cookies.get("session_token")
    assert session_cookie, "No session cookie returned"
    print("Authentication successful.")

    cookies = {"session_token": session_cookie}

    # 3. Test 1099 Drafts Page for Selamu Desalegn
    draft_res = client.get("/drafts-1099?driver_id=1&year=2026", cookies=cookies)
    assert draft_res.status_code == 200, f"Drafts page failed: {draft_res.status_code}"
    html = draft_res.text
    assert "1099 Settlement Draft" in html
    assert "Selamu Desalegn" in html
    assert "34,500.00" in html
    print("Selamu Desalegn 1099 Draft view verified ($34,500.00).")

    # 4. Test 1099 Drafts Page for Ermyas
    draft_ermyas = client.get("/drafts-1099?driver_id=2&year=2026", cookies=cookies)
    assert draft_ermyas.status_code == 200, f"Drafts Ermyas failed: {draft_ermyas.status_code}"
    assert "Ermyas" in draft_ermyas.text
    assert "5,000.00" in draft_ermyas.text
    print("Ermyas 1099 Draft view verified ($5,000.00).")

    # 5. Test Print View
    print_res = client.get("/drafts-1099/1/print?year=2026", cookies=cookies)
    assert print_res.status_code == 200
    assert "1099 Settlement Draft" in print_res.text
    assert "City, State ZIP" in print_res.text
    print("Print template view verified.")

    # 6. Test PDF Download
    pdf_res = client.get("/drafts-1099/1/pdf?year=2026", cookies=cookies)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert len(pdf_res.content) > 1000
    print(f"PDF generation verified ({len(pdf_res.content)} bytes).")

    # 7. Test CSV Download
    csv_res = client.get("/drafts-1099/1/csv?year=2026", cookies=cookies)
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["content-type"]
    assert "34500" in csv_res.text
    print("CSV export verified.")

    print("\nALL TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    run_tests()
