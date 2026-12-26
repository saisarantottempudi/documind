"""Use Chroma's v2 HTTP interface. The API never loads Chroma's Python runtime."""

from contextlib import contextmanager
from math import sqrt
from uuid import UUID

import httpx
from langchain_core.documents import Document

from app.core.config import settings
from app.core.logging import logger
from app.services.embedder import get_embeddings

_COLLECTIONS = "tenants/default_tenant/databases/default_database/collections"


def _client(timeout: float = 30) -> httpx.Client:
    return httpx.Client(
        base_url=f"http://{settings.chroma_host}:{settings.chroma_port}/api/v2/",
        timeout=timeout,
        trust_env=False,
    )


def heartbeat() -> None:
    with _client(timeout=3) as client:
        client.get("heartbeat").raise_for_status()


@contextmanager
def _collection():
    with _client() as client:
        result = (
            client.post(
                _COLLECTIONS, json={"name": settings.chroma_collection, "get_or_create": True}
            )
            .raise_for_status()
            .json()
        )
        collection_id = UUID(result["id"])
        config = result.get("configuration_json") or {}
        space = (config.get("hnsw") or {}).get("space", "l2")
        yield client, f"{_COLLECTIONS}/{collection_id}", space


def index_chunks(chunks: list[str], doc_id: str, filename: str) -> int:
    if not chunks:
        return 0
    embeddings = get_embeddings()
    with _collection() as (client, path, _):
        for start in range(0, len(chunks), 128):
            batch = chunks[start : start + 128]
            indices = range(start, start + len(batch))
            client.post(
                f"{path}/upsert",
                json={
                    "ids": [f"{doc_id}_{i}" for i in indices],
                    "documents": batch,
                    "embeddings": embeddings.embed_documents(batch),
                    "metadatas": [
                        {"doc_id": doc_id, "filename": filename, "chunk_index": i} for i in indices
                    ],
                },
            ).raise_for_status()
    logger.info("chunks_indexed", doc_id=doc_id, count=len(chunks))
    return len(chunks)


def _relevance(distance: float, space: str) -> float:
    # Preserve the relevance conversion used by the previous LangChain adapter.
    if space == "l2":
        return 1 - distance / sqrt(2)
    if space == "cosine":
        return 1 - distance
    if space == "ip":
        return 1 - distance if distance > 0 else -distance
    raise ValueError("Unsupported Chroma distance metric")


def similarity_search(question: str, top_k: int) -> list[tuple[Document, float]]:
    vector = get_embeddings().embed_query(question)
    with _collection() as (client, path, space):
        result = (
            client.post(
                f"{path}/query",
                json={
                    "query_embeddings": [vector],
                    "n_results": top_k,
                    "include": ["documents", "metadatas", "distances"],
                },
            )
            .raise_for_status()
            .json()
        )
    return [
        (Document(page_content=text, metadata=meta), _relevance(distance, space))
        for text, meta, distance in zip(
            result["documents"][0], result["metadatas"][0], result["distances"][0], strict=True
        )
    ]


def list_documents() -> list[dict]:
    seen: dict[str, dict] = {}
    with _collection() as (client, path, _):
        offset = 0
        while True:
            page = (
                client.post(
                    f"{path}/get", json={"include": ["metadatas"], "limit": 500, "offset": offset}
                )
                .raise_for_status()
                .json()
            )
            rows = page["metadatas"]
            for meta in rows:
                doc_id = meta["doc_id"]
                doc = seen.setdefault(
                    doc_id, {"doc_id": doc_id, "filename": meta["filename"], "chunks": 0}
                )
                doc["chunks"] += 1
            if len(rows) < 500:
                break
            offset += len(rows)
    return list(seen.values())


def delete_document(doc_id: str) -> int:
    removed = 0
    with _collection() as (client, path, _):
        while True:
            page = (
                client.post(
                    f"{path}/get", json={"where": {"doc_id": doc_id}, "include": [], "limit": 500}
                )
                .raise_for_status()
                .json()
            )
            ids = page["ids"]
            if ids:
                client.post(f"{path}/delete", json={"ids": ids}).raise_for_status()
                removed += len(ids)
            if len(ids) < 500:
                break
    logger.info("document_deleted", doc_id=doc_id, chunks_removed=removed)
    return removed
