"""The OpenAPI 3.1 document and ``nogat-server/1`` of a tool's server.

``GET /api/v1/openapi.json`` answers the OpenAPI document (AGI-6.2), built from the
tool's catalog: every served command is an operation whose ``operationId`` is the
command's ``operation_id``, with its summary, its description and rules (when to use it
and when not), its options (the query of a ``GET``, the JSON body of a ``POST``; the
options with a ``path_role``, which the server refuses, are left out), its examples and
the problems it answers; ``/server``, ``/openapi.json`` and the jobs are the server's
own, ``<tool>_server``, ``<tool>_openapi`` and ``<tool>_jobs_*``. The paths are
relative to the base of the API and ``servers`` is the relative URL ``../v1``, so the
document reads right at ``/api/v1/openapi.json`` and behind a proxy that routes
``/<tool>/v1/`` to it (AGI-6.9). The texts are English (AGI-9.2).

``GET /api/v1/server`` answers ``nogat-server/1`` (AGI-6.7), which Tuga's layer writes
from :func:`service_of`: the tool, its version, its API major 1 at ``../v1``, relative
to the document, its capabilities (each command group it serves, and ``jobs``), the
lines of the providers whose data it fetches itself
(:attr:`~szkarpawa.Tool.served_lines`) and, served with a page, the page's address and
regulamin. The OpenAPI document is built once per tool.
"""

from __future__ import annotations

import copy
import weakref
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final

from szkarpawa._errors import BY_CODE
from szkarpawa._settings import credential_source, server_credentials
from szkarpawa.catalog.document import input_schema
from szkarpawa.catalog.envelope import result_schema
from szkarpawa.catalog.lines import format_command
from szkarpawa.catalog.spec import API_BASE, Command
from szkarpawa.exceptions import error_schema
from szkarpawa.server._jobs import JOB_SCHEMA
from szkarpawa.server._problems import PROBLEM_MEDIA_TYPE, REGISTRY_PAGE, http_status
from szkarpawa.server._routes import Served, served_commands

if TYPE_CHECKING:
    from tuga import Service

    from szkarpawa.tool import Tool

__all__ = [
    "API_KEY_HEADER",
    "JOBS_PATH",
    "OPENAPI_PATH",
    "SERVER_PATH",
    "capabilities",
    "openapi_document",
    "service_of",
]

SERVER_PATH: Final = f"{API_BASE}/server"
OPENAPI_PATH: Final = f"{API_BASE}/openapi.json"
JOBS_PATH: Final = f"{API_BASE}/jobs"
API_KEY_HEADER: Final = "X-API-Key"
"""The header of the server's run key (AGI-6.5, AGI-6.8)."""

_OPENAPI: Final = "3.1.0"
_BASE_URL: Final = "../v1"
"""``/api/v1`` from a document in it, so that it holds behind a prefix."""
_JSON: Final = "application/json"
_LAYER_ERRORS: Final = ("unauthorized", "forbidden", "rate_limited")
"""What any request may answer: the client's key, the host, the request limit."""
_COMMON_ERRORS: Final = ("validation_error", *_LAYER_ERRORS, "internal_error")
_DOCUMENTS: weakref.WeakKeyDictionary[Tool, Mapping[str, Any]] = (
    weakref.WeakKeyDictionary()
)


def _listed(tool: Tool) -> tuple[Served, ...]:
    """Return the served commands the documents name: not a replaced one (ECO-108).

    A command that another program's command replaces (``Command.replaced_by``) keeps
    its route, but neither OpenAPI nor ``nogat-server/1`` names it.
    """
    return tuple(
        served for served in served_commands(tool) if served.command.replaced_by is None
    )


def capabilities(tool: Tool) -> list[str]:
    """Return what a tool's server serves: each served command group, then ``jobs``.

    Parameters
    ----------
    tool : Tool
        The tool.

    Returns
    -------
    list of str
        The groups of its listed commands in the order of the catalog, then ``jobs``.
    """
    groups = list(dict.fromkeys(item.command.group for item in _listed(tool)))
    return [*groups, "jobs"]


