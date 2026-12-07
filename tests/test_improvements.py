"""Regression coverage for query resilience, context selection and concurrent generation."""
import asyncio
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from answering import (evidence_excerpt, generation_context,
                       system_instruction)
from config import ROOT, Settings
from database import Repository
from ingestion import import_datasets, ingest_pdf
from main import create_app
from models import PertanyaanRequest
from retrieval import comparison_question, resolve_followup, retrieve
from test_core import make_pdf


class QueryResilienceTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = replace(Settings(), data_dir=Path(self.directory), auto_import=False,
                                answer_mode="extractive", semantic_search=False, api_key="")
        self.repo = Repository(self.settings.db_path)
        self.repo.initialize()
        pdf = make_pdf([
            "Rapat ke\n01\nTanggal\n20 Mei 2026\n1. Humas\nPembicara: Budi\nJobdesk pembicara seminar.",
            "Rapat ke\n04\nTanggal\n07 Oktober 2026\n1. Humas\nPembicara: Meydina\nJobdesk pembicara seminar.",
        ])
        ingest_pdf(self.repo, self.settings, pdf, "rapat.pdf")

    def test_polite_language_suffix_and_typo_find_same_evidence(self):
        for query in (
            "Mohon info penanggungjawab pembicara rapat ke-4 dong",
            "Boleh minta info siapa PIC pembicaranya pada rapat keempat? Terima kasih.",
            "Siapa penanggung jawab pembicra pada rapat ke-4?",
            "Siapa penanggung jawab pembciara pada rapat ke-4?",
        ):
            with self.subTest(query=query):
                hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan=query))
                self.assertTrue(hits)
                self.assertIn("Meydina", hits[0]["konten_teks"])
                self.assertTrue(all(hit["meeting_number"] == 4 for hit in hits))

    def test_typo_is_observable_and_preserves_explicit_filter(self):
        hits, meta = retrieve(self.repo, self.settings,
                              PertanyaanRequest(pertanyaan="pembciara rapat ke-1"))
        self.assertEqual(meta["query_corrections"], {"pembciara": "pembicara"})
        self.assertIn("Budi", hits[0]["konten_teks"])

    def test_unknown_subject_and_misspelled_person_are_not_silently_rewritten(self):
        for query in ("harga bitcoin", "vendor bitcoin pembicara", "Pembicara Elon Musk",
                      "Pembicara Meydinna rapat ke-4", "Pembicara Budii rapat ke-1"):
            with self.subTest(query=query):
                hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan=query))
                self.assertEqual(hits, [])

    def test_typo_does_not_bypass_document_or_division(self):
        for fields in ({"document_id": 999}, {"divisi": "ATP"}, {"tahun": 2025}):
            with self.subTest(fields=fields):
                hits, _ = retrieve(self.repo, self.settings,
                    PertanyaanRequest(pertanyaan="pembciara rapat ke-4", **fields))
                self.assertEqual(hits, [])

    def test_followup_changes_meeting_without_reusing_old_meeting(self):
        app = create_app(self.settings)
        with TestClient(app) as client:
            response = client.post("/ask", json={"pertanyaan": "Bagaimana pada rapat ke-1?", "history": [
                {"role": "user", "content": "Siapa penanggung jawab pembicara pada rapat ke-4?"},
                {"role": "assistant", "content": "Pembicara adalah orang yang tidak terverifikasi."},
            ]})
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()["data"]
            self.assertTrue(data["referensi"])
            self.assertTrue(all(source["rapat_ke"] == 1 for source in data["referensi"]))
            self.assertIn("Budi", data["jawaban_ai"])
            self.assertNotIn("Meydina", data["jawaban_ai"])
            self.assertNotIn("terverifikasi", data["metadata"]["resolved_query"])

    def test_followup_does_not_replace_explicit_new_topic(self):
        req = PertanyaanRequest(pertanyaan="Berapa harga bitcoin?", history=[
            {"role": "user", "content": "Siapa pembicara pada rapat ke-4?"}])
        self.assertEqual(resolve_followup(req), req)

    def test_assistant_history_is_never_a_source_of_topics(self):
        req = PertanyaanRequest(pertanyaan="Bagaimana itu?", history=[
            {"role": "assistant", "content": "Pembicara Meydina"}])
        self.assertEqual(resolve_followup(req), req)

    def test_followup_can_recover_topic_across_multiple_short_turns(self):
        req = PertanyaanRequest(pertanyaan="Bagaimana pada rapat ke-1?", history=[
            {"role": "user", "content": "Siapa pembicara divisi Humas pada rapat ke-4?"},
            {"role": "user", "content": "Dan pada rapat ke-2?"}])
        resolved = resolve_followup(req)
        hits, _ = retrieve(self.repo, self.settings, resolved)
        self.assertEqual(resolved.divisi, "Humas")
        self.assertIn("Budi", hits[0]["konten_teks"])

    def test_new_explicit_division_overrides_previous_division(self):
        req = PertanyaanRequest(pertanyaan="Bagaimana pada divisi ATP rapat ke-1?", history=[
            {"role": "user", "content": "Siapa pembicara divisi Humas rapat ke-4?"}])
        resolved = resolve_followup(req)
        hits, _ = retrieve(self.repo, self.settings, resolved)
        self.assertEqual(resolved.divisi, "ATP")
        self.assertEqual(hits, [])

    def test_overview_without_keywords_uses_requested_meeting(self):
        hits, metadata = retrieve(self.repo, self.settings,
            PertanyaanRequest(pertanyaan="Rangkum notulen rapat ke-1 secara lengkap"))
        self.assertTrue(hits)
        self.assertEqual(metadata["retrieval"], "overview")
        self.assertTrue(all(hit["meeting_number"] == 1 for hit in hits))
        self.assertIn("Budi", hits[0]["konten_teks"])

    def test_overview_latest_and_nonexistent_meeting_are_scoped(self):
        hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan="Ringkasan rapat terbaru"))
        self.assertTrue(hits)
        self.assertTrue(all(hit["meeting_number"] == 4 for hit in hits))
        hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan="Rangkum rapat ke-99"))
        self.assertEqual(hits, [])


class MeetingScopeTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = replace(Settings(), data_dir=Path(directory), auto_import=False,
                                answer_mode="extractive", semantic_search=False, api_key="")
        self.repo = Repository(self.settings.db_path)
        self.repo.initialize()
        for meeting in range(1, 6):
            pdf = make_pdf([f"Rapat ke {meeting}\nTanggal {meeting} Oktober 2026\n"
                            f"1. Humas\nProgress sponsor: Tahap {meeting} pengiriman proposal."])
            ingest_pdf(self.repo, self.settings, pdf, f"rapat-{meeting}.pdf")

    def test_comparison_keeps_each_explicit_meeting(self):
        for query in ("Bandingkan sponsor rapat ke-1 dan rapat ke-4",
                      "Bandingkan sponsor antara rapat pertama dan keempat",
                      "Sponsor rapat ke-1 vs ke-4",
                      "Sponsor rapat pertama versus keempat",
                      "Bandingkan sponsor rapat 1, 3 dan 5"):
            expected = {1, 3, 5} if "," in query else {1, 4}
            with self.subTest(query=query):
                hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan=query))
                self.assertEqual({hit["meeting_number"] for hit in hits}, expected)

    def test_meeting_range_includes_intermediate_meetings(self):
        for query in ("Bandingkan sponsor rapat ke-1 sampai ke-5",
                      "Bandingkan sponsor dari rapat pertama hingga kelima",
                      "Bandingkan sponsor rapat 1 sd 5",
                      "Bandingkan sponsor rapat 1–5"):
            with self.subTest(query=query):
                hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan=query))
                self.assertEqual({hit["meeting_number"] for hit in hits}, {1, 2, 3, 4, 5})

    def test_fifth_meeting_ordinal_keeps_historical_scope(self):
        hits, _ = retrieve(self.repo, self.settings, PertanyaanRequest(pertanyaan="Progress sponsor rapat kelima"))
        self.assertEqual({hit["meeting_number"] for hit in hits}, {5})

    def test_comparison_preserves_other_filters(self):
        for fields in ({"divisi": "ATP"}, {"tahun": 2025}, {"document_id": 999}):
            with self.subTest(fields=fields):
                hits, _ = retrieve(self.repo, self.settings,
                    PertanyaanRequest(pertanyaan="Bandingkan sponsor rapat ke-1 sampai ke-5", **fields))
                self.assertEqual(hits, [])
        hits, _ = retrieve(self.repo, self.settings,
            PertanyaanRequest(pertanyaan="Bandingkan sponsor rapat ke-1 dan ke-5", document_id=1))
        self.assertEqual({hit["meeting_number"] for hit in hits}, {1})


