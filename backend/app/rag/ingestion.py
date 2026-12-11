import os
from pathlib import Path
from dotenv import load_dotenv
from langchain_text_splitters import RecursiveCharacterTextSplitter
from app.rag.vectorstore import VectorStore
from app.documents.processor import DocumentProcessor

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def ingest_document(filepath: str, policy_type: str, ensure_index: bool = False):
    """
    Ingests a document (PDF/DOCX/MD/TXT) into the vector store.
    """
    filename = os.path.basename(filepath)
    doc_type = filepath.split('.')[-1].lower()
    normalized_policy_type = policy_type.strip().lower()

    # Text extraction
    if doc_type in ['pdf', 'docx', 'doc']:
        processor = DocumentProcessor()
        doc_info = processor.process_file(filepath, doc_type, filename)
        text = doc_info.text
    elif doc_type in ['txt', 'md']:
        with open(filepath, 'r', encoding='utf-8') as f:
            text = f.read()
    else:
        raise ValueError(f"Unsupported file type for ingestion: {doc_type}")

    # Chunking
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=100,
        length_function=len,
    )
    chunks = text_splitter.split_text(text)

    # Prepare metadata and deterministic IDs so re-ingestion is idempotent
    documents = []
    metadatas = []
    ids = []

    for i, chunk in enumerate(chunks):
        documents.append(chunk)
        metadatas.append({
            "document": filename,
            "policy_type": normalized_policy_type,
            "chunk_index": i,
        })
        ids.append(f"{normalized_policy_type}_{filename}_{i}")

    vs = VectorStore.ensure_index() if ensure_index else VectorStore.get_instance()
    vs.add_documents(documents=documents, metadatas=metadatas, ids=ids)
    return len(chunks)


def ingest_knowledge_base(knowledge_base_dir: str = None) -> dict:
    """Ingests all policy documents under knowledge_base/<policy_type>/ into the configured Pinecone index."""
    if knowledge_base_dir is None:
        knowledge_base_dir = str(Path(__file__).resolve().parents[3] / "knowledge_base")

    VectorStore.ensure_index()
    summary = {}
    base_path = Path(knowledge_base_dir)
    if not base_path.exists():
        raise FileNotFoundError(f"Knowledge base directory not found: {knowledge_base_dir}")

    for file_path in sorted(base_path.rglob("*")):
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() not in {".pdf", ".docx", ".doc", ".txt", ".md"}:
            continue
        rel_parts = file_path.relative_to(base_path).parts
        policy_type = rel_parts[0].lower() if len(rel_parts) > 1 else "general"
        count = ingest_document(str(file_path), policy_type=policy_type, ensure_index=False)
        summary[str(file_path.relative_to(base_path))] = count

    return summary


if __name__ == "__main__":
    results = ingest_knowledge_base()
    print("Ingested knowledge base documents:", results)
