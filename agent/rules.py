"""Peraturan sekatan yang tidak bergantung pada Windows (mudah diuji)."""
from __future__ import annotations

import fnmatch
import hashlib
import ntpath
import re
from typing import Any, Iterable

INSTALLER_NAME_RE = re.compile(
    r"(setup|install|installer|instal|_inst|-inst|\binst\b|bootstrapper|unpack)", re.I
)
INSTALLER_EXTS = (".exe", ".msi", ".msix", ".appx", ".msixbundle", ".appxbundle")

# Folder sistem: program di sini tidak dianggap "installer pelajar".
SYSTEM_PREFIXES = (
    "c:\\windows\\",
    "c:\\program files\\",
    "c:\\program files (x86)\\",
    "c:\\programdata\\pcmonitormaster\\",
)

# Program biasa yang namanya mengandungi "install"/"setup" tetapi bukan pemasangan baharu.
SAFE_NAMES = {
    "msiexec.exe", "trustedinstaller.exe", "tiworker.exe", "setuphost.exe",
    "installagent.exe", "pcmm_agent.exe", "pcmm_agent_ui.exe",
}


def match_blocked_app(name: str, patterns: Iterable[str]) -> str | None:
    """Pulangkan corak yang sepadan jika nama proses disekat."""
    lname = name.lower()
    for pattern in patterns:
        p = pattern.strip().lower()
        if p and fnmatch.fnmatchcase(lname, p):
            return pattern
    return None


def _under(path: str, folders: Iterable[str]) -> bool:
    lpath = path.lower()
    for folder in folders:
        f = folder.lower().rstrip("\\") + "\\"
        if f != "\\" and lpath.startswith(f):
            return True
    return False


def msi_from_cmdline(cmdline: list[str]) -> str | None:
    """Cari fail .msi daripada arahan msiexec /i <fail>."""
    args = [a.strip('"') for a in cmdline[1:]]
    for i, arg in enumerate(args):
        if arg.lower() in ("/i", "-i", "/package", "-package") and i + 1 < len(args):
            return args[i + 1]
        if arg.lower().endswith(".msi"):
            return arg
    return None


def installer_path(
    name: str,
    exe: str | None,
    cmdline: list[str] | None,
    watch_dirs: Iterable[str],
    removable_drives: Iterable[str] = (),
) -> str | None:
    """Tentukan sama ada proses ini ialah pemasangan atau program dari Downloads/USB.

    Pulangkan laluan fail yang patut dimohon kebenaran cikgu, atau None.
    watch_dirs: folder pengguna seperti Downloads dan Desktop.
    removable_drives: huruf pemacu USB, contoh ["E:\\"].
    """
    lname = name.lower()
    cmdline = cmdline or []
    watch_dirs = list(watch_dirs)

    if lname == "msiexec.exe":
        msi = msi_from_cmdline(cmdline)
        if msi and not msi.lower().startswith(SYSTEM_PREFIXES):
            return msi
        return None

    if not exe or lname in SAFE_NAMES:
        return None
    lexe = exe.lower()
    if lexe.startswith(SYSTEM_PREFIXES):
        return None

    # Program yang dijalankan terus dari USB atau Downloads/Desktop (termasuk game "portable").
    if _under(exe, list(removable_drives)) or _under(exe, watch_dirs):
        return exe

    # Installer yang dijalankan dari tempat lain dalam profil pengguna.
    if INSTALLER_NAME_RE.search(ntpath.basename(lexe)) and "\\users\\" in lexe:
        return exe
    return None


