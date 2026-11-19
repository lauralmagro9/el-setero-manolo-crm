"""An httpx client that answers with a scripted list of responses or errors, for testing retries."""

import httpx


def make_client(responses: list) -> tuple[httpx.Client, list]:
    """Return a client that answers with each item of `responses` in turn (an exception is raised), and its request log."""
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = responses[len(calls) - 1]
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.Client(transport=httpx.MockTransport(handler)), calls
