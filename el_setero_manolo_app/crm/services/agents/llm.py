"""Chat model (Groq). Agents depend on this small interface so tests can replace it.

Two uses: `complete` (free text, e.g. the wording of an alert) and `extract` (an answer that must fit a
Pydantic schema, e.g. the data of a voice note). `extract` validates what the model wrote and asks again
when it does not fit, so an agent never works with a half-broken answer.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from groq import BadRequestError, Groq
from pydantic import BaseModel, ValidationError

from ....config import settings
from ..errors import ConfigurationError

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


@dataclass
class LLMReply:
    """One free-text answer of the model, plus the token usage."""

    content: str | None = None
    usage: dict[str, int] = field(default_factory=dict)


class LLM(Protocol):
    """What an agent needs from a chat model."""

    model: str

    def complete(self, messages: list[dict]) -> LLMReply:
        """Return the model's free-text answer to `messages`."""
        ...

    def extract(self, messages: list[dict], schema: type[SchemaT]) -> tuple[SchemaT, dict[str, int]]:
        """Return the model's answer to `messages` as a validated `schema` object, and the token usage."""
        ...


def json_schema_of(model: type[BaseModel]) -> dict[str, Any]:
    """Return the JSON schema of `model` in the shape strict structured outputs need.

    References are inlined and every object forbids extra properties and lists all its properties as required.
    """
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, list):
            return [resolve(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return resolve(definitions[node["$ref"].rsplit("/", 1)[-1]])
        node = {key: resolve(value) for key, value in node.items()}
        if node.get("type") == "object" and "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
        return node

    return resolve(schema)


def _usage(response) -> dict[str, int]:
    """Return the token usage of a Groq response as a plain dict."""
    usage = response.usage
    return {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens} if usage else {}


class AgentLLM:
    """Groq chat completions."""

    def __init__(self, api_key: str):
        cfg = settings.agents
        self.model = cfg.model
        self._client = Groq(api_key=api_key, timeout=cfg.timeout_seconds, max_retries=cfg.max_retries)

    def complete(self, messages: list[dict]) -> LLMReply:
        """Call Groq and return its text answer."""
        response = self._client.chat.completions.create(
            model=self.model, messages=messages, temperature=settings.agents.temperature
        )
        return LLMReply(content=response.choices[0].message.content, usage=_usage(response))

    def extract(self, messages: list[dict], schema: type[SchemaT]) -> tuple[SchemaT, dict[str, int]]:
        """Ask Groq for a JSON answer that fits `schema` and return it validated, with the token usage.

        When the answer is not valid JSON, does not fit the schema or Groq rejects it (json_validate_failed),
        ask again up to agents.extraction_retries times, with agents.retry_temperature so the new answer can
        differ. The error of the last attempt is raised when all of them fail; any other HTTP 400 fails at once.
        """
        cfg = settings.agents
        response_format = {"type": "json_schema", "json_schema": {
            "name": schema.__name__, "strict": cfg.strict_schema, "schema": json_schema_of(schema),
        }}
        totals = {"prompt_tokens": 0, "completion_tokens": 0}
        for attempt in range(cfg.extraction_retries + 1):
            temperature = cfg.temperature if attempt == 0 else cfg.retry_temperature
            try:
                response = self._client.chat.completions.create(
                    model=self.model, messages=messages, temperature=temperature, response_format=response_format
                )
            except BadRequestError as exc:
                if "json_validate_failed" not in str(exc) or attempt == cfg.extraction_retries:
                    raise
                logger.warning("The model broke the schema (HTTP 400), retrying (%s/%s)", attempt + 1, cfg.extraction_retries)
                continue
            for key, value in _usage(response).items():
                totals[key] += value
            try:
                return schema.model_validate(json.loads(response.choices[0].message.content or "")), totals
            except (json.JSONDecodeError, ValidationError) as exc:
                if attempt == cfg.extraction_retries:
                    raise
                logger.warning("Invalid answer from the model, retrying (%s/%s): %s", attempt + 1, cfg.extraction_retries, exc)
        raise AssertionError("unreachable")  # the loop above either returns or raises


def is_configured() -> bool:
    """Return True when the Groq key is set."""
    return bool(settings.agents.api_key)


def get_llm() -> LLM:
    """Return the chat model, or raise ConfigurationError when the Groq key is missing."""
    if not is_configured():
        raise ConfigurationError("Falta la clave de API para el LLM de los agentes (AGENTS_API_KEY)")
    return AgentLLM(settings.agents.api_key)