def service_of(
    tool: Tool,
    *,
    gui: str | None = None,
    terms: Mapping[str, str] | None = None,
) -> Service:
    """Return what ``nogat-server/1`` says of a tool's server (AGI-6.7).

    Parameters
    ----------
    tool : Tool
        The tool: its name, version, capabilities and
        :attr:`~szkarpawa.Tool.served_lines` (``attribution``, ``terms_notice``).
    gui : str, optional
        The address of the GUI served with the API (a :class:`Page`).
    terms : Mapping, optional
        ``{url, version}`` of the regulamin of a public GUI (DEV-15.7).

    Returns
    -------
    tuga.Service
        The document's one service.
    """
    from tuga import Service

    lines = tool.served_lines
    return Service(
        tool=tool.name,
        version=tool.version,
        api={"1": _BASE_URL},
        capabilities=capabilities(tool),
        gui=gui,
        terms=terms,
        attribution=(tuple(lines.lines) or None) if lines else None,
        terms_notice=(tuple(lines.terms_notice) or None) if lines else None,
    )


# --- OpenAPI ----------------------------------------------------------------------


def _problem_response(code: str) -> dict[str, Any]:
    entry = BY_CODE[code]
    return {
        "description": f"{entry.title}: {entry.meaning}",
        "content": {
            PROBLEM_MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/Problem"}}
        },
    }


def _responses(codes: Iterable[str], known: Mapping[str, Any]) -> dict[str, Any]:
    responses = dict(known)
    for code in codes:
        status = str(http_status(code))
        responses.setdefault(status, _problem_response(code))
    return dict(sorted(responses.items()))


def _without_paths(schema: dict[str, Any], served: Served) -> dict[str, Any]:
    """Return the input schema of a command without the options it refuses."""
    body = copy.deepcopy(schema)
    for name in served.paths:
        body["properties"].pop(name, None)
    if "oneOf" in body:
        kept = [
            group
            for group in body["oneOf"]
            if not served.paths.intersection(group["required"])
        ]
        if len(kept) >= 2:
            body["oneOf"] = kept
        elif kept:
            body.pop("oneOf")
            body["required"] = [*body.get("required", []), *kept[0]["required"]]
        else:
            body.pop("oneOf")
    examples = [
        {key: value for key, value in example.items() if key not in served.paths}
        for example in body.pop("examples", [])
    ]
    body.pop("$schema", None)
    if examples:
        body["examples"] = examples
    return body


def _errors_of(command: Command) -> list[str]:
    codes = [*command.errors, *_COMMON_ERRORS]
    if command.network:
        codes.append("source_unavailable")
    return list(dict.fromkeys(codes))


def _description(tool: Tool, command: Command) -> str:
    parts = [command.description]
    if command.rules:
        parts.append("Rules: " + " ".join(command.rules))
    examples = [format_command(tool, command, example) for example in command.examples]
    parts.append("Example: " + examples[0])
    if command.long:
        parts.append(
            "Long: also served as a job (POST /api/v1/jobs with "
            f'{{"command": "{command.name}", "options": {{...}}}}).'
        )
    if command.network and command.rest is not None and not command.rest.key:
        parts.append(
            "Uses the network: the server keeps each answer a day per options, so a "
            "provider is asked once per key."
        )
    return "\n\n".join(parts)


