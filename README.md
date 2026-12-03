# PC Monitor Master

Sistem pemantauan dan kawalan makmal komputer sekolah. Ia boleh dikawal dari **phone (app Android / Telegram) atau PC guru**.

## ⬇️ Muat turun
Di PC guru, muat turun **satu fail** sahaja dari halaman
**[Releases → PCMM-Guru-Setup.exe](https://github.com/akmalhakim-96/pcmonitormaster/releases/latest)**.
Ia sudah mengandungi server, setup PC pelajar, app Android dan akses luar sekolah.

Seterusnya ikut **[📖 Buku Manual (PDF)](docs/manual/Manual-PC-Monitor-Master.pdf)** atau [docs/PANDUAN.md](docs/PANDUAN.md).

## Fungsi
- 🖥 **Pantau live**: skrin seperti video (hingga 15 fps) & aplikasi yang dibuka di semua PC pelajar
- 🖱 **Kawal PC dari jauh**: tetikus, papan kekunci, sentuhan dari phone
- ⏻ **Kuasa**: tutup aplikasi, log keluar, restart atau tutup satu / semua PC
- 🌐 **Sekat laman web** (Chrome & Edge) + SafeSearch dipaksa
- 🎮 **Sekat game/program**: ditutup serta-merta
- 🔐 **Kawal pemasangan**: alert Telegram dengan butang **✅ Proceed / ❌ Tolak**
- 🔓 **Full Access**: matikan semua sekatan (semua PC / satu PC), boleh dihidupkan semula
- 🔗 **Hantar link** ke Chrome semua PC (juga melalui *Share* di phone)
- 🔒 **Kunci skrin**, 💬 **mesej**, 📋 **log aktiviti**
- 📱 **App Android**: imbas QR, terus bersambung di sekolah atau di rumah

## Struktur
| Folder | Isi |
|---|---|
| `server/` | Server web (FastAPI) + dashboard + bot Telegram + akses luar (Cloudflare Tunnel) |
| `agent/` | Agent Windows PC pelajar (servis SYSTEM, UI pelajar, tetingkap setup) |
| `android/` | App Android (WebView + imbas QR) |
| `installer/` | Skrip Inno Setup untuk `PCMM-Guru-Setup.exe` & `PCMM-Pelajar-Setup.exe` |
| `.github/workflows/build.yml` | Bina semua pemasang & terbitkan di Releases secara automatik |
| `tools/demo_agents.py` | Simulasi 25 PC untuk mencuba dashboard |

## Pembangunan
```
pip install -r server/requirements.txt pytest websockets psutil pillow
python -m pytest
python -m server                 # http://localhost:8000
python tools/demo_agents.py      # 25 PC simulasi (baca token dari server/config.json)
```
