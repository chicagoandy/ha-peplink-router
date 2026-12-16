#!/usr/bin/env python3
"""Turn a browser recording (HAR) of the router's web admin into anonymised fixtures.

Use it to learn how the web admin talks to the router (requests the
documented API lacks, such as SpeedFusion Connect locations):

1. Open the router's web admin in Chrome, then DevTools (F12) > Network.
   Tick "Preserve log", and clear the list.
2. Do the things you want recorded in the web admin (open a page, add or
   remove something, Save, Apply Changes).
3. Right-click the request list > "Save all as HAR (sanitized)". The
   sanitized export leaves out cookies; use it, not the plain one.
4. python3 tests/har_to_fixtures.py recording.har --name sfc-add-location

It needs only Python 3.9+. Only calls to /cgi-bin/MANGA/api.cgi and /api/
are kept; headers (and so any cookie or token) are dropped. Requests and
responses go through the same Redactor as capture_fixtures.py, and MACs,
client names and SSIDs are also replaced inside free text (the web admin
shows labels such as "laptop (AA:BB:CC:DD:EE:FF)"). Files go to
tests/fixtures/webui/<name>/: one JSON per call, numbered in the order
they happened, plus index.md. Skim them before sharing.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from capture_fixtures import Redactor  # noqa: E402

API_PATHS = ("/cgi-bin/MANGA/api.cgi", "/api/")
# Query parameters that carry no meaning (cache busting) or must not be kept.
DROP_PARAMS = {"_", "accesstoken", "bauth"}
MAC_IN_TEXT = re.compile(r"(?<![0-9A-Fa-f:])[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}(?![0-9A-Fa-f:])")


def _json_or_text(text: str | None) -> object:
    if text in (None, ""):
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def _response_text(content: dict) -> str | None:
    text = content.get("text")
    if text and content.get("encoding") == "base64":
        try:
            text = base64.b64decode(text).decode("utf-8", "replace")
        except ValueError:
            return None
    return text


def _form_or_json(post: dict) -> object:
    text = post.get("text")
    if text is not None:
        parsed = _json_or_text(text)
        if isinstance(parsed, str) and "=" in parsed and "{" not in parsed:
            return {k: v[-1] for k, v in urllib.parse.parse_qs(parsed).items()}
        return parsed
    params = post.get("params") or []
    return {p.get("name"): p.get("value") for p in params} or None


def calls_from_har(har: dict) -> list[dict]:
    """The router API calls in a HAR, in order: method, path, query, body, page, status, response."""
    calls = []
    for entry in (har.get("log") or {}).get("entries") or []:
        request = entry.get("request") or {}
        url = urllib.parse.urlsplit(request.get("url") or "")
        if not any(url.path.startswith(p) for p in API_PATHS):
            continue
        query = {
            k: v[-1] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()
            if k.lower() not in DROP_PARAMS
        }
        body = _form_or_json(request.get("postData") or {})
        func = query.get("func") or (body.get("func") if isinstance(body, dict) else None)
        if func is None and url.path.startswith("/api/"):
            func = url.path[len("/api/"):]
        page = None
        for header in request.get("headers") or []:
            if (header.get("name") or "").lower() == "referer":
                ref = urllib.parse.parse_qs(urllib.parse.urlsplit(header.get("value") or "").query)
                page = "&".join(f"{k}={ref[k][-1]}" for k in ("mode", "option") if k in ref) or None
        response = entry.get("response") or {}
        calls.append({
            "method": request.get("method"),
            "path": url.path,
            "func": func,
            "query": query,
            "body": body,
            "page": page,
            "status": response.get("status"),
            "response": _json_or_text(_response_text(response.get("content") or {})),
        })
    return calls


def _scrub_text(obj: object, redactor: Redactor) -> object:
    """Replace MACs, client names and SSIDs left inside free text."""
    text = json.dumps(obj)

    placeholders = {str(v).lower() for v in redactor.maps.get("mac", {}).values()}

    def mac(match: re.Match) -> str:
        found = match.group(0)
        if found.lower() in placeholders:  # already replaced (placeholders look like MACs)
            return found
        return str(redactor._placeholder("mac", found))

    text = MAC_IN_TEXT.sub(mac, text)
    for kind in ("client", "ssid", "essid"):
        for original, placeholder in redactor.maps.get(kind, {}).items():
            value = json.loads(original)
            if isinstance(value, str) and len(value) >= 3:
                text = text.replace(json.dumps(value)[1:-1], str(placeholder))
    return json.loads(text)


def anonymise(calls: list[dict]) -> tuple[list[dict], Redactor]:
    redactor = Redactor()
    cleaned = [
        {**call,
         "query": redactor.walk(call["query"]),
         "body": redactor.walk(call["body"]) if isinstance(call["body"], (dict, list)) else call["body"],
         "response": redactor.walk(call["response"]) if isinstance(call["response"], (dict, list)) else call["response"]}
        for call in calls
    ]
    return [_scrub_text(call, redactor) for call in cleaned], redactor


def _summary(call: dict) -> str:
    body = call["body"] if isinstance(call["body"], dict) else {}
    action = body.get("action") or call["query"].get("action") or ""
    stat = call["response"].get("stat") if isinstance(call["response"], dict) else ""
    return f"{call['method']} {call['func'] or call['path']} {action}".strip() + (f" → {stat}" if stat else "")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("har", help="the .har file saved from DevTools")
    ap.add_argument("--name", required=True, help="what was recorded, e.g. sfc-add-location")
    ap.add_argument("--out", default=str(Path(__file__).parent / "fixtures" / "webui"))
    args = ap.parse_args()

    har = json.loads(Path(args.har).read_text(encoding="utf-8"))
    calls, redactor = anonymise(calls_from_har(har))
    if not calls:
        print("No router API calls in this recording.", file=sys.stderr)
        return 1

    name = re.sub(r"[^A-Za-z0-9._-]+", "-", args.name).strip("-") or "recording"
    folder = Path(args.out) / name
    folder.mkdir(parents=True, exist_ok=True)
    lines = [f"# Web admin recording: {name}", "", "| # | Page | Call | HTTP |", "|---|---|---|---|"]
    for n, call in enumerate(calls, 1):
        func = re.sub(r"[^A-Za-z0-9.]+", "-", call["func"] or "call")
        file = folder / f"{n:02d}_{call['method'].lower()}_{func}.json"
        file.write_text(json.dumps(call, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        lines.append(f"| {n} | {call['page'] or ''} | `{_summary(call)}` | {call['status']} |")
    (folder / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Wrote {len(calls)} calls to {folder}")
    print("Replaced:", ", ".join(f"{k} x{v}" for k, v in sorted(redactor.counts.items())) or "nothing")
    print("Skim the files before sharing them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
