"""Ringkas istilah pertanyaan yang tidak ada di kosakata arsip, plus usulan istilah arsipnya.

Setiap kali pengguna memakai istilah yang tidak ditemukan di arsip (mis. "dresscode"
sementara notulen menulis "dc"), retrieval.py mencatatnya ke data/vocab_misses.jsonl.
Skrip ini merangkumnya supaya tambahan untuk SINONYMS diambil dari pertanyaan nyata,
bukan dari tebakan.

Jalankan: ./venv/bin/python vocab_misses.py [--top 20]
"""
import argparse
import collections
import json
import re

from config import Settings
from database import Repository
from retrieval import STOPWORDS


def load_misses(settings: Settings) -> list[dict]:
    path = settings.data_dir / "vocab_misses.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def suggest(conn, matched: list[str], limit: int = 8) -> list[str]:
    """Istilah arsip yang paling sering muncul berdampingan dengan istilah yang ketemu."""
    expression = " OR ".join('"' + term + '"' for term in matched if term.isalnum())
    if not expression:
        return []
    rows = conn.execute("SELECT c.konten_teks, c.divisi FROM chunks c"
                        " JOIN chunks_fts ON chunks_fts.rowid=c.id WHERE chunks_fts MATCH ? LIMIT 60",
                        (expression,)).fetchall()
    counts = collections.Counter()
    for row in rows:
        for token in re.findall(r"[^\W_]+", (row["konten_teks"] + " " + row["divisi"]).lower()):
            if len(token) > 2 and token not in STOPWORDS and token not in matched:
                counts[token] += 1
    return [token for token, _ in counts.most_common(limit)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top", type=int, default=20, help="Jumlah istilah yang ditampilkan.")
    args = parser.parse_args()
    settings = Settings()
    misses = load_misses(settings)
    if not misses:
        print("Belum ada istilah asing yang tercatat di " + str(settings.data_dir / "vocab_misses.jsonl"))
        return 0
    counter = collections.Counter(term for record in misses for term in record["terms"])
    examples = {term: record for record in misses for term in record["terms"]}
    repository = Repository(settings.db_path)
    with repository.connect() as conn:
        for term, count in counter.most_common(args.top):
            record = examples[term]
            print(f"{count:4d}x  {term:20s} contoh: {record['query'][:70]}")
            print(f"      istilah arsip di sekitar: {', '.join(suggest(conn, record['matched'])) or '-'}")
    print(f"\nTotal {len(misses)} catatan, {len(counter)} istilah unik. "
          "Tambahkan yang jelas ke SINONYMS di retrieval.py, lalu hapus catatannya bila perlu.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
