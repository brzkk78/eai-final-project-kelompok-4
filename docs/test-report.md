# Laporan Pengujian

## 1. Lingkup

- **Unit/integration test aplikasi** (tanpa broker): kontrak command/event, aturan kapasitas,
  transisi status, idempotensi inbox, dedup event, version guard, retry/backoff, pengaturan pause,
  guard autentikasi/otorisasi, serta pemetaan error REST upstream.
- **Integrasi broker** (RabbitMQ, Kafka) tidak dijalankan di unit test; dibuktikan lewat skenario demo
  Docker Compose karena membutuhkan broker nyata dan dua proses worker.

## 2. Perintah

```bash
cd app-a
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q

cd ../app-b
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
```

Butuh Python 3.12+ (kode memakai sintaks `str | None`, `asyncio`/`aiosqlite`/`aiokafka` sesuai
`requirements-dev.txt`). `pytest.ini` mengaktifkan `asyncio_mode=auto`.

## 3. Daftar tes otomatis (33 fungsi)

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

### Aplikasi B — 17 fungsi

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

Cakupan terhadap syarat minimal (≥ 8 tes bermakna): terpenuhi — 33 fungsi, mencakup kontrak,
kapasitas/transisi, idempotensi, version guard, retry/backoff, timeout REST, dan guard auth.

## 4. Hasil eksekusi (lingkungan penyusunan)

Dieksekusi dengan Python 3.12.16 portabel dan pytest 8.4.2 (venv terpisah di `/tmp`, tidak masuk repo).

| Perintah | Hasil | Catatan |
|---|---|---|
| `pytest -q` (app-a) | **16 passed**, 0 failed (0,26 s) | 1 peringatan deprecation Starlette `TestClient`/httpx; tidak memengaruhi hasil |
| `pytest -q` (app-b) | **17 passed**, 0 failed (0,35 s) | peringatan sama |
| `python scripts/gen_proto.py` (A dan B) | OK | stub dibuat, `capacity_pb2`/`capacity_pb2_grpc` + `app.grpc_server` berhasil diimpor |
| Validasi OpenAPI | OK | kedua `contracts/openapi-*.yaml` lolos `openapi-spec-validator` |
| Validasi `docker-compose.yml` | OK | YAML terbaca; 6 service terdefinisi |
| Smoke test REST + gRPC tanpa broker | **13/13 PASS** | lihat tabel di bawah |

Smoke test menjalankan `b-api` (HTTP + gRPC) dan `a-api` sungguhan pada port lokal terpisah,
dengan database sementara:

| Cek | Hasil |
|---|---|
| Health A dan B | PASS |
| `GET /api/sessions` A → REST B (service token) | PASS, 6 sesi seed |
| `POST /api/registrations` → 202 + PENDING | PASS |
| Registrasi PENDING tersimpan di DB A | PASS |
| Detail tanpa timeline (broker tidak berjalan) | PASS |
| gRPC `NOT_FOUND` → HTTP 404 `session_not_found` | PASS |
| Validasi `seats` di luar 1..4 → 422 | PASS |
| `/v1/sessions` tanpa service token → 401 | PASS |
| Login operator B | PASS |
| Command belum diproses tanpa worker | PASS |
| Aksi operator untuk transaksi yang belum ada di B → 404 | PASS |

**Yang belum dieksekusi di mesin penyusunan:** integrasi RabbitMQ/Kafka nyata dan skenario Docker
Compose, karena Docker/broker tidak tersedia. Bagian 5 harus dijalankan saat demo untuk mengisi bukti.
Klaim “PASS” di bagian 5 hanya boleh diisi setelah benar-benar dijalankan.

## 5. Uji manual end-to-end (Docker Compose)

Isi kolom hasil saat demo. Skrip lengkap ada di README bagian 5.

| # | Skenario | Bukti yang diharapkan | Hasil |
|---|---|---|---|
| 1 | Happy path dua UI | `PENDING → REGISTERED → ATTENDED`, `correlation_id` sama | _isi_ |
| 2 | B API dimatikan saat katalog | `503 catalog_unavailable`, UI error, tanpa sukses palsu | _isi_ |
| 3 | gRPC sukses + deadline/error | `grpc_code` tampil; deadline via `GRPC_DEADLINE_SECONDS=0.0001` | _isi_ |
| 4 | Worker B berhenti | Command menunggu di queue; UI A tetap `PENDING`; pulih setelah start | _isi_ |
| 5 | Pesan duplikat | Satu registrasi/efek bisnis walau dikirim dua kali | _isi_ |
| 6 | Kontrak invalid | Masuk `failed_messages` dengan alasan; tampil di UI operator | _isi_ |
| 7 | Kafka replay | Group `demo-replay-<ts>`, DB terpisah, group utama utuh | _isi_ |
| 8 | Restart semua service | Data registrasi/timeline/outbox/inbox tetap | _isi_ |
| 9 | Akses tidak berwenang | 401 tanpa token, 403 role salah, kontrol worker hanya operator | _isi_ |
| 10 | Pause/resume worker | API B tetap melayani; pesan menumpuk lalu diproses setelah resume | _isi_ |
| 11 | Penolakan operator | Status `REJECTED` + alasan tampil di UI A | _isi_ |

## 6. Keterbatasan pengujian

- Tidak ada tes beban/konkurensi nyata; validasi kapasitas hanya diuji logis dalam transaksi.
- Integrasi RabbitMQ/Kafka diverifikasi secara manual (bukan testcontainers).
- Tidak ada tes UI otomatis; UI diverifikasi manual lewat skenario demo.
- SQLite satu penulis; perilaku multi-instance API tidak diuji.
