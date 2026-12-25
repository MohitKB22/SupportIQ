"""One interface over Claude, OpenAI and a built-in fallback that needs no key.

The fallback matches keywords. It is always labelled "local-rules" so nobody mistakes it for a model.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

from app.core.config import settings
from app.core.errors import AppError

log = logging.getLogger("supportiq")


class AiUnavailable(AppError):
    status, code = 502, "ai_unavailable"


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)


class Provider(Protocol):
    name: str
    model: str

    def structured(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel: ...
    def chat(self, system: str, history: list[dict], tools: list[dict]) -> Turn: ...


# `history` items: {"role": "user"|"assistant", "text", "calls"?: [ToolCall]} or {"role": "tool", "id", "name", "text"}

class ClaudeProvider:
    name = "anthropic"

    def __init__(self):
        import anthropic
        self.model = settings.ANTHROPIC_MODEL
        self.client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, timeout=45, max_retries=2)
        self.error = anthropic.APIError

    def _call(self, **kw):
        try:
            return self.client.messages.create(model=self.model, max_tokens=2000, **kw)
        except self.error as e:
            log.warning("claude request failed", extra={"kind": type(e).__name__})
            raise AiUnavailable("The AI service did not answer. Try again in a moment.") from None

    def structured(self, system, user, schema):
        r = self._call(system=system, messages=[{"role": "user", "content": user}],
                       tools=[{"name": "answer", "description": "Give the answer.", "input_schema": schema.model_json_schema()}],
                       tool_choice={"type": "tool", "name": "answer"})
        block = next((b for b in r.content if b.type == "tool_use"), None)
        if block is None:
            raise AiUnavailable("The AI service gave an unusable answer. Try again.")
        return _validated(schema, block.input)

    def chat(self, system, history, tools):
        messages: list[dict] = []
        for h in history:
            if h["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": h["id"], "content": h["text"]}
                if messages and messages[-1]["role"] == "user" and isinstance(messages[-1]["content"], list):
                    messages[-1]["content"].append(block)
                else:
                    messages.append({"role": "user", "content": [block]})
            elif h.get("calls"):
                blocks = [{"type": "text", "text": h["text"]}] if h["text"] else []
                blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args} for c in h["calls"]]
                messages.append({"role": "assistant", "content": blocks})
            else:
                messages.append({"role": h["role"], "content": h["text"]})
        kw = {"tools": [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]} for t in tools]}
        r = self._call(system=system, messages=messages, **(kw if tools else {}))
        return Turn("".join(b.text for b in r.content if b.type == "text"),
                    [ToolCall(b.id, b.name, dict(b.input)) for b in r.content if b.type == "tool_use"])


class OpenAiProvider:
    name = "openai"

    def __init__(self):
        import openai
        if not settings.OPENAI_MODEL:
            raise AiUnavailable("Set OPENAI_MODEL to the chat model you want to use.")
        self.model = settings.OPENAI_MODEL
        self.client = openai.OpenAI(api_key=settings.OPENAI_API_KEY, timeout=45, max_retries=2)
        self.error = openai.APIError

    def _call(self, **kw):
        try:
            return self.client.chat.completions.create(model=self.model, **kw).choices[0].message
        except self.error as e:
            log.warning("openai request failed", extra={"kind": type(e).__name__})
            raise AiUnavailable("The AI service did not answer. Try again in a moment.") from None

    def structured(self, system, user, schema):
        m = self._call(messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                       tools=[{"type": "function", "function": {"name": "answer", "parameters": schema.model_json_schema()}}],
                       tool_choice={"type": "function", "function": {"name": "answer"}})
        if not m.tool_calls:
            raise AiUnavailable("The AI service gave an unusable answer. Try again.")
        return _validated(schema, _args(m.tool_calls[0].function.arguments))

    def chat(self, system, history, tools):
        messages: list[dict] = [{"role": "system", "content": system}]
        for h in history:
            if h["role"] == "tool":
                messages.append({"role": "tool", "tool_call_id": h["id"], "content": h["text"]})
            elif h.get("calls"):
                messages.append({"role": "assistant", "content": h["text"] or None, "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args)}}
                    for c in h["calls"]]})
            else:
                messages.append({"role": h["role"], "content": h["text"]})
        kw = {"tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                          "parameters": t["schema"]}} for t in tools]}
        m = self._call(messages=messages, **(kw if tools else {}))
        return Turn(m.content or "", [ToolCall(c.id, c.function.name, _args(c.function.arguments)) for c in m.tool_calls or []])


def _args(raw: str) -> dict:
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _validated(schema: type[BaseModel], data) -> BaseModel:
    try:
        return schema.model_validate(data)
    except ValueError:
        raise AiUnavailable("The AI service gave an unusable answer. Try again.") from None


_override: Provider | None = None


def set_provider(p: Provider | None) -> None:
    """For tests."""
    global _override
    _override = p


def get_provider() -> Provider | None:
    """None means the built-in rules are used."""
    if _override:
        return _override
    choice = settings.AI_PROVIDER
    if choice in ("auto", "anthropic") and settings.ANTHROPIC_API_KEY:
        return ClaudeProvider()
    if choice in ("auto", "openai") and settings.OPENAI_API_KEY:
        return OpenAiProvider()
    return None


def describe() -> dict:
    p = get_provider()
    return {"provider": p.name if p else "local-rules", "model": p.model if p else "keyword rules v1", "is_model": p is not None,
            "embedding_model": settings.EMBEDDING_MODEL}
