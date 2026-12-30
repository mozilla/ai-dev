"""Lookups in the webcompat addon's SmartBlock shims (`shims.js`).

The agent checks whether a shim already covers a provider with the
`find_shims` tool, so it needs no shell or web access for it.
"""

import json
import re
from collections.abc import Iterable, Iterator
from typing import Any

import requests
import tree_sitter_javascript
from claude_agent_sdk import McpServerConfig, create_sdk_mcp_server, tool
from tree_sitter import Language, Node, Parser

from .exceptions import hosts_overlap, pattern_host, to_host

SHIMS_URL = (
    "https://raw.githubusercontent.com/mozilla-firefox/firefox/main/"
    "browser/extensions/webcompat/data/shims.js"
)

SHIMS_SERVER_NAME = "shims"
FIND_SHIMS_TOOL = f"mcp__{SHIMS_SERVER_NAME}__find_shims"

JAVASCRIPT = Language(tree_sitter_javascript.language())

# The TLDs of Google's country domains: `com`, `de`, `co.uk`, `com.au`.
COUNTRY_TLD_RE = re.compile(r"\.(?:com?\.[a-z]{2}|[a-z]{2,3})$")


def named_children(node: Node) -> list[Node]:
    return [child for child in node.named_children if child.type != "comment"]


def string_value(node: Node) -> str:
    """The value of a string literal. Raises ValueError for anything else."""
    if node.type != "string":
        raise ValueError(
            f"line {node.start_point.row + 1}: {node.type} is not a string"
        )
    return "".join(
        json.loads(f'"{part.text.decode()}"')
        if part.type == "escape_sequence"
        else part.text.decode()
        for part in node.named_children
    )


def google_pattern(call: Node) -> str:
    """The pattern for a `matchPatternsForGoogle(base, suffix = "/*")` call.

    The addon's helper returns one pattern per Google country domain. This is a
    single pattern with `*` as the TLD, which `covers_host` knows. Raises
    ValueError for any other call.
    """
    function = call.child_by_field_name("function")
    name = function.text.decode().rpartition(".")[2]
    if name != "matchPatternsForGoogle":
        raise ValueError(f"line {call.start_point.row + 1}: unknown call of {name}")
    arguments = named_children(call.child_by_field_name("arguments"))
    base, suffix = [string_value(argument) for argument in arguments] + ["/*"] * (
        2 - len(arguments)
    )
    return f"{base}*{suffix}"


def url_patterns(node: Node) -> Iterator[str]:
    """Every URL pattern in a shim entry, however deeply it is nested.

    Patterns appear as plain strings in `matches` and `unblocksOnOptIn`, in
    `{patterns: [...]}` objects inside them, and in `contentScripts[].matches`.
    Raises ValueError for an expression whose value isn't known.
    """
    match node.type:
        case "string":
            if "://" in (value := string_value(node)):
                yield value
        case "array" | "object" | "spread_element":
            for child in named_children(node):
                yield from url_patterns(child)
        case "pair":
            yield from url_patterns(node.child_by_field_name("value"))
        case "call_expression":
            yield google_pattern(node)
        case "true" | "false" | "null" | "undefined" | "number":
            pass
        case _:
            raise ValueError(f"line {node.start_point.row + 1}: unknown {node.type}")


def string_fields(entry: Node) -> dict[str, str]:
    """The fields of an object literal whose value is a string."""
    return {
        pair.child_by_field_name("key").text.decode(): string_value(value)
        for pair in entry.named_children
        if pair.type == "pair"
        and (value := pair.child_by_field_name("value")).type == "string"
    }


def find_shim_list(source: str) -> Node:
    """The array literal `AVAILABLE_SHIMS` is set to."""
    root = Parser(JAVASCRIPT).parse(source.encode()).root_node
    for statement in root.named_children:
        for declarator in statement.named_children:
            if declarator.type != "variable_declarator":
                continue
            name = declarator.child_by_field_name("name")
            value = declarator.child_by_field_name("value")
            if name.text == b"AVAILABLE_SHIMS" and value and value.type == "array":
                return value
    raise ValueError("no AVAILABLE_SHIMS list")


