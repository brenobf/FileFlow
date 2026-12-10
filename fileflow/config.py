"""Configurações centrais do FileFlow.

Para adicionar uma extensão ou categoria, edite apenas o dicionário CATEGORIES.
"""

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

APP_NAME = "FileFlow"
APP_VERSION = "1.0.0"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
LOGS_DIR = PROJECT_ROOT / "logs"

LOG_FILE_NAME = "fileflow.log"
HISTORY_FILE_NAME = "history.json"
REPORTS_DIR_NAME = "reports"

OTHERS_CATEGORY = "Outros"

CATEGORIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "Documentos": (".pdf", ".doc", ".docx", ".txt", ".odt", ".rtf", ".md", ".markdown"),
        "Imagens": (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".tiff", ".tif", ".heic", ".heif"),
        "Vídeos": (".mp4", ".avi", ".mkv", ".mov", ".wmv", ".webm"),
        "Músicas": (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"),
        "Planilhas": (".xlsx", ".xls", ".csv", ".ods"),
        "Apresentações": (".ppt", ".pptx", ".odp"),
        "Programas": (
            ".py", ".java", ".js", ".html", ".css", ".cpp", ".c",
            ".php", ".sql", ".json", ".xml", ".yaml", ".yml", ".exe", ".msi", ".bat", ".cmd", ".sh", ".ps1",
        ),
        "Compactados": (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tar.gz", ".tar.bz2", ".tar.xz"),
    }
)

IGNORED_EXTENSIONS = frozenset({".crdownload", ".part", ".partial", ".download", ".tmp"})
IGNORED_NAME_PREFIXES = ("~$",)

HASH_CHUNK_SIZE = 1024 * 1024
MAX_RENAME_ATTEMPTS = 10_000
CONFIRMATION_WORD = "SIM"
HISTORY_DISPLAY_LIMIT = 10
