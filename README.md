# PC Monitor Master

Sistem pemantauan dan kawalan makmal komputer sekolah. Ia boleh dikawal dari **phone atau PC guru** melalui web app.

## Fungsi
- 🖥 **Pantau live**: lihat skrin dan aplikasi yang dibuka di semua PC pelajar
- 🌐 **Sekat laman web**: YouTube, TikTok, laman game dan lain-lain (Chrome & Edge). SafeSearch dipaksa
- 🎮 **Sekat game/program**: Steam, Roblox, Minecraft dan lain-lain ditutup serta-merta
- 🔐 **Kawal pemasangan**: installer disekat. Cikgu menerima alert Telegram dengan butang **✅ Proceed / ❌ Tolak**
- 🔓 **Full Access**: satu suis untuk matikan semua sekatan (semua PC atau satu PC), boleh dihidupkan semula
- 🔗 **Hantar link**: paste link di phone/PC guru dan ia terus terbuka di Chrome semua PC
- 🔒 **Kunci skrin** dan 💬 **hantar mesej** kepada pelajar
- 📋 **Log aktiviti** dan alert Telegram

## Struktur
| Folder | Isi |
|---|---|
| `server/` | Server web (FastAPI) + dashboard (PWA) + bot Telegram. Berjalan di PC guru |
| `agent/` | Agent Windows untuk PC pelajar (servis SYSTEM + UI pelajar) |
| `scripts/` | Bina & pasang agent (`build_agent.bat`, `INSTALL.bat`, `install_agent.ps1`) |
| `tools/demo_agents.py` | Simulasi 25 PC untuk mencuba dashboard |
| `docs/PANDUAN.md` | **Panduan pemasangan langkah demi langkah** |

## Mula cepat
Lihat **[docs/PANDUAN.md](docs/PANDUAN.md)**.

Cuba dashboard tanpa makmal sebenar:
```
pip install -r server/requirements.txt websockets pillow
python -m server            # cipta server/config.json & papar password
python tools/demo_agents.py # terminal lain: 25 PC simulasi
```
Kemudian buka <http://localhost:8000>.

## Ujian
```
pip install pytest
python -m pytest
```
