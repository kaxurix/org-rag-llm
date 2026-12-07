"""FTS5/BM25 retrieval with optional multilingual vectors and explicit filters."""
import json
import difflib
import logging
import math
import re
import threading
import unicodedata
from datetime import datetime, timezone

from config import Settings
from database import Repository
from models import PertanyaanRequest
from ingestion import DIVISIONS

logger = logging.getLogger(__name__)
STOPWORDS = set("""apa apakah siapa siapakah berapa berapakah kapan kapankah dimana bagaimana mengapa
kenapa yang dan atau di ke dari pada untuk dengan dalam tentang terkait mengenai adalah ada
itu ini tersebut nya saya aku kami kita kamu anda tolong coba jelaskan sebutkan tuliskan
berikan tampilkan carikan cari ingin tahu dong ya apakah saja masih sudah belum telah
menurut berdasarkan notula notulen arsip dokumen rapat rabes besar stech s tech soedirman
technophoria tahun acara kegiatan sebuah secara semua seluruh masing masingnya ringkas
ringkasan rangkum rangkuman bandingkan perbandingan perkembangan perubahan antar antara
terbaru terakhir terkini pertama kedua ketiga keempat satu dua tiga empat lalu sebelumnya
hingga sampai saat sekarang juga bisa dapat oleh apa pun serta lebih lanjut ada banyak
divisi jawab hari saja ditanyakan informasi informasinya status akan menjadi seorang sebagai
nantinya nanti bakal bakalan singkat ringkasnya rinci detail lengkap
mohon boleh minta info infonya informasikan informasinya terima kasih makasih dong deh nih
soal kabar aja ya rinciannya penjelasan penjelasannya""".split())
SYNONYMS = [
    {"sponsor", "sponsorship", "sponsoran"},
    {"kendala", "hambatan", "masalah", "kesulitan"},
    {"progres", "progress", "perkembangan", "update"},
    {"jobdesk", "job", "tugas", "tanggung", "penanggung", "pj", "pic", "bertanggung", "mengurus", "menangani"},
    {"venue", "lokasi", "tempat"},
    {"pembicara", "narasumber", "speaker"},
    {"medpart", "partner", "partnership"},
    {"anggaran", "rab", "biaya", "budget", "dana"},
    {"tanggal", "jadwal", "pelaksanaan", "dilaksanakan", "kapan", "berlangsung"},
    {"ditetapkan", "dipilih", "fiksasi", "fiks", "fix", "memfiksasi", "ditentukan"},
    {"pendaftaran", "pendaftar", "peserta", "registrasi"},
    {"vendor", "penyedia", "pemasok", "supplier"},
    {"sewa", "rental", "persewaan"},
    # Notulen menulis "dc" (dresscode), bukan "dresscode"; tanpa grup ini
    # subjek pertanyaan dianggap asing dan bukti ditolak.
    {"dc", "dresscode"},
]
SYNONYM_TERMS = set().union(*SYNONYMS)
DOMAIN_TERMS = SYNONYM_TERMS | {"proyektor", "konsumsi", "lanyard", "cocard", "seminar",
                              "merch", "keamanan", "juri", "moderator", "mc"}
# Presentation and intent words may be absent from a source; subject names must match.
INTENT_TERMS = set().union(*(group for group in SYNONYMS if group & {
    "vendor", "sewa", "progres", "jobdesk", "ditetapkan", "tanggal"}))
ALIASES = {"gimana": "bagaimana", "gmn": "bagaimana", "jelasin": "jelaskan",
           "bandingin": "bandingkan", "penanggungjawab": "penanggung jawab",
           "ricebox": "rice box", "udah": "sudah", "sapa": "siapa",
           "siapakah": "siapa", "kpn": "kapan"}
ORDINALS = {"pertama": 1, "kedua": 2, "ketiga": 3, "keempat": 4, "kelima": 5,
            "keenam": 6, "ketujuh": 7, "kedelapan": 8, "kesembilan": 9, "kesepuluh": 10}
