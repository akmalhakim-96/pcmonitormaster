"""Tetingkap setup PC pelajar: cari PC guru, masukkan kod, siap."""
from __future__ import annotations

import socket
import threading
import tkinter as tk
from tkinter import ttk

from . import discover

BG = "#f4f6f8"
ACCENT = "#0f766e"


class SetupWizard:
    def __init__(self) -> None:
        from . import installer
        self.installer = installer
        self.result = 1
        self.root = tk.Tk()
        self.root.title("Setup PC Pelajar - PC Monitor Master")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        style = ttk.Style(self.root)
        style.configure("TLabel", background=BG, font=("Segoe UI", 10))
        style.configure("H.TLabel", background=BG, font=("Segoe UI", 15, "bold"), foreground=ACCENT)
        style.configure("Big.TEntry", font=("Segoe UI", 14))
        style.configure("Go.TButton", font=("Segoe UI", 11, "bold"))

        f = ttk.Frame(self.root, padding=24, style="TFrame")
        style.configure("TFrame", background=BG)
        f.pack(fill="both")
        ttk.Label(f, text="🖥  Setup PC Pelajar", style="H.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="PC ini akan dipantau oleh PC Monitor Master.").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(2, 16))

        self.server = tk.StringVar()
        self.pc_name = tk.StringVar(value=socket.gethostname())
        self.code = tk.StringVar()
        self.status = tk.StringVar(value="🔎 Mencari PC guru…")

        ttk.Label(f, text="PC guru:").grid(row=2, column=0, sticky="w", pady=4)
        self.server_entry = ttk.Entry(f, textvariable=self.server, width=28, font=("Segoe UI", 11))
        self.server_entry.grid(row=2, column=1, sticky="we", pady=4)
        ttk.Label(f, textvariable=self.status, foreground="#5d6b78").grid(row=3, column=1, sticky="w")

        ttk.Label(f, text="Nama PC ini:").grid(row=4, column=0, sticky="w", pady=(12, 4))
        ttk.Entry(f, textvariable=self.pc_name, width=28, font=("Segoe UI", 11)).grid(
            row=4, column=1, sticky="we", pady=(12, 4))
        ttk.Label(f, text="Contoh: PC01, PC02 …", foreground="#5d6b78").grid(row=5, column=1, sticky="w")

        ttk.Label(f, text="Kod pemasangan:").grid(row=6, column=0, sticky="w", pady=(12, 4))
        code_entry = ttk.Entry(f, textvariable=self.code, width=10, font=("Consolas", 18))
        code_entry.grid(row=6, column=1, sticky="w", pady=(12, 4))
        ttk.Label(f, text="6 digit, dari dashboard: Tetapan → Pasang di PC pelajar",
                  foreground="#5d6b78").grid(row=7, column=1, sticky="w")

        self.msg = tk.StringVar()
        self.msg_label = ttk.Label(f, textvariable=self.msg, foreground="#b91c1c", wraplength=380)
        self.msg_label.grid(row=8, column=0, columnspan=2, sticky="w", pady=(14, 0))

        row = ttk.Frame(f)
        row.grid(row=9, column=0, columnspan=2, sticky="e", pady=(16, 0))
        self.existing = installer.existing_config()
        if self.existing:
            ttk.Button(row, text="Kekalkan tetapan lama", command=self.keep_existing).pack(side="left", padx=4)
        ttk.Button(row, text="Batal", command=self.root.destroy).pack(side="left", padx=4)
        self.go = ttk.Button(row, text="Pasang", style="Go.TButton", command=self.submit)
        self.go.pack(side="left", padx=4)
        self.root.bind("<Return>", lambda _e: self.submit())
        code_entry.focus_set()

        if self.existing:
            self.pc_name.set(self.existing.get("pc_name") or self.pc_name.get())
            self.server.set(self.existing.get("server", "").replace("ws://", "").replace("wss://", ""))
            self.status.set("Tetapan lama dijumpai.")
        threading.Thread(target=self._discover, daemon=True).start()

        self.root.update_idletasks()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        self.root.geometry(f"+{(self.root.winfo_screenwidth() - w) // 2}+{(self.root.winfo_screenheight() - h) // 3}")

    def _discover(self) -> None:
        found = discover.discover(timeout=3)
        self.root.after(0, self._discovered, found)

    def _discovered(self, found: list) -> None:
        if found:
            best = found[0]
            if not self.server.get():
                self.server.set(f"{best['host']}:{best['port']}")
            self.status.set(f"✅ Dijumpai: {best['name'] or best['host']}")
        elif not self.server.get():
            self.status.set("Tidak dijumpai. Taip IP PC guru, contoh 192.168.1.10")
            self.server_entry.focus_set()
        else:
            self.status.set("")

    def _busy(self, busy: bool, text: str = "") -> None:
        self.go.configure(state="disabled" if busy else "normal", text="Memasang…" if busy else "Pasang")
        self.msg_label.configure(foreground="#0f766e" if busy else "#b91c1c")
        self.msg.set(text)

    def submit(self) -> None:
        if str(self.go["state"]) == "disabled":
            return
        try:
            server = discover.normalize_server(self.server.get())
        except ValueError as exc:
            self.msg.set(str(exc))
            return
        name, code = self.pc_name.get().strip(), self.code.get().strip()
        if not name:
            self.msg.set("Masukkan nama PC.")
            return
        if not (code.isdigit() and len(code) == 6):
            self.msg.set("Kod pemasangan mesti 6 digit.")
            return
        self._busy(True, "Menghubungi PC guru…")
        threading.Thread(target=self._do_install, args=(server, name, code), daemon=True).start()

    def _do_install(self, server: str, name: str, code: str) -> None:
        try:
            tokens = discover.register(server, code, name)
            self.installer.install(discover.to_ws(server), tokens["agent_token"], tokens["ui_token"],
                                   tokens.get("pc_name", name))
        except Exception as exc:  # noqa: BLE001
            self.root.after(0, self._busy, False, f"❌ {exc}")
            return
        self.root.after(0, self._done, name)

    def keep_existing(self) -> None:
        cfg = self.existing or {}
        self._busy(True, "Memasang semula…")

        def work() -> None:
            try:
                self.installer.install(cfg["server"], cfg["agent_token"], cfg["ui_token"], cfg["pc_name"])
            except Exception as exc:  # noqa: BLE001
                self.root.after(0, self._busy, False, f"❌ {exc}")
                return
            self.root.after(0, self._done, cfg["pc_name"])

        threading.Thread(target=work, daemon=True).start()

    def _done(self, name: str) -> None:
        self.result = 0
        for child in self.root.winfo_children():
            child.destroy()
        f = ttk.Frame(self.root, padding=32)
        f.pack()
        ttk.Label(f, text="✅  Siap!", style="H.TLabel").pack(anchor="w")
        ttk.Label(f, text=f"'{name}' kini dipantau oleh PC Monitor Master.\n"
                          "PC ini akan muncul di dashboard dalam beberapa saat.\n\n"
                          "Ingat: akaun pelajar mesti 'Standard User'.",
                  justify="left").pack(anchor="w", pady=(8, 16))
        ttk.Button(f, text="Tutup", command=self.root.destroy).pack(anchor="e")

    def run(self) -> int:
        self.root.mainloop()
        return self.result


def run_setup() -> int:
    return SetupWizard().run()
