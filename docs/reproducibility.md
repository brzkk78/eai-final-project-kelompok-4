# Reproduksibilitas — Fresh Clone & Pengujian Broker Nyata

Dokumen ini mencatat lingkungan, commit, perintah, hasil, dan kendala saat menguji ulang
repo dari kondisi bersih (mengikuti bagian 5 dan 8 panduan deployment).

## 1. Lingkungan pengujian

| Komponen | Versi / detail |
|---|---|
| Tanggal uji | 2026-12-16 |
| OS | macOS 15.8.3 (build 24H241), Darwin 24.6.0, arm64 (Apple Silicon) |
| Docker Engine | 29.10.1 (Docker Desktop) |
| Docker Compose | v5.8.1 |
| Python (tes) | 3.12.16 di image `python:3.12-slim`; `pytest` dari `requirements-dev.txt` (`>=8.2,<9.0`) |
| RabbitMQ | `rabbitmq:3.13.7-management` (container healthy, `rabbitmq-diagnostics -q ping` → Pong) |
| Kafka | `apache/kafka:3.7.1`, KRaft single-node (`kafka:9092` internal, `localhost:29092` host) |
| Kafka UI | `provectuslabs/kafka-ui:v0.7.2` |
| Commit dasar | `a98528f2d34e19fabeab7ec68bf08f594414b4c0` (`v1.0.0`, rilis awal) |
| Commit final yang diuji | perubahan pada working tree di atas commit dasar (fitur Tambah Workshop, `kafka-ui`, `compose.yaml`, `.env.example`, docs, tes, CI, skrip smoke). Setelah di-commit, tag `final-v1.0` menunjuk commit tersebut; isi SHA lengkap dengan `git rev-parse "final-v1.0^{commit}"`. |

Catatan SHA: dokumen ini ikut di-commit bersama perubahan lain, sehingga SHA commit final tidak
bisa ditulis ke dalam commit itu sendiri. SHA final yang diserahkan adalah output
`git rev-parse "final-v1.0^{commit}"` dan dicatat di README bagian 9 + LMS.

## 2. Fresh clone (folder baru, tanpa file dari laptop pembuat)

Karena folder kerja utama masih berisi perubahan yang belum di-commit, pengujian menyalin isi
repo tanpa `.git`, `.env`, database, cache, dan stub gRPC ke folder baru
`/tmp/eai-fresh-clone-test` (setara `git clone` pada commit final), lalu menjalankan:

```bash
cp .env.example .env
docker compose config --quiet                 # OK, tanpa error
docker compose -p eai-fresh-test up -d --build
```

`-p eai-fresh-test` dipakai agar named volume lama milik project `eai-final-group4` tidak
tersentuh. Semua build image A/B dan generate stub gRPC dari `contracts/capacity.proto` berhasil
di dalam image.

### Kesiapan sistem (bukan sekadar container running)

| Pemeriksaan | Hasil |
|---|---|
| `docker compose -p eai-fresh-test ps` | `rabbitmq`, `kafka` healthy; `a-api`, `b-api` healthy setelah healthcheck (curl healthz `ok`) |
| `curl -s localhost:8000/healthz` dan `:8001/healthz` | `status: ok` untuk app-a dan app-b |
| `docker compose -p eai-fresh-test exec -T rabbitmq rabbitmq-diagnostics -q ping` | `Ping succeeded` |
| `rabbitmqctl list_queues name messages consumers` | `b.registration.commands 0 1` (1 consumer = worker B aktif) |
| `docker compose -p eai-fresh-test logs --tail 100 a-worker b-worker` | `dispatcher terhubung ke RabbitMQ`, `worker B terhubung`, `worker aktif`, `dispatcher event terhubung ke Kafka`, `consumer Kafka terhubung` |
| Seed B | 6 sesi sintetis (`sesi-01`..`sesi-06`) + 6 registrasi seed tersedia di katalog A via REST B |
| UI A / UI B | HTTP 200 di `:8000` dan `:8001`; UI dari `web-a/` dan `web-b/` disajikan same-origin oleh backend masing-masing (Kafka UI terdefinisi di `:8080`) |

## 3. Tes otomatis (unit/contract, tanpa broker)

```bash
docker run --rm -v "$PWD":/work -w /work python:3.12-slim \
  bash -c 'pip install -q -r app-a/requirements-dev.txt -r app-b/requirements-dev.txt && PYTHON=python ./scripts/run-tests.sh'
```

| Suite | Hasil |
|---|---|
| `app-a` (16 fungsi) | **16 passed**, 1 warning, 0.62 s |
| `app-b` (19 fungsi) | **19 passed**, 1 warning, 0.62 s |
| `scripts/gen_proto.py` (A & B) | stub gRPC berhasil dibuat |

Warning yang muncul hanya `StarletteDeprecationWarning` dari `TestClient`/`httpx`; tidak
memengaruhi hasil. CI `.github/workflows/ci.yml` menjalankan tes unit yang sama di GitHub Actions
(pada push/PR ke `main`), tanpa broker.

## 4. Uji broker nyata (`scripts/smoke.py`)

