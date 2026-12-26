from unittest.mock import Mock

from app.services import cache, rag


def test_repeat_query_uses_serialized_response(monkeypatch):
    store = {}
    redis = Mock()
    redis.get.side_effect = store.get
    redis.setex.side_effect = lambda key, ttl, value: store.update({key: value})
    monkeypatch.setattr(cache, "_get_client", lambda: redis)
    search = Mock(return_value=[(Mock(page_content="Paris", metadata={"doc_id": "1"}), 0.92)])
    monkeypatch.setattr(rag.vectorstore, "similarity_search", search)
    chain = Mock()
    chain.invoke.return_value = "4. ANSWER: Paris"
    monkeypatch.setattr(rag, "_build_chain", lambda: chain)
    question = "Which city?"
    first = rag.answer_question(question, 2)
    assert not first.cached
    second = rag.answer_question(question, 2)
    assert second.cached
    assert second.model_dump(exclude={"cached"}) == first.model_dump(exclude={"cached"})
    search.assert_called_once()
    chain.invoke.assert_called_once()
    assert not rag.answer_question(question, 3).cached
