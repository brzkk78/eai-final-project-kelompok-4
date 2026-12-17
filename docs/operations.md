# Panduan Operasi

Semua perintah dijalankan dari root repo (tempat `compose.yaml`).

## 1. Startup

```bash
cp .env.example .env
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail 100
```

`.env.example` berisi kredensial demo lokal yang langsung bisa dipakai; ganti `SERVICE_TOKEN`,
`AUTH_SECRET`, dan `RABBITMQ_PASSWORD` untuk pemakaian nyata. Build pertama meng-generate stub
gRPC di dalam image dan mengunduh image/dependency (butuh internet).

### Kriteria sistem siap

Tunggu sampai `rabbitmq`, `kafka`, `a-api`, dan `b-api` berstatus `healthy` di `docker compose ps`,
lalu verifikasi broker, API, dan worker:

```bash
curl -s localhost:8000/healthz
curl -s localhost:8001/healthz
docker compose exec rabbitmq rabbitmq-diagnostics -q ping
docker compose exec rabbitmq rabbitmqctl list_queues name messages consumers
docker compose exec kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker compose logs --tail 100 a-worker b-worker
```

Sistem siap jika:
- kedua `/healthz` mengembalikan `status: ok`;
- `rabbitmq-diagnostics -q ping` mengembalikan `Pong`;
- queue `b.registration.commands` punya `consumers = 1` (worker B aktif dan tidak dijeda);
- log `a-worker`/`b-worker` memuat `terhubung` (RabbitMQ/Kafka) dan `worker aktif`;
- di UI B → **Ringkasan & Operasional**, kontrol worker menampilkan status dan jumlah command diproses.

API sengaja tetap hidup walau broker belum siap; worker/dispatcher melakukan retry koneksi
dengan jeda beberapa detik sampai broker tersedia.

| URL | Kegunaan |
|---|---|
| http://localhost:8000 | UI peserta |
| http://localhost:8001 | UI operator |
| http://localhost:8000/docs dan :8001/docs | OpenAPI |
| http://localhost:15672 | RabbitMQ management (default demo `admin`/`admin`) |
| http://localhost:8080 | Kafka UI |
| localhost:50051 | gRPC B dari host (`b-api:50051` di network Compose) |
| localhost:29092 | Kafka dari host (`kafka:9092` di network Compose) |

## 2. Log dan status

```bash
docker compose logs -f a-api a-worker
docker compose logs -f b-api b-worker
docker compose ps
```

Status worker (pause, outbox pending/failed) tersedia di tab **Ringkasan & Operasional** UI B
atau `GET /api/worker/status` (butuh token operator).

## 3. Shutdown, restart, dan reset data demo

```bash
docker compose stop            # hentikan container, data/volume tetap
docker compose start           # nyalakan lagi
docker compose restart a-api a-worker b-api b-worker
```

- Untuk perubahan image/config: `docker compose up -d --build`.
- Untuk menerapkan perubahan `.env` ke container yang sudah ada:
  `docker compose up -d --force-recreate a-api a-worker b-api b-worker`.
- **Jangan** memakai `docker compose down -v` sebagai shutdown rutin: perintah itu menghapus volume
  `a-data`, `b-data`, `rabbitmq-data`, `kafka-data`.
- **Reset data demo secara eksplisit** hanya jika memang diinginkan: backup dulu (bagian 9),
  lalu hentikan dan hapus volume secara sadar:
  ```bash
  docker compose down -v
  docker compose up -d --build   # seed.py B mengisi ulang fixture sintetis
  ```
- Untuk uji fresh clone tanpa menyentuh volume pekerjaan utama, gunakan nama project Compose baru:
  ```bash
  docker compose stop
  docker compose -p eai-fresh-clone up -d --build
  # selesai uji:
  docker compose -p eai-fresh-clone down -v   # hanya volume uji baru
  docker compose start
  ```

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
git checkout final-v1.0     # atau v1.0.0 untuk rilis awal
docker compose up --build -d
```

Skema SQLite kompatibel selama kolom/tabel bersifat aditif; tetap lakukan backup sebelum rollback.
Karena tidak ada migrasi destruktif, DB hasil versi lebih baru tetap terbaca.
Jika perlu mulai bersih: hentikan service, backup, lalu reset eksplisit seperti bagian 3
(seed B berjalan otomatis saat tabel sesi kosong).

## 11. Virtual environment dan file yang tidak di-commit

- `.venv/` hanya untuk menjalankan tes lokal; jangan commit.
- `.env` berisi rahasia; jangan commit. Yang di-commit hanya `.env.example`.
- Database `*.db`, stub hasil generate (`capacity_pb2*.py`), dan `__pycache__/` di-`.gitignore`.

## 12. Troubleshooting

| Gejala | Periksa | Tindakan |
|---|---|---|
| `docker: command not found` di macOS | PATH Docker Desktop | `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"` atau aktifkan Docker Desktop CLI di Settings |
| UI A gagal memuat katalog | `docker compose ps`, log `b-api` | pastikan B sehat; A menampilkan `catalog_unavailable` bila B mati |
| Submit gagal `capacity_check_unavailable` | log `b-api`, port 50051 | pastikan gRPC server hidup; cek `grpc_code` |
| Pesan tetap `PENDING` di A | status `b-worker`, jumlah antrean RabbitMQ | start/resume worker; cek pause di UI B; pastikan `consumers=1` |
| Worker log `ACCESS_REFUSED` | user/password RabbitMQ | samakan `.env` dengan user broker; setelah mengubah `.env`, `docker compose up -d --force-recreate a-api a-worker b-api b-worker` (volume RabbitMQ lama menyimpan user lama) |
| Perubahan `.env` tidak berefek | env container lama | `docker compose up -d --force-recreate <service>` |
| Perubahan UI/CSS tidak muncul | cache browser / image lama | `docker compose up -d --build b-api` atau `a-api`, lalu hard refresh (`Cmd+Shift+R`) |
| Pesan masuk `failed_messages` | isi `last_error` | perbaiki kontrak atau replay manual |
| Event tidak sampai ke A | `GET /api/outbox` B, log `b-worker` | retry outbox; cek Kafka sehat |
| Login 401 | `.env` vs kredensial | login demo: `peserta/peserta123`, `operator/operator123` |
| RabbitMQ menolak koneksi | user/password | gunakan user dari `.env` (default `admin`), bukan `guest` |
| Port host bentrok | `docker compose ps`, port terpakai | hentikan stack lain atau set `A_API_PORT`/`B_API_PORT`/`RABBITMQ_AMQP_PORT`/`KAFKA_HOST_PORT` dst. di `.env` |