def _operation(tool: Tool, served: Served) -> dict[str, Any]:
    command = served.command
    schema = _without_paths(input_schema(command), served)
    operation: dict[str, Any] = {
        "operationId": command.operation_id,
        "summary": command.summary,
        "description": _description(tool, command),
        "tags": [command.group],
    }
    if served.rest.method == "GET":
        required = set(schema.get("required", []))
        examples = schema.get("examples", [{}])
        parameters = []
        for name, prop in schema["properties"].items():
            parameter_schema = {k: v for k, v in prop.items() if k != "description"}
            parameter: dict[str, Any] = {
                "name": name,
                "in": "query",
                "required": name in required,
                "description": prop.get("description", name),
                "schema": parameter_schema,
            }
            for example in examples:
                if name in example:
                    parameter["example"] = example[name]
                    break
            parameters.append(parameter)
        if parameters:
            operation["parameters"] = parameters
    else:
        operation["requestBody"] = {
            "required": True,
            "content": {_JSON: {"schema": schema}},
        }
        if command.check is not None:
            operation["parameters"] = [
                {
                    "name": "check",
                    "in": "query",
                    "required": False,
                    "description": "true: plan the command without effects "
                    f"({tool.schema('plan')})",
                    "schema": {"type": "boolean", "default": False},
                }
            ]
    ok = {
        "description": f"The {result_schema(tool.name)} envelope; its result is "
        f"{command.result_schema}.",
        "content": {_JSON: {"schema": {"$ref": "#/components/schemas/Envelope"}}},
    }
    operation["responses"] = _responses(_errors_of(command), {"200": ok})
    if served.rest.key:
        operation["security"] = [{"ApiKey": []}]
    return operation


def _own_paths(tool: Tool) -> dict[str, Any]:
    job_id = {
        "name": "job_id",
        "in": "path",
        "required": True,
        "description": "The id of the job (32 hexadecimal digits).",
        "schema": {"type": "string", "pattern": "^[A-Za-z0-9_-]{22,64}$"},
    }
    job_ok = {
        "description": f"The job, {JOB_SCHEMA}.",
        "content": {_JSON: {"schema": {"$ref": "#/components/schemas/Job"}}},
    }
    paths: dict[str, Any] = {
        SERVER_PATH.removeprefix(API_BASE): {
            "get": {
                "operationId": f"{tool.name}_server",
                "summary": "What this server serves: nogat-server/1.",
                "description": "The service, its version, the base of each API "
                "major, its capabilities, the providers' lines and, with a GUI, "
                "its address and regulamin (AGI-6.7).",
                "tags": ["server"],
                "responses": {
                    "200": {
                        "description": "The nogat-server/1 document.",
                        "content": {_JSON: {"schema": {"type": "object"}}},
                    }
                },
            }
        },
        OPENAPI_PATH.removeprefix(API_BASE): {
            "get": {
                "operationId": f"{tool.name}_openapi",
                "summary": "This OpenAPI document.",
                "description": "The OpenAPI 3.1 document of the server (AGI-6.2).",
                "tags": ["server"],
                "responses": {
                    "200": {
                        "description": "The document.",
                        "content": {_JSON: {"schema": {"type": "object"}}},
                    }
                },
            }
        },
        JOBS_PATH.removeprefix(API_BASE): {
            "post": {
                "operationId": f"{tool.name}_jobs_start",
                "summary": "Start a job: the run of a long command.",
                "description": "Starts the command as a job (AGI-6.10): the body is "
                '{"command": "<group> <verb>", "options": {...}}, the options as the '
                "command's route takes them; access as for the command (the run key "
                "when rest.key is true). Answers 202, Location: jobs/<id> and the "
                "job. A command that is not long is refused (validation_error, "
                "reason not_a_job); each client has a limit of active jobs "
                "(rate_limited, reason job_limit).",
                "tags": ["server"],
                "security": [{"ApiKey": []}, {}, {"ClientKey": []}],
                "requestBody": {
                    "required": True,
                    "content": {
                        _JSON: {"schema": {"$ref": "#/components/schemas/JobStart"}}
                    },
                },
                "responses": {
                    "202": {
                        "description": "The job was started.",
                        "headers": {
                            "Location": {
                                "description": "jobs/<id>, relative",
                                "schema": {"type": "string"},
                            }
                        },
                        "content": {
                            _JSON: {"schema": {"$ref": "#/components/schemas/Job"}}
                        },
                    },
                    "400": _problem_response("validation_error"),
                },
            }
        },
        f"{JOBS_PATH.removeprefix(API_BASE)}/{{job_id}}": {
            "get": {
                "operationId": f"{tool.name}_jobs_read",
                "summary": "The state of a job.",
                "description": f"The job's {JOB_SCHEMA} document until it expires "
                "after it ended (then not_found, reason job_expired).",
                "tags": ["server"],
                "parameters": [job_id],
                "responses": {"200": job_ok, "404": _problem_response("not_found")},
            }
        },
        f"{JOBS_PATH.removeprefix(API_BASE)}/{{job_id}}/result": {
            "get": {
                "operationId": f"{tool.name}_jobs_result",
                "summary": "The result of an ended job.",
                "description": "What the command's synchronous route answers: the "
                "envelope or the problem of its error; before the job ends 409 "
                "conflict, reason job_running.",
                "tags": ["server"],
                "parameters": [job_id],
                "responses": {
                    "200": {
                        "description": f"The {result_schema(tool.name)} envelope.",
                        "content": {
                            _JSON: {"schema": {"$ref": "#/components/schemas/Envelope"}}
                        },
                    },
                    "404": _problem_response("not_found"),
                    "409": _problem_response("conflict"),
                },
            }
        },
        f"{JOBS_PATH.removeprefix(API_BASE)}/{{job_id}}/cancel": {
            "post": {
                "operationId": f"{tool.name}_jobs_cancel",
                "summary": "Cancel a job.",
                "description": "A queued job ends at once, a running one when its "
                "worker is stopped; the job ends cancelled. Answers 202 and the job.",
                "tags": ["server"],
                "parameters": [job_id],
                "responses": {
                    "202": {
                        "description": "The cancellation was accepted.",
                        "content": {
                            _JSON: {"schema": {"$ref": "#/components/schemas/Job"}}
                        },
                    },
                    "404": _problem_response("not_found"),
                },
            }
        },
    }
    for item in paths.values():
        for operation in item.values():
            operation["responses"] = _responses(_LAYER_ERRORS, operation["responses"])
    return paths


