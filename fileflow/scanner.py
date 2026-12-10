"""Listagem dos arquivos diretamente contidos na pasta selecionada."""

import logging
import stat
from dataclasses import dataclass
from pathlib import Path

from fileflow.config import IGNORED_EXTENSIONS, IGNORED_NAME_PREFIXES
from fileflow.exceptions import InvalidDirectoryError
from fileflow.filesystem import is_link_or_reparse, sanitize_text
from fileflow.models import FileIssue

logger = logging.getLogger(__name__)

_HIDDEN_ATTRIBUTES = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM


@dataclass(frozen=True)
class ScanResult:
    """Resultado da análise: arquivos aptos e arquivos ignorados."""

    directory: Path
    files: tuple[Path, ...]
    skipped: tuple[FileIssue, ...]

    @property
    def total_found(self) -> int:
        """Quantidade de arquivos encontrados (aptos e ignorados)."""
        return len(self.files) + len(self.skipped)


def scan_directory(directory: Path, include_hidden: bool = False) -> ScanResult:
    """Lista os arquivos do primeiro nível da pasta, sem entrar em subpastas."""
    if is_link_or_reparse(directory) or not directory.is_dir():
        raise InvalidDirectoryError("A pasta selecionada não é um diretório seguro.")
    try:
        entries = sorted(directory.iterdir(), key=lambda entry: entry.name.casefold())
    except OSError as error:
        logger.error("Falha ao listar %s: %s", sanitize_text(directory), type(error).__name__)
        raise InvalidDirectoryError("Não foi possível listar o conteúdo da pasta.") from error

    files: list[Path] = []
    skipped: list[FileIssue] = []
    for entry in entries:
        try:
            if not entry.is_symlink() and not is_link_or_reparse(entry) and entry.is_dir():
                continue
            reason = ignore_reason(entry, include_hidden)
        except OSError as error:
            logger.warning("Entrada inacessível %s: %s", sanitize_text(entry.name), type(error).__name__)
            skipped.append(FileIssue(entry, "sem permissão ou inacessível"))
            continue
        if reason is None:
            files.append(entry)
        else:
            skipped.append(FileIssue(entry, reason))
    return ScanResult(directory, tuple(files), tuple(skipped))


def ignore_reason(entry: Path, include_hidden: bool = False) -> str | None:
    """Retorna o motivo para ignorar a entrada, ou None se ela puder ser organizada."""
    if entry.is_symlink():
        return "link simbólico (não é seguido por segurança)"
    if is_link_or_reparse(entry):
        return "junction ou ponto de nova análise (não é seguido por segurança)"
    try:
        info = entry.lstat()
    except OSError:
        return "sem permissão ou inacessível"
    if not stat.S_ISREG(info.st_mode):
        return "não é um arquivo comum"
    if info.st_nlink > 1:
        return "arquivo com hard links (ignorado por segurança)"
    if not include_hidden and is_hidden(entry):
        return "arquivo oculto ou de sistema"
    if entry.name.startswith(IGNORED_NAME_PREFIXES):
        return "arquivo temporário (documento possivelmente aberto em outro programa)"
    if entry.suffix.lower() in IGNORED_EXTENSIONS:
        return "download incompleto ou arquivo temporário"
    return None


def is_hidden(path: Path) -> bool:
    """Indica se o arquivo é oculto (nome iniciado por ponto ou atributo do Windows)."""
    if path.name.startswith("."):
        return True
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    mac_hidden = bool(getattr(info, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0x00008000))
    return bool(attributes & _HIDDEN_ATTRIBUTES) or mac_hidden
