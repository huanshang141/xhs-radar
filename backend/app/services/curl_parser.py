"""Parser for curl commands, raw cookie strings, and JSON credential inputs."""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from typing import Any

# Per-request transient headers that xhshow regenerates on every HTTP call.
TRANSIENT_SIGNATURE_HEADERS: frozenset[str] = frozenset(
    {
        "x-s",
        "x-s-common",
        "x-t",
        "x-b3-traceid",
        "x-xray-traceid",
        "xy-direction",
        "x-mns",
        "x-rap-param",
        "content-length",
        "host",
        "cookie",
        "connection",
        "accept-encoding",
    }
)

PRESERVED_HEADERS: frozenset[str] = frozenset(
    {
        "user-agent",
        "accept",
        "accept-language",
        "origin",
        "referer",
        "content-type",
        "sec-ch-ua",
        "sec-ch-ua-mobile",
        "sec-ch-ua-platform",
        "sec-fetch-dest",
        "sec-fetch-mode",
        "sec-fetch-site",
    }
)


@dataclass(slots=True)
class ParsedCurlCredential:
    cookie_str: str
    headers: dict[str, str]
    detected_auth_type: str


def normalize_cookie_string(raw_cookie: str) -> str:
    """Normalize a cookie header string into semicolon-delimited k=v pairs preserving order."""
    parts = [part.strip() for part in raw_cookie.split(";") if part.strip()]
    seen: dict[str, str] = {}
    for part in parts:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip()
        val = v.strip()
        if key:
            seen[key] = val
    return "; ".join(f"{k}={v}" for k, v in seen.items())


