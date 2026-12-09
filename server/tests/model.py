"""A stand-in for an embedding model behind an OpenAI-compatible API.

It knows a few groups of words that mean the same, in two languages, and puts a
text at how many words of each group it has. So two texts about the same thing
are near each other whatever words they use, as with a real model.
"""

import re

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

ALIKE = [
    {"slow", "sluggish", "latency", "lag", "yavaş"},
    {"payment", "billing", "charge", "invoice", "ödeme"},
    {"login", "password", "credentials", "giriş"},
    {"image", "picture", "photo", "resim"},
]


class Model:
    def __init__(self, url: str) -> None:
        self.url = f"{url}/v1"
        self.down: int | None = None
        """What it answers everything with while it is out of order: 503 as one still loading, 500 as one that broke."""
        self.will_not_take: str | None = None
        """A word that makes the model refuse a text, the way llama.cpp does one too long for it: with a 500."""
        self.asked: list[dict] = []
        """Each request that reached the model: the text, the model's name and the key it came with."""
        self.app = Starlette(routes=[Route("/v1/embeddings", self._embeddings, methods=["POST"])])

    def texts(self) -> list[str]:
        return [asked["input"] for asked in self.asked]

    async def _embeddings(self, request: Request) -> JSONResponse:
        if self.down:
            return JSONResponse({"error": {"message": "the model is out of order"}}, status_code=self.down)
        asked = await request.json()
        self.asked.append(asked | {"key": request.headers.get("authorization")})
        if self.will_not_take and self.will_not_take in asked["input"]:
            return JSONResponse({"error": {"message": "input is too large to process"}}, status_code=500)
        words = re.findall(r"\w+", asked["input"].lower())
        # The last number keeps a text with none of the words from being nowhere at all.
        vector = [sum(word in group for word in words) for group in ALIKE] + [0.01]
        data = [{"object": "embedding", "index": 0, "embedding": vector}]
        return JSONResponse({"object": "list", "model": asked["model"], "data": data})