class ExpandedDatasetTests(unittest.TestCase):
    def test_default_import_includes_fifth_meeting_and_latest_date(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = replace(Settings(), data_dir=Path(directory), dataset_dir=ROOT,
                               dataset_glob="NOTULA RABES STECH 2026 *.pdf",
                               auto_import=False, semantic_search=False)
            repo = Repository(settings.db_path)
            repo.initialize()
            results = import_datasets(repo, settings)
            self.assertEqual(len(results), 5)
            self.assertFalse(any("error" in result for result in results))
            self.assertEqual(repo.stats()["total_pages"], 76)
            hits, metadata = retrieve(repo, settings,
                PertanyaanRequest(pertanyaan="Ringkasan rapat terbaru"))
            self.assertTrue(hits)
            self.assertEqual(metadata["as_of"], "2026-10-28")
            self.assertTrue(all(hit["meeting_number"] == 5 for hit in hits))


class ContextSelectionTests(unittest.TestCase):
    def setUp(self):
        self.settings = replace(Settings(), llm_provider="gemini", answer_mode="auto")

    def source(self, number, meeting=4, text="Sponsor telah mengirim proposal."):
        return {"id": f"S{number}", "halaman": number, "divisi": "Usdan", "rapat_ke": meeting,
                "document_id": meeting, "tanggal_rapat": f"2026-0{meeting}-01", "kutipan": text,
                "file": "notula.pdf"}

    def test_excerpt_prefers_answer_with_multiple_concepts_over_intro_keyword(self):
        text = "Sponsor\n" + "Pengantar umum. " * 60 + "\nSponsor mengirim proposal kepada vendor utama.\n"
        excerpt = evidence_excerpt(text, "sponsor proposal vendor", 180)
        self.assertIn("Sponsor mengirim proposal kepada vendor utama.", excerpt)
        self.assertIn(excerpt, text)
        self.assertLessEqual(len(excerpt), 180)

    def test_comparison_keeps_other_meetings_when_top_results_share_one_meeting(self):
        sources = [self.source(i) for i in range(1, 6)] + [
            self.source(6, 1), self.source(7, 2), self.source(8, 3), self.source(9, 5)]
        context, _ = generation_context(self.settings,
            PertanyaanRequest(pertanyaan="Bandingkan sponsor semua rapat"), sources)
        self.assertEqual({source["tanggal"] for source in context},
                         {"2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01"})
        self.assertEqual(len({source["id"] for source in context}), 8)

    def test_detailed_request_gets_more_sources_than_focused_question(self):
        sources = [self.source(i) for i in range(1, 9)]
        normal, _ = generation_context(self.settings, PertanyaanRequest(pertanyaan="Apa status sponsor?"), sources)
        detailed, _ = generation_context(self.settings, PertanyaanRequest(pertanyaan="Jelaskan sponsor secara lengkap"), sources)
        self.assertEqual(len(normal), 4)
        self.assertEqual(len(detailed), 8)

    def test_latest_progress_is_not_treated_as_multi_meeting_comparison(self):
        self.assertFalse(comparison_question("Apa perkembangan sponsor terbaru?"))
        self.assertTrue(comparison_question("Tolong bandingin sponsor semua rapat"))

    def test_prompt_scales_to_question(self):
        normal = system_instruction(self.settings, PertanyaanRequest(pertanyaan="Siapa pembicara?"))
        detailed = system_instruction(self.settings, PertanyaanRequest(pertanyaan="Jelaskan pembicara secara lengkap"))
        brief = system_instruction(self.settings, PertanyaanRequest(pertanyaan="Jelaskan pembicara singkat"))
        self.assertIn("100 kata", normal)
        self.assertIn("300 kata", detailed)
        self.assertIn("80 kata", brief)
        comparison = system_instruction(self.settings, PertanyaanRequest(pertanyaan="Bandingkan semua rapat"))
        self.assertIn("240 kata", comparison)
        self.assertIn("satu paragraf terpisah untuk setiap rapat", comparison)

    def test_largest_valid_request_keeps_sources_within_context_budget(self):
        settings = replace(self.settings, gemini_max_tokens=8192)
        req = PertanyaanRequest(pertanyaan="Bandingkan semua rapat " + "sponsor " * 240,
            history=[{"role": "user", "content": "a" * 4000} for _ in range(20)])
        sources = [self.source(i, text="Sponsor mengirim proposal. " * 200) for i in range(1, 13)]
        context, history = generation_context(settings, req, sources)
        self.assertEqual(len(context), 8)
        used = len(req.pertanyaan) + sum(len(m["content"]) for m in history) + sum(len(s["teks"]) for s in context)
        self.assertLessEqual(used, (16384 - settings.gemini_max_tokens - 850) * 2)
        self.assertTrue(all(len(s["teks"]) >= 300 for s in context))


class ConcurrentCloudTests(unittest.TestCase):
    def test_two_concurrent_cloud_requests_both_receive_generated_answers(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = replace(Settings(), llm_provider="gemini", data_dir=Path(directory), auto_import=False, api_key="",
                               gemini_api_key="test-secret", answer_mode="auto",
                               semantic_search=False, generation_concurrency=0)
            repo = Repository(settings.db_path)
            repo.initialize()
            ingest_pdf(repo, settings, make_pdf(), "notula.pdf")
            app = create_app(settings)
            with TestClient(app) as client:
                active, peak, calls = 0, 0, []
                ready = asyncio.Event()

                async def handler(request):
                    nonlocal active, peak
                    calls.append(json.loads(request.content))
                    active += 1
                    peak = max(peak, active)
                    if active == 2:
                        ready.set()
                    await asyncio.wait_for(ready.wait(), timeout=2)
                    active -= 1
                    return httpx.Response(200, json={"status": "completed", "steps": [
                        {"type": "model_output", "content": [{"type": "text", "text": json.dumps({
                            "paragraf": [{"teks": "Pembicara: Meydina.", "sumber": ["S1"]}]})}]}]})

                original = app.state.http_client
                simulated = httpx.AsyncClient(transport=httpx.MockTransport(handler))
                app.state.http_client = simulated
                try:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        responses = list(pool.map(lambda _: client.post("/ask", json={
                            "pertanyaan": "Jelaskan informasi pembicara pada rapat ke-4"}), range(2)))
                    self.assertEqual(peak, 2)
                    self.assertEqual(len(calls), 2)
                    for response in responses:
                        self.assertEqual(response.status_code, 200, response.text)
                        data = response.json()["data"]
                        self.assertEqual(data["metadata"]["answer_mode"], "gemini")
                        self.assertIn("Pembicara: Meydina. [S1]", data["jawaban_ai"])
                finally:
                    client.portal.call(simulated.aclose)
                    app.state.http_client = original


if __name__ == "__main__":
    unittest.main()
