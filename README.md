# Final Project EAI — Kelompok 4

**Pendaftaran Workshop (Aplikasi A) & Pengelola Peserta (Aplikasi B)**

Dua aplikasi web terpisah (UI + backend + database sendiri) yang menyelesaikan satu proses bisnis:
peserta memilih sesi workshop dan mendaftar, petugas memvalidasi kapasitas, status
terdaftar/ditolak kembali ke peserta, dan daftar hadir diperbarui.

Integrasi nyata yang dipakai:

| Mekanisme | Arah | Nama / Endpoint |
|---|---|---|
| REST | A → B | `GET /v1/sessions` |
| gRPC unary | A → B | `CheckSessionCapacity` (`contracts/capacity.proto`) |
| RabbitMQ command | A → B | `RegisterParticipant` pada exchange `eai.commands`, queue `b.registration.commands` |
| Kafka event | B → A | event `registration.status.changed`, topic `registration.status.changed`, key = `transaction_id` |

---

## 1. Arsitektur singkat

```mermaid
flowchart LR
  PA["Browser A<br/>peserta"] -->|HTTP| AA["A API :8000"]
  PB["Browser B<br/>operator"] -->|HTTP| BA["B API :8001"]
  AA -->|"REST GET /v1/sessions"| BA
  AA -->|"gRPC CheckSessionCapacity"| BG["B gRPC :50051"]
  AA -->|"SQLite + outbox"| ADB[("A DB")]
  AA -->|outbox dispatcher| MQ[("RabbitMQ")]
  MQ -->|"RegisterParticipant"| BW["B worker"]
  BW -->|"inbox + outbox (1 transaksi)"| BDB[("B DB")]
  BW -->|outbox dispatcher| K[("Kafka")]
  K -->|"registration.status.changed"| AW["A worker"]
  AW -->|"version guard + read model"| ADB
  BA --> BDB
  BG --> BDB
```

**Kepemilikan data**

- **A** memiliki: `registrations` (status pending + read model), `outbox_commands`, `processed_events`, `timeline`.
- **B** memiliki: `sessions`, `registrations` (sumber kebenaran), `inbox_messages`, `outbox_events`,
  `failed_messages`, `worker_control`.
- A tidak pernah membaca database B dan sebaliknya; semua lintas aplikasi lewat REST/gRPC/pesan.

**Proses pakai pesan**

- RabbitMQ: mengantrekan command yang butuh ACK, retry, dan dedup.
- Kafka: menyimpan event status untuk timeline/read model dan kebutuhan replay.
- A tidak menganggap event sebagai command; B tidak membaca DB A.

Detail lengkap: [docs/architecture.md](docs/architecture.md).

---

## 2. Alur standar yang dibuktikan

1. **Katalog** — Browser A memanggil A; A memanggil REST B dengan timeout 2 detik dan validasi status HTTP.
   Jika B mati/timeout, A mengembalikan `503` dan UI menampilkan error (tidak ada sukses palsu).
   Kode: `app-a/app/upstream.py`, `app-a/app/api.py`.
2. **Pre-check kapasitas** — Saat submit, A memanggil gRPC unary B dengan deadline 1,5 detik.
   Error gRPC dipetakan ke HTTP dan ditampilkan. Browser tidak memanggil gRPC.
   Kode: `app-a/app/grpc_client.py`, `app-b/app/grpc_server.py`.
3. **Simpan pending + outbox** — A menulis registrasi `PENDING` dan command outbox dalam satu transaksi,
   lalu merespons `202` + `transaction_id`.
   Kode: `app-a/app/outbox.py`.
4. **Dispatcher A** — Outbox dikirim ke RabbitMQ dengan publisher confirm. Retry maksimal 5 dengan backoff
   (1, 2, 4, … detik, maks 60). Gagal total → registrasi `FAILED` + timeline, terlihat di UI.
   Kode: `app-a/app/dispatcher.py`, `app-a/app/outbox.py`.
