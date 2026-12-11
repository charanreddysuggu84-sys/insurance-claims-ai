from fastapi import APIRouter, Depends, HTTPException, Body
import os
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
from app.db.database import (
    save_claim,
    load_claim,
    get_all_claims,
    claim_number_exists,
    delete_claim as db_delete_claim,
    get_claim_reviews,
)
from app.api.auth import get_current_user
from app.models.claim import ClaimCreateRequest, ClaimUpdateRequest

router = APIRouter()


def get_authorized_claim(claim_id: str, current_user: dict) -> Dict[str, Any]:
    state = load_claim(claim_id)
    if not state:
        raise HTTPException(status_code=404, detail="Claim not found")
    if state.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=403, detail="Not authorized to access this claim")
    return state


def _make_extracted_field(value: Any) -> Dict[str, Any]:
    return {
        "value": value,
        "confidence": 1.0,
        "source": {"document": "Claim Submission Form", "page": None, "section": None},
    }


def _sync_details_into_state(state: Dict[str, Any], updates: Dict[str, Any]) -> None:
    claim_details = state.get("claim_details")
    if not isinstance(claim_details, dict):
        claim_details = {}
    claim_details.update(updates)
    state["claim_details"] = claim_details

    if "claim_number" in updates and updates["claim_number"]:
        state["claim_number"] = updates["claim_number"]

    extracted = state.get("extracted_data")
    if not isinstance(extracted, dict):
        extracted = {"status": "PENDING", "missing_information": []}

    extracted_field_map = [
        "policyholder_name",
        "policy_number",
        "claim_number",
        "claim_type",
        "incident_date",
        "incident_location",
        "incident_description",
        "reported_cause",
        "claimed_amount",
    ]
    for field in extracted_field_map:
        if field in updates:
            val = updates[field]
            if val is not None:
                extracted[field] = _make_extracted_field(val)
            else:
                extracted.pop(field, None)
    state["extracted_data"] = extracted

    if "claim_type" in updates and updates["claim_type"]:
        classification = state.get("classification")
        if not isinstance(classification, dict):
            classification = {}
        classification["claim_type"] = updates["claim_type"]
        state["classification"] = classification


@router.post("/claims", status_code=201)
def create_claim(
    payload: Optional[ClaimCreateRequest] = Body(default=None),
    current_user: dict = Depends(get_current_user),
):
    claim_id = str(uuid.uuid4())
    now = datetime.utcnow().isoformat()

    claim_number = payload.claim_number if (payload and payload.claim_number) else f"CLM-{datetime.utcnow().year}-{claim_id[:8].upper()}"
    if claim_number_exists(claim_number):
        raise HTTPException(status_code=409, detail="A claim with this claim number already exists")

    state: Dict[str, Any] = {
        "claim_id": claim_id,
        "claim_number": claim_number,
        "user_id": current_user["id"],
        "created_at": now,
        "updated_at": now,
        "claim_details": {},
        "documents": [],
        "extracted_data": None,
        "extraction_sources": [],
        "classification": None,
        "checklist": [],
        "retrieved_policy_evidence": [],
        "coverage_assessment": None,
        "fraud_assessment": None,
        "settlement": None,
        "clarifications": [],
        "reviewer_feedback": None,
        "triage_report": None,
        "customer_communication": None,
        "human_reviews": [],
        "workflow_status": "CREATED",
        "current_agent": "none",
        "errors": [],
        "retry_count": 0,
        "audit_log": [f"[{datetime.utcnow().strftime('%H:%M:%S')}] Claim {claim_number} created."],
    }

    if payload:
        submitted = payload.model_dump(exclude_none=True)
        submitted["claim_number"] = claim_number
        _sync_details_into_state(state, submitted)

    save_claim(claim_id, state)
    return {"claim_id": claim_id, "claim_number": claim_number, "status": "CREATED", "state": state}


