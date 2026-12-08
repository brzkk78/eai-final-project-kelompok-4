# Panduan Operasi

Semua perintah dijalankan dari root repo (tempat `docker-compose.yml`).

## 1. Startup

```bash
cp .env.example .env
# isi SERVICE_TOKEN, AUTH_SECRET, RABBITMQ_PASSWORD, akun demo
docker compose up --build -d
docker compose ps
```

Tunggu sampai `rabbitmq` dan `kafka` sehat; `a-api`/`b-api` lalu dapat menerima trafik.
Build pertama meng-generate stub gRPC di dalam image.

Verifikasi cepat:

```bash
curl -s localhost:8000/healthz
curl -s localhost:8001/healthz
docker compose exec rabbitmq rabbitmq-diagnostics -q ping
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
```

| URL | Kegunaan |
|---|---|
| http://localhost:8000 | UI peserta |
| http://localhost:8001 | UI operator |
| http://localhost:15672 | RabbitMQ management |
| localhost:50051 | gRPC B |
| localhost:29092 | Kafka dari host |

## 2. Log dan status

```bash
docker compose logs -f a-api a-worker
docker compose logs -f b-api b-worker
docker compose ps
```

Status worker (pause, outbox pending/failed) tersedia di tab **Ringkasan & Operasional** UI B
atau `GET /api/worker/status` (butuh token operator).

## 3. Shutdown

```bash
docker compose stop            # hentikan container, data tetap
docker compose down            # hapus container & network, volume tetap
docker compose down -v         # PERINGATAN: menghapus volume database/broker
```

Jangan memakai `down -v` kecuali memang ingin memulai demo dari nol.

## 4. Pause / resume worker B

UI B → **Ringkasan & Operasional** → tombol `Jeda`/`Lanjutkan`, atau:

```bash
TOKEN=$(curl -s localhost:8001/api/login -H 'Content-Type: application/json' \
  -d '{"username":"operator","password":"operator123"}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

curl -s -X POST -H "Authorization: Bearer $TOKEN" localhost:8001/api/worker/pause
curl -s -X POST -H "Authorization: Bearer $TOKEN" localhost:8001/api/worker/resume
```

Saat dijeda, consumer RabbitMQ B berhenti mengambil pesan; API B tetap melayani katalog,
antrean, dan aksi operator. Command baru menumpuk di queue sampai resume.

## 5. Pesan gagal di B

Penyebab tipikal: kontrak command invalid (`schema_version`, field hilang), atau retry habis.
Pesan dicatat ke `failed_messages` **sebelum** ACK, sehingga tidak hilang.

```bash
curl -s -H "Authorization: Bearer $TOKEN" localhost:8001/api/failed
```

Pemulihan manual:

- Kasus invalid: perbaiki pengirim/command lalu kirim ulang; pesan failed tetap tersimpan sebagai bukti.
- Kasus sementara (retry habis): publish ulang dengan `message_id` yang sama via endpoint replay,
  atau batalkan penyebabnya lalu gunakan tombol replay di UI.

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  localhost:8001/api/failed/<failed_id>/replay
```

Replay memakai `message_id` asli sehingga inbox B menjamin efek bisnis tidak berlipat.
`replayed_at` diisi; replay kedua pada pesan yang sama ditolak `409 already_replayed`.

## 6. Outbox gagal di A

Outbox A yang gagal publish (mis. RabbitMQ mati melebihi 5 percobaan) menandai registrasi `FAILED`
dan tampil di UI A. Lihat dan pulihkan dari container A:

```bash
docker compose exec a-worker python -m app.cli list
docker compose exec a-worker python -m app.cli retry <message_id>
```

`retry` mengembalikan command ke `PENDING` dengan status registrasi terkait; dispatcher akan
mengirim ulang dengan `message_id` yang sama (B tetap dedup).

## 7. Outbox event gagal di B

Event Kafka yang gagal dikirim tampil di tab operasional (`GET /api/outbox`).
Retry dari UI atau:

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  localhost:8001/api/outbox/<event_id>/retry
```

## 8. Kafka replay (grup baru, DB terpisah)

```bash
docker compose exec -e REPLAY_DB_PATH=/data/replay_read_model.db a-worker \
  python -m app.replay
```

- Membuat consumer group `demo-replay-<timestamp>` dengan `auto_offset_reset=earliest`.
- Menulis ke `/data/replay_read_model.db`, bukan `app_a.db`.
- Grup utama `app-a-registration-readmodel` tidak pernah di-reset.

Cek grup dan isi topic:

```bash
docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh \
  --bootstrap-server localhost:9092 --list
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 --topic registration.status.changed \
  --from-beginning --max-messages 5
```

## 9. Backup dan restore SQLite

### Backup (aman saat service berjalan)

```bash
mkdir -p backup
docker compose exec b-api python -c "import sqlite3; s=sqlite3.connect('/data/app_b.db'); d=sqlite3.connect('/data/backup_b.db'); s.backup(d); d.close(); s.close()"
docker compose cp b-api:/data/backup_b.db ./backup/app_b.db

docker compose exec a-api python -c "import sqlite3; s=sqlite3.connect('/data/app_a.db'); d=sqlite3.connect('/data/backup_a.db'); s.backup(d); d.close(); s.close()"
docker compose cp a-api:/data/backup_a.db ./backup/app_a.db
```

### Restore (wajib hentikan penulis terkait)

```bash
docker compose stop a-api a-worker      # untuk DB A
docker compose run --rm --no-deps --entrypoint python \
  -v "$PWD/backup:/backup" a-api \
  -c "import shutil; shutil.copy('/backup/app_a.db', '/data/app_a.db')"
docker compose start a-api a-worker
```

Ulangi dengan `b-api b-worker` dan `b-data` untuk DB B. Setelah restore, periksa `/healthz`,
antrean UI, dan status outbox.

## 10. Rollback versi aplikasi

```bash
git fetch --tags
git checkout v1.0.0
docker compose up --build -d
```

Skema SQLite kompatibel selama kolom/tabel bersifat aditif; tetap lakukan backup sebelum rollback.
Karena tidak ada migrasi destruktif, DB hasil versi lebih baru tetap terbaca.
Jika perlu mulai bersih: hentikan service, hapus volume data terkait, lalu start ulang (seed B berjalan
otomatis saat tabel sesi kosong).

## 11. Virtual environment dan file yang tidak di-commit

- `.venv/` hanya untuk menjalankan tes lokal; jangan commit.
- `.env` berisi rahasia; jangan commit. Yang di-commit hanya `.env.example`.
- Database `*.db`, stub hasil generate (`capacity_pb2*.py`), dan `__pycache__/` di-`.gitignore`.

## 12. Troubleshooting

| Gejala | Periksa | Tindakan |
|---|---|---|
| UI A gagal memuat katalog | `docker compose ps`, log `b-api` | pastikan B sehat; A menampilkan `catalog_unavailable` bila B mati |
| Submit gagal `capacity_check_unavailable` | log `b-api`, port 50051 | pastikan gRPC server hidup; cek `grpc_code` |
| Pesan tetap `PENDING` di A | `b-worker` status, jumlah antrean RabbitMQ | start/resume worker; cek pause di UI B |
| Pesan masuk `failed_messages` | isi `last_error` | perbaiki kontrak atau replay manual |
| Event tidak sampai ke A | `GET /api/outbox` B, log `b-worker` | retry outbox; cek Kafka sehat |
| Login 401 | `.env` vs kredensial | login demo: `peserta/peserta123`, `operator/operator123` |
| RabbitMQ menolak koneksi | user/password | gunakan user dari `.env` (default `eai`), bukan `guest` |
