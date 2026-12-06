#!/usr/bin/env python3
"""Local-only runtime seeder reading docs/secret.md.

Populates the local SQLite database (default: data/xhs_radar.db) or a running local
XHS Radar API with the DeepSeek LLM provider and Xiaohongshu credential parsed from
docs/secret.md. NEVER prints raw secrets, API keys, or cookies to stdout/stderr.

Usage:
    uv run --project backend python scripts/seed_from_secret.py
    uv run --project backend python scripts/seed_from_secret.py --api-url http://127.0.0.1:8000 --verify-live
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.curl_parser import ParsedCurlCredential, parse_curl_or_cookie  # noqa: E402


@dataclass(slots=True)
class ParsedSecretConfig:
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    xhs_curl_raw: str | None = None
    xhs_credential: ParsedCurlCredential | None = None


def mask_secret(value: str | None) -> str:
    if not value:
        return "<empty>"
    s = value.strip()
    if len(s) <= 8:
        return "***"
    return f"{s[:4]}****{s[-4:]}"


def parse_secret_markdown(secret_path: Path) -> ParsedSecretConfig:
    """Parse LLM provider config and Xiaohongshu curl block from docs/secret.md."""
    text = secret_path.read_text(encoding="utf-8")
    lines = text.splitlines()

    cfg = ParsedSecretConfig()
    section: str | None = None
    curl_lines: list[str] = []
    in_curl = False

    for raw_line in lines:
        stripped = raw_line.strip()

        # Section headers like "# LLM", "# GitHub", "# 小红书"
        if stripped.startswith("#"):
            if in_curl:
                in_curl = False
            heading = stripped.lstrip("#").strip().lower()
            if "llm" in heading:
                section = "llm"
            elif "小红书" in heading or "xiaohongshu" in heading or "xhs" in heading:
                section = "xhs"
            else:
                section = heading
            continue

        if section == "llm":
            if not stripped:
                continue
            # Match tab-separated or whitespace-aligned PARAM / VALUE rows
            # e.g. "base_url (OpenAI)\thttps://api.deepseek.com"
            parts = re.split(r"\t+|\s{2,}", stripped, maxsplit=1)
            if len(parts) == 2:
                key_raw, val = parts[0].strip().lower(), parts[1].strip()
                if key_raw == "param" and val.lower() == "value":
                    continue
                if "base_url" in key_raw and val.startswith(("http://", "https://")):
                    cfg.llm_base_url = val.rstrip("/")
                elif "api_key" in key_raw and val:
                    cfg.llm_api_key = val
                elif key_raw == "model" and val:
                    cfg.llm_model = val
            elif ":" in stripped and not stripped.startswith(("http://", "https://")):
                k, v = stripped.split(":", 1)
                kl = k.strip().lower()
                vs = v.strip()
                if "base_url" in kl and vs.startswith(("http://", "https://")):
                    cfg.llm_base_url = vs.rstrip("/")
                elif "api_key" in kl and vs:
                    cfg.llm_api_key = vs
                elif kl == "model" and vs:
                    cfg.llm_model = vs
            elif stripped.startswith("sk-") and not cfg.llm_api_key:
                cfg.llm_api_key = stripped

        elif section == "xhs":
            if not in_curl:
                if stripped.startswith("curl ") or stripped.startswith("curl\t"):
                    in_curl = True
                    curl_lines.append(raw_line)
            else:
                if not stripped:
                    in_curl = False
                else:
                    curl_lines.append(raw_line)

    if curl_lines:
        cfg.xhs_curl_raw = "\n".join(curl_lines)
        cfg.xhs_credential = parse_curl_or_cookie(raw_input=cfg.xhs_curl_raw)

    return cfg


async def seed_direct_db(
    cfg: ParsedSecretConfig,
    *,
    db_url: str | None = None,
    provider_name: str = "DeepSeek (secret.md)",
    credential_name: str = "Xiaohongshu Web (secret.md)",
) -> dict[str, Any]:
    """Upsert parsed LLM provider and platform credential directly into SQLite."""
    from sqlalchemy import select

    from app.db import configure_database, init_db, session_scope
    from app.models.entities import LLMProvider, PlatformCredential

    if db_url:
        await configure_database(db_url)

    await init_db()

    summary: dict[str, Any] = {"llm_provider": None, "credential": None}

    async with session_scope() as session:
        if cfg.llm_base_url and cfg.llm_api_key and cfg.llm_model:
            # Deactivate existing providers so this seeded provider becomes active
            existing_all = (await session.execute(select(LLMProvider))).scalars().all()
            target: LLMProvider | None = None
            for item in existing_all:
                if item.name == provider_name:
                    target = item
                else:
                    item.is_active = False

            if target is None:
                target = LLMProvider(
                    name=provider_name,
                    provider_type="openai_compat",
                    base_url=cfg.llm_base_url,
                    api_key=cfg.llm_api_key,
                    model=cfg.llm_model,
                    temperature=0.2,
                    max_tokens=2048,
                    is_active=True,
                )
                session.add(target)
                action = "created"
            else:
                target.provider_type = "openai_compat"
                target.base_url = cfg.llm_base_url
                target.api_key = cfg.llm_api_key
                target.model = cfg.llm_model
                target.is_active = True
                action = "updated"

            await session.flush()
            summary["llm_provider"] = {
                "action": action,
                "id": target.id,
                "name": target.name,
                "base_url": target.base_url,
                "model": target.model,
                "api_key_masked": mask_secret(target.api_key),
            }

        if cfg.xhs_credential and cfg.xhs_credential.cookie_str:
            existing_creds = (
                await session.execute(
                    select(PlatformCredential).where(PlatformCredential.platform == "xiaohongshu")
                )
            ).scalars().all()
            target_cred: PlatformCredential | None = None
            for item in existing_creds:
                if item.name == credential_name:
                    target_cred = item
                else:
                    item.is_active = False

            if target_cred is None:
                target_cred = PlatformCredential(
                    name=credential_name,
                    platform="xiaohongshu",
                    auth_type=cfg.xhs_credential.detected_auth_type,
                    cookie_str=cfg.xhs_credential.cookie_str,
                    headers_json=cfg.xhs_credential.headers,
                    is_active=True,
                    status="unverified",
                )
                session.add(target_cred)
                action = "created"
            else:
                target_cred.auth_type = cfg.xhs_credential.detected_auth_type
                target_cred.cookie_str = cfg.xhs_credential.cookie_str
                target_cred.headers_json = cfg.xhs_credential.headers
                target_cred.is_active = True
                target_cred.status = "unverified"
                target_cred.last_error = None
                action = "updated"

            await session.flush()
            summary["credential"] = {
                "action": action,
                "id": target_cred.id,
                "name": target_cred.name,
                "auth_type": target_cred.auth_type,
                "cookie_preview": mask_secret(target_cred.cookie_str),
                "header_count": len(target_cred.headers_json or {}),
            }

        await session.commit()

    return summary


async def seed_via_api(
    cfg: ParsedSecretConfig,
    *,
    api_url: str,
    verify_live: bool = False,
    provider_name: str = "DeepSeek (secret.md)",
    credential_name: str = "Xiaohongshu Web (secret.md)",
) -> dict[str, Any]:
    """Upsert parsed LLM provider and credential via running XHS Radar REST API."""
    import httpx

    base = api_url.rstrip("/")
    summary: dict[str, Any] = {"llm_provider": None, "credential": None}

    async with httpx.AsyncClient(base_url=base, timeout=60.0) as client:
        if cfg.llm_base_url and cfg.llm_api_key and cfg.llm_model:
            resp = await client.get("/api/v1/providers")
            resp.raise_for_status()
            providers = resp.json()
            existing = next((p for p in providers if p.get("name") == provider_name), None)

            payload = {
                "name": provider_name,
                "provider_type": "openai_compat",
                "base_url": cfg.llm_base_url,
                "api_key": cfg.llm_api_key,
                "model": cfg.llm_model,
                "temperature": 0.2,
                "max_tokens": 2048,
                "is_active": True,
            }
            if existing:
                r = await client.patch(f"/api/v1/providers/{existing['id']}", json=payload)
                r.raise_for_status()
                prov = r.json()
                action = "updated"
            else:
                r = await client.post("/api/v1/providers", json=payload)
                r.raise_for_status()
                prov = r.json()
                action = "created"

            await client.post(f"/api/v1/providers/{prov['id']}/activate")
            llm_info: dict[str, Any] = {
                "action": action,
                "id": prov["id"],
                "name": prov["name"],
                "model": prov["model"],
                "api_key_masked": prov.get("api_key_masked", "***"),
            }
            if verify_live:
                test_resp = await client.post(f"/api/v1/providers/{prov['id']}/test")
                llm_info["live_test"] = test_resp.json()
            summary["llm_provider"] = llm_info

        if cfg.xhs_credential and cfg.xhs_credential.cookie_str and cfg.xhs_curl_raw:
            resp = await client.get("/api/v1/credentials")
            resp.raise_for_status()
            creds = resp.json()
            existing_cred = next((c for c in creds if c.get("name") == credential_name), None)

            cred_payload = {
                "name": credential_name,
                "platform": "xiaohongshu",
                "auth_type": "curl",
                "raw_input": cfg.xhs_curl_raw,
                "is_active": True,
            }
            if existing_cred:
                r = await client.patch(
                    f"/api/v1/credentials/{existing_cred['id']}", json=cred_payload
                )
                r.raise_for_status()
                cred = r.json()
                action = "updated"
            else:
                r = await client.post("/api/v1/credentials", json=cred_payload)
                r.raise_for_status()
                cred = r.json()
                action = "created"

            cred_info: dict[str, Any] = {
                "action": action,
                "id": cred["id"],
                "name": cred["name"],
                "auth_type": cred["auth_type"],
                "cookie_preview": cred.get("cookie_preview", "***"),
                "header_count": len(cred.get("header_keys", [])),
            }
            if verify_live:
                verify_resp = await client.post(f"/api/v1/credentials/{cred['id']}/verify")
                cred_info["live_verify"] = verify_resp.json()
            summary["credential"] = cred_info

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed local XHS Radar DB/API from docs/secret.md without leaking secrets."
    )
    parser.add_argument(
        "--secret-file",
        type=Path,
        default=REPO_ROOT / "docs" / "secret.md",
        help="Path to secret.md (default: <repo_root>/docs/secret.md)",
    )
    parser.add_argument(
        "--db-url",
        default=None,
        help="Override SQLAlchemy database URL when seeding directly.",
    )
    parser.add_argument(
        "--api-url",
        default=None,
        help="Seed against a running XHS Radar server (e.g. http://127.0.0.1:8000) instead of direct DB.",
    )
    parser.add_argument(
        "--verify-live",
        action="store_true",
        help="When --api-url is set, invoke live /test and /verify endpoints after seeding.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse secret.md and print masked summary without writing to DB or API.",
    )
    parser.add_argument(
        "--if-exists",
        action="store_true",
        help="Exit 0 with a notice if secret.md does not exist.",
    )

    args = parser.parse_args()
    if not args.secret_file.is_file():
        msg = f"Secret file not found: {args.secret_file}"
        if args.if_exists:
            print(f"SKIP: {msg}")
            return 0
        print(f"ERROR: {msg}", file=sys.stderr)
        return 1

    cfg = parse_secret_markdown(args.secret_file)

    if args.dry_run:
        print("Parsed secret.md (masked dry-run):")
        print(
            f"  LLM        : base_url={cfg.llm_base_url}, model={cfg.llm_model}, "
            f"api_key={mask_secret(cfg.llm_api_key)}"
        )
        if cfg.xhs_credential:
            print(
                f"  Credential : auth_type={cfg.xhs_credential.detected_auth_type}, "
                f"cookie={mask_secret(cfg.xhs_credential.cookie_str)}, "
                f"headers={sorted(cfg.xhs_credential.headers.keys())}"
            )
        else:
            print("  Credential : <not found>")
        return 0

    if args.api_url:
        result = asyncio.run(
            seed_via_api(cfg, api_url=args.api_url, verify_live=args.verify_live)
        )
    else:
        result = asyncio.run(seed_direct_db(cfg, db_url=args.db_url))

    # Print ONLY masked metadata — never raw api_key or cookie_str
    print("Seeded XHS Radar runtime state (all secrets masked):")
    if result.get("llm_provider"):
        lp = result["llm_provider"]
        print(
            f"  LLM [{lp['action']}]: id={lp['id']} name={lp['name']!r} "
            f"model={lp.get('model')} key={lp.get('api_key_masked')}"
        )
        if "live_test" in lp:
            lt = lp["live_test"]
            print(
                f"    Live LLM test: ok={lt.get('ok')} latency_ms={lt.get('latency_ms')} "
                f"error={lt.get('error')}"
            )
    if result.get("credential"):
        cr = result["credential"]
        print(
            f"  Credential [{cr['action']}]: id={cr['id']} name={cr['name']!r} "
            f"auth_type={cr.get('auth_type')} cookie={cr.get('cookie_preview')} "
            f"headers={cr.get('header_count')}"
        )
        if "live_verify" in cr:
            lv = cr["live_verify"]
            print(
                f"    Live XHS verify: valid={lv.get('valid')} status={lv.get('status')} "
                f"message={lv.get('message')}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
