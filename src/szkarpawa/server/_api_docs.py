"""The API page of a tool's server: Nogat AGI-6.12 (standard 1.11).

The kit's page draws the server's ``/api/v1/openapi.json`` for a person. Its three
files are byte-for-byte copies of Nogat's ``design/kit/`` (DEV-15.6) in
``szkarpawa/server/nogat/``, which every tool on Szkarpawa serves and none copies; they
are read once and answered from memory:

* ``GET /api/v1/docs/`` -- ``nogat-api-docs.html``, ``text/html; charset=utf-8``;
* ``GET /api/v1/docs/nogat-api-docs.js`` -- ``text/javascript; charset=utf-8``;
* ``GET /api/v1/docs/nogat-api-docs.css`` -- ``text/css; charset=utf-8``;
* ``GET /api/v1/docs`` -- ``308``, ``Location: docs/``.

Each file is answered with ``Cache-Control: no-cache``, an ``ETag`` (``304`` to
``If-None-Match``) and :data:`CONTENT_SECURITY_POLICY`, which names no other origin;
none needs a key. Every address is relative (the page finds its files beside it and
the document at ``../openapi.json``), so the page reads right under a host's mount
prefix and behind a proxy. The page is no operation of the OpenAPI document.
"""

from __future__ import annotations

import functools
import hashlib
from collections.abc import Awaitable, Callable
from importlib.resources import files
from typing import Final

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from szkarpawa.catalog.spec import API_BASE

__all__ = [
    "API_DOCS_FILES",
    "API_DOCS_PATH",
    "CONTENT_SECURITY_POLICY",
    "api_docs_routes",
    "packaged",
]

API_DOCS_PATH: Final = f"{API_BASE}/docs"
"""The API page's path without its slash, which answers ``308`` to the page."""
API_DOCS_FILES: Final[tuple[tuple[str, str, str], ...]] = (
    ("", "nogat-api-docs.html", "text/html"),
    ("nogat-api-docs.js", "nogat-api-docs.js", "text/javascript"),
    ("nogat-api-docs.css", "nogat-api-docs.css", "text/css"),
)
"""Each file of the page: its path below ``/api/v1/docs/``, its packaged name and its
media type (Starlette adds ``charset=utf-8``)."""
CONTENT_SECURITY_POLICY: Final = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
"""The page's own files and its script's request of the document, nothing else."""

_Endpoint = Callable[[Request], Awaitable[Response]]


@functools.cache
def packaged(name: str) -> bytes:
    """Return the bytes of a file of the page, read once from the package."""
    return files("szkarpawa.server").joinpath("nogat", name).read_bytes()


def _file_endpoint(name: str, media_type: str) -> _Endpoint:
    """Return the endpoint of one file of the page, answered from memory."""
    body = packaged(name)
    tag = '"' + hashlib.sha256(body).hexdigest()[:32] + '"'
    headers = {
        "Cache-Control": "no-cache",
        "ETag": tag,
        "Content-Security-Policy": CONTENT_SECURITY_POLICY,
        "X-Content-Type-Options": "nosniff",
    }

    async def endpoint(request: Request) -> Response:
        wanted = request.headers.get("if-none-match", "")
        if tag in [item.strip() for item in wanted.split(",")] or wanted == "*":
            return Response(status_code=304, headers=headers)
        return Response(body, media_type=media_type, headers=headers)

    return endpoint


async def _to_page(request: Request) -> Response:
    """Answer ``/api/v1/docs`` with ``308`` to the page, relative to its address."""
    return Response(status_code=308, headers={"Location": "docs/"})


def api_docs_routes() -> list[Route]:
    """Return the routes of the page: its three files and the ``308`` to it."""
    return [
        Route(API_DOCS_PATH, _to_page, methods=["GET"]),
        *(
            Route(
                f"{API_DOCS_PATH}/{path}", _file_endpoint(name, media), methods=["GET"]
            )
            for path, name, media in API_DOCS_FILES
        ),
    ]
