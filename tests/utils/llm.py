"""A scripted chat model for the agent tests: no network, fully predictable."""

from el_setero_manolo_app.schemas import ExtractedItem, NoteExtraction
from el_setero_manolo_app.crm.services.agents.llm import LLMReply


def extraction(
    kind: str = "order", *, contact: str | None = None, company: str | None = None,
    items: tuple = (), date: str | None = None, summary: str = "Nota de prueba",
) -> NoteExtraction:
    """Return what the model would extract from a note; `items` are (product_name, quantity[, unit]) tuples."""
    return NoteExtraction(
        kind=kind, contact_name=contact, company_name=company, delivery_date=date, summary=summary,
        items=[ExtractedItem(product_name=i[0], quantity=i[1], unit=i[2] if len(i) > 2 else None) for i in items],
    )


def say(text: str) -> LLMReply:
    """Return a final reply with only text."""
    return LLMReply(content=text)


class ScriptedLLM:
    """Answers with the given replies in order; an Exception in the list is raised instead.

    `complete` expects LLMReply items (see `say`) and `extract` expects NoteExtraction items (see `extraction`).
    """

    model = "scripted-model"
    usage = {"prompt_tokens": 10, "completion_tokens": 5}

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[list[dict]] = []

    def _next(self, messages):
        """Remember what the agent sent and return the next scripted reply (or raise it)."""
        self.calls.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete(self, messages):
        """Return the next scripted free-text reply."""
        return self._next(messages)

    def extract(self, messages, schema):
        """Return the next scripted extraction and a fixed token usage."""
        return self._next(messages), dict(self.usage)
