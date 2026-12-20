"""Standard library client. Never retry a lost authorization automatically."""

import json
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, token: str, port: int = 8787):
        self.token = token
        self.url = f"http://127.0.0.1:{port}/v1/admit"

    def admit(self, ticket: str) -> dict:
        """Consume a pre-approved ticket and return its decision."""
        req = Request(
            self.url,
            json.dumps({"ticket": ticket}).encode(),
            {
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
            },
        )
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            req, timeout=15
        ) as result:
            data = json.load(result)
        if (
            data["ticket"] != ticket
            or type(data["allowed"]) is not bool
            or not isinstance(data["blocked"], list)
        ):
            raise ValueError("invalid decision")
        return data


def openai_tool(client):
    from agents import function_tool

    return function_tool(client.admit)


def langchain_tool(client):
    from langchain_core.tools import tool

    return tool(client.admit)
