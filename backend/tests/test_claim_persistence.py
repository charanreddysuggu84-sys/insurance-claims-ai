import io
import os
import subprocess
import sys
import time
import uuid
import pytest
import requests
from fastapi.testclient import TestClient

from app.main import app
from app.db.database import get_connection, init_db, save_claim, load_claim
from app.models.claim import ClaimExtraction, ClaimClassification, TriageReport
from app.models.coverage import CoverageAssessment, CoverageCondition
from app.models.document import ExtractedField, DocumentSource
from app.models.fraud import FraudAssessment
from app.models.settlement import Settlement, CalculationStep


@pytest.fixture(scope="module", autouse=True)
def ensure_db_initialized():
    init_db()


@pytest.fixture(scope="module")
def test_users():
    """Creates two isolated test users and cleans them (plus cascaded claims) after module tests."""
    client = TestClient(app)
    created_emails = []
    users = []

    for label in ("primary", "other"):
        email = f"persist_test_{label}_{uuid.uuid4().hex[:8]}@example.com"
        created_emails.append(email)
        res = client.post(
            "/api/auth/register",
            json={"email": email, "password": "TestPassword123!", "name": f"Test {label.title()}"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        users.append({
            "id": data["user"]["id"],
            "email": email,
            "token": data["access_token"],
            "headers": {"Authorization": f"Bearer {data['access_token']}"},
        })

    yield client, users[0], users[1]

    # Cleanup all test users (ON DELETE CASCADE removes their claims, docs, results, reviews)
    conn = get_connection()
    cur = conn.cursor()
    for user in users:
        cur.execute(
            "SELECT d.storage_path FROM claim_documents d JOIN claims c ON c.claim_id = d.claim_id WHERE c.user_id = %s",
            (user["id"],),
        )
        for (path,) in cur.fetchall():
            if path and os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        cur.execute("DELETE FROM users WHERE id = %s", (user["id"],))
    conn.commit()
    conn.close()


def test_submit_retrieve_update_delete_and_relational_persistence(test_users):
    client, user1, user2 = test_users
    claim_number = f"CLM-TEST-{uuid.uuid4().hex[:8].upper()}"

    # 1. Submit a new claim with policyholder, incident details, and claimed amount
    create_payload = {
        "claim_number": claim_number,
        "policyholder_name": "Rajesh Kumar",
        "policyholder_email": "rajesh.kumar@example.com",
        "policyholder_phone": "+91-9876543210",
        "policy_number": "MOT-2026-9912",
        "claim_type": "MOTOR",
        "incident_date": "2026-10-09",
        "incident_location": "Main Highway, Mumbai",
        "incident_description": "Rear-ended at traffic light; bumper and trunk damaged.",
        "reported_cause": "Collision",
        "claimed_amount": 180000.0,
    }
    res = client.post("/api/claims", json=create_payload, headers=user1["headers"])
    assert res.status_code == 201, res.text
    created = res.json()
    claim_id = created["claim_id"]
    assert created["claim_number"] == claim_number
    assert created["status"] == "CREATED"

    # 2. Verify claim row is persisted in PostgreSQL
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT claim_id, claim_number, user_id, policyholder_name, policy_number,
               claim_type, incident_date, incident_location, claimed_amount, workflow_status
        FROM claims WHERE claim_id = %s
        """,
        (claim_id,),
    )
    row = cur.fetchone()
    conn.close()
    assert row is not None
    assert row[1] == claim_number
    assert row[2] == user1["id"]
    assert row[3] == "Rajesh Kumar"
    assert row[4] == "MOT-2026-9912"
    assert row[5] == "MOTOR"
    assert row[6] == "2026-10-09"
    assert row[7] == "Main Highway, Mumbai"
    assert float(row[8]) == 180000.0
    assert row[9] == "CREATED"

    # 3. Upload supporting document (DOCX in-memory) and verify claim_documents table
    from docx import Document
    docx_obj = Document()
    docx_obj.add_paragraph("Motor claim damage estimate for Rajesh Kumar.")
    doc_buf = io.BytesIO()
    docx_obj.save(doc_buf)
    doc_buf.seek(0)
    doc_res = client.post(
        f"/api/claims/{claim_id}/documents",
        files={"file": ("estimate.docx", doc_buf, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        headers=user1["headers"],
    )
    assert doc_res.status_code == 200, doc_res.text
    doc_id = doc_res.json()["document_id"]

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT document_id, filename, document_type FROM claim_documents WHERE claim_id = %s", (claim_id,))
    doc_rows = cur.fetchall()
    conn.close()
    assert len(doc_rows) == 1
    assert doc_rows[0][0] == doc_id
    assert doc_rows[0][1] == "estimate.docx"
    assert doc_rows[0][2] == "DOCX"

    # 4. Persist AI agent results, fraud assessment, and settlement via save_claim
    state = load_claim(claim_id)
    state["extracted_data"] = ClaimExtraction(
        policyholder_name=ExtractedField(value="Rajesh Kumar", confidence=0.98, source=DocumentSource(document="Claim Submission Form")),
        claimed_amount=ExtractedField(value=180000.0, confidence=0.95, source=DocumentSource(document="Claim Submission Form")),
    )
    state["classification"] = ClaimClassification(
        claim_type="Motor",
        severity="Major",
        urgency="Expedited",
        documentation_status="Incomplete",
        claim_history_type="Repeat",
    )
    state["coverage_assessment"] = CoverageAssessment(
        conditions=[CoverageCondition(condition="Limit", claim_detail="180000", status="PARTIALLY_COVERED", reason="Exceeds 150000 cap")],
        overall_status="PARTIALLY COVERED",
    )
    state["fraud_assessment"] = FraudAssessment(
        risk_level="HIGH",
        risk_score=78,
        indicators=["[RULE] High-value claim"],
        rationale=["Claimed amount exceeds threshold."],
        recommended_action="SIU review",
    )
    state["settlement"] = Settlement(
        claimed_amount=180000.0,
        eligible_amount=150000.0,
        coverage_limit=150000.0,
        deductible=10000.0,
        preliminary_payable=140000.0,
        calculation_steps=[CalculationStep(description="Initial", amount=180000.0)],
    )
    state["triage_report"] = TriageReport(
        claim_id=claim_id,
        recommendation="SIU_REVIEW",
        summary="High-value motor claim pending FIR.",
        assumptions=[],
        unresolved_information=["Missing FIR"],
    )
    state["workflow_status"] = "COMPLETED"
    save_claim(claim_id, state)

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT risk_score, risk_level, preliminary_payable, workflow_status FROM claims WHERE claim_id = %s", (claim_id,))
    claim_metrics = cur.fetchone()
    cur.execute("SELECT agent_name FROM claim_agent_results WHERE claim_id = %s", (claim_id,))
    stored_agents = {r[0] for r in cur.fetchall()}
    conn.close()
    assert claim_metrics == (78, "HIGH", 140000.0, "COMPLETED")
    assert {"extracted_data", "classification", "coverage_assessment", "fraud_assessment", "settlement", "triage_report"}.issubset(stored_agents)

    # 5. Retrieve all claims (GET /api/claims) and individual claim (GET /api/claims/{claim_id})
    list_res = client.get("/api/claims", headers=user1["headers"])
    assert list_res.status_code == 200
    all_items = list_res.json()
    matching = [c for c in all_items if c["claim_id"] == claim_id]
    assert len(matching) == 1
    assert matching[0]["state"]["fraud_assessment"]["risk_score"] == 78
    assert matching[0]["state"]["settlement"]["preliminary_payable"] == 140000.0

    detail_res = client.get(f"/api/claims/{claim_id}", headers=user1["headers"])
    assert detail_res.status_code == 200
    assert detail_res.json()["state"]["claim_number"] == claim_number

    # 6. Update permitted claim info (PUT /api/claims/{claim_id}) without wiping untouched fields
    put_res = client.put(
        f"/api/claims/{claim_id}",
        json={"incident_location": "Western Express Highway, Mumbai", "claimed_amount": 175000.0},
        headers=user1["headers"],
    )
    assert put_res.status_code == 200, put_res.text
    updated_state = put_res.json()["state"]
    assert updated_state["claim_details"]["incident_location"] == "Western Express Highway, Mumbai"
    assert updated_state["claim_details"]["claimed_amount"] == 175000.0
    # Untouched field preserved
    assert updated_state["claim_details"]["policyholder_name"] == "Rajesh Kumar"

    # 7. Submit human adjuster review decision and verify claim_reviews table
    rev_res = client.post(
        f"/api/claims/{claim_id}/review",
        json={"action": "ESCALATE", "comment": "Escalated to SIU for FIR verification."},
        headers=user1["headers"],
    )
    assert rev_res.status_code == 200, rev_res.text
    assert rev_res.json()["new_status"] == "ESCALATED"

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT action, comment, reviewer_id FROM claim_reviews WHERE claim_id = %s", (claim_id,))
    rev_rows = cur.fetchall()
    conn.close()
    assert len(rev_rows) == 1
    assert rev_rows[0] == ("ESCALATE", "Escalated to SIU for FIR verification.", user1["id"])

    # 8. Authorization & deletion checks
    assert client.get(f"/api/claims/{claim_id}", headers=user2["headers"]).status_code == 403
    assert client.put(f"/api/claims/{claim_id}", json={"incident_location": "Hack"}, headers=user2["headers"]).status_code == 403
    assert client.delete(f"/api/claims/{claim_id}", headers=user2["headers"]).status_code == 403

    # Authorized deletion succeeds for ESCALATED claim and cascades child tables
    del_res = client.delete(f"/api/claims/{claim_id}", headers=user1["headers"])
    assert del_res.status_code == 200
    assert client.get(f"/api/claims/{claim_id}", headers=user1["headers"]).status_code == 404


def test_invalid_submissions_and_conflicts_rejected(test_users):
    client, user1, _ = test_users

    # Invalid claim submissions
    assert client.post("/api/claims", json={"claimed_amount": -50}, headers=user1["headers"]).status_code == 422
    assert client.post("/api/claims", json={"claim_type": "SPACESHIP"}, headers=user1["headers"]).status_code == 422
    assert client.post("/api/claims", json={"incident_date": "10/09/2026"}, headers=user1["headers"]).status_code == 422
    assert client.post("/api/claims", json={"policyholder_name": "   "}, headers=user1["headers"]).status_code == 422
    assert client.post("/api/claims", json={"policyholder_email": "not-an-email"}, headers=user1["headers"]).status_code == 422

    # Duplicate claim_number conflict (409)
    dup_num = f"CLM-DUP-{uuid.uuid4().hex[:8].upper()}"
    r1 = client.post("/api/claims", json={"claim_number": dup_num, "policyholder_name": "Alice"}, headers=user1["headers"])
    assert r1.status_code == 201
    claim_id_1 = r1.json()["claim_id"]

    r2 = client.post("/api/claims", json={"claim_number": dup_num, "policyholder_name": "Bob"}, headers=user1["headers"])
    assert r2.status_code == 409

    # Empty PUT payload rejected
    assert client.put(f"/api/claims/{claim_id_1}", json={}, headers=user1["headers"]).status_code == 400

    # Duplicate claim_number on PUT rejected
    r3 = client.post("/api/claims", json={"policyholder_name": "Charlie"}, headers=user1["headers"])
    assert r3.status_code == 201
    claim_id_2 = r3.json()["claim_id"]
    assert client.put(f"/api/claims/{claim_id_2}", json={"claim_number": dup_num}, headers=user1["headers"]).status_code == 409

    # Finalized claim cannot be deleted (409)
    rev_res = client.post(
        f"/api/claims/{claim_id_1}/review",
        json={"action": "APPROVE", "comment": "Approved after verification."},
        headers=user1["headers"],
    )
    assert rev_res.status_code == 200
    assert client.delete(f"/api/claims/{claim_id_1}", headers=user1["headers"]).status_code == 409

    # Invalid review action rejected
    assert client.post(
        f"/api/claims/{claim_id_2}/review",
        json={"action": "INVALID_ACTION", "comment": "Test"},
        headers=user1["headers"],
    ).status_code == 422


def test_persistence_across_backend_restart(test_users):
    """Starts a real uvicorn backend process, submits & updates a claim, restarts uvicorn, and verifies retrieval."""
    _, user1, _ = test_users
    port = 8011
    base_url = f"http://127.0.0.1:{port}/api"
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

    def start_server():
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=backend_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for _ in range(30):
            try:
                r = requests.get(f"{base_url}/health", timeout=1)
                if r.status_code == 200:
                    return proc
            except requests.RequestException:
                time.sleep(0.5)
        proc.terminate()
        raise RuntimeError("Uvicorn server failed to start")

    proc1 = start_server()
    try:
        res = requests.post(
            f"{base_url}/claims",
            json={
                "policyholder_name": "Restart Persistence User",
                "claim_type": "HEALTH",
                "incident_date": "2026-10-20",
                "claimed_amount": 8700.0,
            },
            headers=user1["headers"],
            timeout=5,
        )
        assert res.status_code == 201, res.text
        claim_id = res.json()["claim_id"]

        upd = requests.put(
            f"{base_url}/claims/{claim_id}",
            json={"incident_location": "Scranton General Hospital"},
            headers=user1["headers"],
            timeout=5,
        )
        assert upd.status_code == 200, upd.text
    finally:
        proc1.terminate()
        proc1.wait(timeout=10)

    # Start fresh backend process
    proc2 = start_server()
    try:
        get_res = requests.get(f"{base_url}/claims/{claim_id}", headers=user1["headers"], timeout=5)
        assert get_res.status_code == 200, get_res.text
        st = get_res.json()["state"]
        assert st["claim_details"]["policyholder_name"] == "Restart Persistence User"
        assert st["claim_details"]["incident_location"] == "Scranton General Hospital"
        assert st["claim_details"]["claimed_amount"] == 8700.0
    finally:
        proc2.terminate()
        proc2.wait(timeout=10)
