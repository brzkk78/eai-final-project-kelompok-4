# Arsitektur — Kelompok 4

## 1. Tujuan

Mendemonstrasikan satu proses bisnis lintas dua aplikasi dengan empat mekanisme integrasi wajib
(REST, gRPC, RabbitMQ, Kafka) beserta pola reliabilitas minimum: outbox, inbox/dedup, retry terbatas,
failed queue + pemulihan manual, version guard, dan consumer group replay terpisah.

## 2. Komponen

| Komponen | Tanggung jawab | Teknologi |
|---|---|---|
| `a-api` | UI peserta, katalog via REST, pre-check via gRPC, simpan pending + outbox, query read model | FastAPI, SQLite |
| `a-worker` | Dispatcher outbox → RabbitMQ, consumer Kafka → read model/timeline | aio-pika, aiokafka |
| `b-api` | UI operator, sumber kebenaran sesi/registrasi, gRPC server, aksi operator | FastAPI, SQLite, grpcio |
| `b-worker` | Consumer command RabbitMQ (pause/resume), dispatcher outbox → Kafka | aio-pika, aiokafka |
| `rabbitmq` | Command queue durable + retry + failed handling | RabbitMQ 3.13 |
| `kafka` | Event log status untuk read model dan replay | Kafka 3.7 (KRaft, 1 node) |

Database terpisah: volume `a-data` dan `b-data`. Tidak ada akses DB lintas aplikasi.

## 3. Model data

### A (`/data/app_a.db`)

- `registrations` — data peserta + status tampilan (`PENDING|REGISTERED|REJECTED|ATTENDED|FAILED`),
  `aggregate_version` hasil event B, `correlation_id`, `session_title` snapshot.
- `outbox_commands` — command `RegisterParticipant`; status `PENDING|SENT|FAILED`, `attempts`,
  `next_attempt_at`, `last_error`.
- `processed_events` — dedup `event_id` + jejak event `applied|stale`.
- `timeline` — read model riwayat status untuk UI detail.
- `replay_events` — hanya untuk demo replay (DB terpisah).

### B (`/data/app_b.db`)

- `sessions` — judul, pemateri, ruang, jadwal, kapasitas, status `OPEN|CLOSED`.
- `registrations` — sumber kebenaran; unik per `transaction_id`, `aggregate_version` mulai 1.
- `inbox_messages` — dedup `message_id` + hasil pemrosesan.
- `outbox_events` — event `registration.status.changed`; status/attempt/backoff.
- `failed_messages` — pesan invalid/retry habis, disimpan **sebelum** ACK; `replayed_at`.
- `worker_control` — flag pause/resume consumer (default aktif).

## 4. Happy path

```mermaid
sequenceDiagram
  autonumber
  participant U as Browser A (peserta)
  participant A as A API
  participant B as B API
  participant G as B gRPC
  participant Q as RabbitMQ
  participant BW as B worker
  participant K as Kafka
  participant AW as A worker

  U->>A: GET /api/sessions
  A->>B: GET /v1/sessions (timeout 2s, service token)
  B-->>A: 200 {items}
  A-->>U: katalog
  U->>A: POST /api/registrations
  A->>G: CheckSessionCapacity(session, seats) deadline 1.5s
  G-->>A: available
  A->>A: TX: registrasi PENDING + outbox command
  A-->>U: 202 {transaction_id}
  A->>Q: publish command (publisher confirm)
  Q->>BW: deliver command
  BW->>BW: TX: cek inbox, validasi kapasitas, simpan registrasi + inbox + outbox event
  BW-->>Q: ACK setelah commit
  BW->>K: publish event (key = transaction_id)
  K->>AW: consume event
  AW->>AW: TX: dedup event_id + version guard + update read model/timeline
  AW->>K: commit offset setelah commit DB
  U->>A: GET /api/registrations/{id} (polling 3s)
  A-->>U: status + timeline
  participant O as Browser B (operator)
  O->>B: POST /api/registrations/{id}/attend
  B->>B: TX: update status v+1 + outbox event
  B-->>O: 200
  B->>K: publish event ATTENDED
  K->>AW: event v2
  AW->>AW: apply v2 (v1 tidak menimpa v2 dan sebaliknya)
```

## 5. Konsistensi dan kegagalan

| Titik gagal | Perilaku | Bukti |
|---|---|---|
| B mati saat katalog | A `503 catalog_unavailable`, UI error | skenario demo 2 |
| Deadline/error gRPC | A `503 capacity_check_unavailable` + `grpc_code`; UI tidak sukses | skenario demo 3 |
| Publish command gagal | Outbox tetap `PENDING`, `attempts` bertambah, backoff 1→2→4… maks 60s, maks 5; habis → `FAILED` + UI | `app-a/app/outbox.py` |
| Worker B mati saat command masuk | Pesan tersimpan di queue durable; diproses setelah worker hidup | skenario demo 4 |
| Pesan duplikat | `inbox_messages.message_id` unik; efek bisnis sekali | skenario demo 5 |
| Kontrak invalid / retry habis | `failed_messages` + alasan + attempt; replay manual operator | skenario demo 6 |
| Publish event gagal | Outbox B retry/backoff; habis → `FAILED`, bisa di-retry dari UI operator | tab Operasional |
| Event Kafka duplikat | A dedup `event_id`; event lebih tua ditolak | `app-a/app/events.py` |
| Crash setelah publish sebelum tandai SENT | Duplikasi event; A tetap dedup; outbox retry | dijelaskan di messaging.md |
| Restart | SQLite + volume; offset Kafka di-commit setelah DB; outbox/inbox pulih | skenario demo 8 |
| Consumer Kafka error tak terduga | Offset tidak di-commit; consumer di-restart dari offset terakhir | `app-a/app/consumer.py` |
| Akses tanpa token / role salah | 401/403; kontrol worker hanya operator | skenario demo 9 |

**Batas jujur:** sistem ini at-least-once, bukan exactly-once lintas database dan broker.
Yang dijamin adalah efek bisnis idempoten (inbox/unique constraint) dan read model yang
tidak menimpa versi lebih baru.

## 6. State machine registrasi

```text
A: PENDING ──event v1 REGISTERED──▶ REGISTERED ──event v2 ATTENDED──▶ ATTENDED
   │                                   └──────event v2 REJECTED──▶ REJECTED
   ├──event v1 REJECTED──▶ REJECTED
   └──outbox gagal total──▶ FAILED (bisa di-reset manual → PENDING)
B: REGISTERED ──operator attend──▶ ATTENDED
   REGISTERED ──operator reject──▶ REJECTED
```

`aggregate_version` selalu naik pada perubahan status; A hanya menerapkan event dengan versi lebih besar.

## 7. Keputusan desain

- **Command vs event dipisah broker**: RabbitMQ untuk kerja yang butuh ACK/retry; Kafka untuk log event
  yang bisa di-replay.
- **Snapshot di A**: judul/jadwal sesi disimpan saat submit agar UI tetap informatif walau B sempat mati.
- **Pre-check bukan reservasi**: keputusan kapasitas final di `BEGIN IMMEDIATE` B; mencegah race.
- **Pause/resume** hanya menahan consumer RabbitMQ; API B tetap melayani, dan status pause terlihat operator.
- **Worker terpisah dari API** memudahkan demo kegagalan tanpa mematikan API; dua aplikasi tetap dua
  image/service dengan UI, backend, dan DB sendiri.
- **Replay** memakai consumer group baru + DB read model terpisah untuk menghindari reset group utama.
- **Kafka key = transaction_id** memastikan semua event satu transaksi berada di partisi yang sama.
