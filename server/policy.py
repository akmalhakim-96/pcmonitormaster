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


# Pelayar selain Chrome & Edge: polisi sekatan web tidak terpakai padanya, jadi ia ditutup.
OTHER_BROWSERS = [
    "firefox.exe", "opera.exe", "opera_gx*.exe", "brave.exe", "vivaldi.exe", "browser.exe",  # Yandex
    "ucbrowser.exe", "tor.exe", "waterfox.exe", "librewolf.exe", "palemoon.exe", "maxthon.exe",
    "chromium.exe", "thorium.exe", "duckduckgo.exe", "arc.exe", "floorp.exe", "seamonkey.exe",
    "iexplore.exe", "safari.exe", "avastbrowser.exe", "avgbrowser.exe", "ccleanerbrowser.exe",
    "360chrome.exe", "qqbrowser.exe", "sogouexplorer.exe", "epic.exe", "slimjet.exe", "torch.exe",
]


def site_label(pattern: str) -> str | None:
    """'youtube.com' -> 'youtube' (untuk kesan tab yang masih terbuka melalui tajuk tetingkap)."""
    host = pattern.strip().lower().split("://")[-1].split("/")[0].split(":")[0].lstrip(".")
    if not host or "*" in host:
        return None
    parts = [x for x in host.split(".") if x not in ("www", "m")]
    if len(parts) < 2:
        return None
    label = parts[-3] if len(parts) >= 3 and parts[-2] in ("com", "co", "net", "org", "gov", "edu") else parts[-2]
    return label if len(label) >= 3 else None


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
    blocked_sites = [] if full else list(settings.get("blocked_sites", []))
    apps = [] if full else list(settings.get("blocked_apps", []))
    if not full and settings.get("block_other_browsers", True):
        apps += [b for b in OTHER_BROWSERS if b not in apps]
    # Laman yang ada pengecualian (contohnya video YouTube dari cikgu) tidak ditutup melalui tajuk tab
    allowed_labels = {site_label(a) for a in allowed}
    labels = []
    for site in blocked_sites:
        lab = site_label(site)
        if lab and lab not in allowed_labels and lab not in labels:
            labels.append(lab)
    return {
        "type": "policy",
        "full_access": full,
        "blocked_sites": blocked_sites,
        "blocked_labels": labels,
        "allowed_sites": allowed,
        "blocked_apps": apps,
        "enforce_admins": bool(settings.get("block_admins", True)) and not full,
        # Akaun Windows: sorok admin dari skrin log masuk (dipaparkan semula semasa Full Access)
        "hide_admins": bool(settings.get("hide_admin_accounts", True)) and not full,
        "autologon": ({"user": str(settings.get("student_account", "")).strip()[:64],
                       "password": str(settings.get("student_password", ""))[:128]}
                      if str(settings.get("student_account", "")).strip() else None),
        "block_installs": bool(settings.get("block_installs")) and not full,
        "safe_search": bool(settings.get("safe_search")) and not full,
        "screenshot_interval": int(settings.get("screenshot_interval", 5)),
    }
