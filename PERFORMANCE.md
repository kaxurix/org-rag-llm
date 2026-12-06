# Verifikasi latensi dan jawaban

Pengujian lokal pada 19 Oktober 2026 melalui POST /ask, setelah model dimuat.

| Pertanyaan | Waktu klien | Mode |
| --- | ---: | --- |
| Siapa yang akan menjadi juri? | 0.068 detik | source_match |
| Jelaskan status juri pada rapat ke-4 secara singkat. | 21.182 detik | ollama |
| Apa perkembangan sponsor terbaru? | 10.324 detik | ollama |

Pertanyaan juri yang sebelumnya menunggu sekitar 90,9 detik kini mengambil pernyataan eksplisit rapat 7 Oktober, halaman 12: Pak Ihsan sudah fiks, sedangkan kehadiran Pak Irham belum pasti. Mode source_match menyatakan bahwa model tidak dipanggil; hasil ini tidak diklaim sebagai inferensi AI.

Dua pertanyaan penjelasan di atas berhasil menggunakan qwen2.5-coder:7b lewat Ollama, tanpa fallback. Layanan memakai Vulkan di RTX 4050; log pemuatan menunjukkan 29/29 layer pada GPU. Konteks 4096 token, batch 128, batas keluaran 256 token, dan keep-alive 30 menit. Pemuatan awal berjalan di latar belakang menggunakan opsi yang sama.

Batas total permintaan AI adalah 25 detik. Saat model gagal atau batas tercapai, metadata menjelaskan alasan fallback. Ini adalah hasil beberapa uji lokal, bukan jaminan latensi untuk semua pertanyaan atau semua perangkat.

Verifikasi lain: 63 pengujian otomatis lulus, 20/20 evaluasi pencarian lulus, serta browser smoke test desktop/ponsel lulus. Evaluasi pencarian memakai database sementara dari empat PDF yang sudah diperbaiki; data unggahan pengguna tetap dipertahankan.

## Peningkatan 30 November 2026

Rangkaian regresi diperluas menjadi 55 pertanyaan: fakta, parafrasa, bahasa percakapan, typo, filter historis, perbandingan, serta 15 pertanyaan negatif. Pada rangkaian yang sama, retrieval sebelum perubahan lulus **35/55**, dan sesudah perubahan lulus **55/55**, dengan **0/15** hasil positif keliru pada kasus negatif.

Satu putaran lokal tanpa generasi AI menghasilkan p50 **5,267 ms** dan p95 **11,74 ms**. MRR bukti acuan@8 adalah **1,0 pada 7 pertanyaan** yang diberi label substring bukti. Hasil lengkap dan batas interpretasinya tersedia pada `EVALUATION.md`; angka ini bukan akurasi semua jawaban AI, benchmark independen, atau hasil uji beban.

Verifikasi aplikasi: **90 tes otomatis lulus**, termasuk perpindahan rapat pada pertanyaan lanjutan, rangkuman tanpa kata kunci, pemilihan kutipan, anggaran konteks, dan dua generasi cloud bersamaan dengan HTTP simulasi. Browser smoke test desktop/ponsel lulus pada server dengan database sementara dan mode extractive. Tidak ada pengukuran latensi Gemini nyata dalam verifikasi ini.

Pencarian semantik tetap opsional. Dependensinya terpasang, tetapi bobot model tidak tersedia di cache lokal, sehingga percobaan hybrid dihentikan dan tidak dilaporkan sebagai hasil hybrid. Tidak ada unduhan model otomatis. Konfigurasi model generatif utama tetap `gemini-3.5-flash-lite`.

## Verifikasi penambahan PDF ke-5, 6 Desember 2026

Impor default kini menyertakan lima PDF notulen (76 halaman), dengan rapat terbaru pada 28 Oktober 2026. Evaluasi regresi dan fixture korpus awal memakai pola eksplisit `NOTULA RABES STECH 2026 [1-4].pdf` agar penambahan arsip tidak mengubah acuan historis.

Verifikasi ulang: **91 tes otomatis lulus** dan **55/55 kasus evaluasi retrieval lulus**. Tes tambahan memeriksa impor kelima PDF serta pemilihan rapat ke-5 untuk rangkuman terbaru.
