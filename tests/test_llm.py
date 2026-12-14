import json

import pytest
import requests

from hive.config import Config
from hive.llm import AuthError, LLMError, OpenRouter, QuotaError


class FakeResponse:
    def __init__(self, status=200, lines=(), body=None):
        self.status_code = status
        self.encoding = None
        self._lines = list(lines)
        self._body = body
        self.text = json.dumps(body) if body is not None else ""

    def iter_lines(self, decode_unicode=False):
        yield from self._lines

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body

    def close(self):
        pass


def stream(*deltas, finish="stop", model="model-a"):
    lines = [": OPENROUTER PROCESSING", ""]
    for delta in deltas:
        lines += ["data: " + json.dumps({"model": model, "choices": [{"delta": delta}]}), ""]
    lines += ["data: " + json.dumps({"model": model, "choices": [{"delta": {}, "finish_reason": finish}]}),
              "", "data: [DONE]"]
    return FakeResponse(lines=lines)


def error(status, message, **metadata):
    return FakeResponse(status=status, body={"error": {"message": message, "code": status, "metadata": metadata}})


class Wire:
    """Stands in for requests.post: replays queued responses and records what was sent."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.sent = []

    def __call__(self, url, headers=None, json=None, **kwargs):
        self.sent.append({"url": url, "headers": headers, "payload": json})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def models(self):
        return [call["payload"]["model"] for call in self.sent]


def unreachable(url, **kwargs):
    raise requests.ConnectionError("offline")


def client(config, *responses, **kwargs):
    wire = Wire(*responses)
    kwargs.setdefault("get", unreachable)
    return OpenRouter(config, post=wire, **kwargs), wire


def test_streams_the_answer_and_reports_progress(config):
    llm, wire = client(config, stream({"reasoning": "hmm"}, {"content": "Hello "}, {"content": "world"}))
    seen = []
    reply = llm.chat("system text", "user text", on_text=seen.append)

    assert (reply.text, reply.model) == ("Hello world", "model-a")
    assert seen and seen[0] == "Hello "
    sent = wire.sent[0]
    assert sent["url"] == "https://llm.test/api/v1/chat/completions"
    assert sent["headers"] == {"Authorization": f"Bearer {config.api_key}"}
    assert sent["payload"]["stream"] is True
    assert sent["payload"]["reasoning"] == {"effort": "none"}
    assert [m["role"] for m in sent["payload"]["messages"]] == ["system", "user"]
    assert "response_format" not in sent["payload"]


def test_json_mode_asks_for_a_json_object(config):
    llm, wire = client(config, stream({"content": "{}"}))
    llm.chat("s", "u", json_mode=True)
    assert wire.sent[0]["payload"]["response_format"] == {"type": "json_object"}


def test_falls_back_to_the_next_model_and_rests_the_one_that_failed(config):
    llm, wire = client(
        config,
        error(429, "Provider returned error", raw="model-a is temporarily rate-limited upstream"),
        stream({"content": "from b"}, model="model-b"),
        stream({"content": "again from b"}, model="model-b"),
    )
    assert llm.chat("s", "u").model == "model-b"
    assert llm.chat("s", "u").text == "again from b"
    assert wire.models() == ["model-a", "model-b", "model-b"]


def test_a_model_openrouter_no_longer_offers_is_skipped(config):
    offered = lambda url, **kw: FakeResponse(body={"data": [{"id": "model-b"}]})
    llm, wire = client(config, stream({"content": "from b"}, model="model-b"), get=offered)
    assert llm.chat("s", "u").text == "from b"
    assert wire.models() == ["model-b"]


def test_a_rejected_request_shape_does_not_rest_the_model(config):
    llm, wire = client(
        config,
        error(400, "response_format is not supported by this model"),
        stream({"content": "{}"}, model="model-b"),
        stream({"content": "prose"}),
    )
    assert llm.chat("s", "u", json_mode=True).model == "model-b"
    assert llm.chat("s", "u").model == "model-a"
    assert wire.models() == ["model-a", "model-b", "model-a"]


def test_an_answer_lost_to_reasoning_counts_as_a_failure(config):
    llm, wire = client(config, stream({"reasoning": "thinking..."}, finish="length"), stream({"content": "ok"}))
    assert llm.chat("s", "u").text == "ok"
    assert wire.models() == ["model-a", "model-b"]


def test_a_model_that_requires_reasoning_is_retried_and_remembered(config):
    refusal = error(400, "Reasoning is mandatory for this endpoint and cannot be disabled.")
    llm, wire = client(config, refusal, stream({"content": "one"}), stream({"content": "two"}))
    llm.chat("s", "u")
    llm.chat("s", "u")
    assert wire.models() == ["model-a", "model-a", "model-a"]
    assert [call["payload"].get("reasoning") for call in wire.sent] == [
        {"effort": "none"}, {"effort": "low"}, {"effort": "low"}]


def test_a_rejected_key_stops_immediately(config):
    llm, wire = client(config, error(401, "No auth credentials found"))
    with pytest.raises(AuthError, match="rejected the API key"):
        llm.chat("s", "u")
    assert len(wire.sent) == 1


def test_a_missing_key_never_reaches_the_network(tmp_path):
    config = Config(api_key="", base_url="https://llm.test/api/v1", models=("model-a",), db_path=tmp_path / "x.db")
    llm, wire = client(config)
    with pytest.raises(AuthError, match="No API key is set"):
        llm.chat("s", "u")
    assert wire.sent == []


def test_the_daily_limit_stops_without_trying_other_models(config):
    limit = error(429, "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day")
    llm, wire = client(config, limit)
    with pytest.raises(QuotaError, match="free AI requests are used up"):
        llm.chat("s", "u")
    assert len(wire.sent) == 1


def test_the_per_minute_limit_waits_then_retries_the_same_model(config):
    naps = []
    limit = error(429, "Rate limit exceeded: free-models-per-min.", headers={"X-RateLimit-Reset": "0"})
    llm, wire = client(config, limit, stream({"content": "ok"}), sleep=naps.append)
    assert llm.chat("s", "u").text == "ok"
    assert wire.models() == ["model-a", "model-a"]
    assert naps == [1.0]


def test_an_error_in_the_middle_of_a_reply_moves_to_the_next_model(config):
    broken = FakeResponse(lines=['data: {"choices": [{"delta": {"content": "par"}}]}',
                                 'data: {"error": {"message": "upstream overloaded"}}'])
    llm, _ = client(config, broken, stream({"content": "whole"}, model="model-b"))
    assert llm.chat("s", "u").text == "whole"


def test_when_every_model_fails_the_error_says_why(config):
    llm, _ = client(config, requests.ConnectionError("down"), error(503, "No endpoints available"))
    with pytest.raises(LLMError) as failure:
        llm.chat("s", "u")
    message = str(failure.value)
    assert "model-a could not be reached" in message
    assert "model-b returned HTTP 503: No endpoints available" in message
    assert not isinstance(failure.value, (AuthError, QuotaError))


def test_status_reports_the_key_the_allowance_and_missing_models(config):
    def get(url, **kwargs):
        if url.endswith("/key"):
            return FakeResponse(body={"data": {"is_free_tier": True, "free_model_daily_requests":
                                               {"used": 8, "limit": 50, "remaining": 42}}})
        return FakeResponse(body={"data": [{"id": "model-a"}, {"id": "something-else"}]})

    info = OpenRouter(config, get=get).status()
    assert info["key"] == "ok" and info["free_tier"] is True
    assert info["daily"] == {"used": 8, "limit": 50, "remaining": 42}
    assert info["models"] == [{"id": "model-a", "available": True}, {"id": "model-b", "available": False}]


def test_status_degrades_quietly_when_the_service_is_unreachable(config):
    info = OpenRouter(config, get=unreachable).status()
    assert info["key"] == "unknown" and info["daily"] is None
    assert all(model["available"] is None for model in info["models"])


def test_status_flags_a_rejected_key(config):
    info = OpenRouter(config, get=lambda url, **kw: FakeResponse(status=401, body={"error": {}})).status()
    assert info["key"] == "invalid"
