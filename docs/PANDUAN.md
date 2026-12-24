# Panduan PC Monitor Master

Untuk makmal dengan **25 PC pelajar (Windows 11)**, **1 PC guru** dan **phone Android cikgu**.

Anda hanya perlu muat turun **satu fail**: `PCMM-Guru-Setup.exe`. Semua komponen lain ada di dalamnya.

---

## Langkah 1: Pasang di PC guru (±5 minit)

1. Di PC guru, buka halaman **Releases** projek ini:
   <https://github.com/akmalhakim-96/pcmonitormaster/releases/latest>
2. Muat turun **`PCMM-Guru-Setup.exe`** dan jalankan. Klik **Yes**, **Next**, kemudian **Install**.
   - Jika Windows memaparkan *"Windows protected your PC"*, klik **More info** dan pilih **Run anyway**.
     Amaran ini muncul kerana program ini belum ditandatangani secara digital.
3. Dashboard akan dibuka. **Cipta password** anda.
4. Selesai. Server hidup sendiri setiap kali PC guru dihidupkan.
   Untuk buka dashboard semula, gunakan ikon **PC Monitor Master** di Desktop.

> **Disyorkan:** Di setting router, tetapkan IP PC guru supaya tidak bertukar (*DHCP Reservation*).

## Langkah 2: Sambung Telegram (alert ke phone)

Di dashboard, buka **Tetapan**, kemudian kad **Telegram**:
1. Di phone, buka Telegram, cari **@BotFather** dan hantar `/newbot`. Ikut arahan untuk beri nama bot.
2. Salin **token** yang diberi, paste di dashboard dan tekan **Sambung**.
3. Tekan **Buka Telegram**, atau imbas QR yang dipaparkan. Kemudian tekan **START**.
4. Kad itu akan bertukar kepada ✅ **Disambung**.

## Langkah 3: Pasang app di phone (Android)

Di dashboard, buka **Tetapan**, kemudian kad **App phone**:
1. Phone mesti dalam **WiFi sekolah**. Imbas QR pertama dengan kamera phone dan muat turun app.
2. Buka fail `PCMonitorMaster.apk`. Benarkan **Install unknown apps** jika diminta.
3. Buka app **PC Monitor**, tekan **📷 Imbas QR**, dan imbas QR kedua.
4. Dashboard terus dibuka dalam app.

Selepas itu, app mencari jalan sendiri: guna **WiFi sekolah** jika ada, atau **link luar sekolah** jika anda di rumah (lihat Langkah 5).

> **iPhone:** buka alamat dashboard dalam Safari, tekan **Share** dan pilih **Add to Home Screen**.

## Langkah 4: Pasang di setiap PC pelajar (±2 minit setiap PC)

1. Pastikan akaun pelajar ialah **Standard User**: Settings → Accounts → Other users → Change account type.
2. Log masuk ke PC pelajar sebagai **Administrator**.
3. Buka Chrome dan pergi ke alamat yang dipaparkan di dashboard (**Tetapan → Pasang di PC pelajar**),
   contohnya `http://192.168.1.10:8000/pasang`. Muat turun **Setup PC Pelajar**.
   (Atau salin `PCMM-Pelajar-Setup.exe` dari pendrive.)
4. Jalankan setup. Ia akan **mencari PC guru sendiri**. Masukkan:
   - **Nama PC**, contoh `PC01`
   - **Kod pemasangan 6 digit**, yang ada di dashboard
5. Tekan **Pasang**. PC itu akan muncul di tab **Makmal** dalam beberapa saat.

> Untuk buang agent dari PC pelajar: **Settings → Apps → PC Monitor Master (PC Pelajar) → Uninstall** (perlu akaun Administrator).

## Langkah 5 (pilihan): Akses dari luar sekolah

Di dashboard, buka **Tetapan** dan hidupkan **Benarkan akses dari luar sekolah**.
- Satu link `https://….trycloudflare.com` akan dipaparkan. Link ini selamat (https) dan memerlukan password.
- Link **bertukar** setiap kali PC guru dihidupkan semula. Anda **tidak perlu** salin link itu secara manual:
  - **App phone** mencarinya sendiri.
  - Bot Telegram **memin** link terkini dalam chat anda.
- PC guru mesti hidup dan bersambung ke internet.

### Domain sendiri (link tetap)
Link `trycloudflare.com` bertukar setiap restart. Untuk link tetap seperti `https://pcmonitor.domaincikgu.com` (percuma):
1. Daftar di **dash.cloudflare.com**, tambah domain (pelan Free). Salin 2 nameserver yang diberi.
2. **Hostinger → Domains → Nameservers**: tukar kepada nameserver Cloudflare. Tunggu domain *Active*.
3. Cloudflare **Zero Trust → Networks → Tunnels → Create tunnel (Cloudflared)**, salin token.
4. **Public hostname**: subdomain `pcmonitor`, Service `HTTP` → `localhost:8000`.
5. Dashboard: **Tetapan → Akses dari luar sekolah → Guna domain sendiri**, paste alamat & token.

## Kemas kini automatik
Tidak perlu pasang semula. PC guru menyemak GitHub Releases setiap 3 jam dan memasang versi baharu sendiri
(bila dashboard tidak dibuka). PC pelajar kemudian dikemas kini dari PC guru. Lihat **Tetapan → 🔄 Kemas kini**.
Nota: pasang manual sekali lagi jika PC guru masih versi tanpa kad Kemas kini.

## Langkah 6 (disyorkan): Sekatan di router

