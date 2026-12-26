"""Exercise a disposable Chroma collection without downloading model weights."""

from time import sleep
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx

from app.core.config import settings
from app.services import vectorstore


def main() -> None:
    settings.chroma_collection = f"smoke-{uuid4()}"
    for _ in range(30):
        try:
            vectorstore.heartbeat()
            break
        except httpx.HTTPError:
            sleep(1)
    else:
        raise RuntimeError("Chroma did not become ready")
    embeddings = Mock()
    embeddings.embed_documents.return_value = [[1.0, 0.0], [0.0, 1.0]]
    embeddings.embed_query.return_value = [1.0, 0.0]
    with patch.object(vectorstore, "get_embeddings", return_value=embeddings):
        assert vectorstore.index_chunks(["north", "east"], "sample", "map.txt") == 2
        assert vectorstore.list_documents() == [
            {"doc_id": "sample", "filename": "map.txt", "chunks": 2}
        ]
        first, score = vectorstore.similarity_search("north", 1)[0]
        assert first.page_content == "north" and score > 0.99
        assert vectorstore.delete_document("sample") == 2
        assert vectorstore.list_documents() == []


if __name__ == "__main__":
    main()
