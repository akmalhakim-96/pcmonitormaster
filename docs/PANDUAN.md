# Panduan Pemasangan PC Monitor Master

Panduan ini untuk makmal dengan **25 PC pelajar (Windows 11)** dan **1 PC guru**.
Ikut langkah mengikut susunan. Anggaran masa: 2 hingga 3 jam untuk keseluruhan makmal.

---

## Bahagian A: Sediakan PC guru (sekali sahaja)

### A1. Pasang Python
1. Muat turun Python 3.12 dari <https://www.python.org/downloads/windows/>.
2. Semasa memasang, **tandakan "Add python.exe to PATH"**.

### A2. Muat turun PC Monitor Master
Salin folder projek ini ke PC guru, contohnya `C:\PCMonitorMaster`.

### A3. Mulakan server
1. Klik dua kali `start_server.bat`. Kali pertama mengambil masa beberapa minit kerana perlu memasang komponen.
2. Skrin akan memaparkan **password dashboard**. Salin dan simpan password ini.
   Password juga ada dalam `server\config.json` dan boleh ditukar di situ.
3. Buka `http://localhost:8000` dalam Chrome di PC guru dan log masuk.
4. Jika Windows Firewall bertanya, pilih **Allow** untuk *Private networks*.

> Supaya server hidup secara automatik: buka **Task Scheduler** dan pilih *Create Basic Task*.
> Pilih trigger **When I log on**, action **Start a program**, kemudian pilih `start_server.bat`.

### A4. Telegram (alert ke phone dengan butang Proceed/Tolak)
1. Di phone, buka Telegram dan cari **@BotFather**. Hantar `/newbot` dan ikut arahan.
   Anda akan menerima **token**, contohnya `7123456789:AAH...`.
2. Buka `server\config.json` dengan Notepad dan masukkan token itu:
   ```json
   "telegram_bot_token": "7123456789:AAH...",
   ```
3. Tutup dan buka semula `start_server.bat`.
4. Di Telegram, buka bot anda dan hantar `/start`. Bot akan membalas **Chat ID** anda.
5. Masukkan Chat ID itu dalam `config.json` (`"telegram_chat_id": "123456789"`) dan mulakan semula server.
6. Bot akan menghantar mesej "PC Monitor Master telah dihidupkan". Telegram sudah siap.

**Arahan Telegram:**

| Arahan | Fungsi |
|---|---|
| `/status` | Berapa PC online, Full Access hidup/mati, permohonan menunggu |
| `/pc` | Senarai PC dan apa yang sedang dibuka |
| `/full_on` atau `/full_on PC05` | Matikan semua sekatan (semua PC atau satu PC) |
| `/full_off` | Hidupkan semula sekatan |
| `/link https://...` | Buka link di semua PC |
| `/lock` / `/unlock` | Kunci / buka skrin semua PC |
| `/pending` | Papar semula permohonan install yang belum dijawab |

---

## Bahagian B: Bina agent untuk PC pelajar (sekali sahaja, di PC guru)

1. Pastikan server sudah dijalankan sekurang-kurangnya sekali (Bahagian A3).
2. Klik dua kali `scripts\build_agent.bat`. Proses ini mengambil masa 3 hingga 5 minit.
3. Apabila ditanya **IP PC guru**, tekan Enter. Jika IP yang dipaparkan salah, taip IP yang betul.
4. Folder `PCMM-Agent` akan dicipta. Salin folder itu ke **pendrive**.

> **Penting:** PC guru perlu IP yang tetap. Jika tidak, agent tidak dapat mencari server selepas IP bertukar.
> Di setting router, cari **DHCP Reservation / Address Reservation** dan tetapkan IP untuk PC guru.

---

## Bahagian C: Sediakan setiap PC pelajar (25 kali)

### C1. Akaun pelajar MESTI "Standard User"
Ini langkah paling penting. Tanpanya, pelajar boleh install apa sahaja.

1. **Settings → Accounts → Other users**.
2. Pastikan ada satu akaun **Administrator** dengan password yang hanya cikgu tahu.
3. Untuk akaun pelajar, tekan **Change account type** dan pilih **Standard User**.

