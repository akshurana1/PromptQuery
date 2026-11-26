from __future__ import annotations

import json
import os
import re
import urllib.request
from abc import ABC, abstractmethod


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    name: str

    @abstractmethod
    def generate(self, system: str, user: str) -> str: ...

    def chat(self, system: str, messages: list[dict[str, str]]) -> str:
        """Multi-turn generation. Default: flatten to one user message."""
        if len(messages) == 1:
            return self.generate(system, messages[0]["content"])
        text = "\n\n".join(f"[{m['role']}]\n{m['content']}" for m in messages)
        return self.generate(system, text)


class OllamaClient(LLMClient):
    """Local models through Ollama. Nothing leaves the machine."""

    name = "ollama"

    def __init__(self, model: str = "qwen3-coder:30b", base_url: str | None = None):
        self.model = model
        self.base_url = (base_url or os.environ.get("OLLAMA_URL")
                         or "http://localhost:11434").rstrip("/")

    def generate(self, system: str, user: str) -> str:
        return self.chat(system, [{"role": "user", "content": user}])

    def chat(self, system: str, messages: list[dict[str, str]]) -> str:
        body = json.dumps({
            "model": self.model, "stream": False, "keep_alive": "30m",
            # num_ctx must be explicit: Ollama silently truncates long prompts otherwise.
            "options": {"temperature": 0, "seed": 0, "num_ctx": 16384, "num_predict": 1500},
            "messages": [{"role": "system", "content": system}, *messages],
        }).encode()
        req = urllib.request.Request(self.base_url + "/api/chat", body,
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.load(resp)["message"]["content"]
        except (OSError, KeyError, ValueError) as e:
            raise LLMError(f"Ollama request failed: {e}") from e


class AnthropicClient(LLMClient):
    name = "anthropic"

    def __init__(self, model: str = "claude-sonnet-4-6", api_key: str | None = None):
        try:
            import anthropic
        except ImportError as e:
            raise LLMError("anthropic package not installed") from e
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        self._client = anthropic.Anthropic(api_key=key)
        self.model = model

    def generate(self, system: str, user: str) -> str:
        return self.chat(system, [{"role": "user", "content": user}])

    def chat(self, system: str, messages: list[dict[str, str]]) -> str:
        import anthropic
        kwargs: dict = {"model": self.model, "max_tokens": 8000, "system": system,
                        "messages": messages}
        try:
            # Determinism is a feature: the same question should yield the same SQL.
            response = self._client.messages.create(temperature=0, **kwargs)
        except anthropic.BadRequestError as e:
            if "temperature" not in str(e):  # some newer models reject sampling params
                raise
            response = self._client.messages.create(**kwargs)
        parts: list[str] = []
        for block in response.content:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
        return "".join(parts)


class OpenAIClient(LLMClient):
    name = "openai"

    def __init__(self, model: str = "gpt-4o", api_key: str | None = None):
        try:
            import openai
        except ImportError as e:
            raise LLMError("openai package not installed (pip install promptquery[openai])") from e
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise LLMError("OPENAI_API_KEY is not set")
        self._client = openai.OpenAI(api_key=key)
        self.model = model

    # Reasoning-class OpenAI models (GPT-5.x, o1, o3, o4) accept
    # `max_completion_tokens` and reject the legacy `max_tokens` parameter.
    _REASONING_PREFIXES = ("gpt-5", "o1", "o3", "o4")

    def generate(self, system: str, user: str) -> str:
        return self.chat(system, [{"role": "user", "content": user}])

    def chat(self, system: str, messages: list[dict[str, str]]) -> str:
        kwargs: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        if self.model.startswith(self._REASONING_PREFIXES):
            # Reasoning models reject `temperature`/`seed`; they sample internally.
            kwargs["max_completion_tokens"] = 4000
        else:
            kwargs["max_tokens"] = 2000
            # Determinism is a feature: same question -> same SQL. temperature=0
            # plus a fixed seed gives best-effort reproducibility on chat models.
            kwargs["temperature"] = 0
            kwargs["seed"] = 0
        response = self._client.chat.completions.create(**kwargs)
        return response.choices[0].message.content or ""


_SQL_BLOCK_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_sql(text: str) -> str:
    match = _SQL_BLOCK_RE.search(text)
    if match:
        return match.group(1).strip().rstrip(";").strip()
    return text.strip().rstrip(";").strip()


def make_client(model_spec: str | None = None) -> LLMClient:
    if model_spec:
        provider, _, model = model_spec.partition("/")
        if not model:
            # No explicit provider — guess from model name
            if provider.startswith("claude"):
                return AnthropicClient(model=provider)
            if provider.startswith(("gpt", "o1", "o3", "o4")):
                return OpenAIClient(model=provider)
            raise LLMError(
                f"Cannot infer provider from model {provider!r}. "
                "Use 'anthropic/<model>' or 'openai/<model>'."
            )
        if provider == "anthropic":
            return AnthropicClient(model=model)
        if provider == "openai":
            return OpenAIClient(model=model)
        if provider == "ollama":
            return OllamaClient(model=model)
        raise LLMError(f"Unknown provider: {provider!r}")

    if os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicClient()
    if os.environ.get("OPENAI_API_KEY"):
        return OpenAIClient()
    raise LLMError(
        "No LLM API key found. Set ANTHROPIC_API_KEY or OPENAI_API_KEY."
    )