STOPWORDS.update(ORDINALS)
STOPWORDS.update({"vs", "versus", "sd"})
# Nama diri ditulis dengan huruf besar di tengah kalimat; kata pertama kalimat dikecualikan.
CAPITALIZED = re.compile(r"(?<!^)\b[A-Z][A-Za-z]*\b")
MEETING_VALUE = r"(?:\d{1,3}|" + "|".join(ORDINALS) + r")\b"
MEETING_PREFIX = r"(?:rapat|rabes)(?:\s+besar)?\s*(?:ke\s*[-:]?\s*)?"
MEETING_REFERENCE = re.compile(MEETING_PREFIX + "(?P<value>" + MEETING_VALUE + ")")
MEETING_CONTINUATION = re.compile(
    r"\s*(?P<connector>,|dan|atau|dengan|versus|vs\.?|sampai|hingga|s\.?d\.?|[-–—])\s*"
    r"(?:(?:rapat|rabes)(?:\s+besar)?\s*)?(?:ke\s*[-:]?\s*)?"
    "(?P<value>" + MEETING_VALUE + ")")


def normalize_query(query: str) -> str:
    query = unicodedata.normalize("NFKC", query).lower()
    return re.sub(r"[^\W_]+", lambda match: ALIASES.get(match[0], match[0]), query)


def meeting_numbers(query: str) -> tuple[int, ...]:
    """Recognize a single meeting, an explicit list, or an inclusive range."""
    query = normalize_query(query)
    numbers = set()

    def value(text):
        return int(text) if text.isdigit() else ORDINALS[text]

    for match in MEETING_REFERENCE.finditer(query):
        previous = value(match["value"])
        numbers.add(previous)
        end = match.end()
        while continuation := MEETING_CONTINUATION.match(query, end):
            current = value(continuation["value"])
            if continuation["connector"] in {"sampai", "hingga", "sd", "s.d", "s.d.", "-", "–", "—"}:
                numbers.update(range(min(previous, current), max(previous, current) + 1))
            else:
                numbers.add(current)
            previous, end = current, continuation.end()
    return tuple(sorted(numbers))


class SemanticEncoder:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = None
        self.lock = threading.Lock()

    def encode(self, texts: list[str]) -> list[list[float]]:
        with self.lock:
            if self.model is None:
                from sentence_transformers import SentenceTransformer
                self.model = SentenceTransformer(self.settings.embedding_model,
                    local_files_only=self.settings.embedding_local_only)
            return self.model.encode(texts, normalize_embeddings=True, batch_size=32,
                                     show_progress_bar=False).tolist()


def tokenize(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE))


def query_groups(query: str) -> list[set[str]]:
    query = normalize_query(query)
    if re.search(r"\bkapan\b", query, re.I):
        query += " tanggal"
    query = re.sub(r"(?:rapat|rabes)(?:\s+besar)?\s*(?:ke\s*[-:]?\s*)?\d+", " ", query, flags=re.I)
    query = re.sub(r"\bdivisi\s+(?:" + "|".join(DIVISIONS) + r")\b", " ", query, flags=re.I)
    # Stopword yang juga anggota SYNONYMS atau nama divisi tetap membawa topik:
    # "perkembangan" -> grup progres, "acara" -> kata kunci divisi Acara. Sebelum ini
    # kata seperti itu dibuang lebih dulu sehingga grup sinonimnya tak pernah terpicu.
    # Istilah yang ditulis terpisah oleh pengguna ("dress code") digabung bila bentuk
    # gabungannya memang dikenal, lalu potongannya dibuang supaya tidak terhitung
    # sebagai istilah asing palsu.
    words = re.findall(r"[^\W_]+", query)
    pairs = {left + right: (left, right) for left, right in zip(words, words[1:])
             if left + right in SYNONYM_TERMS}
    dropped = {part for parts in pairs.values() for part in parts}
    tokens = sorted(t for t in tokenize(query) | set(pairs) if t not in dropped and len(t) > 1
                    and not t.isdigit() and (t not in STOPWORDS or t in SYNONYM_TERMS or t in DIVISIONS))
    groups = []
    for token in tokens[:24]:
        if token.endswith("nya") and token[:-3] in SYNONYM_TERMS:
            token = token[:-3]
        group = next((synonyms for synonyms in SYNONYMS if token in synonyms), {token})
        if group not in groups:
            groups.append(group)
    return groups


