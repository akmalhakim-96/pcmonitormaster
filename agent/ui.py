"""Agent UI: berjalan sebagai pelajar (dilancarkan oleh agent servis).

Tugas:
- hantar tetingkap/aplikasi yang sedang dibuka
- hantar gambar skrin live bila cikgu sedang memantau
- buka link yang dihantar cikgu dalam Google Chrome
- kunci skrin, papar mesej cikgu
- dialog permohonan install
"""
from __future__ import annotations

import asyncio
import base64
import getpass
import io
import logging
import ntpath
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog
from typing import Any

import psutil

from . import rules
from .keymap import QUALITY
from .link import Link

log = logging.getLogger("pcmm.ui")

CHROME_PATHS = [
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
]
EDGE_PATH = r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"

BG = "#0f172a"
FG = "#f8fafc"
ACCENT = "#14b8a6"


class UiAgent:
    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.pc = cfg["pc_name"]
        self.user = getpass.getuser()
        self.link = Link(cfg["server"], cfg["ui_token"], self.pc, "ui", self.on_message, self.on_connect)
        self.ui_queue: queue.Queue = queue.Queue()
        self.live_mode = "off"
        self.live_interval = 5
        self.live_quality = "med"
        self.live_wake = None  # asyncio.Event (dicipta dalam loop)
        self.next_frame = None  # asyncio.Event: server sedia terima bingkai seterusnya
        # Satu thread untuk tangkap skrin (mss) dan satu untuk input (ikut urutan)
        self.capture_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture")
        self.input_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="input")
        self.controlled = False
        self.policy: dict[str, Any] = {}
        self.last_tab_close = 0.0
        self.control_win: tk.Toplevel | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.root: tk.Tk | None = None
        self.lock_win: tk.Toplevel | None = None

    # ================= bahagian asyncio (thread latar) =================
    async def on_connect(self) -> None:
        await self.link.send({"type": "hello", "user": self.user})
        await self.send_status()

    async def on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "policy":
            self.policy = msg
        elif kind == "live":
            self.live_mode = msg.get("mode", "off")
            self.live_interval = max(1, int(msg.get("interval", 5) or 5))
            self.live_quality = msg.get("quality", "med") if msg.get("quality") in QUALITY else "med"
            self.next_frame.set()
            self.live_wake.set()
        elif kind == "next":
            self.next_frame.set()
        elif kind == "input":
            if self.controlled:
                self.input_exec.submit(_safe_input, msg)
        elif kind == "control":
            self.controlled = bool(msg.get("on"))
            if not self.controlled:
                self.input_exec.submit(_release_input)
            self.ui_queue.put(msg)
        elif kind == "open_url":
            await asyncio.to_thread(open_in_chrome, str(msg.get("url", "")))
        elif kind in ("lock", "message", "pick_installer"):
            self.ui_queue.put(msg)

    async def send_status(self) -> None:
        title, proc = await asyncio.to_thread(foreground_window)
        await self.close_blocked_tab(title, proc)
        apps = await asyncio.to_thread(visible_apps)
        await self.link.send({
            "type": "status", "user": self.user, "active_window": title,
            "active_process": proc, "apps": apps,
        })

    async def close_blocked_tab(self, title: str, proc: str) -> None:
        """Tab yang dibuka sebelum sekatan dikenakan: tutup (Ctrl+W) jika ia laman yang disekat."""
        labels = self.policy.get("blocked_labels") or []
        if not labels or self.controlled or proc.lower() not in ("chrome.exe", "msedge.exe"):
            return
        label = rules.title_blocked(title, labels)
        if not label or time.monotonic() - self.last_tab_close < 2:
            return
        self.last_tab_close = time.monotonic()
        self.input_exec.submit(_safe_input, {"t": "keys", "seq": ["ctrl", "w"]})
        await self.link.send({"type": "blocked_site", "name": label, "title": title[:200]})

    async def status_loop(self) -> None:
        while True:
            await asyncio.sleep(2)
            try:
                await self.send_status()
            except Exception:  # noqa: BLE001
                log.exception("Ralat status")

    async def screenshot_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            if self.live_mode == "off" or not self.link.connected.is_set():
                self.live_wake.clear()
                try:
                    await asyncio.wait_for(self.live_wake.wait(), timeout=10)
                except asyncio.TimeoutError:
                    pass
                continue
            started = time.monotonic()
            try:
                if self.live_mode == "stream":
                    await self._stream_frame(loop)
                    continue
                data = await loop.run_in_executor(self.capture_exec, capture_screen, 400, 45)
                await self.link.send({"type": "screenshot", "data": data, "hi": False})
            except Exception:  # noqa: BLE001
                log.exception("Gagal ambil gambar skrin")
                await asyncio.sleep(1)
            wait = self.live_interval - (time.monotonic() - started)
            self.live_wake.clear()
            try:
                await asyncio.wait_for(self.live_wake.wait(), timeout=max(0.2, wait))
            except asyncio.TimeoutError:
                pass

    async def _stream_frame(self, loop: asyncio.AbstractEventLoop) -> None:
        """Strim live: hantar satu bingkai, tunggu server minta seterusnya (kawalan aliran)."""
        width, quality, fps = QUALITY[self.live_quality]
        started = time.monotonic()
        jpeg = await loop.run_in_executor(self.capture_exec, grab_jpeg, width, quality)
        self.next_frame.clear()
        if not await self.link.send_bytes(b"\x01" + jpeg):
            await asyncio.sleep(1)
            return
        try:  # tunggu dashboard terima bingkai ini (rangkaian perlahan = kurang bingkai)
            await asyncio.wait_for(self.next_frame.wait(), timeout=3)
        except asyncio.TimeoutError:
            pass
        rest = 1 / fps - (time.monotonic() - started)
        if rest > 0:
            await asyncio.sleep(rest)

    async def _main(self) -> None:
        self.live_wake = asyncio.Event()
        self.next_frame = asyncio.Event()
        await asyncio.gather(self.link.run(), self.status_loop(), self.screenshot_loop())

    def send_threadsafe(self, msg: dict[str, Any]) -> None:
        if self.loop:
            asyncio.run_coroutine_threadsafe(self.link.send(msg), self.loop)

    # ================= bahagian Tkinter (thread utama) =================
    def run(self) -> None:
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_until_complete, args=(self._main(),), daemon=True).start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.after(200, self._pump)
        self.root.mainloop()

    def _pump(self) -> None:
        try:
            while True:
                msg = self.ui_queue.get_nowait()
                kind = msg["type"]
                if kind == "lock":
                    self.set_lock(bool(msg.get("on")), msg.get("message", ""))
                elif kind == "message":
                    self.show_message(str(msg.get("text", "")))
                elif kind == "pick_installer":
                    self.pick_installer()
                elif kind == "control":
                    self.show_control_banner(bool(msg.get("on")))
        except queue.Empty:
            pass
        if self.control_win is not None:
            self.control_win.lift()
        if self.lock_win is not None:
            self.lock_win.lift()
            self.lock_win.attributes("-topmost", True)
            self.lock_win.focus_force()
        self.root.after(300, self._pump)

    # ---------- kunci skrin ----------
    def set_lock(self, on: bool, message: str) -> None:
        if not on:
            if self.lock_win is not None:
                self.lock_win.destroy()
                self.lock_win = None
            return
        if self.lock_win is None:
            w = tk.Toplevel(self.root)
            w.configure(bg=BG)
            w.overrideredirect(True)
            w.geometry(f"{w.winfo_screenwidth()}x{w.winfo_screenheight()}+0+0")
            w.attributes("-topmost", True)
            w.protocol("WM_DELETE_WINDOW", lambda: None)
            for seq in ("<Key>", "<Alt-F4>", "<Escape>"):
                w.bind(seq, lambda _e: "break")
            tk.Label(w, text="🔒", font=("Segoe UI Emoji", 80), bg=BG, fg=FG).pack(pady=(160, 10))
            w.msg_label = tk.Label(w, font=("Segoe UI", 36, "bold"), bg=BG, fg=FG, wraplength=1200)
            w.msg_label.pack(pady=10)
            tk.Label(w, text="Skrin dikunci oleh cikgu", font=("Segoe UI", 16), bg=BG, fg="#94a3b8").pack()
            self.lock_win = w
        self.lock_win.msg_label.config(text=message or "Sila pandang ke hadapan")

    # ---------- label "sedang dikawal" ----------
    def show_control_banner(self, on: bool) -> None:
        if not on:
            if self.control_win is not None:
                self.control_win.destroy()
                self.control_win = None
            return
        if self.control_win is not None:
            return
        w = tk.Toplevel(self.root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        try:
            w.attributes("-alpha", 0.9)
        except tk.TclError:
            pass
        tk.Label(w, text="🖱  Komputer ini sedang dikawal oleh cikgu", font=("Segoe UI", 11, "bold"),
                 bg="#b45309", fg="white", padx=16, pady=6).pack()
        w.update_idletasks()
        w.geometry(f"+{(w.winfo_screenwidth() - w.winfo_width()) // 2}+0")
        self.control_win = w

    # ---------- mesej ----------
    def show_message(self, text: str) -> None:
        w = tk.Toplevel(self.root)
        w.title("Mesej daripada Cikgu")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        w.resizable(False, False)
        tk.Label(w, text="💬 Mesej daripada Cikgu", font=("Segoe UI", 14, "bold"),
                 bg=BG, fg=ACCENT).pack(padx=30, pady=(20, 8))
        tk.Label(w, text=text, font=("Segoe UI", 13), bg=BG, fg=FG, wraplength=480,
                 justify="left").pack(padx=30, pady=8)
        tk.Button(w, text="OK", width=12, command=w.destroy, bg=ACCENT, fg="white",
                  relief="flat", font=("Segoe UI", 11, "bold")).pack(pady=(8, 20))
        _center(w)
        w.focus_force()

    # ---------- permohonan install ----------
    def pick_installer(self) -> None:
        candidates = recent_installers()
        w = tk.Toplevel(self.root)
        w.title("Perlukan kebenaran cikgu")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        tk.Label(w, text="🔐 Pemasangan perlukan kebenaran cikgu", font=("Segoe UI", 14, "bold"),
                 bg=BG, fg=ACCENT).pack(padx=24, pady=(18, 6))
        tk.Label(w, text="Pilih fail yang anda mahu pasang. Permohonan akan dihantar\n"
                         "ke phone cikgu. Jika diluluskan, pemasangan bermula sendiri.",
                 font=("Segoe UI", 11), bg=BG, fg=FG, justify="left").pack(padx=24)
        lb = tk.Listbox(w, width=70, height=min(8, max(3, len(candidates))), font=("Segoe UI", 10))
        for path in candidates:
            lb.insert("end", path)
        if candidates:
            lb.selection_set(0)
        lb.pack(padx=24, pady=10)

        def browse() -> None:
            path = filedialog.askopenfilename(
                parent=w, title="Pilih installer",
                filetypes=[("Installer", "*.exe *.msi"), ("Semua fail", "*.*")],
            )
            if path:
                path = os.path.normpath(path)
                lb.insert(0, path)
                lb.selection_clear(0, "end")
                lb.selection_set(0)

        def submit() -> None:
            sel = lb.curselection()
            if not sel:
                return
            path = lb.get(sel[0])
            w.destroy()
            threading.Thread(target=self._submit_install, args=(path,), daemon=True).start()

        row = tk.Frame(w, bg=BG)
        row.pack(pady=(0, 18))
        tk.Button(row, text="Pilih fail lain…", command=browse).pack(side="left", padx=4)
        tk.Button(row, text="Batal", command=w.destroy).pack(side="left", padx=4)
        tk.Button(row, text="Hantar permohonan", command=submit, bg=ACCENT, fg="white",
                  relief="flat", font=("Segoe UI", 10, "bold")).pack(side="left", padx=4)
        _center(w)
        w.focus_force()

    def _submit_install(self, path: str) -> None:
        msg: dict[str, Any] = {"type": "install_request", "id": uuid.uuid4().hex,
                               "path": path, "name": ntpath.basename(path), "user": self.user}
        try:
            msg["size"] = os.path.getsize(path)
            msg["sha256"] = rules.sha256_file(path)
        except OSError:
            pass
        self.send_threadsafe(msg)


# ================= fungsi bantuan =================
def _center(w: tk.Toplevel) -> None:
    w.update_idletasks()
    x = (w.winfo_screenwidth() - w.winfo_width()) // 2
    y = (w.winfo_screenheight() - w.winfo_height()) // 3
    w.geometry(f"+{x}+{y}")


def foreground_window() -> tuple[str, str]:
    import win32gui
    import win32process
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return "", ""
    title = win32gui.GetWindowText(hwnd)
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        name = psutil.Process(pid).name()
    except Exception:  # noqa: BLE001
        name = ""
    return title, name


def visible_apps() -> list[str]:
    import win32gui
    import win32process
    names: dict[str, None] = {}

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd) \
                and not win32gui.GetWindow(hwnd, 4):  # GW_OWNER
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                name = psutil.Process(pid).name()
                if name.lower() not in ("explorer.exe", "textinputhost.exe",
                                        "applicationframehost.exe", "pcmm_agent.exe"):
                    names[name] = None
            except Exception:  # noqa: BLE001
                pass
        return True

    win32gui.EnumWindows(cb, None)
    return list(names)[:30]


