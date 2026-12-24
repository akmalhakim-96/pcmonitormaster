from agent import rules
from server.policy import build_policy, url_to_filter

WATCH = [r"C:\Users\ali\Downloads", r"C:\Users\ali\Desktop"]


def test_match_blocked_app():
    pats = ["steam.exe", "minecraft*.exe"]
    assert rules.match_blocked_app("Steam.exe", pats) == "steam.exe"
    assert rules.match_blocked_app("MinecraftLauncher.exe", pats) == "minecraft*.exe"
    assert rules.match_blocked_app("chrome.exe", pats) is None
    assert rules.match_blocked_app("x.exe", ["", "  "]) is None


def test_installer_from_downloads():
    exe = r"C:\Users\ali\Downloads\RobloxPlayerInstaller.exe"
    assert rules.installer_path("RobloxPlayerInstaller.exe", exe, None, WATCH) == exe


def test_portable_game_from_usb_and_desktop():
    assert rules.installer_path("game.exe", r"E:\games\game.exe", None, WATCH, ["E:\\"]) == r"E:\games\game.exe"
    exe = r"C:\Users\ali\Desktop\fun\fun.exe"
    assert rules.installer_path("fun.exe", exe, None, WATCH) == exe


def test_installer_name_elsewhere_in_profile():
    exe = r"C:\Users\ali\AppData\Local\Temp\x\setup.exe"
    assert rules.installer_path("setup.exe", exe, None, WATCH) == exe


def test_system_programs_ignored():
    assert rules.installer_path("chrome.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe", None, WATCH) is None
    assert rules.installer_path("setup.exe", r"C:\Windows\System32\setup.exe", None, WATCH) is None
    assert rules.installer_path("notepad.exe", r"C:\Users\ali\AppData\Local\app\notepad.exe", None, WATCH) is None


def test_msiexec():
    cmd = ["msiexec.exe", "/i", r"C:\Users\ali\Downloads\game.msi", "/qn"]
    assert rules.installer_path("msiexec.exe", r"C:\Windows\System32\msiexec.exe", cmd, WATCH) == \
        r"C:\Users\ali\Downloads\game.msi"
    assert rules.installer_path("msiexec.exe", r"C:\Windows\System32\msiexec.exe",
                                ["msiexec.exe", "/V"], WATCH) is None


def test_browser_policies_restricted():
    p = rules.browser_policies({"blocked_sites": ["youtube.com"], "allowed_sites": ["youtube.com/watch?v=1"],
                                "safe_search": True, "full_access": False})
    chrome = p[r"SOFTWARE\Policies\Google\Chrome"]
    assert chrome["lists"]["URLBlocklist"] == ["youtube.com"]
    assert chrome["lists"]["URLAllowlist"] == ["youtube.com/watch?v=1"]
    assert chrome["dwords"]["IncognitoModeAvailability"] == 1
    assert chrome["dwords"]["ForceGoogleSafeSearch"] == 1
    assert chrome["strings"]["DnsOverHttpsMode"] == "off"
    assert p[r"SOFTWARE\Policies\Microsoft\Edge"]["dwords"]["InPrivateModeAvailability"] == 1


def test_browser_policies_full_access_clears_everything():
    p = rules.browser_policies({"blocked_sites": ["youtube.com"], "safe_search": True, "full_access": True})
    for spec in p.values():
        assert all(v == [] for v in spec["lists"].values())
        assert all(v is None for v in spec["dwords"].values())
        assert all(v is None for v in spec["strings"].values())


def test_url_to_filter():
    assert url_to_filter("https://www.youtube.com/watch?v=abc#t=1") == "www.youtube.com/watch?v=abc"
    assert url_to_filter("forms.gle/xyz/") == "forms.gle/xyz"


def test_build_policy_full_access():
    settings = {"blocked_sites": ["a.com"], "blocked_apps": ["g.exe"], "allowed_sites": [],
                "block_installs": True, "safe_search": True, "global_full_access": False,
                "screenshot_interval": 5}
    p = build_policy(settings, False, ["https://a.com/video"])
    assert p["blocked_sites"] == ["a.com"] and "a.com/video" in p["allowed_sites"]
    p = build_policy(settings, True, [])
    assert p["full_access"] and not p["blocked_apps"] and not p["block_installs"]


