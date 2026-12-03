from agent.keymap import QUALITY, to_absolute, vk_for


def test_vk_for_browser_codes():
    assert vk_for("KeyA") == (0x41, False)
    assert vk_for("Digit7") == (0x37, False)
    assert vk_for("F5") == (0x74, False)
    assert vk_for("ArrowLeft") == (0x25, True)
    assert vk_for("Enter") == (0x0D, False)
    assert vk_for("NumpadEnter") == (0x0D, True)
    assert vk_for("Nope") is None


def test_vk_for_named_shortcuts():
    assert vk_for("win") == (0x5B, True)
    assert vk_for("alt") == (0xA4, False)
    assert vk_for("tab") == (0x09, False)
    assert vk_for("c") == (0x43, False)
    assert vk_for("ESC") == (0x1B, False)


def test_to_absolute_single_screen():
    screen = virtual = (0, 0, 1920, 1080)
    assert to_absolute(0, 0, screen, virtual) == (0, 0)
    assert to_absolute(1, 1, screen, virtual) == (65535, 65535)
    x, y = to_absolute(0.5, 0.5, screen, virtual)
    assert abs(x - 32750) < 40 and abs(y - 32750) < 40


def test_to_absolute_second_monitor_on_left():
    # monitor kedua di kiri: desktop maya bermula di x=-1280
    x, _ = to_absolute(0, 0, (0, 0, 1920, 1080), (-1280, 0, 3200, 1080))
    assert abs(x - 1280 * 65535 / 3199) < 2
    x2, _ = to_absolute(1, 0, (0, 0, 1920, 1080), (-1280, 0, 3200, 1080))
    assert x2 == 65535


def test_quality_presets():
    assert set(QUALITY) == {"low", "med", "high"}
    assert all(fps <= 15 for _w, _q, fps in QUALITY.values())
