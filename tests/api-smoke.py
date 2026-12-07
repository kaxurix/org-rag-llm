"""Exercise the real local HTTP server against an isolated five-PDF archive.

python tests/api-smoke.py
python tests/api-smoke.py --live-gemini --output scratch/gemini-smoke.json

The optional live run sends two generation requests to the configured Gemini
project. Default execution disables the cloud key and verifies quote fallback.
Source and scope checks do not establish semantic accuracy of every AI claim.
"""
import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-gemini", action="store_true")
    parser.add_argument("--browser", action="store_true", help="Run the existing Chromium browser checks as well.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    settings = Settings()
    if args.live_gemini and not settings.gemini_api_key.strip():
        raise SystemExit("GEMINI_API_KEY belum diisi.")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as directory:
        environment = {**os.environ, "DATA_DIR": directory, "DATASET_DIR": str(ROOT),
            "DATASET_GLOB": "NOTULA RABES STECH 2026 *.pdf", "AUTO_IMPORT": "true",
            "ANSWER_MODE": "gemini" if args.live_gemini else "auto", "API_KEY": "",
            "SEMANTIC_SEARCH": "false", "PYTHONIOENCODING": "utf-8"}
        if not args.live_gemini:
            environment["GEMINI_API_KEY"] = ""
        with open(Path(directory) / "server.log", "w", encoding="utf-8") as log:
            process = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "main:app",
                "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=environment,
                stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            results = []
            try:
                with httpx.Client(base_url=base, timeout=settings.gemini_timeout + 10, trust_env=False) as client:
                    deadline = time.monotonic() + 30
                    while True:
                        if process.poll() is not None:
                            raise RuntimeError("Server uji berhenti sebelum siap.")
                        try:
                            if client.get("/health", timeout=1).status_code == 200:
                                break
                        except httpx.RequestError:
                            pass
                        if time.monotonic() >= deadline:
                            raise RuntimeError("Server uji belum siap setelah 30 detik.")
                        time.sleep(0.1)

                    def request(method, path, **kwargs):
                        response = client.request(method, path, **kwargs)
                        if not response.is_success:
                            detail = response.json().get("detail", "Permintaan ditolak.")
                            raise RuntimeError(f"{method} {path}: HTTP {response.status_code}: {detail}")
                        return response

                    status = request("GET", "/status").json()["data"]
                    assert status["total_documents"] == 5
                    assert status["total_pages"] == 76
                    assert status["ai"]["provider"] == "gemini"
                    assert "ollama" not in status
                    assert client.get("/").status_code == 200
                    assert client.get("/static/app.js").status_code == 200
                    for query, meetings in (
                        ("Bandingkan sponsor rapat ke-1 dan ke-4", {1, 4}),
                        ("Bandingkan sponsor rapat ke-1 sampai ke-5", {1, 2, 3, 4, 5}),
                    ):
                        data = request("POST", "/search", json={"pertanyaan": query}).json()["data"]
                        assert {s["rapat_ke"] for s in data["referensi"]} == meetings, query

                    for query, meetings, expected in (
                        ("Siapa penanggung jawab pembicara pada rapat ke-4?", {4}, "Meydina"),
                        ("Bandingkan perkembangan sponsor dari rapat ke-1 sampai ke-5.", {1, 2, 3, 4, 5}, "sponsor"),
                        ("Berapa harga bitcoin hari ini?", set(), None),
                    ):
                        data = request("POST", "/ask", json={"pertanyaan": query}).json()["data"]
                        meta, sources = data["metadata"], data["referensi"]
                        assert {s["rapat_ke"] for s in sources} == meetings, query
                        if expected is None:
                            assert meta["answer_mode"] == "no_evidence"
                        else:
                            assert expected.casefold() in data["jawaban_ai"].casefold(), query
                            citations = set(re.findall(r"\[(S\d+)\]", data["jawaban_ai"]))
                            assert citations and citations <= {s["id"] for s in sources}
                            if args.live_gemini:
                                assert meta["answer_mode"] == "gemini", meta.get("fallback_reason")
                                context_ids = set(meta["context_source_ids"])
                                assert citations <= context_ids
                                assert {s["rapat_ke"] for s in sources if s["id"] in context_ids} == meetings
                                if len(meetings) > 1:
                                    source_meetings = {s["id"]: s["rapat_ke"] for s in sources}
                                    covered = set()
                                    for paragraph in re.split(r"\n\s*\n", data["jawaban_ai"].strip()):
                                        ids = re.findall(r"\[(S\d+)\]", paragraph)
                                        paragraph_meetings = {source_meetings[sid] for sid in ids}
                                        assert len(paragraph_meetings) == 1, "Each comparison paragraph needs sources from one meeting."
                                        covered.update(paragraph_meetings)
                                    assert covered == meetings, "Comparison must cover each requested meeting."
                            else:
                                assert meta["answer_mode"] in {"source_match", "extractive"}
                        results.append({"question": query, "answer": data["jawaban_ai"],
                            "metadata": meta, "sources": sources})
                        print(f"PASS {meta['answer_mode']}: {query}", flush=True)
                    pdf = request("GET", results[0]["sources"][0]["url"].split("#")[0])
                    assert pdf.content.startswith(b"%PDF-")
                    report = {"passed": True, "target": "live Gemini" if args.live_gemini else "local, cloud key disabled",
                        "documents": status["total_documents"], "pages": status["total_pages"], "results": results,
                        "limits": "Checks cover HTTP behavior, expected facts, scope and citation IDs; human review is needed for all claims."}
                    if args.output:
                        args.output.parent.mkdir(parents=True, exist_ok=True)
                        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                    print("PASS HTTP status, meeting lists/ranges, answers, citations and PDF source.", flush=True)
                    if args.browser:
                        subprocess.run(["node", "tests/browser-smoke.mjs"], cwd=ROOT,
                            env={**environment, "APP_URL": base}, check=True, timeout=180)
            except Exception as exc:
                if args.output:
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(json.dumps({"passed": False,
                        "target": "live Gemini" if args.live_gemini else "local, cloud key disabled",
                        "error": str(exc), "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
                raise
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    main()