def parse_cookie_dict(cookie_str: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for part in cookie_str.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip()
        if key:
            result[key] = v.strip()
    return result


def sanitize_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    """Strip transient signature headers and keep safe browser/client headers."""
    if not headers:
        return {}
    cleaned: dict[str, str] = {}
    for raw_k, raw_v in headers.items():
        if raw_v is None:
            continue
        key_lower = str(raw_k).strip().lower()
        val = str(raw_v).strip()
        if not key_lower or not val:
            continue
        if key_lower.startswith("^") or not re.fullmatch(r"[a-z0-9_-]+", key_lower):
            continue
        if key_lower in TRANSIENT_SIGNATURE_HEADERS:
            continue
        if key_lower in PRESERVED_HEADERS or not key_lower.startswith("x-"):
            cleaned[key_lower] = val
    return cleaned


_ANSI_C_SIMPLE_ESCAPES: dict[str, str] = {
    "a": "\a",
    "b": "\b",
    "e": "\x1b",
    "E": "\x1b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "v": "\v",
    "\\": "\\",
    "'": "'",
    '"': '"',
    "?": "?",
}


def _decode_ansi_c_body(body: str) -> str:
    out: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in _ANSI_C_SIMPLE_ESCAPES:
            out.append(_ANSI_C_SIMPLE_ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            m = re.match(r"x([0-9a-fA-F]{1,2})", body[i + 1 :])
            if m:
                out.append(chr(int(m.group(1), 16)))
                i += 1 + len(m.group(0))
            else:
                out.append("\\x")
                i += 2
        elif nxt == "u":
            m = re.match(r"u([0-9a-fA-F]{1,4})", body[i + 1 :])
            if m:
                out.append(chr(int(m.group(1), 16)))
                i += 1 + len(m.group(0))
            else:
                out.append("\\u")
                i += 2
        elif nxt == "U":
            m = re.match(r"U([0-9a-fA-F]{1,8})", body[i + 1 :])
            if m:
                codepoint = int(m.group(1), 16)
                out.append(chr(codepoint) if codepoint <= 0x10FFFF else m.group(0))
                i += 1 + len(m.group(0))
            else:
                out.append("\\U")
                i += 2
        elif nxt in "01234567":
            m = re.match(r"([0-7]{1,3})", body[i + 1 :])
            assert m is not None
            out.append(chr(int(m.group(1), 8)))
            i += 1 + len(m.group(0))
        else:
            out.append("\\" + nxt)
            i += 2
    return "".join(out)


def _unwrap_ansi_c_quotes(command: str) -> str:
    # Decode ANSI-C $'...' literals and re-quote safely with shlex.quote before shlex.split.
    def _replace(match: re.Match[str]) -> str:
        decoded = _decode_ansi_c_body(match.group(1))
        return shlex.quote(decoded)

    return re.sub(r"\$'((?:\\.|[^'\\])*)'", _replace, command)


def _normalize_cmd_curl(command: str) -> str:
    """Normalize Windows CMD `Copy as cURL (cmd)` caret-escaped syntax into POSIX-like form."""
    if not re.search(r'\^"|(?:\^\r?\n)', command):
        return command
    normalized = re.sub(r"\^\r?\n\s*", " ", command)
    # Convert escaped inner quotes `^\^"` before outer `^"` quotes.
    normalized = normalized.replace('^\\^"', '\\"')
    normalized = normalized.replace('^"', '"')
    # Unescape remaining CMD caret escapes (^%, ^{, ^}, ^(, ^), ^&, etc.).
    return re.sub(r"\^(\S)", r"\1", normalized)


def _extract_from_curl(command: str) -> tuple[str, dict[str, str]]:
    normalized = _normalize_cmd_curl(command)
    normalized = _unwrap_ansi_c_quotes(normalized)
    normalized = normalized.replace("\\\r\n", " ").replace("\\\n", " ")
    try:
        tokens = shlex.split(normalized)
    except ValueError:
        tokens = normalized.split()

    cookie_parts: list[str] = []
    headers: dict[str, str] = {}

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-b", "--cookie") and i + 1 < len(tokens):
            cookie_parts.append(tokens[i + 1])
            i += 2
            continue
        if tok.startswith("--cookie="):
            cookie_parts.append(tok.split("=", 1)[1])
            i += 1
            continue
        if tok in ("-H", "--header") and i + 1 < len(tokens):
            header_line = tokens[i + 1]
            if ":" in header_line:
                hk, hv = header_line.split(":", 1)
                hk_l = hk.strip().lower()
                hv_s = hv.strip()
                if hk_l == "cookie":
                    cookie_parts.append(hv_s)
                else:
                    headers[hk_l] = hv_s
            i += 2
            continue
        if tok.startswith("--header="):
            header_line = tok.split("=", 1)[1]
            if ":" in header_line:
                hk, hv = header_line.split(":", 1)
                hk_l = hk.strip().lower()
                hv_s = hv.strip()
                if hk_l == "cookie":
                    cookie_parts.append(hv_s)
                else:
                    headers[hk_l] = hv_s
            i += 1
            continue
        if tok in ("-A", "--user-agent") and i + 1 < len(tokens):
            headers["user-agent"] = tokens[i + 1]
            i += 2
            continue
        i += 1

    cookie_str = normalize_cookie_string("; ".join(cookie_parts))
    return cookie_str, sanitize_headers(headers)


def parse_curl_or_cookie(
    raw_input: str | None = None,
    cookie_str: str | None = None,
    headers_json: dict[str, Any] | None = None,
) -> ParsedCurlCredential:
    """Parse raw curl command, cookie string, or JSON input into normalized credential fields."""
    merged_headers = sanitize_headers(headers_json)
    final_cookie = normalize_cookie_string(cookie_str or "")
    detected_auth_type = "cookie"

    text_input = (raw_input or "").strip()
    if text_input:
        lower = text_input.lstrip().lower()
        if lower.startswith(("curl ", "curl\t")) or "\ncurl " in lower:
            extracted_cookie, extracted_headers = _extract_from_curl(text_input)
            if extracted_cookie:
                final_cookie = extracted_cookie
            merged_headers = {**extracted_headers, **merged_headers}
            detected_auth_type = "curl"
        elif text_input.startswith("{") and text_input.endswith("}"):
            try:
                payload = json.loads(text_input)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                if "cookie_str" in payload or "cookie" in payload or "cookies" in payload:
                    raw_c = (
                        payload.get("cookie_str")
                        or payload.get("cookie")
                        or payload.get("cookies")
                    )
                    if isinstance(raw_c, str):
                        final_cookie = normalize_cookie_string(raw_c)
                    elif isinstance(raw_c, list):
                        # Playwright storageState cookies list
                        pairs = [
                            f"{c.get('name')}={c.get('value')}"
                            for c in raw_c
                            if isinstance(c, dict) and c.get("name")
                        ]
                        final_cookie = normalize_cookie_string("; ".join(pairs))
                        detected_auth_type = "playwright_storage"
                    elif isinstance(raw_c, dict):
                        final_cookie = normalize_cookie_string(
                            "; ".join(f"{k}={v}" for k, v in raw_c.items())
                        )
                    if isinstance(payload.get("headers"), dict):
                        merged_headers = {
                            **sanitize_headers(payload["headers"]),
                            **merged_headers,
                        }
                else:
                    # Treat flat JSON dict as cookie key/value pairs
                    final_cookie = normalize_cookie_string(
                        "; ".join(f"{k}={v}" for k, v in payload.items() if v is not None)
                    )
        else:
            # Raw cookie string (optionally prefixed with "cookie:")
            cleaned = re.sub(r"^cookie\s*:\s*", "", text_input, flags=re.IGNORECASE)
            final_cookie = normalize_cookie_string(cleaned)

    return ParsedCurlCredential(
        cookie_str=final_cookie,
        headers=merged_headers,
        detected_auth_type=detected_auth_type,
    )
