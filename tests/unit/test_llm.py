"""Tests for the Groq chat model wrapper (the Groq client is always replaced by a stub)."""

import json
from types import SimpleNamespace

import httpx
import pytest
from groq import BadRequestError
from pydantic import BaseModel, ValidationError

from el_setero_manolo_app.schemas import NoteExtraction
from el_setero_manolo_app.crm.services.agents.llm import AgentLLM, json_schema_of


class Answer(BaseModel):
    """A small schema for the tests."""

    value: int


def bad_request(code: str) -> BadRequestError:
    """Return the 400 error Groq sends, with the given error code."""
    response = httpx.Response(400, request=httpx.Request("POST", "https://api.groq.com/chat"))
    return BadRequestError(f"Error code: 400 - {code}", response=response, body={"error": {"code": code}})


def answer(text: str, tokens: tuple[int, int] = (7, 3)) -> SimpleNamespace:
    """Return an object shaped like a Groq chat completion whose message is `text`."""
    message = SimpleNamespace(content=text)
    usage = SimpleNamespace(prompt_tokens=tokens[0], completion_tokens=tokens[1])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


class StubClient:
    """Plays the given outcomes in order (an Exception is raised) and remembers the arguments of each call."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    @property
    def temperatures(self) -> list[float]:
        """The temperature of each call."""
        return [request["temperature"] for request in self.requests]

    def create(self, **kwargs):
        """Return or raise the next outcome."""
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_llm(*outcomes) -> tuple[AgentLLM, StubClient]:
    """Return an AgentLLM whose Groq client is a stub."""
    llm = AgentLLM("test-key")
    llm._client = StubClient(*outcomes)
    return llm, llm._client


MESSAGES = [{"role": "user", "content": "hola"}]


class TestComplete:
    """Tests for AgentLLM.complete."""

    def test_0_returns_the_text_and_the_usage(self):
        """The free-text answer and its token usage are returned; no schema is requested."""
        llm, client = make_llm(answer("hecho"))
        reply = llm.complete(MESSAGES)
        assert reply.content == "hecho" and reply.usage == {"prompt_tokens": 7, "completion_tokens": 3}
        assert "response_format" not in client.requests[0]


class TestExtract:
    """Tests for AgentLLM.extract."""

    def test_0_returns_a_validated_object_and_the_usage(self):
        """The JSON the model wrote is validated against the schema and returned with the token usage."""
        llm, client = make_llm(answer('{"value": 4}'))
        result, usage = llm.extract(MESSAGES, Answer)
        assert result == Answer(value=4) and usage == {"prompt_tokens": 7, "completion_tokens": 3}
        assert client.temperatures == [0.0]

    def test_1_asks_for_the_schema_in_strict_mode(self):
        """The request carries the JSON schema of the model class and the strict flag of the settings."""
        llm, client = make_llm(answer('{"value": 1}'))
        llm.extract(MESSAGES, Answer)
        schema = client.requests[0]["response_format"]["json_schema"]
        assert client.requests[0]["response_format"]["type"] == "json_schema"
        assert schema["name"] == "Answer" and schema["strict"] is True
        assert schema["schema"]["required"] == ["value"] and schema["schema"]["additionalProperties"] is False

    def test_2_broken_json_is_asked_again_with_some_temperature(self):
        """Text that is not JSON is retried with the retry temperature; the usage of every attempt is added up."""
        llm, client = make_llm(answer("no es json"), answer('{"value": 2}'))
        result, usage = llm.extract(MESSAGES, Answer)
        assert result.value == 2 and client.temperatures == [0.0, 0.3]
        assert usage == {"prompt_tokens": 14, "completion_tokens": 6}

    def test_3_answer_that_does_not_fit_the_schema_is_asked_again(self):
        """Valid JSON with the wrong fields is not accepted: it is retried instead of passed on."""
        llm, client = make_llm(answer('{"value": "mucho"}'), answer(json.dumps({"other": 1})), answer('{"value": 3}'))
        assert llm.extract(MESSAGES, Answer)[0].value == 3
        assert client.temperatures == [0.0, 0.3, 0.3]

    def test_4_schema_rejected_by_groq_is_asked_again(self):
        """A 400 json_validate_failed (the model broke the schema while generating) is retried."""
        llm, client = make_llm(bad_request("json_validate_failed"), answer('{"value": 5}'))
        assert llm.extract(MESSAGES, Answer)[0].value == 5
        assert client.temperatures == [0.0, 0.3]

    def test_5_gives_up_after_the_configured_retries(self):
        """If every attempt fails the error is raised (the note is left in error to be retried later)."""
        llm, client = make_llm(*[answer("roto") for _ in range(4)])
        with pytest.raises(json.JSONDecodeError):
            llm.extract(MESSAGES, Answer)
        assert len(client.requests) == 4  # the first call plus three retries

    def test_6_invalid_answers_end_with_a_validation_error(self):
        """The last attempt fails the schema: the ValidationError reaches the caller."""
        llm, client = make_llm(*[answer('{"value": "x"}') for _ in range(4)])
        with pytest.raises(ValidationError):
            llm.extract(MESSAGES, Answer)
        assert len(client.requests) == 4

    def test_7_other_bad_requests_are_not_retried(self):
        """Only the broken schemas are retried; any other 400 fails at once."""
        llm, client = make_llm(bad_request("context_length_exceeded"))
        with pytest.raises(BadRequestError):
            llm.extract(MESSAGES, Answer)
        assert len(client.requests) == 1


class TestJsonSchemaOf:
    """Tests for json_schema_of."""

    @staticmethod
    def objects(node):
        """Yield every object schema inside `node`."""
        if isinstance(node, dict):
            if node.get("type") == "object":
                yield node
            for value in node.values():
                yield from TestJsonSchemaOf.objects(value)
        elif isinstance(node, list):
            for item in node:
                yield from TestJsonSchemaOf.objects(item)

    def test_0_references_are_inlined_and_every_object_is_strict(self):
        """The note schema has no $ref/$defs, and each object lists all its properties and forbids extras."""
        schema = json_schema_of(NoteExtraction)
        assert "$ref" not in json.dumps(schema) and "$defs" not in schema
        objects = list(self.objects(schema))
        assert len(objects) == 2  # the note and its lines
        for node in objects:
            assert node["additionalProperties"] is False and node["required"] == list(node["properties"])
