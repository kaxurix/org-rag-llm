"""Repeatable retrieval evaluation against actual PDFs, isolated from the live database."""
import argparse
import json
import math
import statistics
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from config import ROOT, Settings
from database import Repository
from ingestion import import_datasets
from models import PertanyaanRequest
from retrieval import SemanticEncoder, resolve_followup, retrieve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Simpan laporan Markdown.")
    parser.add_argument("--cases", type=Path, default=ROOT / "eval_cases.json", help="Berkas kasus evaluasi.")
    parser.add_argument("--json-output", type=Path, help="Simpan hasil dan latensi per pertanyaan sebagai JSON.")
    parser.add_argument("--semantic", action="store_true", help="Bandingkan hybrid dengan model embedding lokal yang sudah tersedia.")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if not cases:
        raise SystemExit("Berkas evaluasi harus memuat minimal satu kasus.")
    results = []
    with tempfile.TemporaryDirectory() as directory:
        settings = replace(Settings(), data_dir=Path(directory), dataset_dir=ROOT,
                           dataset_glob="NOTULA RABES STECH 2026 [1-4].pdf",
                           semantic_search=args.semantic, embedding_local_only=True)
        semantic = SemanticEncoder(settings) if args.semantic else None
        if semantic:
            # Fail explicitly rather than report a hybrid experiment that fell back to BM25.
            try:
                semantic.encode(["pemeriksaan model evaluasi"])
            except (ImportError, OSError):
                raise SystemExit("Model/dependensi embedding belum tersedia lokal. Siapkan model terlebih dahulu; "
                                 "evaluasi hybrid dihentikan tanpa fallback atau unduhan otomatis.") from None
        repository = Repository(settings.db_path)
        repository.initialize()
        imports = import_datasets(repository, settings, semantic)
        if len(imports) != 4 or any("error" in result for result in imports):
            raise SystemExit("Evaluasi membutuhkan keempat PDF notulen asli yang dapat dibaca.")
        if args.semantic and any(result.get("warning") for result in imports):
            raise SystemExit("Embedding sebagian dokumen gagal; evaluasi hybrid dihentikan.")
        for case in cases:
            req = PertanyaanRequest(pertanyaan=case["query"], **case.get("request", {}))
            started = time.perf_counter()
            chunks, metadata = retrieve(repository, settings, resolve_followup(req), semantic)
            elapsed = round((time.perf_counter() - started) * 1000, 3)
            text = "\n".join(chunk["konten_teks"] for chunk in chunks).casefold()
            meetings = {chunk["meeting_number"] for chunk in chunks}
            failures = []
            if case.get("no_evidence"):
                if chunks:
                    failures.append("Arsip tidak relevan dikembalikan")
            else:
                if not chunks:
                    failures.append("Tidak ada hasil")
                for expected in case.get("contains", []):
                    if expected.casefold() not in text:
                        failures.append(f"Bukti tidak ditemukan: {expected}")
                if not set(case.get("meetings", [])) <= meetings:
                    failures.append("Cakupan rapat kurang")
                if "only_meeting" in case and meetings != {case["only_meeting"]}:
                    failures.append("Filter rapat terbaru keliru")
                if "only_division" in case and any(c["divisi"] != case["only_division"] for c in chunks):
                    failures.append("Filter divisi keliru")
            rank = None
            if case.get("rank_contains"):
                rank = next((i for i, chunk in enumerate(chunks, 1) if all(
                    expected.casefold() in chunk["konten_teks"].casefold() for expected in case["rank_contains"])), None)
                if rank is None:
                    failures.append("Bukti acuan pemeringkatan tidak ditemukan")
            if args.semantic and metadata.get("semantic_fallback"):
                failures.append("Hybrid tidak berjalan; hasil tidak boleh diklaim sebagai evaluasi hybrid")
            results.append({"query": case["query"], "passed": not failures, "failures": failures,
                            "retrieval_ms": elapsed, "evidence_rank": rank, "result_count": len(chunks),
                            "negative": bool(case.get("no_evidence")), "metadata": metadata})
        stats = repository.stats()
    passed = sum(result["passed"] for result in results)
    timings = sorted(result["retrieval_ms"] for result in results)
    ranked = [result for case, result in zip(cases, results) if case.get("rank_contains")]
    negatives = [result for result in results if result["negative"]]
    metrics = {"passed": passed, "total": len(results), "dataset": stats,
               "retrieval_p50_ms": round(statistics.median(timings), 3),
               "retrieval_p95_ms": timings[math.ceil(len(timings) * .95) - 1],
               "ranked_cases": len(ranked),
               "evidence_mrr_at_8": round(sum(1 / r["evidence_rank"] if r["evidence_rank"] else 0
                                             for r in ranked) / len(ranked), 4) if ranked else None,
               "negative_cases": len(negatives), "false_positives": sum(r["result_count"] > 0 for r in negatives)}
    lines = ["# Evaluasi pencarian arsip", "", f"Hasil: **{passed}/{len(results)} kasus lulus**.", "",
        f"Dataset: {stats['total_documents']} PDF, {stats['total_pages']} halaman, {stats['total_chunks']} chunks.", "",
        f"Mode: {'hybrid (embedding lokal)' if args.semantic else 'BM25'}, top 8. Data evaluasi diimpor ulang ke database sementara; database pengguna tidak diubah.", "",
        f"Latensi retrieval satu putaran: p50 **{metrics['retrieval_p50_ms']} ms**, p95 **{metrics['retrieval_p95_ms']} ms** (tanpa generasi AI).",
        f"Kasus negatif: **{len(negatives)}**; hasil positif keliru: **{metrics['false_positives']}**.",
        f"MRR bukti acuan@8: **{metrics['evidence_mrr_at_8']}** pada **{len(ranked)}** pertanyaan berlabel substring bukti.", "",
        "| Pertanyaan | Hasil | Catatan |", "| --- | --- | --- |"]
    for result in results:
        lines.append(f"| {result['query']} | {'Lulus' if result['passed'] else 'Gagal'} | {'; '.join(result['failures']) or 'Bukti dan filter sesuai'} |")
    lines.extend(["", "Evaluasi ini mengukur keberadaan bukti di hasil pencarian dan kepatuhan filter, bukan akurasi semua jawaban AI.",
        "Kasus mencakup fakta, tanggal, divisi, rapat terbaru, perbandingan empat rapat, dan penolakan pertanyaan di luar arsip.",
        "Cakupan terbatas pada kasus yang dicantumkan di eval_cases.json; tambahkan kasus baru sesuai penggunaan nyata.", ""])
    lines.extend(["MRR di atas memakai potongan pertama yang mengandung seluruh substring `rank_contains`, bukan label relevansi manusia pada setiap potongan.",
                  "Angka latensi bergantung perangkat/cache dan bukan hasil uji beban. Kasus merupakan regression suite pengembang, bukan benchmark independen.", ""])
    report = "\n".join(lines)
    if args.output:
        args.output.write_text(report, encoding="utf-8")
    if args.json_output:
        args.json_output.write_text(json.dumps({"metrics": metrics, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
