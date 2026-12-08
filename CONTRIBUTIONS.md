# Kontribusi Anggota — Kelompok 4

> Isi nama/NIM sesuai kontribusi nyata. Bagian ini harus jujur: jangan mencantumkan orang yang tidak
> mengerjakan bagian terkait, dan jangan menggelembungkan peran.

## 1. Pembagian modul (usulan)

| Anggota | Nama / NIM | Fokus utama | Berkas/bukti |
|---|---|---|---|
| Ketua / Anggota 1 | _isi_ | **Aplikasi A**: UI peserta, FastAPI, outbox dispatcher, consumer Kafka, replay | `app-a/app/*`, `app-a/static/*`, `app-a/tests/*` |
| Anggota 2 | _isi_ | **Aplikasi B**: UI operator, FastAPI, gRPC server, aturan kapasitas, aksi operator | `app-b/app/*`, `app-b/static/*`, `app-b/tests/*` |
| Anggota 3 | _isi_ | **Messaging & kontrak**: command/event, inbox/dedup, version guard, retry, failed queue, replay | `contracts/*`, `docs/messaging.md`, `app-b/app/worker.py`, `app-a/app/events.py` |
| Anggota 4 | _isi_ | **Infrastruktur, pengujian, dokumen**: Docker Compose, seed, skenario demo, laporan tes, README | `docker-compose.yml`, `app-b/seed.py`, `docs/*`, `README.md` |

Semua anggota wajib memahami alur end-to-end (REST → gRPC → RabbitMQ → Kafka) karena akan ditanya saat demo.

## 2. Matriks kontribusi (isi persentase/commit)

| Anggota | Commit utama | PR/branch | Bagian yang diuji sendiri | Catatan |
|---|---|---|---|---|
| _isi_ | _sha/tag_ | `feat/app-a-*` | katalog, submit, timeline | |
| _isi_ | _sha/tag_ | `feat/app-b-*` | antrean, hadir/tolak | |
| _isi_ | _sha/tag_ | `feat/messaging-*` | duplikat, replay, invalid | |
| _isi_ | _sha/tag_ | `chore/deploy-*` | compose, restart, backup | |

## 3. Alur kerja Git yang dipakai

1. Satu repo, branch `main` selalu bisa dijalankan.
2. Setiap fitur lewat branch `feat/<area>-<ringkas>` dan pull request ke `main`.
3. Minimal satu anggota lain me-review sebelum merge (bukan self-merge).
4. Commit kecil dengan pesan jelas; hindari commit berisi `.env`, `.venv`, atau database.
5. Tag rilis akhir: `v1.0.0`; catat SHA final di README bagian artefak.
6. Bila berpasangan, gunakan co-author trailer:

```text
Co-authored-by: Nama Anggota <email@example.com>
```

## 4. Pernyataan

Kami menyatakan daftar di atas mencerminkan kontribusi nyata masing-masing anggota. Jika ada
perbedaan persepsi, diselesaikan internal dan tabel diperbarui sebelum pengumpulan.

Tanggal: _isi_

Tanda tangan (opsional): _isi_