@router.get("/claims")
def list_claims(current_user: dict = Depends(get_current_user)):
    all_claims = get_all_claims(user_id=current_user["id"])
    lightweight_claims = []
    for c in all_claims:
        state = c.get("state", {})

        extracted_data = state.get("extracted_data")
        if not isinstance(extracted_data, dict):
            extracted_data = {}

        classification = state.get("classification")
        if not isinstance(classification, dict):
            classification = {}

        fraud_assessment = state.get("fraud_assessment")
        if not isinstance(fraud_assessment, dict):
            fraud_assessment = {}

        settlement = state.get("settlement")
        if not isinstance(settlement, dict):
            settlement = {}

        claim_details = state.get("claim_details")
        if not isinstance(claim_details, dict):
            claim_details = {}

        docs = [
            {
                "document_id": d.get("document_id"),
                "filename": d.get("filename"),
                "document_type": d.get("document_type"),
            }
            for d in (state.get("documents") or [])
            if isinstance(d, dict)
        ]

        lightweight_claims.append({
            "claim_id": c["claim_id"],
            "state": {
                "claim_number": state.get("claim_number"),
                "workflow_status": state.get("workflow_status"),
                "current_agent": state.get("current_agent"),
                "created_at": state.get("created_at"),
                "updated_at": state.get("updated_at"),
                "claim_details": claim_details,
                "extracted_data": {
                    "policyholder_name": extracted_data.get("policyholder_name"),
                    "policy_number": extracted_data.get("policy_number"),
                    "claimed_amount": extracted_data.get("claimed_amount"),
                    "incident_date": extracted_data.get("incident_date"),
                    "claim_type": extracted_data.get("claim_type"),
                },
                "classification": {
                    "claim_type": classification.get("claim_type"),
                    "severity": classification.get("severity"),
                    "urgency": classification.get("urgency"),
                },
                "fraud_assessment": {
                    "risk_score": fraud_assessment.get("risk_score"),
                    "risk_level": fraud_assessment.get("risk_level"),
                } if fraud_assessment else None,
                "settlement": {
                    "preliminary_payable": settlement.get("preliminary_payable"),
                } if settlement else None,
                "documents": docs,
                "audit_log": (state.get("audit_log") or [])[-5:],
            },
        })
    return lightweight_claims


@router.get("/claims/{claim_id}/report")
def get_report(claim_id: str, current_user: dict = Depends(get_current_user)):
    state = get_authorized_claim(claim_id, current_user)
    return state.get("triage_report")