def one_edit_apart(left: str, right: str) -> bool:
    """One insertion, deletion, substitution or adjacent transposition, never fuzzy names."""
    if abs(len(left) - len(right)) > 1 or left == right:
        return False
    if len(left) == len(right):
        changed = [i for i, (a, b) in enumerate(zip(left, right)) if a != b]
        return len(changed) == 1 or (len(changed) == 2 and changed[1] == changed[0] + 1
            and left[changed[0]] == right[changed[1]] and left[changed[1]] == right[changed[0]])
    shorter, longer = sorted((left, right), key=len)
    index = next((i for i, (a, b) in enumerate(zip(shorter, longer)) if a != b), len(shorter))
    return shorter[index:] == longer[index + 1:]


def expand_query(conn, groups: list[set[str]]) -> tuple[list[set[str]], dict[str, str]]:
    """Use the live FTS vocabulary; keep unknown subjects instead of silently dropping them."""
    expanded, corrections = [], {}
    # A connection-local vocabulary also works on databases created by earlier versions.
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.query_vocab USING fts5vocab(main, chunks_fts, 'row')")
    for group in groups:
        if len(group) != 1:
            expanded.append(group)
            continue
        term = next(iter(group))
        replacement = None
        if term.endswith("nya") and term[:-3] in DOMAIN_TERMS:
            stem = term[:-3]
            replacement = stem
        elif conn.execute("SELECT 1 FROM query_vocab WHERE term=?", (term,)).fetchone():
            expanded.append(group)
            continue
        # Only expand to known domain vocabulary. Arbitrary person/organisation names
        # must never be rewritten to a different person/organisation in the archive.
        if replacement is None and len(term) >= 5:
            alternatives = [word for word in DOMAIN_TERMS if len(word) >= 5
                            and word[0] == term[0] and one_edit_apart(term, word)]
            choices = set(alternatives)
            if len(choices) == 1:
                replacement = choices.pop()
        if replacement:
            corrections[term] = replacement
            group = next((synonyms for synonyms in SYNONYMS if replacement in synonyms), {replacement})
        if group not in expanded:
            expanded.append(group)
    return expanded, corrections


def resolve_followup(req: PertanyaanRequest) -> PertanyaanRequest:
    """Carry a user's topic forward, while current meeting/year/division takes priority."""
    if not req.history:
        return req
    query = normalize_query(req.pertanyaan)
    if re.search(r"\b(rangkum|rangkuman|ringkasan)\b", query) and not re.search(r"\b(itu|tersebut|mereka)\b", query):
        return req
    groups = query_groups(query)
    topicless = not any(not group <= INTENT_TERMS for group in groups)
    if not topicless:
        return req
    division = req.divisi or infer_division(req.pertanyaan)
    for message in reversed(req.history):
        if message.role != "user":
            continue
        prior = normalize_query(message.content[:600])
        division = division or infer_division(prior)
        # Extract topics rather than appending old temporal constraints to a new question.
        prior = MEETING_REFERENCE.sub(" ", prior)
        prior = re.sub(r"\b(?:20\d{2}|terbaru|terakhir|terkini)\b", " ", prior)
        tokens = tokenize(prior)
        terms = [sorted(group & tokens or group)[0] for group in query_groups(prior)
                 if not group <= INTENT_TERMS and not group & set(DIVISIONS)]
        if terms:
            return req.model_copy(update={"pertanyaan": req.pertanyaan + " " + " ".join(terms),
                                          "divisi": division})
    return req


def infer_division(query: str) -> str | None:
    explicit = re.search(r"\bdivisi\s+(" + "|".join(DIVISIONS) + r")\b", query, re.I)
    if explicit:
        return DIVISIONS[explicit[1].lower()]
    inferred = {DIVISIONS[token] for token in tokenize(query) if token in DIVISIONS and token != "acara"}
    return next(iter(inferred)) if len(inferred) == 1 else None


