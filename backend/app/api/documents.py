from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
import shutil
import os
import uuid
from app.db.database import save_claim
from app.documents.processor import DocumentProcessor
from app.api.auth import get_current_user
from app.api.claims import get_authorized_claim

router = APIRouter()

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_DOC_EXTENSIONS = {"pdf", "docx", "doc", "jpg", "jpeg", "png"}

@router.post("/claims/{claim_id}/documents")
async def upload_document(
    claim_id: str,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    state = get_authorized_claim(claim_id, current_user)

    if not file.filename or "." not in file.filename:
        raise HTTPException(status_code=400, detail="File must have a valid filename and extension")

    safe_filename = os.path.basename(file.filename)
    doc_type = safe_filename.rsplit(".", 1)[-1].lower()
    if doc_type not in ALLOWED_DOC_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported document type '{doc_type}'. Allowed: {', '.join(sorted(ALLOWED_DOC_EXTENSIONS))}",
        )

    stored_name = f"{claim_id}_{uuid.uuid4().hex[:8]}_{safe_filename}"
    filepath = os.path.join(UPLOAD_DIR, stored_name)
    with open(filepath, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    processor = DocumentProcessor()
    doc_info = processor.process_file(filepath, doc_type, safe_filename)

    if "documents" not in state or not isinstance(state["documents"], list):
        state["documents"] = []
    state["documents"].append(doc_info.model_dump())
    save_claim(claim_id, state)

    return {"status": "success", "document_id": doc_info.document_id, "filename": safe_filename}