def test_policy_labels_and_admin_enforcement():
    settings = {"blocked_sites": ["youtube.com", "tiktok.com"], "blocked_apps": [], "allowed_sites": [],
                "block_installs": True, "safe_search": True, "global_full_access": False,
                "screenshot_interval": 5, "block_admins": True, "block_other_browsers": True}
    p = build_policy(settings, False, [])
    assert p["blocked_labels"] == ["youtube", "tiktok"] and p["enforce_admins"] is True
    assert "vivaldi.exe" in p["blocked_apps"]
    # video YouTube dari cikgu: tab YouTube tidak ditutup automatik
    p = build_policy(settings, False, ["https://www.youtube.com/watch?v=abc"])
    assert p["blocked_labels"] == ["tiktok"]
    p = build_policy(settings, True, [])
    assert p["blocked_labels"] == [] and p["enforce_admins"] is False and p["blocked_apps"] == []
    settings["block_other_browsers"] = False
    assert "vivaldi.exe" not in build_policy(settings, False, [])["blocked_apps"]


def test_title_matches_blocked_site():
    from agent.rules import title_blocked
    labels = ["youtube", "tiktok", "facebook"]
    assert title_blocked("(3) Lagu Raya - YouTube - Google Chrome", labels) == "youtube"
    assert title_blocked("TikTok - Make Your Day - Personal - Microsoft​ Edge", labels) == "tiktok"
    assert title_blocked("Facebook - Google Chrome", labels) == "facebook"
    assert title_blocked("cara sekat youtube - Carian Google - Google Chrome", labels) is None
    assert title_blocked("Google Docs - Google Chrome", labels) is None


def test_accounts_to_hide():
    from agent.rules import accounts_to_hide
    accts = [{"name": "Cikgu", "admin": True}, {"name": "Komputer 02", "admin": False},
             {"name": "Administrator", "admin": True, "disabled": True}, {"name": "Guest", "admin": False}]
    assert accounts_to_hide(accts) == ["Cikgu"]
    # semua akaun admin: jangan sorok apa-apa (elak PC tanpa akaun kelihatan)
    assert accounts_to_hide([{"name": "Cikgu", "admin": True}, {"name": "Murid", "admin": True}]) == []
    # akaun pelajar dilumpuhkan: jangan sorok
    assert accounts_to_hide([{"name": "Cikgu", "admin": True}, {"name": "Murid", "admin": False, "disabled": True}]) == []


def test_policy_accounts():
    base = {"blocked_sites": [], "blocked_apps": [], "allowed_sites": [], "block_installs": True,
            "safe_search": True, "global_full_access": False, "screenshot_interval": 5,
            "hide_admin_accounts": True, "auto_login": True, "student_account": " Komputer 02 ", "student_password": ""}
    p = build_policy(base, False, [])
    assert p["hide_admins"] is True and p["autologon"] == {"user": "Komputer 02", "password": ""}
    p = build_policy(base, True, [])  # Full Access: akaun admin dipaparkan semula
    assert p["hide_admins"] is False
    base["student_account"] = ""  # nama kosong: setiap PC cari sendiri
    assert build_policy(base, False, [])["autologon"] == {"user": "", "password": ""}
    base["auto_login"] = False
    assert build_policy(base, False, [])["autologon"] is None


def test_pick_student_per_pc():
    from agent.rules import pick_student
    admin = {"name": "Cikgu", "admin": True}
    pc2 = [admin, {"name": "Komputer 02", "admin": False}, {"name": "Guest", "admin": False}]
    assert pick_student(pc2) == ("Komputer 02", None)
    assert pick_student(pc2, "Komputer 07") == ("Komputer 02", None)  # nama tiada: cari sendiri
    two = pc2 + [{"name": "Murid", "admin": False}]
    assert pick_student(two, "murid") == ("Murid", None)
    assert pick_student(two)[0] is None and "Lebih daripada satu" in pick_student(two)[1]
    assert pick_student([admin])[0] is None
