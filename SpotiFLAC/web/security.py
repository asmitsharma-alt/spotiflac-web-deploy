from __future__ import annotations

import hashlib
import hmac
import secrets

import httpx


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(token: str, expected_hash: str) -> bool:
    return hmac.compare_digest(token_hash(token), expected_hash)


async def verify_turnstile(secret_key: str, token: str, remote_ip: str) -> bool:
    if not secret_key:
        return True
    if not token:
        return False
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": secret_key, "response": token, "remoteip": remote_ip},
        )
    if resp.status_code != 200:
        return False
    data = resp.json()
    return bool(data.get("success"))

