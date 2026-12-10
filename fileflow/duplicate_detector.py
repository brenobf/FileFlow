"""Detecção informativa de arquivos com conteúdo idêntico (SHA-256)."""

import hashlib
import logging
import os
import stat
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from fileflow.config import HASH_CHUNK_SIZE
from fileflow.filesystem import is_link_or_reparse, sanitize_text
from fileflow.models import FileIssue

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DuplicateResult:
    """Grupos de arquivos idênticos e arquivos que não puderam ser lidos."""

    groups: tuple[tuple[Path, ...], ...]
    errors: tuple[FileIssue, ...]
    files_analyzed: int


def compute_sha256(path: Path, chunk_size: int = HASH_CHUNK_SIZE) -> str:
    """Calcula SHA-256 com leitura estável, sem seguir links simbólicos."""
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size <= 0:
        raise ValueError("chunk_size deve ser um inteiro positivo")
    if is_link_or_reparse(path):
        raise OSError("Links e pontos de nova análise não são lidos")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise OSError("A entrada não é um arquivo regular")
        try:
            path_before = path.lstat()
        except OSError as error:
            raise OSError("O arquivo mudou durante a leitura") from error
        if (before.st_dev, before.st_ino) != (path_before.st_dev, path_before.st_ino):
            raise OSError("O arquivo foi substituído durante a leitura")
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
        after = os.fstat(stream.fileno())
        try:
            path_after = path.lstat()
        except OSError as error:
            raise OSError("O arquivo mudou durante a leitura") from error
        identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        path_identity = (path_after.st_dev, path_after.st_ino, path_after.st_size, path_after.st_mtime_ns)
        if identity_before != identity_after or identity_after != path_identity:
            raise OSError("O arquivo foi alterado durante a leitura")
        return digest.hexdigest()


def find_duplicates(files: Iterable[Path], chunk_size: int = HASH_CHUNK_SIZE) -> DuplicateResult:
    """Agrupa arquivos com conteúdo idêntico. Arquivos vazios são desconsiderados.

    Os arquivos são agrupados por tamanho e só os de mesmo tamanho têm o hash calculado.
    Nenhum arquivo é alterado.
    """
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size <= 0:
        raise ValueError("chunk_size deve ser um inteiro positivo")
    candidates = list(files)
    errors: list[FileIssue] = []
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in candidates:
        try:
            if is_link_or_reparse(path):
                raise OSError("Link ou ponto de nova análise ignorado")
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise OSError("A entrada não é um arquivo regular")
            if info.st_size > 0:
                by_size[info.st_size].append(path)
        except OSError as error:
            logger.warning("Não foi possível inspecionar %s: %s", sanitize_text(path.name), type(error).__name__)
            errors.append(FileIssue(path, "não foi possível ler o arquivo com segurança"))

    by_content: dict[tuple[int, str], list[Path]] = defaultdict(list)
    for size, same_size in by_size.items():
        if len(same_size) < 2:
            continue
        for path in same_size:
            try:
                by_content[(size, compute_sha256(path, chunk_size))].append(path)
            except (OSError, ValueError) as error:
                logger.warning("Falha ao calcular o hash de %s: %s", sanitize_text(path.name), type(error).__name__)
                errors.append(FileIssue(path, "não foi possível ler o arquivo com segurança"))

    groups = sorted(
        (tuple(sorted(group)) for group in by_content.values() if len(group) > 1),
        key=lambda group: str(group[0]).casefold(),
    )
    return DuplicateResult(tuple(groups), tuple(errors), len(candidates))
