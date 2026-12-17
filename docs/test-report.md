# Laporan Pengujian

## 1. Lingkup

- **Unit/integration test aplikasi (tanpa broker)**: kontrak command/event, aturan kapasitas,
  transisi status, idempotensi inbox, dedup event, version guard, retry/backoff, pengaturan pause,
  guard autentikasi/otorisasi, endpoint tambah workshop operator, serta pemetaan error REST upstream.
- **Integrasi broker nyata (RabbitMQ, Kafka, dua worker)**: dijalankan terpisah terhadap stack
  Docker Compose memakai `scripts/smoke.py` (lihat bagian 4–5), karena membutuhkan broker nyata.

## 2. Perintah

```bash
# Host dengan Python 3.12+ dan dependency dev:
python3.12 -m pip install -r app-a/requirements-dev.txt -r app-b/requirements-dev.txt
PYTHON=python3.12 ./scripts/run-tests.sh

# Atau tanpa memasang dependency di host (dipakai saat pengujian ini):
docker run --rm -v "$PWD":/work -w /work python:3.12-slim \
  bash -c 'pip install -q -r app-a/requirements-dev.txt -r app-b/requirements-dev.txt && PYTHON=python ./scripts/run-tests.sh'

# Uji broker nyata terhadap stack Docker Compose yang sedang jalan:
python3 scripts/smoke.py
# atau untuk project Compose terpisah:
COMPOSE_PROJECT=eai-fresh-test python3 scripts/smoke.py
```

Butuh Python 3.12+ (kode memakai sintaks `str | None`, `asyncio`/`aiosqlite`/`aiokafka` sesuai
`requirements-dev.txt`). `pytest.ini` mengaktifkan `asyncio_mode=auto`. CI
`.github/workflows/ci.yml` menjalankan tes unit yang sama pada push/PR ke `main` (tanpa broker).

## 3. Daftar tes otomatis (35 fungsi)

### Aplikasi A — 16 fungsi

| File | Tes | Yang diverifikasi |
|---|---|---|
| `tests/test_upstream.py` | `test_fetch_sessions_success` | Parsing respons REST B sesuai kontrak |
| | `test_fetch_sessions_maps_upstream_5xx` | Status non-2xx dipetakan ke `UpstreamUnavailable`/protokol |
| | `test_fetch_sessions_maps_timeout` | Timeout REST dipetakan ke `UpstreamTimeout` |
| | `test_fetch_sessions_rejects_bad_contract` | Bentuk respons menyimpang ditolak (tidak menampilkan data palsu) |
| `tests/test_events.py` | `test_event_applies_and_updates_timeline` | Event valid mengubah read model + timeline |
| | `test_duplicate_event_is_ignored` | `event_id` sama berefek sekali |
| | `test_stale_version_cannot_overwrite_newer_state` | Versi lebih tua tidak menimpa state lebih baru |
| | `test_event_for_unknown_transaction_is_ignored` | Event transaksi tak dikenal tidak membuat baris |
| | `test_invalid_event_is_rejected` | Envelope/status tidak valid ditolak |
| `tests/test_api.py` | `test_health_and_login_and_role_guard` | Health, login demo, guard role peserta |
| | `test_token_with_wrong_secret_is_rejected` | Tanda tangan token salah → 401 |
| | `test_operator_role_cannot_use_participant_endpoints` | Role operator → 403 di endpoint peserta |
| `tests/test_outbox.py` | `test_create_pending_registration_and_outbox_atomically` | Registrasi `PENDING` + outbox dalam satu transaksi |
| | `test_publish_failure_retries_then_marks_registration_failed` | Attempt bertambah, backoff, gagal total → `FAILED` |
| | `test_failed_outbox_can_be_reset_manually` | Pemulihan manual `FAILED → PENDING` |
| | `test_retry_delay_is_bounded` | Backoff dibatasi 60 detik |

### Aplikasi B — 19 fungsi

