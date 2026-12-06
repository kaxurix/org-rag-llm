# Evaluasi pencarian arsip

Hasil: **55/55 kasus lulus**.

Dataset: 4 PDF, 57 halaman, 131 chunks.

Mode: BM25, top 8. Data evaluasi diimpor ulang ke database sementara; database pengguna tidak diubah.

Latensi retrieval satu putaran: p50 **5.267 ms**, p95 **11.74 ms** (tanpa generasi AI).
Kasus negatif: **15**; hasil positif keliru: **0**.
MRR bukti acuan@8: **1.0** pada **7** pertanyaan berlabel substring bukti.

| Pertanyaan | Hasil | Catatan |
| --- | --- | --- |
| Siapa penanggung jawab pembicara pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab medpart pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Apa kendala divisi ATP pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Apa vendor cocard dan lanyard pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Apa vendor proyektor dan HT pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Kapan rapat ke-4 dilaksanakan? | Lulus | Bukti dan filter sesuai |
| Kapan rapat ke-1 dilaksanakan? | Lulus | Bukti dan filter sesuai |
| Apa progress Sekbend pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Berapa harga rice box konsumsi pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Apa perkembangan sponsor terbaru? | Lulus | Bukti dan filter sesuai |
| Bandingkan perkembangan sponsorship pada semua rapat. | Lulus | Bukti dan filter sesuai |
| Apa rencana divisi Usdan pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Siapa presiden Indonesia? | Lulus | Bukti dan filter sesuai |
| Berapa harga bitcoin hari ini? | Lulus | Bukti dan filter sesuai |
| Apa resep nasi goreng? | Lulus | Bukti dan filter sesuai |
| Apa pembahasan sponsor pada rapat ke-9? | Lulus | Bukti dan filter sesuai |
| Apa perkembangan sponsor tahun 2025? | Lulus | Bukti dan filter sesuai |
| Siapa yang akan menjadi juri? | Lulus | Bukti dan filter sesuai |
| Siapa yang menjadi juri pada rapat ke-1? | Lulus | Bukti dan filter sesuai |
| Siapa saja juri pada semua rapat? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab pembicara pada rapat ke-4? Mohon infonya. | Lulus | Bukti dan filter sesuai |
| Boleh minta info siapa PIC narasumber rapat keempat? Terima kasih. | Lulus | Bukti dan filter sesuai |
| Tolong jelasin siapa penanggungjawab pembicara di rapat ke-4 dong | Lulus | Bukti dan filter sesuai |
| Siapa pj pembicaranya pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab pembicra pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab pembciara pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Apa vendor proyektor dan HT pada rapat kedua? Mohon informasinya. | Lulus | Bukti dan filter sesuai |
| Siapa penyedia sewa proyektor dan HT pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Vendor proyektornya dan HT di rapat ke-2 apa ya? | Lulus | Bukti dan filter sesuai |
| Apa vendor proyektro dan HT pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Gimana perkembangan sponsor terbaru? | Lulus | Bukti dan filter sesuai |
| Ada update soal sponsor terbaru? | Lulus | Bukti dan filter sesuai |
| Bagaimana progres sponsro terbaru? | Lulus | Bukti dan filter sesuai |
| Apa kabar sponsorship terkini? | Lulus | Bukti dan filter sesuai |
| Bagaimana perkembangan sponsornya pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Tolong bandingin perkembangan sponsor dari semua rapat | Lulus | Bukti dan filter sesuai |
| Apa aja hambatan divisi ATP di rapat kedua? | Lulus | Bukti dan filter sesuai |
| Gimana kendalanya divisi ATP pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Berapa harga rice box konsumsi pada rapat ke-4? Mohon rinciannya. | Lulus | Bukti dan filter sesuai |
| Berapa harga ricebox konsumsi pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Kapan rapat keempat berlangsung? | Lulus | Bukti dan filter sesuai |
| Tanggal rapat pertama kapan ya? | Lulus | Bukti dan filter sesuai |
| Siapa aja juri yang udah fix di rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Mohon info penanggung jawab medpart pada rapat ke-4 dong | Lulus | Bukti dan filter sesuai |
| Jelaskan progres sekben pada rapat ke-4 | Lulus | Bukti dan filter sesuai |
| Mohon info harga bitcoin pada rapat ke-4 | Lulus | Bukti dan filter sesuai |
| Siapa vendor bitcoin pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Berapa harga ethereum konsumsi pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab pembicara pada rapat ke-99? Mohon infonya. | Lulus | Bukti dan filter sesuai |
| Ada update soal sponsor terbaru tahun 2025? | Lulus | Bukti dan filter sesuai |
| Apa vendor proyektor dan bitcoin pada rapat ke-2? | Lulus | Bukti dan filter sesuai |
| Siapa penanggung jawab pembicara Elon Musk pada rapat ke-4? | Lulus | Bukti dan filter sesuai |
| Apa kabar cuaca besok? | Lulus | Bukti dan filter sesuai |
| Tolong jelasin resep rendang dong | Lulus | Bukti dan filter sesuai |
| Siapa presiden Amerika? Mohon informasinya. | Lulus | Bukti dan filter sesuai |

Evaluasi ini mengukur keberadaan bukti di hasil pencarian dan kepatuhan filter, bukan akurasi semua jawaban AI.
Kasus mencakup fakta, tanggal, divisi, rapat terbaru, perbandingan empat rapat, dan penolakan pertanyaan di luar arsip.
Cakupan terbatas pada kasus yang dicantumkan di eval_cases.json; tambahkan kasus baru sesuai penggunaan nyata.

MRR di atas memakai potongan pertama yang mengandung seluruh substring `rank_contains`, bukan label relevansi manusia pada setiap potongan.
Angka latensi bergantung perangkat/cache dan bukan hasil uji beban. Kasus merupakan regression suite pengembang, bukan benchmark independen.