### C2. Pasang agent
1. Log masuk dengan akaun **Administrator**.
2. Masukkan pendrive dan buka folder `PCMM-Agent`.
3. Klik dua kali **INSTALL.bat** dan pilih **Yes**.
4. Taip nama PC (contoh `PC01`) dan tekan Enter.
5. Mesej "Siap!" akan dipaparkan. Dalam beberapa saat, PC itu muncul di dashboard.

### C3. Uji
Log masuk sebagai pelajar dan cuba langkah berikut:
- Buka `youtube.com` dalam Chrome. Ia sepatutnya disekat.
- Jalankan sebarang `setup.exe` dari Downloads. Ia akan ditutup dan Telegram cikgu menerima **Proceed / Tolak**.
- Tekan **Proceed** di Telegram. Pemasangan akan bermula di PC pelajar.

### C4. (Disyorkan) Reboot Restore Rx
Perisian percuma ini mengembalikan PC ke keadaan asal setiap kali restart.
- Pasang **selepas** agent dipasang dan diuji.
- Program yang cikgu luluskan akan hilang selepas restart. Untuk pemasangan kekal, matikan Reboot Restore dahulu.

---

## Bahagian D: Sekatan di router (lapisan tambahan, disyorkan)

Agent menyekat laman web dalam Chrome dan Edge. Untuk sekatan seluruh WiFi, termasuk phone pelajar, gunakan **NextDNS**:

1. Daftar percuma di <https://nextdns.io>.
2. Di tab **Parental Control**, sekat kategori seperti *Games, Social Networks, Gambling, Porn* dan aplikasi seperti *YouTube, TikTok, Roblox*.
3. Di tab **Setup**, salin dua alamat **IPv4 DNS**.
4. Log masuk ke router dan cari **DNS** (biasanya di *WAN* atau *DHCP settings*). Gantikan DNS dengan alamat NextDNS.
5. Muat turun app **NextDNS** di phone untuk ubah sekatan dari mana-mana.

> Agent sudah mematikan "Secure DNS" dalam Chrome dan Edge, jadi pelajar tidak boleh mengelak sekatan router melalui setting pelayar.

---

## Bahagian E: Akses dashboard dari phone

### Dalam WiFi sekolah
Buka `http://<IP-PC-guru>:8000` dalam Chrome phone, contohnya `http://192.168.1.10:8000`.

### Dari luar sekolah (Cloudflare Tunnel, percuma)
1. Muat turun `cloudflared-windows-amd64.exe` dari
   <https://github.com/cloudflare/cloudflared/releases/latest> dan namakan semula kepada `cloudflared.exe`.
2. Buka Command Prompt dalam folder itu dan jalankan:
   ```
   cloudflared.exe tunnel --url http://localhost:8000
   ```
3. Skrin akan memaparkan alamat seperti `https://abc-def-ghi.trycloudflare.com`. Buka alamat ini di phone.
4. Alamat ini **bertukar setiap kali** cloudflared dimulakan semula. Untuk alamat tetap, daftar domain dan
   gunakan *Named Tunnel* (lihat <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/>).

Alternatif lebih mudah: pasang **Tailscale** (percuma) di PC guru dan phone, kemudian buka `http://<IP-Tailscale-PC-guru>:8000`.

### Pasang sebagai app di phone
Di Chrome phone, tekan **⋮** dan pilih **Add to Home screen / Install app**. Dashboard akan dibuka seperti app biasa.
Selepas dipasang, cikgu boleh **Share** link dari WhatsApp atau Chrome terus ke "PC Monitor" untuk dihantar ke semua PC.

> Dashboard boleh diakses dari internet, jadi tukar password dalam `config.json` kepada yang kuat (sekurang-kurangnya 12 aksara).
> Selepas 5 cubaan password salah, akses disekat 10 minit dan alert dihantar ke Telegram.

---

## Cara guna harian