5. **Worker B** — Consumer memeriksa `message_id` (inbox), menjalankan aturan bisnis, lalu menyimpan
   registrasi + inbox + outbox event dalam satu transaksi. ACK setelah commit.
   Kapasitas divalidasi ulang **di dalam transaksi** (`BEGIN IMMEDIATE`), pre-check bukan reservasi.
   Kode: `app-b/app/service.py`, `app-b/app/worker.py`.
6. **Dispatcher B** — Event dipublikasikan ke Kafka dengan key `transaction_id`; outbox ditandai `SENT`
   hanya setelah broker mengonfirmasi. Duplikasi kiriman aman karena A mendeduplikasi `event_id`.
7. **Consumer A** — Auto-commit dimatikan; offset di-commit setelah perubahan DB commit.
   Event dengan `aggregate_version` lebih kecil/sama tidak menimpa state (version guard).
   UI A polling setiap 3 detik.
   Kode: `app-a/app/events.py`, `app-a/app/consumer.py`.
8. **Aksi operator B** — Menandai hadir/menolak membuat event baru (`event_id` baru,
   `aggregate_version` bertambah), lalu dikirim ke A. Kode: `app-b/app/service.py`, `app-b/app/api.py`.

Kontrak lengkap: [docs/messaging.md](docs/messaging.md).

---

## 3. Struktur repository

```text
.
├── app-a/                  # Aplikasi A — Pendaftaran Workshop
│   ├── app/                # FastAPI, outbox, dispatcher, consumer Kafka, replay, CLI
│   ├── tests/              # 16 tes otomatis
│   ├── scripts/gen_proto.py
│   └── Dockerfile
├── app-b/                  # Aplikasi B — Pengelola Peserta
│   ├── app/                # FastAPI, gRPC server, worker RabbitMQ, dispatcher Kafka
│   ├── seed.py             # 6 sesi + 6 registrasi sintetis
│   ├── tests/              # 19 tes otomatis
│   ├── scripts/gen_proto.py
│   └── Dockerfile
├── web-a/                  # UI A (katalog, form, daftar + timeline) — disalin ke image A
├── web-b/                  # UI B (antrean, sesi & daftar hadir, ringkasan & operasional) — disalin ke image B
├── contracts/
│   ├── capacity.proto
│   ├── openapi-a.yaml
│   └── openapi-b.yaml
├── docs/
│   ├── architecture.md
│   ├── messaging.md
│   ├── operations.md
│   ├── reproducibility.md  # lingkungan, command, hasil uji fresh clone
│   └── test-report.md
├── scripts/run-tests.sh    # runner pytest A + B
├── scripts/smoke.py        # uji end-to-end broker nyata terhadap stack jalan
├── .github/workflows/ci.yml
├── compose.yaml
└── .env.example
```

Catatan struktur:
- UI A dan B dipisah di `web-a/` dan `web-b/`, disalin ke image oleh Dockerfile masing-masing
  lalu dilayani same-origin oleh backend (`/` dan `/static/*`). Tidak perlu CORS dan tidak ada
  broker secret/service token di bundle frontend.
- Tes diletakkan di `app-a/tests` dan `app-b/tests` karena masing-masing image dibangun dari
  konteks aplikasinya sendiri; runner gabungan ada di `scripts/run-tests.sh`.

---

## 4. Menjalankan (Docker Compose)

Prasyarat: Docker Engine/Desktop + Docker Compose v2, port `8000`, `8001`, `50051`, `5672`,
`15672`, `29092`, `8080` bebas. Image yang dipakai sudah dipin: `rabbitmq:3.13.7-management`,
`apache/kafka:3.7.1` (mode KRaft single-node), `provectuslabs/kafka-ui:v0.7.2`.

```bash
git clone https://github.com/brzkk78/eai-final-project-kelompok-4.git
cd eai-final-project-kelompok-4
cp .env.example .env
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail 100
```

`.env.example` sudah berisi kredensial demo lokal sehingga perintah di atas langsung berjalan.
Untuk pemakaian nyata, ganti `SERVICE_TOKEN`, `AUTH_SECRET`, dan `RABBITMQ_PASSWORD`.
Build pertama mengunduh image/dependency (butuh internet) dan meng-generate stub gRPC dari
`contracts/capacity.proto` di dalam image (tidak perlu `protoc` di laptop).

