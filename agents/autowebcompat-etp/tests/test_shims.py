import asyncio
from unittest import mock

import pytest
import requests
from hackbot_agents.autowebcompat_etp import shims

SHIMS_JS = """
const AVAILABLE_SHIMS = [
  {
    id: "InstagramEmbed",
    name: "Instagram embed placeholder",
    bug: "1892173",
    matches: ["https://www.instagram.com/embed.js"],
    unblocksOnOptIn: ["*://www.instagram.com/*", "*://*.fbcdn.net/*"],
  },
  {
    id: "AdNexusAST",
    name: "AdNexus AST",
    bug: "1734130",
    matches: ["*://*.adnxs.com/*/ast.js*"],
  },
];
"""


# As in Firefox's shims.js since bug 1930133.
GOOGLE_MAPS_ENTRY = """\
  {
    id: "GoogleMapsEdit",
    name: "Google Maps edit dialogs",
    bug: "1930133",
    contentScripts: [
      {
        js: "google-maps-edit.js",
        matches: InterventionHelpers.matchPatternsForGoogle(
          "*://www.google.",
          "/maps*"
        ),
        excludeMatches: ["*://www.google.com/*"],
      },
    ],
  },
"""

UNREADABLE_ENTRY = """\
  {
    id: "Computed",
    matches: someHelper("*://computed.example/*"),
  },
"""


def with_entry(entry):
    """SHIMS_JS with another entry before the others."""
    return SHIMS_JS.replace("SHIMS = [\n", f"SHIMS = [\n{entry}")


def find(args, source=SHIMS_JS, **get):
    response = mock.Mock(text=source)
    with mock.patch.object(
        shims.requests, "get", **(get or {"return_value": response})
    ) as fetched:
        reply = asyncio.run(shims.find_shims.handler(args))
    return reply, fetched


def test_find_shims_matches_by_host():
    reply, fetched = find({"hosts": ["https://www.instagram.com/embed.js"]})
    assert not reply.get("is_error")
    text = reply["content"][0]["text"]
    assert text.startswith("1 matching shim(s):")
    assert "InstagramEmbed" in text and "AdNexusAST" not in text
    # Only the patterns that cover the host are listed.
    assert "fbcdn.net" not in text
    assert fetched.call_args.args[0] == shims.SHIMS_URL


def test_find_shims_matches_subdomains_and_wildcards():
    reply, _ = find({"hosts": ["acdn.adnxs.com", "*.fbcdn.net"]})
    text = reply["content"][0]["text"]
    assert text.startswith("2 matching shim(s):")


def test_find_shims_without_a_match():
    reply, _ = find({"hosts": ["example.com"]})
    assert reply["content"][0]["text"] == "No shim covers these hosts."


def test_find_shims_needs_hosts():
    reply, fetched = find({"hosts": []})
    assert reply["is_error"]
    fetched.assert_not_called()


def test_find_shims_reports_a_failed_fetch():
    reply, _ = find({"hosts": ["example.com"]}, side_effect=requests.ConnectionError())
    assert reply["is_error"]
    assert "Could not fetch the shims" in reply["content"][0]["text"]


def test_matching_shims_keeps_id_name_and_bug():
    existing = shims.parse_shims(SHIMS_JS)
    assert shims.matching_shims(existing, ["adnxs.com"]) == [
        {
            "id": "AdNexusAST",
            "name": "AdNexus AST",
            "bug": "1734130",
            "patterns": ["*://*.adnxs.com/*/ast.js*"],
        }
    ]


@pytest.mark.parametrize(
    ("host", "covered"),
    [
        ("www.google.de", True),
        ("www.google.co.uk", True),
        ("www.google.com.au", True),
        ("google.fr", True),
        ("maps.google.de", False),
        ("www.google.example.com", False),
        ("google.example.com", False),
        ("www.googleapis.com", False),
    ],
)
def test_google_country_patterns(host, covered):
    existing = shims.parse_shims(with_entry(GOOGLE_MAPS_ENTRY))
    assert shims.unreadable_shims(existing) == []
    found = [
        pattern
        for match in shims.matching_shims(existing, [host])
        for pattern in match["patterns"]
    ]
    assert ("*://www.google.*/maps*" in found) == covered


@pytest.mark.parametrize(
    ("call", "patterns"),
    [
        ('matchPatternsForGoogle("*://www.google.")', ["*://www.google.*/*"]),
        (
            '["https://a.example/*", ...H.matchPatternsForGoogle("*://g.", "/x")]',
            ["https://a.example/*", "*://g.*/x"],
        ),
    ],
)
def test_google_patterns_call_forms(call, patterns):
    entry = f'  {{\n    id: "G",\n    matches: {call},\n  }},\n'
    assert shims.parse_shims(with_entry(entry))[0] == {"id": "G", "patterns": patterns}


def test_unreadable_entry_does_not_hide_the_others():
    source = with_entry(UNREADABLE_ENTRY)
    reply, _ = find({"hosts": ["www.instagram.com"]}, source)
    assert not reply.get("is_error")
    text = reply["content"][0]["text"]
    assert text.startswith("1 matching shim(s):") and "InstagramEmbed" in text
    assert "couldn't be read: Computed." in text

    reply, _ = find({"hosts": ["computed.example"]}, source)
    text = reply["content"][0]["text"]
    assert text.startswith("No shim covers these hosts.")
    assert "couldn't be read: Computed." in text


def test_content_between_entries_is_reported():
    existing = shims.parse_shims(with_entry("  // More shims.\n  ...MORE_SHIMS,\n"))
    assert len(existing) == 3
    assert shims.unreadable_shims(existing) == ["(unknown)"]
    assert "not a valid object literal" in existing[0]["unreadable"]


def test_parse_shims_ignores_formatting():
    source = with_entry(GOOGLE_MAPS_ENTRY)
    one_line = " ".join(line.strip() for line in source.splitlines())
    assert shims.parse_shims(one_line) == shims.parse_shims(source)


def test_parse_shims_ignores_comments_and_reads_escapes():
    entry = r"""
  /* { id: "Old", matches: ["*://old.example/*"] }, */
  {
    id: "New",
    name: "The \"new\" one", // was "*://old.example/*"
    matches: [/* "*://old.example/*", */ "*://new.example/*"],
  },
"""
    assert shims.parse_shims(with_entry(entry))[0] == {
        "id": "New",
        "name": 'The "new" one',
        "patterns": ["*://new.example/*"],
    }


def test_syntax_error_in_an_entry():
    entry = '  {\n    id: "Broken",\n    matches: ["*://a.example/*" "b"],\n  },\n'
    existing = shims.parse_shims(with_entry(entry))
    assert len(shims.unreadable_shims(existing)) == 1
    assert shims.matching_shims(existing, ["www.instagram.com"])


@pytest.mark.parametrize(
    "source",
    ["", f"const AVAILABLE_SHIMS = [\n{UNREADABLE_ENTRY}];\n"],
    ids=["no list", "no readable entry"],
)
def test_find_shims_reports_a_failed_parse(source):
    reply, _ = find({"hosts": ["example.com"]}, source)
    assert reply["is_error"]
    assert "Could not parse the shims" in reply["content"][0]["text"]