| Mahu buat | Di dashboard |
|---|---|
| Lihat skrin semua pelajar | Tab **Makmal**. Tekan satu PC untuk skrin besar (live setiap 1 saat) |
| Hantar link ke semua PC | Tab **Link**: paste link, tekan **Hantar**. Atau butang **🔗 Hantar Link** |
| Hantar link ke beberapa PC | **☑️ Pilih PC**, tekan PC yang dikehendaki, kemudian **🔗 Hantar Link** |
| Kunci skrin (pelajar perlu fokus) | **🔒 Kunci Skrin** |
| Matikan semua sekatan | Suis **Full Access** di atas (semua PC), atau di dalam butiran satu PC |
| Luluskan install | Tab **Install** atau terus di Telegram (**✅ Proceed / ❌ Tolak**) |
| Tambah laman/game disekat | Tab **Tetapan**, kemudian **Simpan** (berkuat kuasa serta-merta) |
| Semak sejarah | Tab **Aktiviti** (pilih "Alert sahaja" untuk perkara penting) |

**Link YouTube untuk pelajaran:** walaupun YouTube disekat, link yang dihantar oleh cikgu dibenarkan
**untuk hari itu sahaja**. Pelajar boleh tonton video tersebut tetapi tidak boleh melayari YouTube sesuka hati.

---

## Cara ia berfungsi (ringkas)

```
 Phone / PC guru  ──►  Server (PC guru :8000)  ◄──  Agent di setiap PC pelajar
   (dashboard)          + bot Telegram               ├─ servis SYSTEM: sekatan, installer
                                                     └─ UI pelajar: skrin, link, kunci, mesej
```

- **Agent servis** berjalan sebagai SYSTEM melalui Task Scheduler. Akaun pelajar (Standard User) **tidak boleh** menutupnya.
- **Agent UI** dilancarkan semula oleh servis dalam masa 10 saat jika ditutup. Task Manager juga disekat untuk pelajar.
- Sekatan laman web ditulis sebagai **polisi Chrome & Edge** (URLBlocklist). Incognito, Guest dan pemasangan extension
  (contohnya VPN) juga disekat.
- Pelayar lain (Firefox, Opera, Brave, Tor) disekat sebagai program secara lalai.
- **Installer** dan program yang dijalankan dari **Downloads, Desktop atau pendrive USB** ditutup, dan permohonan dihantar kepada cikgu.
  Jika pelajar cuba guna **prompt password admin (UAC)**, prompt ditutup dan pelajar boleh memilih fail untuk dimohon.
- Bila cikgu tekan **Proceed**, fail disalin ke folder selamat, disemak (SHA-256) supaya tidak ditukar, kemudian dijalankan dengan kuasa admin.
- Jika server terputus, sekatan **kekal berjalan** menggunakan polisi terakhir.
- Akaun **Administrator** (cikgu) tidak disekat oleh agent.

## Perkara yang perlu diberitahu kepada pelajar
Maklumkan secara bertulis bahawa komputer makmal **dipantau** (skrin, aplikasi dan laman yang dibuka).
Masukkan dalam peraturan makmal dan dapatkan tandatangan pelajar. Ini amalan yang adil dan melindungi pihak sekolah.

## Had yang perlu diketahui
- Gambar skrin hanya merakam **monitor utama**.
- Pelajar yang mahir mungkin cuba menggunakan laman proksi. Gunakan NextDNS (Bahagian D) dan sekat kategori *Proxies/VPN*.
- Meluluskan installer bermaksud program itu dijalankan dengan kuasa penuh. Luluskan hanya program yang anda kenali.

## Menyelesaikan masalah

| Masalah | Penyelesaian |
|---|---|
| PC tidak muncul di dashboard | Semak `C:\ProgramData\PCMonitorMaster\logs\service.log`. Pastikan IP server betul dan Firewall PC guru membenarkan port 8000 |
| PC online tetapi tiada skrin | Tiada pelajar log masuk, atau agent UI belum bermula (tunggu 10 saat) |
| Tanda ⚠️ pada PC | Servis perlindungan tidak berjalan. Restart PC tersebut |
| Laman masih boleh dibuka | Tutup **semua** tetingkap Chrome dan buka semula. Semak `chrome://policy` |
| Telegram tiada alert | Semak token & chat ID dalam `config.json`, kemudian mulakan semula server |
| Buang agent dari satu PC | Jalankan `uninstall_agent.ps1` sebagai Administrator |