def browser_policies(policy: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Bina nilai registry polisi Chrome & Edge daripada polisi server.

    Pulangkan {kunci_registry: {"lists": {...}, "dwords": {...}, "strings": {...}}}.
    Senarai kosong / nilai None bermaksud padam.
    """
    full = bool(policy.get("full_access"))
    blocked = [] if full else list(policy.get("blocked_sites", []))
    allowed = list(policy.get("allowed_sites", [])) if blocked else []
    safe = bool(policy.get("safe_search")) and not full

    common_lists = {
        "URLBlocklist": blocked,
        "URLAllowlist": allowed,
        "ExtensionInstallBlocklist": [] if full else ["*"],
    }
    common_dwords = {
        "BrowserGuestModeEnabled": None if full else 0,
        "ForceGoogleSafeSearch": 1 if safe else None,
        "ForceYouTubeRestrict": 1 if safe else None,  # 1 = Moderate
    }
    common_strings = {
        # Matikan DNS-over-HTTPS supaya penapisan DNS router (NextDNS) tidak dielak.
        "DnsOverHttpsMode": None if full else "off",
    }
    chrome = {
        "lists": dict(common_lists),
        "dwords": {**common_dwords, "IncognitoModeAvailability": None if full else 1},
        "strings": dict(common_strings),
    }
    edge = {
        "lists": dict(common_lists),
        "dwords": {**common_dwords, "InPrivateModeAvailability": None if full else 1,
                   "ForceBingSafeSearch": 1 if safe else None},
        "strings": dict(common_strings),
    }
    return {
        r"SOFTWARE\Policies\Google\Chrome": chrome,
        r"SOFTWARE\Policies\Microsoft\Edge": edge,
    }


def sha256_file(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


BROWSER_SUFFIXES = (" - google chrome", " - microsoft edge", " - microsoft\u200b edge")


def title_blocked(title: str, labels: list[str]) -> str | None:
    """Kesan tab pelayar yang memaparkan laman disekat melalui tajuk tetingkap.

    Contoh: "Video - YouTube - Google Chrome" -> "youtube". Tajuk dipecah ikut " - " / " | ";
    padanan mesti satu bahagian penuh (supaya "cara sekat youtube - Carian Google" tidak terkena).
    """
    t = title.strip().lower()
    for suf in BROWSER_SUFFIXES:
        if suf in t:
            t = t[: t.rindex(suf)]
            break
    else:
        return None
    # Edge menambah nama profil: "... - Personal" (bahagian lain tidak menjejaskan padanan)
    parts = {x.strip() for chunk in t.split(" - ") for x in chunk.split(" | ")}
    for lab in labels:
        if lab in parts:
            return lab
    return None


BUILTIN_ACCOUNTS = {"administrator", "guest", "defaultaccount", "wdagutilityaccount", "defaultuser0"}


def pick_student(accounts: list[dict[str, Any]], preferred: str = "") -> tuple[str | None, str | None]:
    """Akaun untuk log masuk automatik pada PC ini. Pulangkan (nama, amaran).

    Nama setiap PC boleh berbeza: jika nama pilihan tiada, ambil satu-satunya akaun
    Standard User yang aktif.
    """
    students = [a["name"] for a in accounts
                if not a.get("disabled") and not a.get("admin") and a["name"].lower() not in BUILTIN_ACCOUNTS]
    for name in students:
        if name.lower() == preferred.strip().lower():
            return name, None
    if len(students) == 1:
        return students[0], None
    if not students:
        return None, "Tiada akaun Standard User di PC ini; tukar akaun pelajar kepada Standard User"
    return None, "Lebih daripada satu akaun pelajar (" + ", ".join(students) + "); taip nama di Tetapan"


def accounts_to_hide(accounts: list[dict[str, Any]]) -> list[str]:
    """Akaun Administrator yang patut disorok dari skrin log masuk.

    Hanya jika ada sekurang-kurangnya satu akaun BUKAN admin yang aktif, supaya PC tidak
    terkunci tanpa sebarang akaun yang kelihatan. accounts: [{"name", "admin", "disabled"}].
    """
    usable = [a for a in accounts if not a.get("disabled") and a["name"].lower() not in BUILTIN_ACCOUNTS]
    if not any(not a.get("admin") for a in usable):
        return []
    return [a["name"] for a in usable if a.get("admin")]
