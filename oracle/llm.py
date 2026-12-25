"""LLM access for the fixer and for benchmark code generation.

The provider is chosen in .cloudcostguard.yml (llm.provider). The API key is
read from the environment variable named by llm.api_key_env, never from the
config file. An LLM here is any callable (system, prompt) -> text, so tests
can pass a stub.

The real clients also keep `llm.usage`: one dict per call with the token counts
the provider reported (input_tokens, output_tokens, reasoning_tokens), so the
fixer can show what a run cost. Stubs without it are fine.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from typing import Callable

from cloudsmell_polyglot.config import LLMConfig

LLM = Callable[[str, str], str]

MAX_TOKENS = 16000


class LLMError(RuntimeError):
    pass


def usage_of(llm: object) -> list[dict]:
    """The token usage list a real client keeps (empty for stubs)."""
    usage = getattr(llm, "usage", None)
    return usage if isinstance(usage, list) else []


def sum_usage(calls: list[dict]) -> dict:
    keys = ("input_tokens", "output_tokens", "reasoning_tokens")
    total = {k: sum(int(c.get(k) or 0) for c in calls) for k in keys}
    return {**total, "total_tokens": total["input_tokens"] + total["output_tokens"], "calls": len(calls)}


def make_llm(cfg: LLMConfig, model: str | None = None) -> LLM:
    model = model or cfg.model
    if not model:
        raise LLMError(f"no model configured for provider '{cfg.provider}' (set llm.model)")
    api_key = os.environ.get(cfg.api_key_env)
    if cfg.provider == "anthropic":
        return _anthropic(model, api_key, cfg.base_url, cfg.api_key_env)
    if cfg.provider in ("openai", "openrouter"):
        if not api_key:
            raise LLMError(f"environment variable {cfg.api_key_env} is not set")
        return _openai(model, api_key, cfg.base_url)
    raise LLMError(f"unknown provider: {cfg.provider}")


def _anthropic(model: str, api_key: str | None, base_url: str | None, api_key_env: str) -> LLM:
    try:
        import anthropic
    except ImportError as e:
        raise LLMError("the 'anthropic' package is not installed (pip install '.[llm]')") from e
    # Without an explicit key the SDK falls back to ANTHROPIC_API_KEY / an `ant auth login` profile.
    client = anthropic.Anthropic(api_key=api_key, base_url=base_url) if api_key else anthropic.Anthropic(base_url=base_url)

    def complete(system: str, prompt: str) -> str:
        try:
            response = client.beta.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": "high"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as e:
            raise LLMError(f"Anthropic API error: {e}") from e
        except TypeError as e:  # raised by the SDK when no credentials can be resolved
            raise LLMError(f"no Anthropic credentials: set {api_key_env} ({e})") from e
        u = response.usage
        complete.usage.append({"input_tokens": (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
                               + (getattr(u, "cache_creation_input_tokens", 0) or 0),
                               "output_tokens": u.output_tokens or 0, "reasoning_tokens": 0})
        if response.stop_reason == "refusal":
            raise LLMError("the model declined the request")
        if response.stop_reason == "max_tokens":
            raise LLMError("the response hit max_tokens before finishing")
        return "".join(b.text for b in response.content if b.type == "text")

    complete.usage = []
    return complete


OPENAI_BASE_URL = "https://api.openai.com/v1"
REQUEST_TIMEOUT = 600  # seconds; long rewrites can take a few minutes
# Free tiers often answer 429 (rate limit) or 503 (overloaded) for a few seconds;
# retry those twice before giving up, so one blip does not fail a whole Fix All.
RETRY_STATUS = {429, 500, 502, 503}
RETRY_WAITS = (5, 15)  # seconds


def _ssl_context() -> ssl.SSLContext:
    # python.org builds on macOS ship without root certificates; use certifi's when present.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _error_message(body: str) -> str:
    """The human-readable message from an OpenAI-style error body, else the raw text."""
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    # Gemini's OpenAI-compatible endpoint can wrap the error in an array.
    for item in payload if isinstance(payload, list) else [payload]:
        err = item.get("error") if isinstance(item, dict) else None
        if isinstance(err, dict) and err.get("message"):
            return " ".join(str(err["message"]).split())
    return " ".join(body.split())[:500]


def _post_chat(url: str, api_key: str, body: dict, usage: list[dict]) -> dict:
    """POST an OpenAI-style chat completion; retries rate limits; records token usage; returns choices[0]."""
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    for wait in (*RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=_ssl_context()) as r:
                data = json.loads(r.read().decode())
            break
        except urllib.error.HTTPError as e:
            message = _error_message(e.read().decode(errors="replace"))
            if e.code == 429 and re.search(r"requests per day limit exceeded|GenerateRequestsPerDay", message, re.I):
                raise LLMError("HTTP 429: daily request quota exhausted. Retry after the provider resets the quota.") from e
            if wait is not None and e.code in RETRY_STATUS:  # rate limit / overloaded: wait and try again
                time.sleep(wait)
                continue
            raise LLMError(f"LLM API error: HTTP {e.code}: {message}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise LLMError(f"LLM API unreachable: {e}") from e
        except json.JSONDecodeError as e:
            raise LLMError(f"LLM API returned invalid JSON: {e}") from e
    u = data.get("usage") or {}
    usage.append({"input_tokens": u.get("prompt_tokens") or 0,
                  "output_tokens": u.get("completion_tokens") or 0,
                  "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0})
    # OpenRouter can return HTTP 200 with an error body and no choices.
    choices = data.get("choices") or []
    if not choices:
        raise LLMError(f"LLM API returned no choices: {data.get('error') or 'empty response'}")
    choice = choices[0]
    if choice.get("finish_reason") == "length":
        raise LLMError("the response hit max_tokens before finishing")
    return choice


def _openai(model: str, api_key: str, base_url: str | None) -> LLM:
    """OpenAI-compatible chat completions (OpenAI, OpenRouter, Gemini, ...) over plain HTTPS.

    Uses only the standard library, so it has no native dependencies.
    """
    url = (base_url or OPENAI_BASE_URL).rstrip("/") + "/chat/completions"

    def complete(system: str, prompt: str) -> str:
        choice = _post_chat(url, api_key, {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }, complete.usage)
        return (choice.get("message") or {}).get("content") or ""

    complete.usage = []
    return complete


# ---------- chat with tools (the website's assistant) ----------

CHAT_MAX_TOKENS = 4000  # chat answers are short; the cap keeps a runaway answer cheap


class ChatSession:
    """A multi-turn conversation in which the model may call tools.

    step() sends the conversation and returns {"text": str, "tool_calls": [{"id", "name", "args"}]};
    add_tool_results() answers every call of the last step. `usage` keeps the
    token counts of each request. Implemented per provider below.
    """

    usage: list[dict]

    def step(self) -> dict:  # pragma: no cover - interface
        raise NotImplementedError

    def add_tool_results(self, results: list[tuple[str, str]]) -> None:  # pragma: no cover - interface
        raise NotImplementedError


def _parse_args(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


class _OpenAIChat(ChatSession):
    def __init__(self, model: str, api_key: str, base_url: str | None, system: str,
                 history: list[dict], tools: list[dict]):
        self.url = (base_url or OPENAI_BASE_URL).rstrip("/") + "/chat/completions"
        self.model, self.api_key, self.usage = model, api_key, []
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                       "parameters": t["parameters"]}} for t in tools]
        self.messages = [{"role": "system", "content": system},
                         *({"role": m["role"], "content": m["content"]} for m in history)]

    def step(self) -> dict:
        choice = _post_chat(self.url, self.api_key, {
            "model": self.model, "max_tokens": CHAT_MAX_TOKENS, "messages": self.messages, "tools": self.tools,
        }, self.usage)
        message = choice.get("message") or {}
        # Keep the assistant message exactly as returned (some providers attach
        # signatures to tool calls that must be sent back unchanged).
        self.messages.append({**message, "role": "assistant"})
        calls = [{"id": c.get("id") or f"call_{i}", "name": (c.get("function") or {}).get("name", ""),
                  "args": _parse_args((c.get("function") or {}).get("arguments"))}
                 for i, c in enumerate(message.get("tool_calls") or [])]
        return {"text": message.get("content") or "", "tool_calls": calls}

    def add_tool_results(self, results: list[tuple[str, str]]) -> None:
        self.messages += [{"role": "tool", "tool_call_id": call_id, "content": content} for call_id, content in results]


class _AnthropicChat(ChatSession):
    def __init__(self, client, model: str, api_key_env: str, system: str, history: list[dict], tools: list[dict]):
        self.client, self.model, self.api_key_env, self.system, self.usage = client, model, api_key_env, system, []
        self.tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        self.messages = [{"role": m["role"], "content": m["content"]} for m in history]

    def step(self) -> dict:
        import anthropic
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=CHAT_MAX_TOKENS,
                system=self.system,
                messages=self.messages,
                tools=self.tools,
                output_config={"effort": "low"},  # chat: short answers, few tool calls
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as e:
            raise LLMError(f"Anthropic API error: {e}") from e
        except TypeError as e:  # raised by the SDK when no credentials can be resolved
            raise LLMError(f"no Anthropic credentials: set {self.api_key_env} ({e})") from e
        u = response.usage
        self.usage.append({"input_tokens": (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0)
                           + (getattr(u, "cache_creation_input_tokens", 0) or 0),
                           "output_tokens": u.output_tokens or 0, "reasoning_tokens": 0})
        if response.stop_reason == "refusal":
            raise LLMError("the model declined the request")
        if response.stop_reason == "max_tokens":
            raise LLMError("the response hit max_tokens before finishing")
        # Send the assistant content back unchanged (thinking blocks included).
        self.messages.append({"role": "assistant", "content": [b.to_dict() for b in response.content]})
        return {"text": "".join(b.text for b in response.content if b.type == "text"),
                "tool_calls": [{"id": b.id, "name": b.name, "args": _parse_args(b.input)}
                               for b in response.content if b.type == "tool_use"]}

    def add_tool_results(self, results: list[tuple[str, str]]) -> None:
        # Every tool result of one step goes back in a single user message.
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": content} for call_id, content in results]})


def make_chat(cfg: LLMConfig, system: str, history: list[dict], tools: list[dict]) -> ChatSession:
    """A tool-calling chat with the configured provider.

    history: earlier turns as [{"role": "user" | "assistant", "content": str}];
    tools: [{"name", "description", "parameters": JSON schema}].
    """
    if not cfg.model:
        raise LLMError(f"no model configured for provider '{cfg.provider}' (set llm.model)")
    api_key = os.environ.get(cfg.api_key_env)
    if cfg.provider == "anthropic":
        try:
            import anthropic
        except ImportError as e:
            raise LLMError("the 'anthropic' package is not installed (pip install '.[llm]')") from e
        client = (anthropic.Anthropic(api_key=api_key, base_url=cfg.base_url) if api_key
                  else anthropic.Anthropic(base_url=cfg.base_url))
        return _AnthropicChat(client, cfg.model, cfg.api_key_env, system, history, tools)
    if cfg.provider in ("openai", "openrouter"):
        if not api_key:
            raise LLMError(f"environment variable {cfg.api_key_env} is not set")
        return _OpenAIChat(cfg.model, api_key, cfg.base_url, system, history, tools)
    raise LLMError(f"unknown provider: {cfg.provider}")


_CODE_BLOCK = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str:
    """The last ```python fenced block in a response (or the whole text if none)."""
    blocks = _CODE_BLOCK.findall(text)
    return (blocks[-1] if blocks else text).strip("\n") + "\n"