### Kapan sistem dinyatakan siap

Jangan hanya melihat container `running`; periksa broker, API, dan worker:

```bash
# 1. Container sehat (rabbitmq, kafka, a-api, b-api = healthy)
docker compose ps

# 2. API hidup
curl -s http://localhost:8000/healthz
curl -s http://localhost:8001/healthz

# 3. Broker sehat
docker compose exec rabbitmq rabbitmq-diagnostics -q ping
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list

# 4. Worker terhubung (cari log "terhubung"/"aktif")
docker compose logs --tail 100 a-worker b-worker

# 5. Consumer B terdaftar di queue (consumers = 1 saat worker aktif)
docker compose exec rabbitmq rabbitmqctl list_queues name messages consumers
```

Sistem siap ketika `rabbitmq`/`kafka`/`a-api`/`b-api` berstatus `healthy`, kedua `/healthz`
mengembalikan `status: ok`, `b.registration.commands` punya 1 consumer (tidak sedang dijeda),
dan log `a-worker`/`b-worker` menunjukkan koneksi RabbitMQ/Kafka berhasil. Status worker,
outbox, dan pesan gagal juga terlihat di UI B → **Ringkasan & Operasional** atau
`GET /api/worker/status` (token operator). `/healthz` API sengaja tidak memeriksa broker;
worker mati tidak disamarkan sebagai sehat dan terlihat di panel operasional.

Aplikasi menangani broker yang lebih lambat dari API: dispatcher/worker memakai loop koneksi
dengan retry (`connect_robust` + jeda 3–5 detik), dan `depends_on: condition: service_healthy`
menahan worker sampai broker sehat.

| Layanan | URL / Port |
|---|---|
| UI A (peserta) | http://localhost:8000 |
| UI B (operator) | http://localhost:8001 |
| OpenAPI A | http://localhost:8000/docs |
| OpenAPI B | http://localhost:8001/docs |
| gRPC B | `b-api:50051` di network Compose, `localhost:50051` dari host |
| RabbitMQ AMQP / management | `localhost:5672` / http://localhost:15672 (user/password dari `.env`; default demo `admin`/`admin`) |
| Kafka (host) / internal | `localhost:29092` / `kafka:9092` (dipakai container & Kafka UI) |
| Kafka UI | http://localhost:8080 (cluster `local`, bootstrap `kafka:9092`) |
| Database | volume `a-data` (`/data/app_a.db`) dan `b-data` (`/data/app_b.db`) |

**Akun demo** (dapat diubah lewat `.env`): `peserta / peserta123` dan `operator / operator123`.

Port default dipublikasikan ke semua interface agar demo dua laptop bisa memakai
`http://<IP-laptop-1>:8000` dan `:8001` (UI memakai hostname halaman yang sedang dibuka).
Untuk pemakaian satu laptop yang lebih tertutup, ubah mapping port di `compose.yaml` menjadi
`127.0.0.1:8000:8000` dst. Semua klien Kafka/RabbitMQ aplikasi berjalan di network Compose
(`kafka:9092`, `rabbitmq:5672`), jadi tidak bergantung pada listener host.

Saat start, `seed.py` mengisi 6 sesi dan 6 registrasi (termasuk 2 peserta hadir) hanya jika tabel sesi
masih kosong. A mulai tanpa registrasi dan terisi lewat demo.

### Menjalankan tanpa Docker (opsional)

```bash
# Aplikasi A
cd app-a
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/gen_proto.py
A_DB_PATH=./data/app_a.db uvicorn app.main:app --port 8000

# Aplikasi B (terminal lain)
cd app-b
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/gen_proto.py
B_DB_PATH=./data/app_b.db python seed.py
python -m app.serve
```

Butuh RabbitMQ (`localhost:5672`) dan Kafka (`localhost:29092`) yang berjalan lokal.
Worker: `python -m app.worker` di masing-masing direktori.

---

## 5. Skenario demo (±12 menit, video cadangan 3–5 menit)

