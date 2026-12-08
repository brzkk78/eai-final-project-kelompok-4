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
   `aggregate_version` bertambah), lalu dikirim ke A. Kode: `app-b/app/api.py`.

Kontrak lengkap: [docs/messaging.md](docs/messaging.md).

---

## 3. Struktur repository

```text
.
├── app-a/                  # Aplikasi A — Pendaftaran Workshop
│   ├── app/                # FastAPI, outbox, dispatcher, consumer Kafka, replay, CLI
│   ├── static/             # UI A (katalog, form, daftar + timeline)
│   ├── tests/              # 16 tes otomatis
│   ├── scripts/gen_proto.py
│   └── Dockerfile
├── app-b/                  # Aplikasi B — Pengelola Peserta
│   ├── app/                # FastAPI, gRPC server, worker RabbitMQ, dispatcher Kafka
│   ├── static/             # UI B (antrean, sesi & daftar hadir, ringkasan & operasional)
│   ├── seed.py             # 6 sesi + 6 registrasi sintetis
│   ├── tests/              # 17 tes otomatis
│   ├── scripts/gen_proto.py
│   └── Dockerfile
├── contracts/
│   ├── capacity.proto
│   ├── openapi-a.yaml
│   └── openapi-b.yaml
├── docs/
│   ├── architecture.md
│   ├── messaging.md
│   ├── operations.md
│   └── test-report.md
├── docker-compose.yml
└── .env.example
```

---

## 4. Menjalankan (Docker Compose)

Prasyarat: Docker + Docker Compose v2, port `8000`, `8001`, `50051`, `5672`, `15672`, `29092` bebas.

```bash
cp .env.example .env
# wajib: ganti SERVICE_TOKEN, AUTH_SECRET, dan RABBITMQ_PASSWORD.
# Akun demo default: peserta/peserta123 dan operator/operator123 (boleh diganti di .env).
docker compose up --build
```

Build pertama meng-generate stub gRPC dari `contracts/capacity.proto` di dalam image
(tidak perlu `protoc` di laptop). Tunggu hingga `a-api`, `b-api`, `rabbitmq`, `kafka` sehat.

| Layanan | URL / Port |
|---|---|
| UI A (peserta) | http://localhost:8000 |
| UI B (operator) | http://localhost:8001 |
| OpenAPI A | http://localhost:8000/docs |
| OpenAPI B | http://localhost:8001/docs |
| gRPC B | `localhost:50051` |
| RabbitMQ management | http://localhost:15672 (user/password dari `.env`) |
| Kafka (host) | `localhost:29092` |
| Database | volume `a-data` (`/data/app_a.db`) dan `b-data` (`/data/app_b.db`) |

**Akun demo** (dapat diubah lewat `.env`): `peserta / peserta123` dan `operator / operator123`.

Saat start, `seed.py` mengisi 6 sesi dan 6 registrasi (termasuk 2 peserta hadir) hanya jika tabel sesi
masih kosong. A mulai tanpa registrasi dan terisi lewat demo.

### Menjalankan tanpa Docker (opsional)

```bash
# Aplikasi A
cd app-a
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/gen_proto.py
A_DB_PATH=./data/app_a.db uvicorn app.main:app --port 8000

# Aplikasi B (terminal lain)
cd app-b
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/gen_proto.py
B_DB_PATH=./data/app_b.db python seed.py
python -m app.serve
```

Butuh RabbitMQ (`localhost:5672`) dan Kafka (`localhost:29092`) yang berjalan lokal.
Worker: `python -m app.worker` di masing-masing direktori.

---

## 5. Skenario demo (±12 menit)

Tiga skenario kegagalan wajib ditampilkan langsung; sisanya boleh log/video.

| # | Skenario | Langkah | Bukti yang dinilai |
|---|---|---|---|
| 1 | **Happy path dua UI** | Login A → pilih `sesi-01` → kirim pendaftaran → buka B → antrean → `Hadir` → kembali ke A | Status berubah `PENDING → REGISTERED → ATTENDED`, timeline + `correlation_id` sama |
| 2 | **Data REST tidak ada / B tidak tersedia** | Hentikan B: `docker compose stop b-api` → muat ulang katalog A / submit | A menampilkan error `catalog_unavailable` / `capacity_check_unavailable`; tidak ada status sukses palsu |
| 3 | **RPC berhasil & deadline/error gRPC** | Submit normal (sukses), lalu `docker compose stop b-api` dan submit lagi | Error gRPC ditampilkan (`UNAVAILABLE`); respons API memuat `grpc_code`. Untuk `DEADLINE_EXCEEDED`, jalankan A dengan `GRPC_DEADLINE_SECONDS=0.0001` |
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

Menjalankan (per aplikasi):

```bash
cd app-a && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q

cd ../app-b && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
```

Status eksekusi lokal: **16 passed** (A) dan **17 passed** (B) dengan Python 3.12.16 + pytest 8.4.2.
Tes mencakup ≥ 8 skenario bermakna (total 33 fungsi: 16 di A, 17 di B):
kontrak command/event, kapasitas & transisi status, dedup inbox, version guard,
dedup `event_id`, retry/backoff & outbox gagal, timeout REST, guard auth/role.
Integrasi broker diuji terpisah lewat demo (bukan di unit test).
Rincian: [docs/test-report.md](docs/test-report.md).

---

## 7. Pengujian penerimaan (fresh clone)

1. Anggota lain clone repo di folder baru.
2. `cp .env.example .env` lalu isi konfigurasi lokal.
3. `docker compose up --build`.
4. Selesaikan happy path + satu skenario kegagalan tanpa file tambahan dari laptop pembuat.
5. Catat hasil di `docs/test-report.md`.

---

## 8. Artefak pengumpulan

Isi sebelum dikumpulkan:

- URL repo GitHub (private, dosen diberi akses): `TODO`
- Tag final: `TODO` (mis. `v1.0.0`)
- Commit SHA final: `TODO`
- Video/log demo: `TODO`
- Daftar kontribusi anggota: [CONTRIBUTIONS.md](CONTRIBUTIONS.md)

Semua konfigurasi rahasia hanya di `.env` (tidak di-commit). `.env.example` memuat placeholder.

---

## 9. Panduan operasi

Lihat [docs/operations.md](docs/operations.md): startup/shutdown, pause worker, membaca & replay queue gagal,
Kafka replay, backup/restore SQLite, rollback versi, dan aturan virtual environment.

---

## 10. Keterbatasan yang disadari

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