def build_filters(req: PertanyaanRequest):
    conditions, parameters = [], []
    division = req.divisi or infer_division(req.pertanyaan)
    if division:
        division = DIVISIONS.get(division.lower(), division)
        conditions.append("(c.divisi = ? COLLATE NOCASE OR d.divisi = ? COLLATE NOCASE)")
        parameters.extend([division, division])
    requested_year = re.search(r"\b(20\d{2})\b", req.pertanyaan)
    year = req.tahun or (int(requested_year[1]) if requested_year else None)
    if year:
        conditions.append("coalesce(CAST(substr(c.meeting_date,1,4) AS INTEGER),d.tahun) = ?")
        parameters.append(year)
    if req.document_id:
        conditions.append("d.id = ?")
        parameters.append(req.document_id)
    meetings = meeting_numbers(req.pertanyaan)
    if len(meetings) == 1:
        conditions.append("c.meeting_number = ?")
        parameters.append(meetings[0])
    elif meetings:
        conditions.append("c.meeting_number IN (" + ",".join("?" for _ in meetings) + ")")
        parameters.extend(meetings)
    return conditions, parameters


def person_question(query: str) -> bool:
    return bool(re.search(r"\bsiapa\b", normalize_query(query)))


def comparison_question(query: str) -> bool:
    query = normalize_query(query)
    return bool(len(meeting_numbers(query)) > 1
                or re.search(r"\b(bandingkan|perbandingan|perubahan|antar|semua|seluruh|riwayat)\b", query)
                or (re.search(r"\bperkembangan\b", query)
                    and not re.search(r"\b(terbaru|terakhir|terkini)\b", query)))


def looks_like_name(query: str, group: set[str]) -> bool:
    """Nama diri tidak boleh dianggap istilah asing biasa; orangnya jangan diganti diam-diam."""
    return bool({word.lower() for word in CAPITALIZED.findall(query)} & group)


def log_vocab_misses(settings: Settings, query: str, terms: list[str], groups: list[set[str]],
                     corpus_tokens: set[str]):
    """Catat istilah yang tidak ada di kosakata arsip; dirangkum oleh vocab_misses.py."""
    if not terms:
        return
    known = sorted({term for group in groups for term in group if term in corpus_tokens})[:12]
    try:
        path = settings.data_dir / "vocab_misses.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "query": query, "terms": terms, "matched": known}, ensure_ascii=False) + "\n")
    except OSError:
        logger.warning("Gagal menulis vocab_misses.jsonl", exc_info=True)


