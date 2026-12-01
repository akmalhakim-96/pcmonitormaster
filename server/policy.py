"""Bina polisi (senarai sekatan) yang dihantar kepada setiap PC pelajar."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

_HOST_RE = re.compile(r"^[\w.-]+(:\d{1,5})?$")


def normalize_url(url: str) -> str:
    """Pastikan URL ada skema supaya boleh dibuka dalam Chrome."""
    url = url.strip()
    if not url:
        raise ValueError("URL kosong")
    if "://" not in url:
        # Tolak skema lain seperti javascript: atau file: (tetapi benarkan host:port)
        if re.match(r"^[a-zA-Z][\w+.-]*:(?!\d)", url):
            raise ValueError("Hanya link http/https dibenarkan")
        url = "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname \
            or not _HOST_RE.match(parts.netloc):
        raise ValueError("URL tidak sah")
    return url


def url_to_filter(url: str) -> str:
    """Tukar URL kepada corak polisi Chrome yang membenarkan halaman itu sahaja.

    Contoh: https://www.youtube.com/watch?v=abc#t=10 -> www.youtube.com/watch?v=abc
    Corak yang lebih spesifik dalam URLAllowlist mengatasi URLBlocklist,
    jadi video ini boleh dibuka walaupun youtube.com disekat.
    """
    parts = urlsplit(normalize_url(url))
    pattern = parts.netloc + (parts.path or "")
    if parts.query:
        pattern += "?" + parts.query
    return pattern.rstrip("/") if not parts.query else pattern


def build_policy(
    settings: dict[str, Any],
    pc_full_access: bool,
    shared_links: list[str],
) -> dict[str, Any]:
    full = bool(settings.get("global_full_access")) or pc_full_access
    allowed = list(settings.get("allowed_sites", []))
    for link in shared_links:
        try:
            pattern = url_to_filter(link)
        except ValueError:
            continue
        if pattern not in allowed:
            allowed.append(pattern)
    return {
        "type": "policy",
        "full_access": full,
        "blocked_sites": [] if full else list(settings.get("blocked_sites", [])),
        "allowed_sites": allowed,
        "blocked_apps": [] if full else list(settings.get("blocked_apps", [])),
        "block_installs": bool(settings.get("block_installs")) and not full,
        "safe_search": bool(settings.get("safe_search")) and not full,
        "screenshot_interval": int(settings.get("screenshot_interval", 5)),
    }
