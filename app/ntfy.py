"""Lightweight ntfy HTTP client."""

from __future__ import annotations

from typing import Any

import httpx


class NtfyError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def publish(
    server_url: str,
    topic: str,
    message: str,
    *,
    title: str | None = None,
    priority: int | str | None = None,
    tags: str | list[str] | None = None,
    token: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    base = (server_url or "").strip().rstrip("/")
    topic_name = (topic or "").strip().strip("/")
    if not base:
        raise NtfyError("Set the ntfy server URL first.")
    if not topic_name:
        raise NtfyError("Set an ntfy topic first.")
    url = f"{base}/{topic_name}"
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if title:
        headers["Title"] = title
    if priority is not None and str(priority) != "":
        headers["Priority"] = str(priority)
    if tags:
        headers["Tags"] = ",".join(tags) if isinstance(tags, list) else str(tags)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = httpx.post(url, content=message.encode("utf-8"), headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise NtfyError(f"Could not reach the ntfy server: {exc}") from exc
    if response.status_code >= 400:
        detail = (response.text or "").strip() or response.reason_phrase
        raise NtfyError(
            f"ntfy returned HTTP {response.status_code}: {detail}",
            status_code=response.status_code,
        )
    body: Any
    try:
        body = response.json()
    except ValueError:
        body = {"ok": True, "text": response.text}
    return {"ok": True, "status_code": response.status_code, "url": url, "response": body}
