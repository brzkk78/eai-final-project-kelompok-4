# Kontribusi Anggota — Kelompok 4

> Isi nama/NIM dan tautan commit/PR sesuai kontribusi nyata. Bagian ini harus jujur: jangan
> mencantumkan orang yang tidak mengerjakan bagian terkait, dan jangan menggelembungkan peran.

## 1. Pembagian modul

| Anggota | Nama / NIM | Fokus utama | Berkas/fitur | Bukti uji/demo yang bisa dijelaskan |
|---|---|---|---|---|
| Ketua / Anggota 1 | _Abimanyu / 2413000017_ | **Aplikasi A**: UI peserta, FastAPI, outbox dispatcher, consumer Kafka, replay | `app-a/app/*`, `web-a/*`, `app-a/tests/*` | `app-a/tests` (16 tes), demo katalog REST, submit `PENDING`, Kafka replay |
| Anggota 2 | _Putri Victoria Vivena Damanik / 2413000007_ | **Aplikasi B**: UI operator, FastAPI, gRPC server, aturan kapasitas, aksi operator, tambah workshop | `app-b/app/*`, `web-b/*`, `app-b/tests/*` | `app-b/tests` (19 tes), demo antrean, Hadir/Tolak, form Tambah Workshop |
| Anggota 3 | _Putri Victoria Vivena Damanik / 2413000007_ | **Messaging & kontrak**: command/event, inbox/dedup, version guard, retry, failed queue, replay | `contracts/*`, `docs/messaging.md`, `app-b/app/worker.py`, `app-a/app/events.py` | demo duplikat, kontrak invalid → `failed_messages`, pause/resume, replay |
| Anggota 4 | _Abimanyu / 2413000017_ | **Infrastruktur, pengujian, dokumen**: Docker Compose, seed, skenario demo, laporan tes, README | `compose.yaml`, `app-b/seed.py`, `docs/*`, `README.md`, `scripts/*`, `.github/workflows/ci.yml` | fresh clone + readiness, restart persistence, `docs/reproducibility.md`, CI |


## 2. Alur kerja Git yang dipakai

1. Satu repo, branch `main` selalu bisa dijalankan.
2. Setiap fitur lewat branch `feat/<area>-<ringkas>` dan pull request ke `main`.
3. Minimal satu anggota lain me-review sebelum merge (bukan self-merge).
4. Commit kecil dengan pesan jelas; hindari commit berisi `.env`, `.venv`, atau database.
5. Tag rilis akhir: `final-v1.0` (annotated tag pada commit final; lihat README bagian 9).
6. Bila berpasangan, gunakan co-author trailer:
```

## 3. Pernyataan

Kami menyatakan daftar di atas mencerminkan kontribusi nyata masing-masing anggota. Jika ada
perbedaan persepsi, diselesaikan internal dan tabel diperbarui sebelum pengumpulan.