def _key_file(tool: Tool, name: str) -> str:
    """Say where a credential of the server stands, on any machine."""
    fixed, variable = credential_source(tool.name, name, environ={}).files
    return f"{fixed} in nogat's configuration directory, else the one {variable} names"


def _components(tool: Tool) -> dict[str, Any]:
    front, run = (_key_file(tool, name) for name in server_credentials(tool.name))
    envelope = result_schema(tool.name)
    error = error_schema(tool.name)
    return {
        "schemas": {
            "Envelope": {
                "type": "object",
                "description": f"{envelope}: Nogat's result-1 envelope.",
                "required": ["schema", "tool", "version", "command", "status"],
                "properties": {
                    "schema": {"const": envelope},
                    "tool": {"const": tool.name},
                    "version": {"type": "string"},
                    "command": {"type": "string"},
                    "check": {"type": "boolean"},
                    "status": {"enum": ["ok", "partial", "failed", "cancelled"]},
                    "result": {},
                    "computation_version": {"type": "integer", "minimum": 1},
                    "notices": {"type": "array", "items": {"type": "object"}},
                    "attribution": {"type": "array", "items": {"type": "string"}},
                    "terms_notice": {"type": "array", "items": {"type": "string"}},
                    "provenance": {"type": "object"},
                },
            },
            "Problem": {
                "type": "object",
                "description": f"RFC 9457 problem with the fields of {error} "
                f"(AGI-6.3); type is the code's entry of {REGISTRY_PAGE}. A request "
                "refused before its route (the client's key, the host, the body's "
                "type, the request limit) has no schema, message and exit_code.",
                "required": ["type", "title", "status", "detail", "instance", "code"],
                "properties": {
                    "type": {"type": "string", "format": "uri"},
                    "title": {"type": "string"},
                    "status": {"type": "integer"},
                    "detail": {"type": "string"},
                    "instance": {"type": "string"},
                    "schema": {"const": error},
                    "code": {"type": "string"},
                    "message": {"type": "string"},
                    "hint": {"type": "string"},
                    "details": {"type": "object"},
                    "exit_code": {"type": ["integer", "null"]},
                    "command": {"type": "string"},
                    "errors": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "pointer": {"type": "string"},
                                "type": {"type": "string"},
                                "message": {"type": "string"},
                            },
                        },
                    },
                },
            },
            "Job": {
                "type": "object",
                "description": f"{JOB_SCHEMA} (Nogat schemas/exchange/job-1).",
                "required": ["schema", "id", "tool", "command", "state", "created_at"],
                "properties": {
                    "schema": {"const": JOB_SCHEMA},
                    "id": {"type": "string"},
                    "tool": {"const": tool.name},
                    "command": {"type": "string"},
                    "state": {
                        "enum": [
                            "queued",
                            "running",
                            "succeeded",
                            "partial",
                            "failed",
                            "interrupted",
                            "cancelled",
                        ]
                    },
                    "progress": {
                        "type": "object",
                        "properties": {
                            "done": {"type": "integer"},
                            "total": {"type": "integer"},
                        },
                    },
                    "created_at": {"type": "string", "format": "date-time"},
                    "started_at": {"type": ["string", "null"], "format": "date-time"},
                    "finished_at": {"type": ["string", "null"], "format": "date-time"},
                },
            },
            "JobStart": {
                "type": "object",
                "required": ["command"],
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "A long catalog command, <group> <verb>.",
                    },
                    "options": {"type": "object", "default": {}},
                },
                "additionalProperties": False,
            },
        },
        "securitySchemes": {
            "ClientKey": {
                "type": "http",
                "scheme": "bearer",
                "description": "The key of a client (a front or another tool), on a "
                f"server with a file of its clients' keys: {front}. Such a server "
                "asks every request for one and runs nothing that needs ApiKey.",
            },
            "ApiKey": {
                "type": "apiKey",
                "in": "header",
                "name": API_KEY_HEADER,
                "description": f"The server's run key, for the commands whose rest.key "
                f"is true. Its file: {run}.",
            },
        },
    }


