"""Provider selection for the LLM client (no network calls)."""

import json

import pytest

from cloudsmell_polyglot.config import load_config
from oracle import llm as llm_mod
from oracle.llm import LLMError, make_llm


def _cfg(tmp_path, body):
    (tmp_path / ".cloudcostguard.yml").write_text(body)
    return load_config(tmp_path).llm


def test_openrouter_defaults(tmp_path):
    cfg = _cfg(tmp_path, "llm:\n  provider: openrouter\n  model: anthropic/claude-opus-5.5\n")
    assert cfg.base_url == "https://openrouter.ai/api/v1"
    assert cfg.api_key_env == "OPENROUTER_API_KEY"


def test_openrouter_needs_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    cfg = _cfg(tmp_path, "llm:\n  provider: openrouter\n  model: anthropic/claude-opus-5.5\n")
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        make_llm(cfg)


def test_openrouter_needs_model(tmp_path):
    cfg = _cfg(tmp_path, "llm:\n  provider: openrouter\n")
    with pytest.raises(LLMError, match="no model"):
        make_llm(cfg)


class _FakeHTTP:
    """Stands in for urllib.request.urlopen: records the request, returns a canned body."""
    request = None
    body = None

    def __init__(self, request, timeout=None, context=None):
        _FakeHTTP.request = request

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(_FakeHTTP.body).encode()


def _choice(content, finish="stop"):
    return {"choices": [{"finish_reason": finish, "message": {"content": content}}]}


@pytest.fixture
def fake_http(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", _FakeHTTP)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    return _cfg(tmp_path, "llm:\n  provider: openrouter\n  model: anthropic/claude-opus-5.5\n")


def test_openrouter_request(fake_http):
    _FakeHTTP.body = _choice("ok")
    assert make_llm(fake_http)("sys", "hi") == "ok"
    req = _FakeHTTP.request
    assert req.full_url == "https://openrouter.ai/api/v1/chat/completions"
    assert req.get_header("Authorization") == "Bearer sk-or-test"
    sent = json.loads(req.data)
    assert sent["model"] == "anthropic/claude-opus-5.5"
    assert sent["max_tokens"] == llm_mod.MAX_TOKENS
    assert sent["messages"][0] == {"role": "system", "content": "sys"}


def test_openrouter_error_body(fake_http):
    _FakeHTTP.body = {"error": {"message": "rate limited"}}
    with pytest.raises(LLMError, match="rate limited"):
        make_llm(fake_http)("sys", "hi")


def test_truncated_response(fake_http):
    _FakeHTTP.body = _choice("partial", finish="length")
    with pytest.raises(LLMError, match="max_tokens"):
        make_llm(fake_http)("sys", "hi")


def test_http_error_message_is_readable(fake_http, monkeypatch):
    import io
    import urllib.error

    def raise_402(request, timeout=None, context=None):
        body = b'{"error":{"message":"This request requires more credits","code":402}}'
        raise urllib.error.HTTPError(request.full_url, 402, "Payment Required", {}, io.BytesIO(body))

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", raise_402)
    with pytest.raises(LLMError) as e:
        make_llm(fake_http)("sys", "hi")
    assert str(e.value) == "LLM API error: HTTP 402: This request requires more credits"


def test_retries_rate_limit_then_succeeds_and_records_usage(fake_http, monkeypatch):
    import io
    import urllib.error

    calls = []

    def flaky(request, timeout=None, context=None):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError(request.full_url, 503, "Unavailable", {}, io.BytesIO(b'{"error":{"message":"busy"}}'))
        _FakeHTTP.body = {**_choice("ok"), "usage": {"prompt_tokens": 12, "completion_tokens": 3,
                                                     "completion_tokens_details": {"reasoning_tokens": 1}}}
        return _FakeHTTP(request)

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    llm = make_llm(fake_http)
    assert llm("sys", "hi") == "ok"
    assert len(calls) == 3
    assert llm.usage == [{"input_tokens": 12, "output_tokens": 3, "reasoning_tokens": 1}]


def test_gives_up_after_retries(fake_http, monkeypatch):
    import io
    import urllib.error

    def always_429(request, timeout=None, context=None):
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many", {}, io.BytesIO(b'{"error":{"message":"slow down"}}'))

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", always_429)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    with pytest.raises(LLMError, match="HTTP 429: slow down"):
        make_llm(fake_http)("sys", "hi")


def test_daily_quota_reports_reason_without_short_retries(fake_http, monkeypatch):
    import io
    import urllib.error

    def daily_limit(request, **kwargs):
        body = b'[{"error":{"message":"Quota exceeded.\\nGenerate content requests per day limit exceeded on Free Tier"}}]'
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many", {}, io.BytesIO(body))

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", daily_limit)
    monkeypatch.setattr(llm_mod.time, "sleep", lambda _: pytest.fail("daily quota retried"))
    with pytest.raises(LLMError, match="daily request quota exhausted"):
        make_llm(fake_http)("sys", "hi")
