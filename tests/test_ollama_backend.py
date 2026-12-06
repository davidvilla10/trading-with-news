"""Backend de Ollama con un servidor simulado (sin red ni Ollama instalado)."""
import io
import json

import pytest

from twn.filter.llm import LLMError, Usage, classify, make_client
from twn.filter.ollama_backend import RoutingClient, is_ollama
from tests.test_llm_classifier import ITEMS, TICKERS, _r


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_opener(reply: dict, seen: list):
    def opener(req, timeout):
        seen.append((req.full_url, json.loads(req.data.decode("utf-8")), timeout))
        return FakeResp(json.dumps(reply).encode("utf-8"))
    return opener


def test_ollama_classify_end_to_end_with_fake_server():
    seen = []
    content = json.dumps({"results": [_r("1"), _r("2", relevant=False, event="otro",
                                                   direction="neutral")]})
    reply = {"message": {"content": content}, "done_reason": "stop",
             "prompt_eval_count": 900, "eval_count": 120}
    client = RoutingClient(None, host="http://oracle:11434", opener=fake_opener(reply, seen))
    u = Usage()
    out = classify(ITEMS, "NVDA", TICKERS, client=client, model="ollama:qwen3:8b", usage=u)
    assert out["1"].relevant and not out["2"].relevant
    url, body, _ = seen[0]
    assert url == "http://oracle:11434/api/chat"
    assert body["model"] == "qwen3:8b" and body["stream"] is False
    assert body["format"]["properties"]["results"]["type"] == "array"     # JSON Schema
    assert body["messages"][0]["role"] == "system" and "clasificador" in body["messages"][0]["content"]
    assert "fallbacks" not in body and body["options"]["temperature"] == 0
    assert u.by_model["ollama:qwen3:8b"][:3] == [1, 900, 120] and u.cost_usd() == 0.0


def test_ollama_truncated_answer_is_an_error():
    reply = {"message": {"content": "{"}, "done_reason": "length"}
    client = RoutingClient(None, opener=fake_opener(reply, []))
    with pytest.raises(LLMError, match="cortada"):
        classify(ITEMS, "NVDA", TICKERS, client=client, model="ollama:qwen3:8b")


def test_routing_without_key_only_serves_ollama():
    client = make_client(None)
    assert isinstance(client, RoutingClient)
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        classify(ITEMS, "NVDA", TICKERS, client=client, model="claude-haiku-5-5")
    assert is_ollama("ollama:gemma3:4b") and not is_ollama("claude-opus-5-5")


def test_routing_sends_claude_models_to_anthropic():
    from types import SimpleNamespace
    calls = []

    def create(**kw):
        calls.append(kw["model"])
        return SimpleNamespace(stop_reason="end_turn", usage=None, content=[SimpleNamespace(
            type="text", text=json.dumps({"results": [_r("1"), _r("2")]}))])

    fake_anthropic = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    client = RoutingClient(lambda: fake_anthropic, opener=fake_opener({}, []))
    classify(ITEMS, "NVDA", TICKERS, client=client, model="claude-haiku-5-5")
    assert calls == ["claude-haiku-5-5"]