Tiga skenario kegagalan wajib ditampilkan langsung; sisanya boleh log/video.

| # | Skenario | Langkah | Bukti yang dinilai |
|---|---|---|---|
| 1 | **Happy path dua UI** | Login A → pilih `sesi-01` → kirim pendaftaran → buka B → antrean → `Hadir` → kembali ke A | Status berubah `PENDING → REGISTERED → ATTENDED`, timeline + `correlation_id` sama |
| 2 | **Data REST tidak ada / B tidak tersedia** | Hentikan B: `docker compose stop b-api` → muat ulang katalog A / submit | A menampilkan error `catalog_unavailable` / `capacity_check_unavailable`; tidak ada status sukses palsu |
| 3 | **RPC berhasil & deadline/error gRPC** | Submit normal (sukses), lalu `docker compose stop b-api` dan submit lagi | Error gRPC ditampilkan (`UNAVAILABLE`); respons API memuat `grpc_code`. Untuk `DEADLINE_EXCEEDED`: `GRPC_DEADLINE_SECONDS=0.0001 docker compose up -d --force-recreate a-api`, submit lagi, lalu kembalikan dengan `docker compose up -d --force-recreate a-api` |
| 4 | **Worker B berhenti** | `docker compose stop b-worker` → kirim 2 pendaftaran → lihat queue di RabbitMQ → `docker compose start b-worker` | Command menunggu, diproses saat worker pulih; UI A tetap `PENDING` selama menunggu |
| 5 | **Pesan duplikat** | `docker compose exec a-worker python -m app.demo_publish --mode duplicate --session-id sesi-02` | Hanya satu registrasi/efek bisnis, meski pesan diterima dua kali (`inbox` dedup) |
| 6 | **Retry habis / kontrak invalid** | `docker compose exec a-worker python -m app.demo_publish --mode invalid --session-id sesi-02` | Muncul di tab **Ringkasan & Operasional → Pesan Gagal** dengan alasan `schema_version`; attempt tercatat |
| 7 | **Kafka replay** | `docker compose exec -e REPLAY_DB_PATH=/data/replay_read_model.db a-worker python -m app.replay` | Consumer group baru (`demo-replay-<timestamp>`) dan DB read model terpisah; ringkasan jumlah event; group utama tidak di-reset |
| 8 | **Restart aplikasi** | `docker compose restart a-api a-worker b-api b-worker` | Registrasi/timeline/outbox/inbox tetap ada; alur pulih |
| 9 | **Akses tidak berwenang** | `curl -i localhost:8001/api/queue` (tanpa token) dan login peserta → akses endpoint operator | `401` tanpa token; `403` untuk role peserta; kontrol worker hanya operator |

Demo tambahan:

- **Pause/resume worker** dari UI B (tab Ringkasan & Operasional). API B tetap melayani saat worker dijeda.
- **Penolakan operator**: tombol `Tolak` di antrean, alasan tampil di UI A.

---

## 6. Tes otomatis

Repo menyediakan runner `scripts/run-tests.sh` (menjalankan `python -m pytest -q` untuk A dan B).
Butuh Python 3.12+.

```bash
# Host dengan Python 3.12+ dan dependency dev terpasang:
python3.12 -m pip install -r app-a/requirements-dev.txt -r app-b/requirements-dev.txt
PYTHON=python3.12 ./scripts/run-tests.sh

# Atau lewat Docker tanpa memasang dependency di host:
docker run --rm -v "$PWD":/work -w /work python:3.12-slim \
  bash -c 'pip install -q -r app-a/requirements-dev.txt -r app-b/requirements-dev.txt && PYTHON=python ./scripts/run-tests.sh'
```

**Uji broker nyata (stack Docker Compose sedang berjalan):**

```bash
python3 scripts/smoke.py
# untuk project Compose lain: COMPOSE_PROJECT=eai-fresh-clone python3 scripts/smoke.py
```

