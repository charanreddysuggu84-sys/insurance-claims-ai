import time
from app.rag.vectorstore import KnowledgeBaseError
from langchain_groq import ChatGroq
from langchain_core.prompts import PromptTemplate
from app.graph.state import ClaimState
from app.models.coverage import CoverageAssessment
from app.rag.retriever import PolicyRetriever
import json

def coverage_agent(state: ClaimState) -> ClaimState:
    print("--- COVERAGE AGENT ---")
    state["current_agent"] = "coverage_agent"
    
    extracted_data = state.get("extracted_data")
    classification = state.get("classification")
    
    if not extracted_data or not classification:
        state["errors"].append({"agent": "coverage_agent", "error": "Missing extraction or classification data"})
        return state
        
    policy_type = classification.claim_type.lower()
    
    # 1. RAG Retrieval (bounded retry for transient errors only)
    query = f"Coverage rules, limits, exclusions, deductibles, and required documents for {policy_type} insurance claim."
    if extracted_data.reported_cause and extracted_data.reported_cause.value:
        query += f" Incident cause: {extracted_data.reported_cause.value}."

    retrieved_evidence = None
    kb_error = None
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        try:
            retriever = PolicyRetriever()
            retrieved_evidence = retriever.retrieve(query=query, policy_type=policy_type, n_results=5)
            kb_error = None
            break
        except KnowledgeBaseError as exc:
            kb_error = exc
            if exc.retryable and attempt < max_attempts:
                print(f"Knowledge base error (attempt {attempt}/{max_attempts}), retrying: {exc}")
                time.sleep(2 * attempt)
                continue
            break
        except Exception as exc:
            kb_error = KnowledgeBaseError(
                f"Unexpected retrieval error ({type(exc).__name__}): {exc}", retryable=False
            )
            break

    if kb_error is not None:
        # Infrastructure problem: NOT a policy decision. Do not create a coverage assessment.
        state["retrieved_policy_evidence"] = []
        state["errors"].append({
            "agent": "coverage_agent",
            "error_type": "KNOWLEDGE_BASE_UNAVAILABLE",
            "error": f"Knowledge base unavailable: {kb_error}",
            "retryable": kb_error.retryable,
        })
        state["workflow_status"] = "FAILED"
        return state

    state["retrieved_policy_evidence"] = retrieved_evidence

    if not retrieved_evidence:
        # Knowledge base works, but holds nothing for this policy type: information is missing.
        state["coverage_assessment"] = CoverageAssessment(
            conditions=[],
            overall_status="INFORMATION REQUIRED",
            notes=(
                f"No policy evidence was found in the knowledge base for policy type '{policy_type}'. "
                "This is a gap in the policy documents, not a coverage decision. Manual policy review is required."
            ),
        )
        return state
    
    evidence_text = ""
    for idx, ev in enumerate(retrieved_evidence):
        evidence_text += f"\n--- Evidence {idx + 1} from {ev['document']} ---\n{ev['text']}\n"
        
    # 2. LLM Evaluation
    llm = ChatGroq(model="openai/gpt-oss-120b", temperature=0)
    
    prompt = PromptTemplate(
        template="""You are an expert insurance coverage assessment agent.
Evaluate the claim based ONLY on the retrieved policy evidence. DO NOT invent or assume policy terms, limits, or deductibles.

Extracted Claim Data:
{extracted_data}

Retrieved Policy Evidence:
{evidence_text}

Rules:
1. For each condition found in the evidence (e.g., Filing deadline, Mandatory documents like FIR, Deductibles, Limits), evaluate if the claim complies.
2. Status must be one of: COMPLIANT, NON_COMPLIANT, PARTIALLY_COVERED, INFORMATION_REQUIRED.
3. If evidence is missing for a key assessment, state INFORMATION_REQUIRED.
4. Set the overall_status appropriately based on individual conditions.
5. Provide reasoning and cite the source document.

Respond strictly with a JSON matching the requested structure.
""",
        input_variables=["extracted_data", "evidence_text"]
    )
    
    chain = prompt | llm.with_structured_output(CoverageAssessment)
    
    try:
        coverage_result = chain.invoke({
            "extracted_data": extracted_data.model_dump_json(),
            "evidence_text": evidence_text
        })
        state["coverage_assessment"] = coverage_result
        
    except Exception as e:
        print(f"Coverage error: {e}")
        state["errors"].append({"agent": "coverage_agent", "error": str(e)})
        
    return state