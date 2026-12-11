from pydantic import BaseModel, Field, EmailStr, field_validator
from typing import List, Optional
from datetime import date, datetime
from .document import ExtractedField

ALLOWED_CLAIM_TYPES = {"MOTOR", "HEALTH", "PROPERTY", "TRAVEL", "LIABILITY"}

def _validate_non_empty_trimmed(value: Optional[str], field_name: str) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace")
    return cleaned

class ClaimCreateRequest(BaseModel):
    claim_number: Optional[str] = Field(default=None, max_length=64)
    policyholder_name: Optional[str] = Field(default=None, max_length=200)
    policyholder_email: Optional[EmailStr] = None
    policyholder_phone: Optional[str] = Field(default=None, max_length=40)
    policy_number: Optional[str] = Field(default=None, max_length=100)
    claim_type: Optional[str] = Field(default=None, max_length=50)
    incident_date: Optional[str] = None
    incident_location: Optional[str] = Field(default=None, max_length=300)
    incident_description: Optional[str] = Field(default=None, max_length=5000)
    reported_cause: Optional[str] = Field(default=None, max_length=500)
    claimed_amount: Optional[float] = Field(default=None, ge=0)

    @field_validator(
        "claim_number",
        "policyholder_name",
        "policyholder_phone",
        "policy_number",
        "incident_location",
        "incident_description",
        "reported_cause",
    )
    @classmethod
    def check_trimmed_strings(cls, v: Optional[str], info) -> Optional[str]:
        return _validate_non_empty_trimmed(v, info.field_name)

    @field_validator("claim_type")
    @classmethod
    def check_claim_type(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip().upper()
        if cleaned not in ALLOWED_CLAIM_TYPES:
            raise ValueError(f"claim_type must be one of: {', '.join(sorted(ALLOWED_CLAIM_TYPES))}")
        return cleaned

    @field_validator("incident_date")
    @classmethod
    def check_incident_date(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("incident_date cannot be empty")
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError:
            raise ValueError("incident_date must be in YYYY-MM-DD format")
        return cleaned

class ClaimUpdateRequest(ClaimCreateRequest):
    pass

class ClaimExtraction(BaseModel):
    policyholder_name: Optional[ExtractedField] = None
    policy_number: Optional[ExtractedField] = None
    claim_number: Optional[ExtractedField] = None
    claim_type: Optional[ExtractedField] = None
    incident_date: Optional[ExtractedField] = None
    filing_date: Optional[ExtractedField] = None
    incident_location: Optional[ExtractedField] = None
    incident_description: Optional[ExtractedField] = None
    reported_cause: Optional[ExtractedField] = None
    claimed_amount: Optional[ExtractedField] = None
    itemized_costs: Optional[ExtractedField] = None
    supporting_documents: Optional[ExtractedField] = None
    prior_claim_references: Optional[ExtractedField] = None
    submission_channel: Optional[ExtractedField] = None
    
    status: str = Field(default="PENDING", description="Status of extraction: PENDING, COMPLETED, or INFORMATION_REQUIRED")
    missing_information: List[str] = Field(default_factory=list)

class ChecklistItem(BaseModel):
    document: str
    is_present: bool
    is_mandatory: bool
    evidence_source: Optional[str] = None

class ClaimClassification(BaseModel):
    claim_type: str = Field(description="Motor, Health, Property, Travel, Liability")
    severity: str = Field(description="Minor, Moderate, Major, Catastrophic")
    urgency: str = Field(description="Routine, Expedited, Emergency")
    documentation_status: str = Field(description="Complete, Incomplete")
    claim_history_type: str = Field(description="First-time, Repeat")
    checklist: List[ChecklistItem] = Field(default_factory=list)

class ClarificationRequest(BaseModel):
    reason: str
    required_document: Optional[str] = None
    related_claim_field: Optional[str] = None
    priority: str = Field(description="HIGH | MEDIUM | LOW")
    source_rule: Optional[str] = None

class TriageReport(BaseModel):
    claim_id: str
    recommendation: str = Field(description="REQUEST_DOCUMENTS | MANUAL_REVIEW | SIU_REVIEW | COVERAGE_REVIEW | ESCALATE | PREPARE_FOR_ADJUSTER")
    summary: str
    assumptions: List[str] = Field(default_factory=list)
    unresolved_information: List[str] = Field(default_factory=list)