`scripts/smoke.py` menjalankan pengecekan end-to-end (REST, gRPC, RabbitMQ, Kafka,
pause/resume, duplikat, kontrak invalid, penolakan operator, restart, replay) dan hanya
memakai stdlib Python. Hasil eksekusi terakhir tercatat di `docs/reproducibility.md`.

Status eksekusi: **16 passed** (A) dan **19 passed** (B) — total **35 fungsi** dengan Python 3.12.16 +
pytest 8.x (detail dan waktu ada di [docs/test-report.md](docs/test-report.md)).
Tes mencakup ≥ 8 skenario bermakna: kontrak command/event, kapasitas & transisi status,
dedup inbox, version guard, dedup `event_id`, retry/backoff & outbox gagal, timeout REST,
guard auth/role, serta endpoint tambah workshop operator.
CI GitHub Actions (`.github/workflows/ci.yml`) menjalankan tes unit yang sama pada push/PR ke `main`.
Tes yang membutuhkan broker nyata (RabbitMQ/Kafka) tidak ada di unit test; itu dibuktikan terpisah
lewat skenario demo Docker Compose dan dicatat di `docs/test-report.md` + `docs/reproducibility.md`.

---

## 7. Pengujian penerimaan (fresh clone)

Checklist mengikuti panduan:

1. Clone repo di folder baru, checkout commit yang dinilai.
2. `cp .env.example .env` (tidak perlu file tambahan dari laptop pembuat).
3. `docker compose config --quiet` lalu `docker compose up -d --build`; tunggu sampai kriteria
   **"Kapan sistem dinyatakan siap"** di bagian 4 terpenuhi (broker, API, worker).
4. Jalankan seed otomatis (B), buka UI A dan UI B, selesaikan satu transaksi penuh dan telusuri
   `correlation_id` di kedua aplikasi.
5. Jalankan `PYTHON=python3.12 ./scripts/run-tests.sh` (atau via Docker) dan satu uji broker nyata
   (skenario demo 1/4/5).
6. Pause worker B: `POST /api/worker/pause` (atau tombol UI B), pastikan API B tetap hidup, buat
   transaksi baru, lalu resume — buktikan pesan mengantre dan akhirnya diproses.
7. Kirim duplikat (`--mode duplicate`) — buktikan efek bisnis tidak berlipat.
8. Restart aplikasi (`docker compose restart a-api a-worker b-api b-worker`) — data, outbox, inbox tetap.
9. Kafka replay dengan group/DB read model baru (`python -m app.replay`), group utama tidak berubah.
10. Catat OS, versi Docker/Compose, commit SHA, command, hasil, dan kendala di
    [docs/reproducibility.md](docs/reproducibility.md).

Jika laptop sudah punya stack lama dengan nama project sama (`eai-final-group4`) dan volume lama,
gunakan nama project Compose baru agar mulai bersih tanpa menghapus volume pekerjaan utama:

```bash
# Hentikan stack lama agar port bebas (volume tetap aman):
docker compose stop
# Jalankan clone/folder baru dengan nama project berbeda:
docker compose -p eai-fresh-clone up -d --build
# Setelah selesai, hapus hanya stack uji baru (opsional, volume uji baru ikut terhapus):
docker compose -p eai-fresh-clone down -v
# Nyalakan kembali stack lama:
docker compose start
```

Alternatif tanpa mematikan stack lama: set port host berbeda di `.env` (`A_API_PORT=18000`,
`B_API_PORT=18001`, `B_GRPC_PORT=50051` dst.) dan akses UI di port tersebut.

---

## 8. Menghentikan dan memulihkan lingkungan lokal

```bash
docker compose stop      # hentikan semua service, volume/data tetap
docker compose start     # nyalakan lagi
docker compose ps
```

- **Jangan** memakai `docker compose down -v` sebagai shutdown rutin karena menghapus volume
  `a-data`, `b-data`, `rabbitmq-data`, `kafka-data`.
- Untuk perubahan image/config: `docker compose up -d --build` (atau `--force-recreate` untuk
  menerapkan perubahan `.env` ke container yang sudah ada).
