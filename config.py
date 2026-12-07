"""Configuration without model downloads or database connections at import time."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def flag(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes"}


def local_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


@dataclass(frozen=True)
class Settings:
    data_dir: Path = local_path(os.getenv("DATA_DIR", "data"))
    dataset_dir: Path = local_path(os.getenv("DATASET_DIR", "."))
    dataset_glob: str = os.getenv("DATASET_GLOB", "NOTULA RABES STECH 2026 *.pdf")
    auto_import: bool = flag("AUTO_IMPORT", True)
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "25"))
    max_pdf_pages: int = int(os.getenv("MAX_PDF_PAGES", "300"))
    answer_mode: str = os.getenv("ANSWER_MODE", "auto")
    llm_provider: str = os.getenv("LLM_PROVIDER", "gemini")
    gemini_api_key: str = field(default=os.getenv("GEMINI_API_KEY", ""), repr=False)
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    gemini_timeout: float = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "40"))
    gemini_max_tokens: int = int(os.getenv("GEMINI_MAX_TOKENS", "2048"))
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    openai_api_key: str = field(default=os.getenv("OPENAI_API_KEY", ""), repr=False)
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_timeout: float = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "40"))
    openai_max_tokens: int = int(os.getenv("OPENAI_MAX_TOKENS", "2048"))
    generation_concurrency: int = int(os.getenv("GENERATION_CONCURRENCY", "0"))
    semantic_search: bool = flag("SEMANTIC_SEARCH", False)
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    embedding_local_only: bool = flag("EMBEDDING_LOCAL_ONLY", True)
    api_key: str = os.getenv("API_KEY", "")

    def __post_init__(self):
        if self.answer_mode not in {"auto", "extractive", "gemini", "openai"}:
            raise ValueError("ANSWER_MODE harus auto, extractive, gemini, atau openai.")
        if self.llm_provider not in {"gemini", "openai"}:
            raise ValueError("LLM_PROVIDER harus gemini atau openai.")
        if not 0 <= self.generation_concurrency <= 16:
            raise ValueError("GENERATION_CONCURRENCY harus 0 (otomatis) atau 1–16.")
        if self.gemini_timeout <= 0 or not 256 <= self.gemini_max_tokens <= 8192:
            raise ValueError("Timeout atau batas token Gemini tidak valid.")
        if self.openai_timeout <= 0 or not 256 <= self.openai_max_tokens <= 8192:
            raise ValueError("Timeout atau batas token provider OpenAI-compatible tidak valid.")
        if min(self.max_upload_mb, self.max_pdf_pages) <= 0:
            raise ValueError("Batas unggahan dan halaman harus positif.")

    @property
    def provider(self) -> str:
        return self.answer_mode if self.answer_mode in {"gemini", "openai"} else self.llm_provider

    @property
    def generation_timeout(self) -> float:
        return self.openai_timeout if self.provider == "openai" else self.gemini_timeout

    @property
    def generation_max_tokens(self) -> int:
        return self.openai_max_tokens if self.provider == "openai" else self.gemini_max_tokens

    @property
    def generation_slots(self) -> int:
        return self.generation_concurrency or 4

    @property
    def db_path(self) -> Path:
        return self.data_dir / "campusorg.sqlite3"
