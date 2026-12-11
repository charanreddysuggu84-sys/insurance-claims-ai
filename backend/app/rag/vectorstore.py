import os
import time
from pinecone import Pinecone, ServerlessSpec
from pinecone.exceptions import PineconeApiException, NotFoundException
from langchain_google_genai import GoogleGenerativeAIEmbeddings


class KnowledgeBaseError(Exception):
    """Raised when the vector store / policy knowledge base cannot be accessed."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _is_permanent_pinecone_error(exc: Exception) -> bool:
    if isinstance(exc, NotFoundException):
        return True
    status = getattr(exc, "status", None)
    if status in (400, 401, 403, 404):
        return True
    msg = str(exc).upper()
    return any(code in msg for code in ("404", "NOT_FOUND", "401", "403", "UNAUTHORIZED", "INVALID_ARGUMENT"))


class VectorStore:
    _instance = None

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls):
        cls._instance = None

    def __init__(self):
        pinecone_api_key = os.getenv("PINECONE_API_KEY")
        if not pinecone_api_key:
            raise KnowledgeBaseError("PINECONE_API_KEY environment variable is not set", retryable=False)

        self.pc = Pinecone(api_key=pinecone_api_key)
        self.index_name = (os.getenv("PINECONE_INDEX_NAME") or "policy-knowledge-base").strip()
        self.dimension = 768
        self.embeddings = GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-001",
            output_dimensionality=self.dimension,
        )

        try:
            if not self.pc.has_index(self.index_name):
                raise KnowledgeBaseError(
                    f"Pinecone index '{self.index_name}' does not exist in the configured Pinecone project.",
                    retryable=False,
                )
            self.index = self.pc.Index(self.index_name)
        except KnowledgeBaseError:
            raise
        except Exception as exc:
            raise KnowledgeBaseError(
                f"Failed to connect to Pinecone index '{self.index_name}': {exc}",
                retryable=not _is_permanent_pinecone_error(exc),
            ) from exc

    @classmethod
    def ensure_index(cls, cloud: str = None, region: str = None) -> "VectorStore":
        """Creates the configured Pinecone serverless index if missing, then returns a connected VectorStore."""
        pinecone_api_key = os.getenv("PINECONE_API_KEY")
        if not pinecone_api_key:
            raise KnowledgeBaseError("PINECONE_API_KEY environment variable is not set", retryable=False)

        pc = Pinecone(api_key=pinecone_api_key)
        index_name = (os.getenv("PINECONE_INDEX_NAME") or "policy-knowledge-base").strip()
        cloud = cloud or os.getenv("PINECONE_CLOUD", "aws")
        region = region or os.getenv("PINECONE_REGION", "us-east-1")

        if not pc.has_index(index_name):
            pc.create_index(
                name=index_name,
                dimension=768,
                metric="cosine",
                spec=ServerlessSpec(cloud=cloud, region=region),
            )
            for _ in range(30):
                desc = pc.describe_index(index_name)
                if getattr(desc.status, "ready", False):
                    break
                time.sleep(2)

        cls.reset_instance()
        return cls.get_instance()

    def add_documents(self, documents: list[str], metadatas: list[dict], ids: list[str]):
        if not documents:
            return
        # Embed the documents
        vectors = self.embeddings.embed_documents(documents)

        # Prepare data for pinecone
        records = []
        for i in range(len(documents)):
            # Inject text into metadata so we can retrieve it
            meta = metadatas[i].copy()
            meta["text"] = documents[i]

            records.append((
                ids[i],
                vectors[i],
                meta,
            ))

        # Upsert in batches of 100
        batch_size = 100
        for i in range(0, len(records), batch_size):
            self.index.upsert(vectors=records[i:i + batch_size])

    def query(self, query_texts: list[str], n_results: int = 5, where: dict = None):
        if not query_texts:
            return {"documents": [[]], "metadatas": [[]]}

        query_text = query_texts[0]
        try:
            query_vector = self.embeddings.embed_query(query_text)
            results = self.index.query(
                vector=query_vector,
                top_k=n_results,
                filter=where,
                include_metadata=True,
            )
        except Exception as exc:
            raise KnowledgeBaseError(
                f"Vector store query failed for index '{self.index_name}': {exc}",
                retryable=not _is_permanent_pinecone_error(exc),
            ) from exc

        retrieved_docs = []
        retrieved_metas = []

        for match in results.get("matches", []):
            meta = dict(match.get("metadata") or {})
            retrieved_docs.append(meta.pop("text", ""))
            if "score" in match:
                meta["score"] = match["score"]
            retrieved_metas.append(meta)

        return {
            "documents": [retrieved_docs],
            "metadatas": [retrieved_metas],
        }