| File | Tes | Yang diverifikasi |
|---|---|---|
| `tests/test_register_command.py` | `test_command_within_capacity_is_registered` | Dalam kapasitas → `REGISTERED` + inbox + outbox event |
| | `test_command_exceeding_capacity_is_rejected` | Melebihi sisa kursi → `REJECTED` |
| | `test_duplicate_message_has_no_second_effect` | `message_id` sama tidak menambah kursi kedua kali |
| | `test_closed_session_is_rejected` | Sesi `CLOSED` ditolak |
| | `test_unknown_session_is_rejected` | Sesi tidak ada ditolak dengan alasan |
| | `test_invalid_command_contract_is_permanent_error` | Kontrak invalid → `PermanentCommandError` (tidak di-retry) |
| `tests/test_operator_actions.py` | `test_operator_marks_attendance_and_bumps_version` | `REGISTERED → ATTENDED`, versi +1, event outbox |
| | `test_operator_cannot_mark_attendance_twice` | Transisi ganda ditolak |
| | `test_operator_rejects_registered_participant` | `REGISTERED → REJECTED` + alasan |
| | `test_operator_cannot_modify_rejected_registration` | Registrasi ditolak tidak bisa diubah |
| | `test_operator_action_for_unknown_registration_raises_lookup` | Id tidak dikenal → `LookupError`/404 |
| `tests/test_worker_control.py` | `test_worker_pause_flag_roundtrip` | Pause/resume tersimpan dan terbaca |
| | `test_failed_command_is_stored_and_can_be_marked_replayed` | Pesan gagal tersimpan + bisa ditandai replay |
| | `test_outbox_event_failure_retries_then_failed` | Outbox event retry lalu `FAILED` |
| | `test_retry_delay_is_bounded` | Backoff dibatasi |
| `tests/test_api.py` | `test_login_and_service_token_guards` | Login operator + service token untuk `/v1/sessions` |
| | `test_participant_role_cannot_operate` | Role peserta tidak bisa aksi operator |
| | `test_operator_can_create_session` | Operator membuat workshop → 201 `OPEN`, tampil di `/api/sessions` dan `/v1/sessions` |
| | `test_create_session_requires_operator_and_valid_range` | Anonim 401, peserta 403, waktu selesai ≤ mulai 400 `invalid_time_range`, kapasitas 0 → 422 |

Cakupan terhadap syarat minimal (≥ 8 tes bermakna): terpenuhi — 35 fungsi, mencakup kontrak,
kapasitas/transisi, idempotensi, version guard, retry/backoff, timeout REST, guard auth, dan
fitur tambah workshop.

## 4. Hasil eksekusi

### 4.1 Tes otomatis

Dieksekusi 2026-12-16 dengan image `python:3.12-slim` (Python 3.12.16, dependency dari
`requirements-dev.txt`, pytest 8.x) di Docker Desktop macOS arm64:

| Perintah | Hasil | Catatan |
|---|---|---|
| `scripts/run-tests.sh` → `app-a` | **16 passed**, 0 failed (0,62 s) | 1 warning deprecation Starlette `TestClient`/httpx; tidak memengaruhi hasil |
| `scripts/run-tests.sh` → `app-b` | **19 passed**, 0 failed (0,62 s) | peringatan sama |
| `python scripts/gen_proto.py` (A dan B) | OK | stub dibuat dari `contracts/capacity.proto` |
| `docker compose config --quiet` (`.env.example` dan `.env`) | OK | validasi konfigurasi Compose |
| `scripts/smoke.py` pada fresh clone (`eai-fresh-test`) | **38/38 PASS** | broker RabbitMQ + Kafka nyata, lihat 4.2 |

### 4.2 Uji broker nyata & fresh clone (2026-12-16)

Disalin ke folder baru tanpa `.env`/DB/cache, `cp .env.example .env`,
`docker compose -p eai-fresh-test up -d --build`, lalu `python3 scripts/smoke.py`:
**38/38 pengecekan PASS** (diulang, tetap 38/38). Rincian lengkap ada di
[docs/reproducibility.md](reproducibility.md). Bukti utama:

- Operator membuat workshop `Workshop Fresh Clone` (`201`, `sesi-de42aa1c`), langsung tampil di katalog A.
- Happy path: `202 PENDING` → worker B → `REGISTERED` → operator `Hadir` → event Kafka → `ATTENDED`,
  timeline `REGISTERED,ATTENDED`, `correlation_id` sama di A dan B; 2 event Kafka untuk transaksi itu.
- Penolakan operator: `REJECTED` + alasan sampai di A lewat event.
- B API dimatikan: katalog A `503 catalog_unavailable`; submit `503 capacity_check_unavailable`
  dengan `grpc_code: UNAVAILABLE`; `GRPC_DEADLINE_SECONDS=0.0001` → `grpc_code: DEADLINE_EXCEEDED`.