Dijalankan dari root repo terhadap stack fresh clone:

```bash
COMPOSE_PROJECT=eai-fresh-test python3 scripts/smoke.py
```

Hasil: **38/38 pengecekan PASS** (diulang pada run berikutnya juga 38/38 PASS). Ringkasan bukti:

| Area | Hasil yang teramati |
|---|---|
| REST A→B + fitur operator | Operator membuat workshop `Workshop Fresh Clone` → `201`, id `sesi-de42aa1c`; langsung muncul di katalog A |
| Happy path | Submit A → `202 PENDING`; worker B memproses → A `REGISTERED`; operator B `Hadir` → event Kafka → A `ATTENDED`; timeline `REGISTERED,ATTENDED`; `correlation_id` `e2e-corr-001` sama di A dan B |
| Kafka | Topic `registration.status.changed` berisi 2 event untuk transaksi yang sama (REGISTERED & ATTENDED), key `transaction_id` |
| Penolakan operator | `POST /api/registrations/{id}/reject` → `REJECTED`; alasan `Uji penolakan E2E` + event `REJECTED` tampil di A |
| B API mati | Katalog A → `503 catalog_unavailable`; submit A → `503 capacity_check_unavailable` dengan `grpc_code: UNAVAILABLE`; pulih setelah `start b-api` |
| gRPC deadline | `GRPC_DEADLINE_SECONDS=0.0001` + recreate `a-api` → submit `503 capacity_check_unavailable`, `grpc_code: DEADLINE_EXCEEDED`; setelah restore default katalog `200` |
| Pause/resume worker B | Pause → API B tetap melayani; transaksi baru `202 PENDING`; queue `b.registration.commands` = 1 pesan, 0 consumer; resume → pesan diproses, A `REGISTERED`, queue kembali 0 pesan/1 consumer |
| Duplikat | `demo_publish --mode duplicate` mengirim 2 salinan; B hanya punya 1 registrasi (`registrations=1`) dan 1 baris inbox untuk `message_id` tersebut |
| Kontrak invalid | `demo_publish --mode invalid` → tercatat di `failed_messages` dengan alasan `schema_version command tidak didukung: 99`, terlihat di `GET /api/failed` |
| Restart aplikasi | `docker compose restart a-api a-worker b-api b-worker` → jumlah baris DB identik sebelum/sesudah (fresh run: A registrations 2, outbox 2, processed_events 3, timeline 3; B registrations 9, inbox 3, outbox 13, failed 1); transaksi baru setelah restart tetap `REGISTERED` |
| Kafka replay | `REPLAY_DB_PATH=/data/replay_read_model.db python -m app.replay` → group baru `demo-replay-1797410977`, DB terpisah, 5 event masuk `replay_events`; group utama `app-a-registration-readmodel` tetap ada dan offset-nya tidak berubah |
| Auth/role | Tanpa token `401`; token peserta ke endpoint operator `403`; service token salah/tanpa `401` |

Catatan: `scripts/smoke.py` menulis data demo (workshop, registrasi, failed message, DB replay).
Untuk pengujian bersih, jalankan pada project Compose baru (`COMPOSE_PROJECT=...`) seperti di atas,
lalu bersihkan project uji tersebut.

## 5. Kendala dan hal yang perlu diketahui

- **CLI Docker Desktop tidak ada di PATH** pada Mac ini; perintah memakai
  `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"` (ditambahkan di
  troubleshooting README/operations).
- **Unduhan pertama butuh internet**: fresh `up --build` mengunduh image
  `rabbitmq:3.13.7-management` (dan image lain bila belum ada di cache). Setelah ter-cache,
  build/start berikutnya cepat.
- **Log awal aiokafka**: saat Kafka baru start, `a-worker` sempat mencatat
  `Topic ... not found` / `GroupCoordinatorNotAvailableError` beberapa ratus milidetik sebelum
  topic/coordinator siap; consumer melakukan retry dan akhirnya `consumer Kafka terhubung`.
  Kriteria siap harus memeriksa log akhir dan status worker, bukan satu baris log awal.
- **Named volume RabbitMQ menyimpan user lama**: mengubah kredensial di `.env` tidak mengubah
  user di volume lama. Solusi: `docker compose up -d --force-recreate a-api a-worker b-api b-worker`
  setelah user broker sesuai, atau mulai dari project/volume baru. Untuk fresh clone gunakan
  `-p <nama-baru>` agar tidak memakai volume lama.
- **Port host dipakai default** (`8000`, `8001`, `50051`, `5672`, `15672`, `29092`, `8080`);
  stack lama dihentikan dulu atau gunakan override port di `.env` (`A_API_PORT`, dst.).
  Kafka host listener meng-advertise `localhost:29092`; container memakai `kafka:9092`.
- **Offline/CI**: CI hanya menjalankan unit/contract test tanpa broker; bukti integrasi broker
  nyata adalah hasil `scripts/smoke.py` di dokumen ini dan `docs/test-report.md`.
- **Data asli aman**: volume project `eai-final-group4` tidak dihapus saat uji fresh clone;
  pembersihan hanya dilakukan pada project uji `eai-fresh-test`.
