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