Untuk sekatan seluruh WiFi, termasuk phone pelajar, gunakan **NextDNS** (percuma):
1. Daftar di <https://nextdns.io>. Di tab **Parental Control**, sekat *Games, Social Networks, Porn, Gambling, Proxies/VPN*.
2. Di tab **Setup**, salin dua alamat **IPv4 DNS** dan masukkan dalam setting **DNS** router.

---

## Cara guna harian

| Mahu buat | Di dashboard / app |
|---|---|
| Lihat skrin semua pelajar | Tab **Makmal**. Tekan satu PC untuk skrin **live seperti video** (hingga 15 bingkai sesaat) |
| Kawal PC pelajar | Tekan PC, kemudian **🖱 Kawal PC**. Gerak tetikus, klik, taip; di phone: sentuh = klik, sentuh lama = klik kanan |
| Tutup aplikasi | Tekan PC, kemudian **✕** pada nama aplikasi |
| Log keluar / Restart / Tutup PC | Satu PC: butang dalam butiran PC. Semua: **⏻ Kuasa** di tab Makmal. Telegram: `/restart`, `/tutup` |
| Hantar link ke semua PC | Tab **Link**: paste link dan tekan **Hantar**. Atau di phone: **Share** link ke app **PC Monitor** |
| Hantar link ke beberapa PC | **☑️ Pilih PC**, tekan PC yang dikehendaki, kemudian **🔗 Hantar Link** |
| Susun PC ikut makmal | Tab Makmal → **＋ Folder baharu**, seret PC ke folder. Butang besar dalam folder hanya untuk PC di dalamnya |
| Hidupkan / tutup semua PC | **⚡ Hidupkan semua** / **⏻ Tutup semua** (Hidupkan perlu *Wake on LAN* = Enabled dalam BIOS & kabel LAN) |
| Kunci skrin semua pelajar | **🔒 Kunci semua** (satu tekan) |
| Matikan semua sekatan | Suis **Full Access** di atas (semua PC), atau dalam butiran satu PC |
| Luluskan install | Telegram: **✅ Proceed / ❌ Tolak**, atau tab **Install** |
| Tambah laman/game disekat | **Tetapan**, kemudian **Simpan** (berkuat kuasa serta-merta) |
| Semak sejarah | Tab **Aktiviti** (pilih "Alert sahaja" untuk perkara penting) |

**Arahan Telegram:** `/status`, `/pc`, `/full_on`, `/full_off`, `/full_on PC05`, `/link https://...`, `/lock`, `/unlock`, `/pending`, `/web`, `/restart`, `/tutup`

**Link YouTube untuk pelajaran:** walaupun YouTube disekat, link yang dihantar oleh cikgu dibenarkan untuk **hari itu sahaja**.

---

## Bagaimana ia berfungsi

```
 Phone (app / Telegram) ─┐
                         ├─►  PC guru: server + dashboard  ◄──  Agent di 25 PC pelajar
 PC guru (browser)  ─────┘    (+ link luar sekolah)              ├─ servis SYSTEM: sekatan & installer
                                                                 └─ UI pelajar: skrin, link, kunci, mesej
```

- Agent di PC pelajar berjalan sebagai **SYSTEM**. Akaun Standard User **tidak boleh** menutupnya.
  Task Manager juga disekat untuk pelajar.
- Sekatan laman ditulis sebagai **polisi Chrome & Edge**. Incognito, Guest dan extension (contohnya VPN) disekat.
  Pelayar lain (Firefox, Opera, Brave, Tor) disekat sebagai program.
- **Installer** dan program yang dijalankan dari **Downloads, Desktop atau USB** ditutup, dan permohonan dihantar kepada cikgu.
  Prompt **password admin (UAC)** juga ditutup. Pelajar boleh memilih fail untuk dimohon.
- Bila cikgu tekan **Proceed**, fail disemak (SHA-256) supaya tidak ditukar, kemudian dipasang dengan kuasa admin.
- Jika PC guru tutup, **sekatan kekal berjalan** menggunakan tetapan terakhir.
- Akaun **Administrator** (cikgu) tidak disekat.

## Perkara penting
- **Maklumkan kepada pelajar** secara bertulis bahawa komputer makmal dipantau. Masukkan dalam peraturan makmal.
- Luluskan installer hanya untuk program yang anda kenali.
- Jika guna **Reboot Restore Rx / Deep Freeze**, pasang agent dahulu. Program yang diluluskan akan hilang selepas restart
  kecuali "freeze" dimatikan semasa pemasangan.
- Gambar skrin merakam **monitor utama** sahaja.

## Menyelesaikan masalah

| Masalah | Penyelesaian |
|---|---|
| Setup pelajar tidak jumpa PC guru | Taip IP PC guru secara manual (ada di Tetapan dashboard). Pastikan kedua-dua PC dalam rangkaian yang sama |
| "Kod pemasangan salah" | Semak kod di **Tetapan → Pasang di PC pelajar**. Selepas 10 cubaan salah, tunggu 10 minit |
| PC tidak muncul di dashboard | Semak `C:\ProgramData\PCMonitorMaster\logs\service.log` di PC pelajar |
| Tanda ⚠️ pada PC | Servis perlindungan tidak berjalan. Restart PC tersebut |
| App phone "Tidak dapat sambung" | Di sekolah: guna WiFi sekolah. Di rumah: hidupkan akses luar sekolah & sambung Telegram |
| Laman masih boleh dibuka | Tutup **semua** tetingkap Chrome dan buka semula. Semak `chrome://policy` |
| Lupa password dashboard | Di PC guru, buka `C:\ProgramData\PCMonitorMasterServer\config.json` (Notepad sebagai Administrator), padam baris `dashboard_password_hash`, kemudian restart PC guru. Dashboard akan meminta password baharu |
| Log server | `C:\ProgramData\PCMonitorMasterServer\logs\server.log` |
