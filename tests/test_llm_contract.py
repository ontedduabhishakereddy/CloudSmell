"""Contract tests: the real provider clients against a local fake HTTP server.

No API keys and no network. These check the exact request each provider path
sends (endpoint, headers, body) and that a real-shaped response is parsed.
They do not prove that a given account or key works.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cloudsmell_polyglot.config import LLMConfig
from oracle.llm import LLMError, make_llm

ANTHROPIC_OK = {
    "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
    "content": [{"type": "text", "text": "fixed code"}],
    "stop_reason": "end_turn", "stop_sequence": None,
    "usage": {"input_tokens": 10, "output_tokens": 3},
}
OPENAI_OK = {
    "id": "chatcmpl-test", "object": "chat.completion", "model": "gpt-test",
    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "fixed code"}}],
}


@pytest.fixture
def fake_server():
    """Yields (base_url, state); set state['reply'] = (status, body) before calling."""
    state = {"requests": [], "reply": (200, {})}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("content-length", 0)))
            state["requests"].append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "json": json.loads(body)})
            status, reply = state["reply"]
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", state
    server.shutdown()


def test_anthropic_provider_request_and_response(fake_server, monkeypatch):
    pytest.importorskip("anthropic")
    base, state = fake_server
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    state["reply"] = (200, ANTHROPIC_OK)
    llm = make_llm(LLMConfig(provider="anthropic", model="claude-opus-5-5", api_key_env="ANTHROPIC_API_KEY", base_url=base))
    assert llm("system prompt", "user prompt") == "fixed code"

    req = state["requests"][0]
    assert req["path"].startswith("/v1/messages")
    # Newer SDKs send the key as a bearer token; older ones as x-api-key.
    h = req["headers"]
    assert h.get("x-api-key") == "sk-ant-test" or h.get("authorization") == "Bearer sk-ant-test"
    assert "server-side-fallback-2026-07-01" in req["headers"]["anthropic-beta"]
    body = req["json"]
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 16000
    assert body["system"] == "system prompt"
    assert body["messages"] == [{"role": "user", "content": "user prompt"}]
    assert body["output_config"] == {"effort": "high"} and body["fallbacks"] == "default"


@pytest.mark.parametrize("stop_reason,match", [("refusal", "declined"), ("max_tokens", "max_tokens")])
def test_anthropic_provider_stop_reasons(fake_server, monkeypatch, stop_reason, match):
    pytest.importorskip("anthropic")
    base, state = fake_server
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    state["reply"] = (200, {**ANTHROPIC_OK, "stop_reason": stop_reason})
    llm = make_llm(LLMConfig(provider="anthropic", model="claude-opus-5-5", api_key_env="ANTHROPIC_API_KEY", base_url=base))
    with pytest.raises(LLMError, match=match):
        llm("s", "u")


def test_anthropic_provider_api_error(fake_server, monkeypatch):
    pytest.importorskip("anthropic")
    base, state = fake_server
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    state["reply"] = (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "bad model"}})
    llm = make_llm(LLMConfig(provider="anthropic", model="claude-opus-5-5", api_key_env="ANTHROPIC_API_KEY", base_url=base))
    with pytest.raises(LLMError, match="Anthropic API error"):
        llm("s", "u")


def test_openai_provider_request_and_response(fake_server, monkeypatch):
    base, state = fake_server
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    state["reply"] = (200, OPENAI_OK)
    llm = make_llm(LLMConfig(provider="openai", model="gpt-test", api_key_env="OPENAI_API_KEY", base_url=base + "/v1"))
    assert llm("system prompt", "user prompt") == "fixed code"
    req = state["requests"][0]
    assert req["path"] == "/v1/chat/completions"
    assert req["headers"]["authorization"] == "Bearer sk-openai-test"
    assert req["json"]["model"] == "gpt-test"
    assert req["json"]["messages"][0] == {"role": "system", "content": "system prompt"}


def test_openai_provider_default_url(monkeypatch):
    import oracle.llm as llm_mod
    seen = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(OPENAI_OK).encode()

    def fake_urlopen(request, timeout=None, context=None):
        seen["url"] = request.full_url
        return Resp()

    monkeypatch.setattr(llm_mod.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    make_llm(LLMConfig(provider="openai", model="gpt-test", api_key_env="OPENAI_API_KEY"))("s", "u")
    assert seen["url"] == "https://api.openai.com/v1/chat/completions"