@router.get("/analytics")
def get_analytics(current_user: dict = Depends(get_current_user)):
    claims = get_all_claims(user_id=current_user["id"])
    
    total = len(claims)
    approved = 0
    rejected = 0
    pending = 0
    
    amount_by_type = {}
    
    risk_strat = {
        "Low Risk (<25)": 0,
        "Medium Risk (25-50)": 0,
        "Elevated (51-85)": 0,
        "Critical / Fraud Flag": 0
    }
    for c in claims:
        st = c.get("state", {})
        status = st.get("workflow_status", "")
        if status == "COMPLETED":
            # Just inferring from the extracted data or report, but let's use a simple heuristic
            report = st.get("triage_report")
            if report and report.get("final_decision") in ["APPROVED", "FAST_TRACK"]:
                approved += 1
            elif report and report.get("final_decision") in ["REJECTED", "FLAGGED_FOR_FRAUD"]:
                rejected += 1
            else:
                pending += 1
        elif status == "RUNNING":
            pending += 1
            
        c_type = "unknown"
        if st.get("classification") and isinstance(st["classification"], dict):
            c_type = st["classification"].get("claim_type", "unknown").replace("_", " ").title()
            
        extracted = st.get("extracted_data")
        amount = 0
        if extracted and isinstance(extracted, dict) and extracted.get("claimed_amount"):
            try:
                # Basic string to float extraction
                import re
                val = str(extracted["claimed_amount"].get("value", "0"))
                amount = float(re.sub(r'[^\d.]', '', val))
            except:
                amount = 0
                
        if c_type not in amount_by_type:
            amount_by_type[c_type] = 0
        amount_by_type[c_type] += amount
        
        # Risk Stratification
        fraud = st.get("fraud_assessment")
        if fraud and isinstance(fraud, dict):
            score = fraud.get("risk_score", 0)
            if score < 25: risk_strat["Low Risk (<25)"] += 1
            elif score <= 50: risk_strat["Medium Risk (25-50)"] += 1
            elif score <= 85: risk_strat["Elevated (51-85)"] += 1
            else: risk_strat["Critical / Fraud Flag"] += 1
        else:
            risk_strat["Low Risk (<25)"] += 1

    # Dynamic 7-day velocity data based on actual claims
    today_date = datetime.utcnow().date()
    # Initialize 7 days tracking dicts
    velocity_map = {}
    for i in range(6, -1, -1):
        d = today_date - timedelta(days=i)
        velocity_map[d] = {"date": d.strftime("%a"), "intake": 0, "settled": 0, "escalated": 0}
        
    for c in claims:
        st = c.get("state", {})
        
        # Parse created_at
        c_at_str = st.get("created_at")
        if c_at_str:
            try:
                c_date = datetime.fromisoformat(c_at_str).date()
                if c_date in velocity_map:
                    velocity_map[c_date]["intake"] += 1
            except Exception:
                pass
                
        # Parse updated_at
        u_at_str = st.get("updated_at")
        if u_at_str:
            try:
                u_date = datetime.fromisoformat(u_at_str).date()
                if u_date in velocity_map:
                    status = st.get("workflow_status", "")
                    if status == "COMPLETED":
                        rep = st.get("triage_report", {})
                        if isinstance(rep, dict) and rep.get("final_decision") in ["APPROVED", "FAST_TRACK", "REJECTED"]:
                            velocity_map[u_date]["settled"] += 1
                        else:
                            velocity_map[u_date]["escalated"] += 1
                    elif status in ["ESCALATED", "PENDING_DOCUMENTS"]:
                        velocity_map[u_date]["escalated"] += 1
            except Exception:
                pass

    # Advanced Metrics Calculation
    total_time_mins = 0
    completed_claims = 0
    siu_active_count = 0
    urgent_count = risk_strat.get("Critical / Fraud Flag", 0)
    
    last_7_days = datetime.utcnow() - timedelta(days=7)
    prior_7_days = datetime.utcnow() - timedelta(days=14)
    current_week_claims = 0
    prior_week_claims = 0
    auto_cleared = 0

    for c in claims:
        st = c.get("state", {})
        status = st.get("workflow_status", "")
        
        c_at_str = st.get("created_at")
        u_at_str = st.get("updated_at")
        if c_at_str:
            try:
                c_dt = datetime.fromisoformat(c_at_str)
                if c_dt >= last_7_days:
                    current_week_claims += 1
                elif c_dt >= prior_7_days:
                    prior_week_claims += 1
            except: pass
            
        if status == "COMPLETED" and c_at_str and u_at_str:
            try:
                c_dt = datetime.fromisoformat(c_at_str)
                u_dt = datetime.fromisoformat(u_at_str)
                diff = (u_dt - c_dt).total_seconds() / 60.0
                total_time_mins += diff
                completed_claims += 1
                
                rep = st.get("triage_report", {})
                if isinstance(rep, dict) and rep.get("final_decision") in ["APPROVED", "FAST_TRACK"]:
                    auto_cleared += 1
            except: pass
            
        if status in ["ESCALATED", "PENDING_DOCUMENTS"]:
            siu_active_count += 1
            
    avg_decision_time_mins = round(total_time_mins / completed_claims, 1) if completed_claims > 0 else 0
    auto_clearance_rate = round((auto_cleared / completed_claims) * 100, 1) if completed_claims > 0 else 0
    
    total_vs_last_wk = 0
    if prior_week_claims > 0:
        total_vs_last_wk = round(((current_week_claims - prior_week_claims) / prior_week_claims) * 100, 1)
    else:
        total_vs_last_wk = 100 if current_week_claims > 0 else 0

    processing_velocity = list(velocity_map.values())
    
    # Generate Agent metrics based on volume
    agent_metrics = {
        "pipeline_latency": max(120, min(800, int(total * 2.4))),
        "intake_active": max(1, min(100, int(total * 0.4))),
        "intake_acc": 99.4,
        "class_active": max(1, min(100, int(total * 0.3))),
        "class_acc": 99.8,
        "policy_active": max(1, min(100, int(total * 0.5))),
        "policy_excl": max(0, min(50, int(rejected * 1.2))),
        "fraud_active": max(1, min(100, int(total * 0.2))),
        "fraud_flagged": urgent_count,
        "settle_active": max(1, min(100, int(approved * 0.8))),
        "critique_active": max(1, min(100, int(total * 0.15)))
    }

    return {
        "total": total,
        "approved": approved,
        "rejected": rejected,
        "pending": pending,
        "type_amounts": [{"name": k, "amount": v} for k, v in amount_by_type.items()],
        "risk_stratification": [{"name": k, "value": v} for k, v in risk_strat.items()],
        "processing_velocity": processing_velocity,
        "total_vs_last_wk": total_vs_last_wk,
        "auto_clearance_rate": auto_clearance_rate,
        "avg_decision_time_mins": avg_decision_time_mins,
        "urgent_count": urgent_count,
        "siu_active_count": siu_active_count,
        "current_week_claims": current_week_claims,
        "agent_metrics": agent_metrics
    }

