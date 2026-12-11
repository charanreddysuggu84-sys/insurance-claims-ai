from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from app.db.database import save_claim, save_claim_review
from app.api.auth import get_current_user
from app.api.claims import get_authorized_claim

router = APIRouter()

ALLOWED_REVIEW_ACTIONS = {"APPROVE", "REJECT", "REQUEST_DOCUMENTS", "ESCALATE"}


class ReviewDecision(BaseModel):
    action: str
    comment: str

    @field_validator("action")
    @classmethod
    def validate_action(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if cleaned not in ALLOWED_REVIEW_ACTIONS:
            raise ValueError(f"action must be one of: {', '.join(sorted(ALLOWED_REVIEW_ACTIONS))}")
        return cleaned

    @field_validator("comment")
    @classmethod
    def validate_comment(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("comment cannot be empty")
        return cleaned


@router.post("/claims/{claim_id}/review")
def review_claim(
    claim_id: str,
    decision: ReviewDecision,
    current_user: dict = Depends(get_current_user),
):
    state = get_authorized_claim(claim_id, current_user)

    review_record = save_claim_review(
        claim_id=claim_id,
        reviewer_id=current_user["id"],
        action=decision.action,
        comment=decision.comment,
    )
    review_record["reviewer_name"] = current_user.get("name")

    if "audit_log" not in state or not isinstance(state["audit_log"], list):
        state["audit_log"] = []
    state["audit_log"].append({
        "agent": "HUMAN_ADJUSTER",
        "reviewer_id": current_user["id"],
        "action": decision.action,
        "comment": decision.comment,
        "timestamp": review_record.get("created_at"),
    })

    if "human_reviews" not in state or not isinstance(state["human_reviews"], list):
        state["human_reviews"] = []
    state["human_reviews"].insert(0, review_record)

    # Update status based on decision
    if decision.action == "APPROVE":
        state["workflow_status"] = "APPROVED"
    elif decision.action == "REJECT":
        state["workflow_status"] = "REJECTED"
    elif decision.action == "REQUEST_DOCUMENTS":
        state["workflow_status"] = "PENDING_DOCUMENTS"
    elif decision.action == "ESCALATE":
        state["workflow_status"] = "ESCALATED"

    save_claim(claim_id, state)

    return {"status": "success", "new_status": state["workflow_status"], "review": review_record}