_grabber = threading.local()


def _grab_image():
    """Tangkap skrin utama (dengan kursor). Mesti dipanggil dari thread capture yang sama."""
    import mss
    from PIL import Image, ImageDraw
    sct = getattr(_grabber, "sct", None)
    if sct is None:
        sct = _grabber.sct = mss.mss()
    mon = sct.monitors[1]
    raw = sct.grab(mon)
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    try:  # lukis kursor tetikus (mss tidak merakamnya)
        import win32gui
        _flags, _h, (cx, cy) = win32gui.GetCursorInfo()
        x, y = cx - mon["left"], cy - mon["top"]
        if 0 <= x < img.width and 0 <= y < img.height:
            s = max(1, img.width // 1280)
            arrow = [(x, y), (x, y + 17 * s), (x + 4 * s, y + 13 * s), (x + 7 * s, y + 20 * s),
                     (x + 10 * s, y + 19 * s), (x + 7 * s, y + 12 * s), (x + 12 * s, y + 12 * s)]
            ImageDraw.Draw(img).polygon(arrow, fill="white", outline="black")
    except Exception:  # noqa: BLE001
        pass
    return img


def _encode(img, width: int, quality: int) -> bytes:
    from PIL import Image
    if img.width > width:
        img = img.resize((width, int(img.height * width / img.width)), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def grab_jpeg(width: int, quality: int) -> bytes:
    return _encode(_grab_image(), width, quality)


def capture_screen(width: int, quality: int) -> str:
    return base64.b64encode(grab_jpeg(width, quality)).decode("ascii")


def _safe_input(ev: dict) -> None:
    try:
        from . import remote_input
        remote_input.handle(ev)
    except Exception:  # noqa: BLE001
        log.exception("Gagal laksana input kawalan jauh")


def _release_input() -> None:
    try:
        from . import remote_input
        remote_input.release_all()
    except Exception:  # noqa: BLE001
        pass


def open_in_chrome(url: str) -> None:
    if not url.startswith(("http://", "https://")):
        return
    for p in CHROME_PATHS + [EDGE_PATH]:
        exe = os.path.expandvars(p)
        if os.path.isfile(exe):
            subprocess.Popen([exe, url], close_fds=True)
            return
    os.startfile(url)  # type: ignore[attr-defined]


def recent_installers(days: int = 3) -> list[str]:
    home = Path.home()
    folders = [home / "Downloads", home / "Desktop", home / "OneDrive" / "Desktop"]
    cutoff = time.time() - days * 86400
    found: list[tuple[float, str]] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for f in folder.iterdir():
            try:
                if f.suffix.lower() in rules.INSTALLER_EXTS and f.is_file():
                    mtime = max(f.stat().st_mtime, f.stat().st_ctime)
                    if mtime >= cutoff:
                        found.append((mtime, str(f)))
            except OSError:
                continue
    found.sort(reverse=True)
    return [p for _, p in found[:10]]
