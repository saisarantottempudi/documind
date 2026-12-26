import json
from importlib.metadata import distributions
from unittest.mock import Mock

import httpx
import pytest

from app.services import vectorstore as store

COLLECTION = "5a34eb47-d206-4532-be10-7dfd06c45f89"


def test_excluded_runtime_packages():
    packages = {dist.name.lower().replace("_", "-") for dist in distributions()}
    assert packages.isdisjoint({"chromadb", "langchain-chroma", "orjson"})


@pytest.fixture
def transport(monkeypatch):
    requests = []
    replies = []

    def handle(request):
        assert request.url.path.startswith("/api/v2/")
        if request.url.path.endswith("/collections"):
            assert json.loads(request.content) == {"name": "documind", "get_or_create": True}
            return httpx.Response(200, json={"id": COLLECTION})
        requests.append(request)
        return replies.pop(0)

    def client(timeout=30):
        return httpx.Client(base_url="http://test/api/v2/", transport=httpx.MockTransport(handle))

    embed = Mock()
    embed.embed_documents.side_effect = lambda texts: [[1.0, 0.0] for _ in texts]
    embed.embed_query.return_value = [1.0, 0.0]
    monkeypatch.setattr(store, "_client", client)
    monkeypatch.setattr(store, "get_embeddings", lambda: embed)
    return requests, replies


def test_batch_preserves_chunk_ids(transport):
    requests, replies = transport
    replies.extend([httpx.Response(200), httpx.Response(200)])
    assert store.index_chunks(["text"] * 129, "doc", "example.txt") == 129
    assert requests[1].url.path.endswith(f"/{COLLECTION}/upsert")
    payload = json.loads(requests[1].content)
    assert payload["ids"] == ["doc_128"]
    assert payload["metadatas"][0]["chunk_index"] == 128
    assert payload["embeddings"] == [[1.0, 0.0]]


def test_search_preserves_sources_and_scores(transport):
    requests, replies = transport
    replies.append(
        httpx.Response(
            200,
            json={
                "documents": [["passage"]],
                "metadatas": [[{"doc_id": "one"}]],
                "distances": [[0.0]],
            },
        )
    )
    ((doc, score),) = store.similarity_search("question", 3)
    assert doc.page_content == "passage" and doc.metadata["doc_id"] == "one"
    assert score == 1.0
    assert json.loads(requests[0].content)["n_results"] == 3


def test_list_and_delete_only_matched_ids(transport):
    requests, replies = transport
    metadata = {"doc_id": "one", "filename": "first.txt"}
    replies.extend(
        [
            httpx.Response(200, json={"metadatas": [metadata] * 500}),
            httpx.Response(200, json={"metadatas": [metadata]}),
            httpx.Response(200, json={"ids": ["one_0"]}),
            httpx.Response(200),
            httpx.Response(200, json={"ids": []}),
        ]
    )
    assert store.list_documents() == [dict(metadata, chunks=501)]
    assert json.loads(requests[1].content)["offset"] == 500
    assert store.delete_document("one") == 1
    assert json.loads(requests[2].content)["where"] == {"doc_id": "one"}
    assert json.loads(requests[3].content) == {"ids": ["one_0"]}
    assert store.delete_document("one") == 0


def test_heartbeat_propagates_failure(transport):
    requests, replies = transport
    replies.append(httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        store.heartbeat()
    assert requests[0].url.path == "/api/v2/heartbeat"
