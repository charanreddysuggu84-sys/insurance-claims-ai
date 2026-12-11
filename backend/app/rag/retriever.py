from app.rag.vectorstore import VectorStore
from typing import List, Dict, Any, Optional


def normalize_policy_type(raw_type: Optional[str]) -> Optional[str]:
    if not raw_type:
        return None
    cleaned = raw_type.strip().lower()
    if any(k in cleaned for k in ("motor", "auto", "vehicle", "collision")):
        return "motor"
    if any(k in cleaned for k in ("health", "medical", "hospital")):
        return "health"
    if any(k in cleaned for k in ("property", "home", "fire")):
        return "property"
    if "travel" in cleaned:
        return "travel"
    if "liability" in cleaned:
        return "liability"
    return cleaned


class PolicyRetriever:
    def __init__(self, vector_store=None):
        self.vs = vector_store if vector_store is not None else VectorStore.get_instance()

    def retrieve(self, query: str, policy_type: str = None, n_results: int = 5) -> List[Dict[str, Any]]:
        normalized_type = normalize_policy_type(policy_type)
        where_clause = {"policy_type": normalized_type} if normalized_type else None

        results = self.vs.query(
            query_texts=[query],
            n_results=n_results,
            where=where_clause,
        )

        retrieved_evidence = []
        if results and "documents" in results and results["documents"]:
            docs = results["documents"][0]
            metas = results["metadatas"][0] if "metadatas" in results else []

            for i, doc_text in enumerate(docs):
                meta = metas[i] if i < len(metas) else {}
                retrieved_evidence.append({
                    "text": doc_text,
                    "document": meta.get("document", "Unknown"),
                    "policy_type": meta.get("policy_type", "Unknown"),
                    "score": meta.get("score"),
                })

        return retrieved_evidence