def parse_shims(source: str) -> list[dict[str, Any]]:
    """Pull each shim's id, name, bug and URL patterns out of `shims.js`.

    An entry with an expression we don't know, such as a call of a new helper, is
    returned with the error as `unreadable` and no patterns, so the others can
    still be used. Raises ValueError if no entry can be read.
    """
    shims = []
    for entry in named_children(find_shim_list(source)):
        fields = {}
        try:
            if entry.type != "object" or entry.has_error:
                line = entry.start_point.row + 1
                raise ValueError(f"line {line}: not a valid object literal")
            fields = string_fields(entry)
            result = {"patterns": list(url_patterns(entry))}
        except ValueError as exc:
            fields.setdefault("id", "(unknown)")
            result = {"patterns": [], "unreadable": str(exc)}
        shims.append(
            {key: fields[key] for key in ("id", "name", "bug") if key in fields}
            | result
        )
    if all("unreadable" in shim for shim in shims):
        raise ValueError("no readable entry in AVAILABLE_SHIMS")
    return shims


def unreadable_shims(existing: list[dict[str, Any]]) -> list[str]:
    """The ids of the entries `parse_shims` couldn't read."""
    return [entry["id"] for entry in existing if "unreadable" in entry]


def covers_host(pattern: str, host: str) -> bool:
    """Whether a shim's URL pattern overlaps `host`, for any TLD if it ends in `.*`."""
    covered = pattern_host(pattern)
    if covered.endswith(".*"):
        covered = covered.removesuffix(".*")
        host = COUNTRY_TLD_RE.sub("", host)
    return hosts_overlap(covered, host)


def matching_shims(
    existing: list[dict[str, Any]], hosts: Iterable[str]
) -> list[dict[str, Any]]:
    """The shims with a URL pattern covering one of `hosts`, with those patterns."""
    hosts = set(hosts)
    matches = []
    for entry in existing:
        overlapping = [
            pattern
            for pattern in entry["patterns"]
            if any(covers_host(pattern, host) for host in hosts)
        ]
        if overlapping:
            matches.append(
                {key: entry[key] for key in ("id", "name", "bug") if key in entry}
                | {"patterns": overlapping}
            )
    return matches


@tool(
    "find_shims",
    "Look up existing SmartBlock shims of Firefox's webcompat addon "
    "(browser/extensions/webcompat/data/shims.js on main). Returns every shim "
    "with a URL pattern covering one of `hosts`, with its id, name, bug and "
    "the patterns that matched.",
    {
        "type": "object",
        "properties": {
            "hosts": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Hosts of the provider's scripts and resources, as host "
                    "names, URLs or match patterns, e.g. `www.instagram.com`."
                ),
            },
        },
        "required": ["hosts"],
        "additionalProperties": False,
    },
)
async def find_shims(args: dict) -> dict:
    hosts = [host for host in (to_host(h) for h in args.get("hosts", [])) if host]
    if not hosts:
        return {
            "content": [{"type": "text", "text": "Pass at least one host."}],
            "is_error": True,
        }
    try:
        response = requests.get(SHIMS_URL, timeout=60)
        response.raise_for_status()
    except requests.RequestException as exc:
        return {
            "content": [{"type": "text", "text": f"Could not fetch the shims: {exc}"}],
            "is_error": True,
        }
    try:
        existing = parse_shims(response.text)
    except ValueError as exc:
        return {
            "content": [{"type": "text", "text": f"Could not parse the shims: {exc}"}],
            "is_error": True,
        }
    matches = matching_shims(existing, hosts)
    text = (
        f"{len(matches)} matching shim(s):\n{json.dumps(matches, indent=2)}"
        if matches
        else "No shim covers these hosts."
    )
    if unreadable := unreadable_shims(existing):
        text += f"\nNot checked, as their entries couldn't be read: {', '.join(unreadable)}."
    return {"content": [{"type": "text", "text": text}]}


def build_shims_server() -> McpServerConfig:
    """An in-process MCP server with the `find_shims` tool."""
    return create_sdk_mcp_server(name=SHIMS_SERVER_NAME, tools=[find_shims])