@router.get("/claims/{claim_id}")
def get_claim(claim_id: str, current_user: dict = Depends(get_current_user)):
    state = get_authorized_claim(claim_id, current_user)
    reviews = get_claim_reviews(claim_id)
    if reviews:
        state["human_reviews"] = reviews
    return {"claim_id": claim_id, "state": state}


@router.put("/claims/{claim_id}")
def update_claim(
    claim_id: str,
    payload: ClaimUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    state = get_authorized_claim(claim_id, current_user)

    if state.get("workflow_status") == "RUNNING":
        raise HTTPException(status_code=409, detail="Cannot update claim while workflow is running")

    fields_to_update = payload.model_fields_set
    if not fields_to_update:
        raise HTTPException(status_code=400, detail="No update fields provided")

    updates = {field: getattr(payload, field) for field in fields_to_update}

    if "claim_number" in updates and updates["claim_number"]:
        if claim_number_exists(updates["claim_number"], exclude_claim_id=claim_id):
            raise HTTPException(status_code=409, detail="A claim with this claim number already exists")

    _sync_details_into_state(state, updates)

    if "audit_log" not in state or not isinstance(state["audit_log"], list):
        state["audit_log"] = []
    state["audit_log"].append({
        "timestamp": datetime.utcnow().isoformat(),
        "agent": "USER_UPDATE",
        "action": "UPDATED_DETAILS",
        "updated_fields": sorted(fields_to_update),
    })

    save_claim(claim_id, state)
    return {"claim_id": claim_id, "status": "UPDATED", "state": state}


@router.delete("/claims/{claim_id}")
def delete_claim(claim_id: str, current_user: dict = Depends(get_current_user)):
    state = get_authorized_claim(claim_id, current_user)

    status = state.get("workflow_status")
    if status == "RUNNING":
        raise HTTPException(status_code=409, detail="Cannot delete claim while workflow is running")
    if status in {"APPROVED", "REJECTED"}:
        raise HTTPException(status_code=409, detail="Cannot delete a finalized claim")

    for doc in state.get("documents") or []:
        if isinstance(doc, dict):
            filepath = (doc.get("metadata") or {}).get("filepath")
            if filepath and os.path.isfile(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass

    deleted = db_delete_claim(claim_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Claim not found")

    return {"status": "deleted", "claim_id": claim_id}


@router.get("/claims/{claim_id}/status")
def get_claim_status(claim_id: str, current_user: dict = Depends(get_current_user)):
    state = get_authorized_claim(claim_id, current_user)
    return {
        "workflow_status": state.get("workflow_status"),
        "current_agent": state.get("current_agent")
    }
