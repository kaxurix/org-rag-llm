"""OpenAI-compatible generation contract (9router, OpenAI, vLLM) without real API calls."""
import asyncio
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from answering import GenerationUnavailable, answer_question
from config import Settings
from main import create_app
from models import PertanyaanRequest


class OpenAITests(unittest.TestCase):
    def setUp(self):
        self.settings = replace(Settings(), llm_provider="openai", answer_mode="auto",
                                openai_base_url="https://9router.example/v1", openai_api_key="test-secret",
                                openai_model="hb/deepseek-v4-flash:free")
        self.req = PertanyaanRequest(pertanyaan="Jelaskan informasi pembicara.")
        self.sources = [{"id": "S1", "file": "notula.pdf", "halaman": 1,
                         "tanggal_rapat": "2026-10-07", "kutipan": "Pembicara: Meydina."}]

    def call(self, handler, settings=None, sources=None):
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                return await answer_question(settings or self.settings, client, self.req,
                                              self.sources if sources is None else sources)
        return asyncio.run(run())

    def response(self, paragraph=None, model="deepseek-v4-flash", choices=True):
        payload = {"model": model, "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
        if choices:
            payload["choices"] = [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(
                {"paragraf": [paragraph or {"teks": "Meydina", "sumber": ["S1"]}]})}}]
        return httpx.Response(200, json=payload)

    def test_request_and_citations(self):
        requests = []
        def handler(request):
            requests.append(request)
            return self.response()
        answer, meta = self.call(handler)
        self.assertEqual(answer, "Meydina [S1]")
        self.assertEqual(meta["answer_mode"], "openai")
        self.assertEqual(meta["provider"], "openai")
        self.assertEqual(meta["model_llm"], "deepseek-v4-flash")
        self.assertEqual(meta["llm_prompt_tokens"], 100)
        self.assertEqual(len(requests), 1)
        request = requests[0]
        self.assertEqual(str(request.url), "https://9router.example/v1/chat/completions")
        self.assertEqual(request.headers["authorization"], "Bearer test-secret")
        self.assertNotIn("test-secret", str(request.url))
        body = json.loads(request.content)
        self.assertEqual(body["model"], "hb/deepseek-v4-flash:free")
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(json.loads(body["messages"][1]["content"])["SUMBER"][0]["id"], "S1")
        # The citation enum must pin the model to the sources that are actually in context.
        schema = body["response_format"]["json_schema"]
        self.assertTrue(schema["strict"])
        self.assertEqual(schema["schema"]["$defs"]["GeneratedParagraph"]["properties"]["sumber"]["items"]["enum"], ["S1"])

    def test_sse_done_sentinel_suffix_is_tolerated(self):
        # 9router appends `data: [DONE]` after the JSON body of non-stream replies.
        def handler(request):
            return httpx.Response(200, content=self.response().content + b"data: [DONE]",
                                  headers={"content-type": "application/json"})
        answer, meta = self.call(handler)
        self.assertEqual(meta["answer_mode"], "openai")
        self.assertEqual(answer, "Meydina [S1]")

    def test_missing_key_never_calls_provider(self):
        def forbidden(request):
            self.fail("Missing key must not issue network requests")
        answer, meta = self.call(forbidden, replace(self.settings, openai_api_key=""))
        self.assertEqual(meta["fallback_reason"], "api_key_missing")
        self.assertIn("Meydina", answer)

    def test_extractive_mode_never_calls_provider(self):
        def forbidden(request):
            self.fail("Quote-only mode must not send data to the provider")
        answer, meta = self.call(forbidden, replace(self.settings, answer_mode="extractive"))
        self.assertEqual(meta["answer_mode"], "extractive")
        self.assertIn("Meydina", answer)

    def test_errors_use_quotes_without_retrying(self):
        for status, reason in [(400, "invalid_request"), (401, "api_key_invalid"),
                               (403, "api_key_invalid"), (404, "model_missing"), (429, "rate_limited")]:
            with self.subTest(status=status):
                requests = []
                def handler(request):
                    requests.append(request)
                    return httpx.Response(status, json={"error": "test-secret"})
                answer, meta = self.call(handler)
                self.assertEqual(meta["fallback_reason"], reason)
                self.assertEqual(meta["answer_mode"], "extractive")
                self.assertNotIn("test-secret", answer + str(meta))
                self.assertEqual(len(requests), 1)

    def test_incomplete_or_invalid_citations_use_quotes(self):
        for response in [self.response({"teks": "Meydina", "sumber": ["S99"]}),
                         self.response({"teks": "Meydina [S99]", "sumber": ["S1"]}),
                         self.response(choices=False),
                         httpx.Response(200, json={"choices": [{"message": {"content": "bukan json"}}]})]:
            with self.subTest(response=response):
                _, meta = self.call(lambda request: response)
                self.assertEqual(meta["answer_mode"], "extractive")

    def test_timeout_uses_quotes(self):
        async def slow(request):
            await asyncio.sleep(0.1)
            return self.response()
        _, meta = self.call(slow, replace(self.settings, openai_timeout=0.01))
        self.assertEqual(meta["fallback_reason"], "llm_timeout")

    def test_forced_openai_returns_failure(self):
        with self.assertRaises(GenerationUnavailable):
            self.call(lambda request: httpx.Response(429), replace(self.settings, answer_mode="openai"))

    def test_provider_selection_and_openai_budgets(self):
        self.assertEqual(self.settings.provider, "openai")
        self.assertEqual(self.settings.generation_timeout, self.settings.openai_timeout)
        self.assertEqual(self.settings.generation_max_tokens, self.settings.openai_max_tokens)
        self.assertEqual(self.settings.generation_slots, 4)
        # ANSWER_MODE forces the provider; LLM_PROVIDER only sets the auto default.
        gemini = replace(Settings(), llm_provider="gemini")
        self.assertEqual(gemini.provider, "gemini")
        self.assertEqual(gemini.generation_timeout, gemini.gemini_timeout)
        self.assertEqual(gemini.generation_max_tokens, gemini.gemini_max_tokens)
        self.assertEqual(replace(gemini, answer_mode="openai").provider, "openai")

    def test_invalid_provider_or_mode_is_rejected_at_startup(self):
        for overrides in [{"llm_provider": "ollama"}, {"answer_mode": "ollama"}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                replace(Settings(), **overrides)

    def test_status_probes_configured_base_url_without_exposing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(replace(self.settings, data_dir=Path(directory), auto_import=False))
            with TestClient(app) as client:
                async def handler(request):
                    self.assertEqual(request.url.path, "/v1/models")
                    self.assertEqual(request.headers["authorization"], "Bearer test-secret")
                    return httpx.Response(200, content=b'{"data": [{"id": "hb/deepseek-v4-flash:free"}]}data: [DONE]',
                                          headers={"content-type": "application/json"})
                app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
                try:
                    response = client.get("/status")
                    self.assertNotIn("test-secret", response.text)
                    ai = response.json()["data"]["ai"]
                    self.assertEqual(ai["provider"], "openai")
                    self.assertTrue(ai["available"])
                    self.assertTrue(ai["model_ready"])
                finally:
                    client.portal.call(app.state.http_client.aclose)

    def test_missing_key_status_keeps_archive_available(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(replace(self.settings, data_dir=Path(directory), auto_import=False, openai_api_key=""))
            with TestClient(app) as client:
                self.assertEqual(client.get("/health").status_code, 200)
                ai = client.get("/status").json()["data"]["ai"]
                self.assertFalse(ai["configured"])
                self.assertFalse(ai["model_ready"])
                self.assertEqual(ai["error"], "api_key_missing")


if __name__ == "__main__":
    unittest.main()
