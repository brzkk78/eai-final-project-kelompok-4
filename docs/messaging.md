# Skema Command, Event, dan Konfigurasi Messaging

Dokumen ini adalah sumber kebenaran untuk kontrak pesan. Implementasi:
`app-a/app/outbox.py` (envelope command), `app-b/app/service.py` (validasi + event),
`app-a/app/events.py` (validasi event).

## 1. Nama resource

| Resource | Nilai |
|---|---|
| Exchange (command) | `eai.commands` (direct, durable) |
| Queue command | `b.registration.commands` (durable) |
| Routing key | `RegisterParticipant` |
| Topic event | `registration.status.changed` (auto-create; 1 partisi di compose demo) |
| Consumer group (utama) | `app-a-registration-readmodel` |
| Consumer group replay | `demo-replay-<unix-timestamp>` |
| Key pesan Kafka | `transaction_id` |

## 2. Envelope command (A → B)

```json
{
  "message_id": "0a1f6c1e-8f43-4a2e-9e6e-2b1f0a7c9d11",
  "type": "RegisterParticipant",
  "schema_version": 1,
  "correlation_id": "c7a4f0c2-2f3a-4c41-8bd0-7f0b6f2a9c33",
  "transaction_id": "t9e1d8a7-1111-4b2c-8a3d-5e6f7a8b9c0d",
  "occurred_at": "2026-12-15T03:21:44.512Z",
  "data": {
    "registration_id": "t9e1d8a7-1111-4b2c-8a3d-5e6f7a8b9c0d",
    "session_id": "sesi-01",
    "participant_name": "Rani Putri",
    "participant_email": "rani@example.com",
    "seats": 1
  }
}
```

### Aturan validasi B (`validate_command`)

1. `type == "RegisterParticipant"`, `schema_version == 1`.
2. `message_id`, `correlation_id`, `transaction_id`, `occurred_at`, `data` wajib ada dan tidak kosong.
3. `data.registration_id == transaction_id` — jaminan idempotensi satu transaksi = satu registrasi.
4. `registration_id`, `session_id`, `participant_name`, `participant_email` wajib.
5. `seats` dapat dikonversi ke integer dan berada pada 1..4.

Pelanggaran → `PermanentCommandError`; pesan dicatat ke `failed_messages` sebelum ACK.

### Semantik B

- Kunci idempotensi: `message_id` (inbox). Jika sudah ada, kembalikan hasil tersimpan tanpa efek baru.
- Pagar kedua: `registrations.transaction_id` unik.
- Keputusan kapasitas dilakukan **di dalam transaksi** (`BEGIN IMMEDIATE`):
  `capacity - SUM(seats)` untuk status `REGISTERED`/`ATTENDED`; tolak bila status sesi bukan `OPEN`
  atau sisa kursi kurang.
- Hasil (status `REGISTERED`/`REJECTED`, alasan, sisa kursi) disimpan ke `inbox_messages.result`
  dan di-ACK hanya setelah commit.

## 3. Envelope event (B → A)

```json
{
  "event_id": "5c8c0b1e-4b57-4d38-8a0b-5c0f2c2e1d44",
  "type": "registration.status.changed",
  "schema_version": 1,
  "correlation_id": "c7a4f0c2-...",
  "transaction_id": "t9e1d8a7-...",
  "occurred_at": "2026-12-15T03:21:46.002Z",
  "aggregate_type": "registration",
  "aggregate_id": "t9e1d8a7-...",
  "aggregate_version": 1,
  "data": {
    "registration_id": "t9e1d8a7-...",
    "session_id": "sesi-01",
    "status": "REGISTERED",
    "previous_status": null,
    "reason": null,
    "seats": 1,
    "participant_name": "Rani Putri",
    "participant_email": "rani@example.com",
    "attended_at": null,
    "changed_by": "system"
  }
}
```

`data.status` ∈ `{REGISTERED, REJECTED, ATTENDED}`. `aggregate_version` naik monoton per registrasi.
Snapshot judul/jadwal sesi tidak dikirim lewat event; A sudah menyimpannya saat submit.

### Aturan validasi A (`validate_event`)

1. Field wajib: `event_id`, `type`, `schema_version`, `correlation_id`, `transaction_id`,
   `occurred_at`, `aggregate_id`, `aggregate_version`, `data`.
2. `schema_version == 1`; `type == "registration.status.changed"`.
3. `data.status` salah satu status yang diizinkan; `aggregate_version` dapat dikonversi ke integer.
4. `transaction_id` harus sama dengan id registrasi lokal yang dibuat A.

Hasil pemrosesan: `applied`, `duplicate` (event_id sudah ada), `stale`
(`aggregate_version <= aggregate_version` lokal), `unknown_transaction` (registrasi tak dikenal —
event diabaikan; tidak membuat baris baru).
`duplicate`/`stale` tetap di-commit dan dicatat agar replay tidak memutar ulang efek.

## 4. Delivery semantics & retry

### Command (RabbitMQ)

- Persistent message, publisher confirm dari A sebelum outbox ditandai `SENT`.
- B meng-ACK **setelah** commit transaksi.
- Retry aplikasi untuk error sementara: header `x-retry-count`, pesan dipublikasikan ulang lalu
  pesan lama di-ACK, dengan backoff `min(60, 2^n)` detik. Budget consumer B
  `B_MAX_CONSUMER_RETRIES` (default **3**, sengaja berbeda dari budget outbox A yang 5).
  Saat budget habis, pesan dicatat ke `failed_messages` **sebelum** di-ACK.
- Jika republish retry sendiri gagal, pesan di-`nack(requeue=True)` agar tidak hilang.
- Invalid kontrak tidak di-retry.
- Replay manual: operator memilih pesan failed lalu memanggil endpoint replay; pesan dipublikasikan ulang
  dengan `message_id` asli sehingga inbox B tetap menjamin idempotensi.

### Event (Kafka)

- Producer `acks=all`, `send_and_wait`; key = `transaction_id`.
- Outbox B: status `PENDING → SENT`, `attempts`, `next_attempt_at`, budget
  `B_MAX_PUBLISH_ATTEMPTS` (default 5); habis → `FAILED` dan bisa di-retry manual dari UI operator
  (kembali ke `PENDING`).
- Consumer A: `enable_auto_commit=False`, commit offset setelah DB commit; error tak terduga
  melempar exception sehingga consumer reconnect dan memutar dari offset terakhir.

## 5. Replay Kafka (tanpa reset group utama)

```bash
docker compose exec -e REPLAY_DB_PATH=/data/replay_read_model.db a-worker \
  python -m app.replay
```

- Grup baru `demo-replay-<timestamp>` dengan `auto_offset_reset="earliest"`.
- Database read model terpisah (`replay_events`), tidak menyentuh `app_a.db`.
- Grup utama `app-a-registration-readmodel` tidak pernah di-reset; consumer utama tetap manual commit.

## 6. Invarian

- `transaction_id` = id registrasi di A dan di B = key Kafka.
- Semua event satu transaksi berada pada partisi yang sama (key = `transaction_id`; dengan 1 partisi
  hal ini otomatis, dan tetap benar bila partisi ditambah).
- Satu `message_id` maksimal berefek sekali; satu `event_id` maksimal berefek sekali.
- Event dengan `aggregate_version` lebih kecil/sama tidak pernah menimpa state yang lebih baru.
- `PENDING` di A hanya berarti "command belum dikonfirmasi terkirim"; jangan tampilkan seolah sukses.