- **Reset data demo secara eksplisit** (hanya jika memang ingin mulai dari nol): backup dulu
  (lihat [docs/operations.md](docs/operations.md) bagian Backup), lalu `docker compose down -v`
  dan `docker compose up -d --build`; `seed.py` B akan mengisi ulang fixture sintetis saat tabel
  sesi kosong. Jangan menyalin database produksi.

---

## 9. Artefak pengumpulan

- URL repo GitHub (private; akun dosen diundang sebagai collaborator dan sudah menerima akses):
  `https://github.com/brzkk78/eai-final-project-kelompok-4`
- Tag final (annotated): `final-v1.0` — buat pada commit final setelah semua perubahan di-commit:
  ```bash
  git tag -a final-v1.0 -m "Final project EAI submission"
  git push origin main
  git push origin final-v1.0
  git rev-parse "final-v1.0^{commit}"
  ```
- Commit SHA final (tulis SHA lengkap hasil `git rev-parse "final-v1.0^{commit}"` di sini dan di LMS):
  `isi-setelah-commit-final` (rilis awal sebelumnya: `v1.0.0` di `a98528f2d34e19fabeab7ec68bf08f594414b4c0`)
- Video demo 3–5 menit yang dapat diakses dosen: `isi-URL-video-setelah-merekam`
- Lokasi artefak di repo:
  - README: `README.md`
  - Kontrak: `contracts/` (`openapi-a.yaml`, `openapi-b.yaml`, `capacity.proto`)
  - Bukti pengujian: `docs/test-report.md`, `docs/reproducibility.md`
  - Kontribusi anggota: `CONTRIBUTIONS.md`
- Format LMS: nomor kelompok, anggota, tema; URL repo + status public/private + akses dosen;
  tag final dan commit SHA lengkap; URL video demo; lokasi README/kontrak/hasil uji/CONTRIBUTIONS.md;
  daftar fitur selesai, keterbatasan, serta bantuan eksternal/AI sesuai aturan kelas.

Semua konfigurasi rahasia hanya di `.env` (tidak di-commit). `.env.example` memuat kredensial demo lokal.
Tag yang sudah dikumpulkan menjadi acuan penilaian; perbaikan setelah tenggat dicatat sebagai commit
baru dan disebutkan terpisah, bukan diam-diam mengganti tag.

---

## 10. Panduan operasi

Lihat [docs/operations.md](docs/operations.md): startup/shutdown, readiness, pause worker, membaca &
replay queue gagal, Kafka replay, backup/restore SQLite, rollback versi, dan aturan virtual environment.
Catatan reproduksibilitas: [docs/reproducibility.md](docs/reproducibility.md).

---

## 11. Keterbatasan yang disadari

- SQLite dipakai sebagai database lab (satu penulis pada satu waktu); bukan untuk skala produksi.
- Login demo memakai token HMAC dan dua akun dari `.env`; belum ada manajemen pengguna, TLS, atau RBAC penuh.
- Pengiriman pesan bersifat **at-least-once**. Dedup menjamin efek bisnis sekali, bukan exactly-once lintas broker.
- Pre-check gRPC bersifat informatif; keputusan akhir kapasitas selalu dihitung ulang di transaksi B.
- Kafka satu node (`replication.factor=1`), tanpa skema registry; `schema_version` divalidasi aplikasi.
- UI memakai polling (3–4 detik), belum WebSocket.
- Endpoint daftar belum dipaginasi; cukup untuk 10–50 data awal.
- Health API tidak memeriksa broker. Status worker dan jumlah outbox terlihat di endpoint/UI operator B,
  sehingga worker yang mati tidak disamarkan sebagai sehat.
- Compose memisahkan API dan worker per aplikasi menjadi container berbeda (bukan satu container per aplikasi)
  agar skenario “worker berhenti” dapat didemokan tanpa mematikan API. Ini tetap dua aplikasi/service terpisah.
- Replay Kafka hanya menulis read model demo terpisah; tidak memutar ulang command bisnis.
- CI hanya menjalankan unit/contract test tanpa broker; bukti integrasi RabbitMQ/Kafka nyata dicatat
  terpisah di `docs/reproducibility.md` dan `docs/test-report.md`.