def retrieve(repository: Repository, settings: Settings, req: PertanyaanRequest, semantic=None):
    groups = query_groups(req.pertanyaan)
    # Semua kata isi bisa habis dimakan STOPWORDS ("bandingkan perkembangan acara pada
    # semua rapat"). Dulu ini berhenti sebagai "bukti belum ditemukan"; sekarang sajikan
    # potongan representatif per bagian dan katakan terus terang bahwa kata kuncinya habis.
    keywordless = not groups
    overview = keywordless
    conditions, parameters = build_filters(req)
    columns = "c.*,d.nama_file,d.tahun,d.meeting_number source_meeting_number"
    join = " FROM chunks c JOIN documents d ON d.id=c.document_id "
    explicit_latest = bool(re.search(r"\b(terbaru|terakhir|terkini)\b", req.pertanyaan, re.I))
    compare = comparison_question(req.pertanyaan)
    historical = bool(re.search(r"\b(pertama|kedua|ketiga|keempat|awal|dulu|sebelumnya)\b", req.pertanyaan, re.I))
    specific_meeting = any("c.meeting_number" in condition for condition in conditions)
    implicit_latest = person_question(req.pertanyaan) and not (compare or historical or specific_meeting)
    latest = explicit_latest or implicit_latest
    as_of = None
    with repository.connect() as conn:
        # Frekuensi dokumen setiap istilah arsip; dipakai saat syarat antar konsep
        # tidak menyisakan hasil (lihat tangga pelonggaran di bawah).
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.query_vocab USING fts5vocab(main, chunks_fts, 'row')")
        vocabulary = {row[0]: row[1] for row in conn.execute("SELECT term, doc FROM temp.query_vocab")}
        groups, corrections = expand_query(conn, groups) if groups else ([], {})
        if latest:
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            row = conn.execute("SELECT max(c.meeting_date)" + join + where, parameters).fetchone()
            if row[0]:
                as_of = row[0]
                conditions.append("c.meeting_date=?")
                parameters.append(row[0])
        where = " AND " + " AND ".join(conditions) if conditions else ""
        # Only alphanumeric tokens reach MATCH; user FTS operators are never executed.
        if overview:
            rows = conn.execute("SELECT " + columns + ", row_number() OVER (PARTITION BY "
                "c.document_id,c.meeting_date,c.divisi ORDER BY length(c.konten_teks) DESC,c.id) section_rank" + join +
                " WHERE 1=1" + where + " ORDER BY section_rank,c.meeting_date DESC,c.divisi,c.id LIMIT 120",
                parameters).fetchall()
        else:
            expression = " OR ".join('"' + word + '"' for group in groups for word in sorted(group))
            rows = conn.execute("SELECT " + columns + ", bm25(chunks_fts, 1.0, 0.35) bm25_score" + join +
                " JOIN chunks_fts ON chunks_fts.rowid=c.id WHERE chunks_fts MATCH ?" + where +
                " ORDER BY bm25_score, c.id LIMIT 120", [expression, *parameters]).fetchall()
        candidates = {row["id"]: {**dict(row), "rrf": 1 / (60 + rank)} for rank, row in enumerate(rows, 1)}
        warning = ("Pertanyaan ini tidak menyisakan kata kunci yang bisa dicari; yang "
                   "ditampilkan potongan representatif per bagian dan divisi.") if keywordless else None
        semantic_failed = False
        strategy = "overview" if overview else "bm25"
        if semantic is not None and not overview:
            try:
                vector = semantic.encode([req.pertanyaan])[0]
                semantic_rows = conn.execute("SELECT " + columns + join +
                    " WHERE c.embedding_model=? AND c.embedding IS NOT NULL" + where,
                    [settings.embedding_model, *parameters]).fetchall()
                scored = []
                for row in semantic_rows:
                    embedding = json.loads(row["embedding"])
                    if len(embedding) != len(vector):
                        continue
                    denominator = math.sqrt(sum(x*x for x in vector) * sum(x*x for x in embedding))
                    score = sum(x*y for x, y in zip(vector, embedding)) / denominator if denominator else 0
                    if score >= 0.58:
                        scored.append((score, dict(row)))
                for rank, (score, row) in enumerate(sorted(scored, key=lambda pair: pair[0], reverse=True)[:60], 1):
                    candidate = candidates.setdefault(row["id"], {**row, "rrf": 0})
                    candidate["rrf"] += 1 / (60 + rank)
                    candidate["semantic_score"] = score
                strategy = "hybrid" if semantic_rows else "bm25"
                if not semantic_rows:
                    warning = "Belum ada embedding untuk model aktif. Jalankan ingest.py --reindex."
            except Exception:
                logger.exception("Pencarian semantik gagal; menggunakan BM25")
                semantic_failed = True
                warning = "Pencarian semantik tidak tersedia; hasil menggunakan pencarian kata kunci."

    qualified = []
    # Unknown subjects (e.g. bitcoin) must not match generic words such as "harga".
    # Require each query concept to exist among the filtered candidate texts.
    corpus_tokens = set()
    candidate_tokens = {}
    for candidate in candidates.values():
        text_tokens = tokenize(candidate["konten_teks"] + " " + candidate["divisi"])
        candidate_tokens[candidate["id"]] = text_tokens
        corpus_tokens.update(text_tokens)
    subjects = [group for group in groups if not group <= INTENT_TERMS]
    required_groups = subjects or groups
    # Istilah yang tidak ada sama sekali di arsip tidak boleh mem-veto seluruh hasil:
    # notulen menulis "dc", pengguna menulis "dresscode". Istilah itu keluar dari syarat
    # wajib, tetap dipakai untuk skor, dan dilaporkan sebagai unknown_terms supaya
    # jawabannya jujur. Harga yang tetap dijaga: nama diri (huruf besar di tengah kalimat)
    # wajib cocok, agar jawaban tidak berpindah ke orang atau organisasi lain.
    unknown_groups = [group for group in required_groups
                      if not group & corpus_tokens and not looks_like_name(req.pertanyaan, group)]
    unknown_terms = sorted(term for group in unknown_groups for term in group)
    required_groups = [group for group in required_groups if group not in unknown_groups]
    # Tangga terakhir: kalau tidak ada satu pun kandidat yang memuat semua konsep wajib
    # (mis. "dresscode ketika hari h": arsip memakai "dc", dan "ketika" tidak pernah
    # muncul di potongan yang sama), sisakan konsep paling spesifik dan sebutkan yang
    # dilepas. Tanpa ini pertanyaan seperti itu berakhir tanpa jawaban.
    relaxed_terms: list[str] = []
    if len(required_groups) > 1 and candidates:
        containing = [{candidate["id"] for candidate in candidates.values()
                       if group & candidate_tokens[candidate["id"]]} for group in required_groups]
        if not set.intersection(*containing):
            rarest = min(required_groups, key=lambda group: min(vocabulary.get(term, 0) for term in group))
            relaxed_terms = sorted(term for group in required_groups if group is not rarest for term in group)
            required_groups = [rarest]
    missing_concepts = any(not group & corpus_tokens for group in required_groups)
    log_vocab_misses(settings, req.pertanyaan, unknown_terms, groups, corpus_tokens)
    for candidate in candidates.values():
        if overview:
            candidate.update(coverage=1.0, score=candidate["rrf"])
            qualified.append(candidate)
            continue
        tokens = candidate_tokens[candidate["id"]]
        coverage = sum(bool(group & tokens) for group in groups) / len(groups)
        subject_coverage = (sum(bool(group & tokens) for group in required_groups) / len(required_groups)
                            if required_groups else 1.0)
        minimum = 1.0 if len(required_groups) <= 2 else 0.6
        if (missing_concepts or subject_coverage < minimum) and candidate.get("semantic_score", 0) < 0.65:
            continue
        candidate["coverage"] = coverage
        # Coverage prevents a single frequent keyword from outranking a precise match.
        candidate["score"] = candidate["rrf"] * (0.4 + 0.6 * coverage)
        # Prefer evidence whose concepts occur together, rather than scattered dialogue.
        local_coverage = max((sum(bool(group & line_tokens) for group in groups) / len(groups)
                              for line_tokens in map(tokenize, candidate["konten_teks"].splitlines())), default=0)
        candidate["score"] *= 1 + 0.25 * local_coverage
        if re.search(r"\b(progres|progress|perkembangan)\b", req.pertanyaan, re.I):
            for group in groups:
                topic = "|".join(re.escape(term) for term in group)
                if re.search(r"(?:progress|progres)\s+(?:" + topic + r")\b", candidate["konten_teks"], re.I):
                    candidate["score"] *= 1.7
                    break
        if candidate["meeting_number"] == candidate["source_meeting_number"]:
            candidate["score"] *= 1.12
        # Distinguish the person filling a role from the committee member handling it.
        # A progress/decision sentence is stronger evidence than a jobdesk allocation.
        if person_question(req.pertanyaan) and not re.search(
                r"\b(pj|pic|penanggung|jobdesk|mengurus|menangani)\b", req.pertanyaan, re.I):
            if re.search(r"(?:juri|pembicara|narasumber|moderator|mc)\s+(?:sudah\s+)?(?:fiks|fix|adalah|yaitu|dari|dengan)",
                         candidate["konten_teks"], re.I):
                candidate["score"] *= 1.8
            if re.search(r"\b(?:pak|bu|bapak|ibu|kak|mas)\s+[A-Z]", candidate["konten_teks"], re.I):
                candidate["score"] *= 1.15
            if "Pembagian Job desk" in candidate["konten_teks"] or "Rincian Jobdesk" in candidate["konten_teks"]:
                candidate["score"] *= 0.35
        if re.search(r"\bkapan\s+(?:rapat|rabes)\b", req.pertanyaan, re.I) and re.search(
                r"Rapat ke\s*\d+.*?Tanggal", candidate["konten_teks"], re.I | re.S):
            candidate["score"] *= 2
        qualified.append(candidate)
    qualified.sort(key=lambda c: (-c["score"], c["id"]))
    selected, seen_text = [], set()
    page_counts = {}

    def append(candidate):
        page = (candidate["document_id"], candidate["page_num"])
        normalized = " ".join(candidate["konten_teks"].split()).lower()
        dedup_tokens = tokenize(normalized)
        if normalized in seen_text or page_counts.get(page, 0) >= 2:
            return
        for prior in selected:
            if (candidate["meeting_date"], candidate["divisi"]) == (prior["meeting_date"], prior["divisi"]):
                previous = " ".join(prior["konten_teks"].split()).lower()
                prior_tokens = prior["_dedup_tokens"]
                length_ratio = min(len(normalized), len(previous)) / max(len(normalized), len(previous), 1)
                token_overlap = len(dedup_tokens & prior_tokens) / max(1, len(dedup_tokens | prior_tokens))
                if length_ratio >= 0.75 and token_overlap >= 0.7 and difflib.SequenceMatcher(
                        None, normalized, previous, autojunk=False).ratio() > 0.88:
                    return
        seen_text.add(normalized)
        page_counts[page] = page_counts.get(page, 0) + 1
        candidate["_dedup_tokens"] = dedup_tokens
        selected.append(candidate)

    if compare:
        seen_meetings = set()
        for candidate in qualified:
            meeting = (candidate["meeting_number"], candidate["meeting_date"])
            if meeting == (None, None):
                meeting = (candidate["document_id"], None)
            if meeting not in seen_meetings and len(selected) < req.top_k:
                append(candidate)
                seen_meetings.add(meeting)
    for candidate in qualified:
        if len(selected) >= req.top_k:
            break
        append(candidate)
    if unknown_terms and not warning:
        warning = ("Istilah " + ", ".join(f"'{term}'" for term in unknown_terms)
                   + " tidak ditemukan di arsip; jawaban ini disusun dari istilah lain yang cocok.")
    elif relaxed_terms and not warning:
        warning = ("Istilah " + ", ".join(f"'{term}'" for term in relaxed_terms)
                   + " tidak muncul bersama istilah lain di arsip; hasil ini memakai istilah paling spesifik.")
    return selected, {"retrieval": strategy, "warning": warning,
                      "unknown_terms": unknown_terms, "keywordless": keywordless,
                      "relaxed_terms": relaxed_terms,
                      "temporal_scope": "latest_implicit" if implicit_latest else "latest_explicit" if explicit_latest
                        else "specific_meeting" if specific_meeting else "all_meetings",
                      "as_of": as_of, "query_corrections": corrections,
                      "candidate_count": len(candidates), "qualified_count": len(qualified),
                      "semantic_fallback": semantic_failed}


def references(chunks: list[dict]) -> list[dict]:
    return [{
        "id": f"S{i}", "document_id": chunk["document_id"], "file": chunk["nama_file"],
        "halaman": chunk["page_num"], "divisi": chunk["divisi"], "tahun": chunk["tahun"],
        "tanggal_rapat": chunk["meeting_date"], "rapat_ke": chunk["meeting_number"],
        "kutipan": chunk["konten_teks"], "url": f"/documents/{chunk['document_id']}/pdf#page={chunk['page_num']}",
    } for i, chunk in enumerate(chunks, 1)]