def _description_of(tool: Tool) -> str:
    """Return the description of the API: how the server answers."""
    return (
        f"The REST interface of {tool.title}'s command catalog: every command with a "
        "route is served at /api/v1/<group>/<verb> (GET for options a URL carries, "
        "POST with a JSON object of the options otherwise) and answers the "
        f"{result_schema(tool.name)} envelope, as `{tool.name} <group> <verb> --json` "
        "prints it; an error is application/problem+json with the fields of "
        f"{error_schema(tool.name)}. The server takes no file path: an option with a "
        "path_role is refused (forbidden, reason local_option) and its inline form is "
        "used instead. A long command (`long` in the catalog) also runs as a job, "
        "nogat-job/1, at POST /api/v1/jobs. A command whose rest.key is true needs "
        "the server's run key in X-API-Key. A server with a file of its clients' keys "
        "asks every request for one of them (Authorization: Bearer) and runs none of "
        "those commands. Each client has a limit of requests and of active jobs."
    )


def openapi_document(tool: Tool) -> Mapping[str, Any]:
    """Return the OpenAPI 3.1 document of a tool's server.

    The document is built once per tool: the same object every time.

    Parameters
    ----------
    tool : Tool
        The tool: ``info`` holds its title, version and summary, ``paths`` its
        served commands but the replaced ones.

    Returns
    -------
    Mapping
        The document.
    """
    found = _DOCUMENTS.get(tool)
    if found is not None:
        return found
    paths = _own_paths(tool)
    tags: dict[str, str] = {}
    for served in _listed(tool):
        path = served.rest.path.removeprefix(API_BASE)
        paths[path] = {served.rest.method.lower(): _operation(tool, served)}
        tags.setdefault(served.command.group, served.command.group)
    document: Mapping[str, Any] = {
        "openapi": _OPENAPI,
        "info": {
            "title": tool.title,
            "version": tool.version,
            "summary": tool.summary,
            "description": _description_of(tool),
        },
        "servers": [
            {
                "url": _BASE_URL,
                "description": "The base of the API, relative to this document.",
            }
        ],
        "tags": [
            {"name": "server", "description": "The server's own routes."},
            *(
                {"name": name, "description": f"The commands of the group {name}."}
                for name in tags
            ),
        ],
        "security": [{}, {"ClientKey": []}],
        "paths": paths,
        "components": _components(tool),
    }
    _DOCUMENTS[tool] = document
    return document