- Pause worker B: API B tetap hidup, queue `b.registration.commands` menampung 1 pesan dengan
  0 consumer, A tetap `PENDING`; resume → diproses menjadi `REGISTERED`.
- Duplikat: 2 salinan dikirim, B mencatat 1 registrasi dan 1 inbox untuk `message_id` itu.
- Kontrak invalid: tercatat di `failed_messages` (`schema_version command tidak didukung: 99`).
- Restart `a-api a-worker b-api b-worker`: jumlah baris registrations/outbox/inbox/processed_events/
  timeline/failed identik sebelum-sesudah; transaksi baru setelah restart tetap `REGISTERED`.
- Kafka replay: group `demo-replay-1797410977`, DB `/data/replay_read_model.db`, 5 event masuk
  `replay_events`; group utama `app-a-registration-readmodel` tetap dan offset tidak berubah.
- Auth/role: tanpa token `401`, token peserta ke endpoint operator `403`.

## 5. Uji manual end-to-end (Docker Compose)

Semua baris di bawah sudah diverifikasi pada stack fresh clone (skrip otomatis/curl); skrip
langkah manual tetap ada di README bagian 5.

| # | Skenario | Bukti yang diharapkan | Hasil |
|---|---|---|---|
| 1 | Happy path dua UI | `PENDING → REGISTERED → ATTENDED`, `correlation_id` sama | **PASS** — UI A/B HTTP 200, transisi lengkap, timeline + correlation sama, 2 event Kafka |
| 2 | B API dimatikan saat katalog | `503 catalog_unavailable`, UI error, tanpa sukses palsu | **PASS** — `503 catalog_unavailable`; pulih setelah `start b-api` |
| 3 | gRPC sukses + deadline/error | `grpc_code` tampil; deadline via `GRPC_DEADLINE_SECONDS=0.0001` | **PASS** — `UNAVAILABLE` saat B mati; `DEADLINE_EXCEEDED` dengan deadline 0.0001, keduanya HTTP 503 `capacity_check_unavailable` |
| 4 | Worker B berhenti | Command menunggu di queue; UI A tetap `PENDING`; pulih setelah start | **PASS** — lewat pause worker: queue 1 pesan/0 consumer, A `PENDING`; resume memproses jadi `REGISTERED` |
| 5 | Pesan duplikat | Satu registrasi/efek bisnis walau dikirim dua kali | **PASS** — 2 salinan, `registrations=1`, `inbox=1` |
| 6 | Kontrak invalid | Masuk `failed_messages` dengan alasan; tampil di UI operator | **PASS** — alasan `schema_version command tidak didukung: 99`, tampil di `/api/failed` |
| 7 | Kafka replay | Group `demo-replay-<ts>`, DB terpisah, group utama utuh | **PASS** — group `demo-replay-1797410977`, 5 event, DB terpisah, offset group utama tetap |
| 8 | Restart semua service | Data registrasi/timeline/outbox/inbox tetap | **PASS** — jumlah baris DB A dan B identik sebelum/sesudah, transaksi baru tetap diproses |
| 9 | Akses tidak berwenang | 401 tanpa token, 403 role salah, kontrol worker hanya operator | **PASS** — 401 tanpa token/service token, 403 token peserta di endpoint operator/pause |
| 10 | Pause/resume worker | API B tetap melayani; pesan menumpuk lalu diproses setelah resume | **PASS** — API B katalog 200 saat dijeda; pesan menumpuk lalu diproses setelah resume |
| 11 | Penolakan operator | Status `REJECTED` + alasan tampil di UI A | **PASS** — `REJECTED`, alasan `Uji penolakan E2E` + timeline `REJECTED` di A |

## 6. Keterbatasan pengujian

- Tidak ada tes beban/konkurensi nyata; validasi kapasitas hanya diuji logis dalam transaksi.
- Integrasi RabbitMQ/Kafka diverifikasi dengan skrip smoke terhadap broker nyata, bukan
  testcontainers di CI.
- Tidak ada tes UI otomatis (browser); UI diverifikasi manual/HTTP (halaman dan endpoint) serta
  skenario demo.
- SQLite satu penulis; perilaku multi-instance API tidak diuji.
- CI hanya menjalankan unit/contract test; bukti broker nyata ada di dokumen ini dan
  `docs/reproducibility.md`.
