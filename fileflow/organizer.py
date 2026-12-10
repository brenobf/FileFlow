"""Planejamento e execução conservadora da organização de arquivos."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import logging
import json
from datetime import datetime
import os
import secrets
import shutil
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fileflow.classifier import classify_file
from fileflow.config import MAX_RENAME_ATTEMPTS
from fileflow.exceptions import FileFlowError, UnsafeDirectoryError
from fileflow.filesystem import directory_identity, is_link_or_reparse, sanitize_text
from fileflow.models import FileIssue
from fileflow.scanner import ScanResult
from fileflow.validator import is_protected_directory

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FileSnapshot:
    """Características usadas para detectar substituições após a simulação."""
    size: int
    modified_ns: int
    device: int
    inode: int
    links: int

    @classmethod
    def capture(cls, path: Path) -> FileSnapshot:
        info = path.lstat()
        return cls(info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino, info.st_nlink)


@dataclass(frozen=True)
class PlannedMove:
    source: Path
    destination: Path
    category: str
    snapshot: FileSnapshot

    @property
    def renamed(self) -> bool:
        return self.source.name != self.destination.name


@dataclass(frozen=True)
class OrganizationPlan:
    directory: Path
    moves: tuple[PlannedMove, ...]
    skipped: tuple[FileIssue, ...]
    total_found: int
    directory_id: tuple[int, int] | None = None

    @property
    def categories(self) -> tuple[str, ...]:
        return tuple(sorted({move.category for move in self.moves}))

    @property
    def conflicts(self) -> tuple[PlannedMove, ...]:
        return tuple(move for move in self.moves if move.renamed)


@dataclass(frozen=True)
class MoveOutcome:
    source: Path
    destination: Path
    category: str


@dataclass(frozen=True)
class ExecutionResult:
    directory: Path
    moved: tuple[MoveOutcome, ...]
    failed: tuple[FileIssue, ...]
    skipped: tuple[FileIssue, ...]
    total_found: int
    interrupted: bool = False
    journal_path: Path | None = None

    @property
    def categories_used(self) -> tuple[str, ...]:
        return tuple(sorted({outcome.category for outcome in self.moved}))


def build_plan(scan: ScanResult, extension_map: Mapping[str, str] | None = None) -> OrganizationPlan:
    """Monta simulação sem criar arquivos ou diretórios."""
    moves: list[PlannedMove] = []
    skipped = list(scan.skipped)
    taken_names: dict[str, set[str] | None] = {}
    for source in scan.files:
        category = classify_file(source, extension_map)
        target_dir = scan.directory / category
        if category not in taken_names:
            taken_names[category] = _names_in_category(target_dir)
        names = taken_names[category]
        if names is None:
            skipped.append(FileIssue(source, f"a pasta de destino '{category}' não pode ser usada com segurança"))
            continue
        try:
            snapshot = FileSnapshot.capture(source)
            destination = unique_destination(target_dir, source.name, names)
        except (OSError, FileFlowError) as error:
            logger.warning("Falha ao planejar %s: %s", sanitize_text(source.name), type(error).__name__)
            skipped.append(FileIssue(source, "não foi possível planejar o destino com segurança"))
            continue
        names.add(destination.name.casefold())
        moves.append(PlannedMove(source, destination, category, snapshot))
    return OrganizationPlan(scan.directory, tuple(moves), tuple(skipped), scan.total_found, directory_identity(scan.directory))


def execute_plan(plan: OrganizationPlan) -> ExecutionResult:
    """Executa a simulação com revalidação, diário e contabilidade de interrupções."""
    _revalidate_root(plan, check_protected=True)
    journal_path, journal_fd = _start_journal(plan)
    moved: list[MoveOutcome] = []
    failed: list[FileIssue] = []
    skipped = list(plan.skipped)
    interrupted = False
    for index, move in enumerate(plan.moves):
        try:
            _revalidate_root(plan, check_protected=False)
        except UnsafeDirectoryError as error:
            failed.append(FileIssue(move.source, str(error)))
            _journal_write(journal_fd, {"evento": "raiz_insegura", "arquivo": move.source.name})
            skipped.extend(FileIssue(item.source, "não processado porque a pasta selecionada deixou de ser segura") for item in plan.moves[index + 1:])
            break
        problem = _revalidate(move, plan.directory)
        if problem is not None:
            logger.warning("Arquivo ignorado: %s (%s)", sanitize_text(move.source.name), sanitize_text(problem))
            skipped.append(FileIssue(move.source, problem))
            continue
        destination = move.destination
        try:
            _journal_write(journal_fd, {"evento": "pendente", "origem": move.source.name, "destino": move.destination.name})
            destination = _prepare_destination(move)
            safe_move(move.source, destination)
        except KeyboardInterrupt:
            interrupted = True
            candidate = locals().get("destination", move.destination)
            if candidate.exists() and not move.source.exists():
                moved.append(MoveOutcome(move.source, candidate, move.category))
                _journal_write(journal_fd, {"evento": "movido_recuperado", "origem": move.source.name, "destino": candidate.name})
            else:
                failed.append(FileIssue(move.source, "execução interrompida; confira a origem e o destino antes de repetir"))
            _journal_write(journal_fd, {"evento": "interrompido", "arquivo": move.source.name})
            skipped.extend(FileIssue(item.source, "não processado devido à interrupção") for item in plan.moves[index + 1:])
            break
        except (OSError, FileFlowError) as error:
            logger.error("Falha ao movimentar %s: %s", sanitize_text(move.source.name), type(error).__name__)
            failed.append(FileIssue(move.source, _describe_failure(error)))
            _journal_write(journal_fd, {"evento": "falha", "arquivo": move.source.name, "erro": type(error).__name__})
            continue
        moved.append(MoveOutcome(move.source, destination, move.category))
        try:
            _journal_write(journal_fd, {"evento": "movido", "origem": move.source.name, "destino": destination.name})
        except OSError:
            failed.append(FileIssue(move.source, "arquivo movimentado, mas não foi possível atualizar o diário de recuperação"))
            interrupted = True
            skipped.extend(FileIssue(item.source, "não processado porque o diário falhou") for item in plan.moves[index + 1:])
            break
        logger.info("Movido: %s -> %s", sanitize_text(move.source.name), sanitize_text(destination.name))
    try:
        _journal_write(journal_fd, {"evento": "fim", "movidos": len(moved), "falhas": len(failed), "interrompido": interrupted})
    except OSError:
        interrupted = True
        if not failed:
            failed.append(FileIssue(plan.directory, "não foi possível finalizar o diário de recuperação"))
    keep_journal = interrupted or bool(failed)
    _close_journal(journal_fd, journal_path, keep=keep_journal)
    return ExecutionResult(plan.directory, tuple(moved), tuple(failed), tuple(skipped), plan.total_found, interrupted, journal_path if keep_journal else None)


def unique_destination(target_dir: Path, file_name: str, taken_names: set[str]) -> Path:
    """Gera nome livre respeitando o limite de 255 bytes do componente."""
    suffix = _compound_suffix(file_name)
    stem = file_name[:-len(suffix)] if suffix else file_name
    candidate = file_name
    counter = 1
    while candidate.casefold() in taken_names:
        if counter > MAX_RENAME_ATTEMPTS:
            raise FileFlowError(f"Não foi possível encontrar um nome livre para '{sanitize_text(file_name)}'.")
        marker = f"_{counter}"
        suffix_bytes = os.fsencode(suffix)
        marker_bytes = os.fsencode(marker)
        budget = 255 - len(suffix_bytes) - len(marker_bytes)
        encoded_stem = os.fsencode(stem)
        truncated = encoded_stem[:max(1, budget)]
        while truncated:
            try:
                safe_stem = os.fsdecode(truncated)
                break
            except UnicodeDecodeError:
                truncated = truncated[:-1]
        else:
            safe_stem = "arquivo"
        candidate = f"{safe_stem}{marker}{suffix}"
        counter += 1
    return target_dir / candidate


def _compound_suffix(name: str) -> str:
    lower = name.casefold()
    for suffix in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lower.endswith(suffix):
            return name[-len(suffix):]
    return Path(name).suffix


def safe_move(source: Path, destination: Path) -> None:
    """Move sem sobrescrever; cópias só removem a origem após staging verificado."""
    if is_link_or_reparse(source) or is_link_or_reparse(destination.parent):
        raise OSError("Origem ou destino é um link/ponto de nova análise.")
    source_info = source.lstat()
    if not stat.S_ISREG(source_info.st_mode) or source_info.st_nlink > 1:
        raise OSError("A origem não é arquivo regular independente.")
    if os.path.lexists(destination):
        raise FileExistsError(errno.EEXIST, "O destino já existe", str(destination))
    if os.name == "nt":
        try:
            os.rename(source, destination)
            moved_info = destination.lstat()
            if (moved_info.st_dev, moved_info.st_ino) != (source_info.st_dev, source_info.st_ino):
                try:
                    os.rename(destination, source)
                except OSError:
                    logger.critical("Entrada substituída preservada em %s", sanitize_text(destination.name))
                raise OSError("A origem foi substituída durante a renomeação; entrada preservada.")
            return
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
            _copy_then_remove_source(source, destination)
            return
    try:
        _rename_no_replace(source, destination)
        return
    except OSError as error:
        if error.errno == errno.EXDEV:
            _copy_then_remove_source(source, destination)
            return
        if error.errno not in {errno.ENOSYS, errno.EINVAL, errno.EPERM, getattr(errno, "ENOTSUP", errno.EPERM), getattr(errno, "EOPNOTSUPP", errno.EPERM)}:
            raise
    # Sistemas sem renameat2: hard link exclusivo; se não suportado, tenta cópia.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(source, flags)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink > 1:
            raise OSError("A origem deixou de ser um arquivo regular independente.")
        try:
            os.link(source, destination, follow_symlinks=False)
        except OSError as error:
            if error.errno in {errno.EPERM, errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", errno.EPERM), errno.EXDEV}:
                _copy_then_remove_source(source, destination)
                return
            raise
        after_link = source.lstat()
        if (after_link.st_dev, after_link.st_ino) != (before.st_dev, before.st_ino) or after_link.st_nlink != before.st_nlink + 1:
            raise OSError("A origem mudou ou recebeu hard link durante a movimentação.")
        try:
            _stage_and_remove_source(source, after_link)
        except Exception:
            # A cópia por hard link é preservada se a remoção não puder ser
            # provada segura. Nunca apagar o destino em resposta a interrupção.
            raise


def _rename_no_replace(source: Path, destination: Path, expected_source: os.stat_result | None = None) -> None:
    """renameat2(RENAME_NOREPLACE), usando descritores das pastas no Linux."""
    if not sys.platform.startswith("linux"):
        raise OSError(errno.ENOSYS, "renomeação sem substituição indisponível")
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise OSError(errno.ENOSYS, "renameat2 indisponível")
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    if destination.parent.parent != source.parent:
        raise OSError(errno.EPERM, "destino fora da pasta raiz autorizada", str(destination))
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    src_fd = os.open(source.parent, flags)
    try:
        # Abre a categoria relativamente ao descritor da raiz, não pelo caminho
        # completo. Uma troca por symlink entre checagem e rename não é seguida.
        dst_fd = os.open(destination.parent.name, flags, dir_fd=src_fd)
        try:
            expected = expected_source or os.stat(source.name, dir_fd=src_fd, follow_symlinks=False)
            _rename_at_no_replace(renameat2, src_fd, source.name, dst_fd, destination.name, destination)
            actual = os.stat(destination.name, dir_fd=dst_fd, follow_symlinks=False)
            if (actual.st_dev, actual.st_ino, actual.st_nlink) != (expected.st_dev, expected.st_ino, expected.st_nlink):
                try:
                    _rename_at_no_replace(renameat2, dst_fd, destination.name, src_fd, source.name, source)
                except OSError:
                    logger.critical("Entrada substituída preservada em %s", sanitize_text(destination.name))
                raise OSError("A origem foi substituída durante a renomeação; entrada preservada.")
        finally:
            os.close(dst_fd)
    finally:
        os.close(src_fd)


def _rename_at_no_replace(renameat2, src_fd: int, src_name: str, dst_fd: int, dst_name: str, display: Path) -> None:
    result = renameat2(src_fd, os.fsencode(src_name), dst_fd, os.fsencode(dst_name), 1)
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(display))


def _stage_and_remove_source(source: Path, expected: os.stat_result) -> None:
    """Renomeia a entrada para nome privado, confere inode e só então a remove."""
    parent = source.parent
    for _ in range(20):
        staged = parent / f".fileflow_pending_{secrets.token_hex(12)}"
        try:
            if sys.platform.startswith("linux"):
                libc = ctypes.CDLL(None, use_errno=True)
                renameat2 = getattr(libc, "renameat2", None)
                if renameat2 is None:
                    raise OSError(errno.ENOSYS, "renameat2 indisponível")
                renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
                renameat2.restype = ctypes.c_int
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                parent_fd = os.open(parent, flags)
                try:
                    _rename_at_no_replace(renameat2, parent_fd, source.name, parent_fd, staged.name, staged)
                finally:
                    os.close(parent_fd)
            elif os.name == "nt":
                os.rename(source, staged)  # Windows rename não substitui destino existente.
            else:
                _rename_exclusive_portable(source, staged)
            break
        except FileExistsError:
            continue
    else:
        raise OSError("Não foi possível reservar nome temporário para confirmar a origem.")
    staged_info = staged.lstat()
    if (staged_info.st_dev, staged_info.st_ino, staged_info.st_nlink) != (expected.st_dev, expected.st_ino, expected.st_nlink):
        try:
            if sys.platform.startswith("linux"):
                libc = ctypes.CDLL(None, use_errno=True)
                renameat2 = getattr(libc, "renameat2", None)
                if renameat2 is None:
                    raise OSError(errno.ENOSYS, "renameat2 indisponível")
                renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
                renameat2.restype = ctypes.c_int
                parent_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0))
                try:
                    _rename_at_no_replace(renameat2, parent_fd, staged.name, parent_fd, source.name, source)
                finally:
                    os.close(parent_fd)
            else:
                os.rename(staged, source)
        except OSError:
            logger.critical("Arquivo substituído preservado em quarentena: %s", sanitize_text(staged.name))
        raise OSError("A origem foi substituída durante a movimentação; arquivo preservado.")
    staged.unlink()


def _rename_exclusive_portable(source: Path, destination: Path) -> None:
    """Usa renamex_np(RENAME_EXCL) no macOS; falha fechada em outros POSIX."""
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        renamex = getattr(libc, "renamex_np", None)
        if renamex is None:
            raise OSError(errno.ENOSYS, "renamex_np indisponível")
        renamex.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        renamex.restype = ctypes.c_int
        if renamex(os.fsencode(source), os.fsencode(destination), 0x00000004) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code), str(destination))
        return
    raise OSError(errno.ENOSYS, "remoção segura indisponível nesta plataforma; origem preservada")


def _copy_then_remove_source(source: Path, destination: Path) -> None:
    """Copia, verifica SHA-256 e remove apenas a entrada original comprovada."""
    if sys.platform.startswith("linux") and os.supports_dir_fd:
        _copy_then_remove_linux_at(source, destination)
        return
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(source, flags)
    created = False
    copy_verified = False
    try:
        with os.fdopen(descriptor, "rb") as reader:
            before = os.fstat(reader.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_nlink > 1:
                raise OSError("A origem não é arquivo regular independente.")
            digest_source = hashlib.sha256()
            out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            out_fd = os.open(destination, out_flags, 0o600)
            created = True
            with os.fdopen(out_fd, "wb") as writer:
                for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                    digest_source.update(chunk)
                    writer.write(chunk)
                writer.flush()
                os.fsync(writer.fileno())
            after = os.fstat(reader.fileno())
            current = source.lstat()
            before_id = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            after_id = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            path_id = (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
            if before_id != after_id or before_id != path_id:
                raise OSError("O arquivo de origem foi alterado durante a cópia.")
        digest_dest = hashlib.sha256()
        with destination.open("rb") as copied:
            for chunk in iter(lambda: copied.read(1024 * 1024), b""):
                digest_dest.update(chunk)
        if digest_source.digest() != digest_dest.digest():
            raise OSError("A integridade da cópia não pôde ser confirmada.")
        copy_verified = True
        shutil.copystat(source, destination, follow_symlinks=False)
        _stage_and_remove_source(source, before)
    except Exception:
        if created:
            try:
                current = source.lstat()
                same_source = (current.st_dev, current.st_ino) == (before.st_dev, before.st_ino)
            except OSError:
                same_source = False
            if same_source and not copy_verified:
                destination.unlink(missing_ok=True)
            elif same_source and copy_verified:
                # A falha ocorreu antes do staging; a origem original continua
                # no lugar, portanto a cópia temporária pode ser removida.
                destination.unlink(missing_ok=True)
            # Se a origem sumiu ou foi substituída, preservar o destino evita
            # perda de dados, mesmo que isso deixe uma cópia extra.
        raise
    # BaseException/KeyboardInterrupt não remove o destino: pode ter ocorrido
    # depois do unlink atômico do nome temporário.


def _copy_then_remove_linux_at(source: Path, destination: Path) -> None:
    """Fallback Linux ancorado em dirfd: não reabre diretórios por caminhos mutáveis."""
    if destination.parent.parent != source.parent:
        raise OSError(errno.EPERM, "destino fora da pasta raiz autorizada", str(destination))
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root_fd = os.open(source.parent, dir_flags)
    category_fd = -1
    output_fd = -1
    created = False
    source_stat = None
    try:
        category_fd = os.open(destination.parent.name, dir_flags, dir_fd=root_fd)
        source_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        source_fd = os.open(source.name, source_flags, dir_fd=root_fd)
        with os.fdopen(source_fd, "rb") as reader:
            source_stat = os.fstat(reader.fileno())
            if not stat.S_ISREG(source_stat.st_mode) or source_stat.st_nlink > 1:
                raise OSError("A origem não é arquivo regular independente.")
            output_fd = os.open(
                destination.name,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                0o600,
                dir_fd=category_fd,
            )
            created = True
            digest_source = hashlib.sha256()
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                digest_source.update(chunk)
                view = memoryview(chunk)
                while view:
                    written = os.write(output_fd, view)
                    view = view[written:]
            os.fsync(output_fd)
            after = os.fstat(reader.fileno())
            current = os.stat(source.name, dir_fd=root_fd, follow_symlinks=False)
            before_id = (source_stat.st_dev, source_stat.st_ino, source_stat.st_size, source_stat.st_mtime_ns, source_stat.st_nlink)
            after_id = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_nlink)
            path_id = (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns, current.st_nlink)
            if before_id != after_id or before_id != path_id:
                raise OSError("O arquivo de origem foi alterado durante a cópia.")
            # Preserva atributos estendidos (incluindo ACLs POSIX quando
            # expostos como xattrs), mantendo o descritor da origem aberto.
            if hasattr(os, "listxattr") and hasattr(os, "getxattr") and hasattr(os, "setxattr"):
                try:
                    for attribute in os.listxattr(reader.fileno()):
                        os.setxattr(output_fd, attribute, os.getxattr(reader.fileno(), attribute))
                except OSError as error:
                    raise OSError("Não foi possível preservar os metadados estendidos do arquivo.") from error
        os.fchmod(output_fd, stat.S_IMODE(source_stat.st_mode))
        try:
            os.utime(output_fd, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
        except (TypeError, NotImplementedError, OSError):
            pass
        os.lseek(output_fd, 0, os.SEEK_SET)
        digest_dest = hashlib.sha256()
        while True:
            chunk = os.read(output_fd, 1024 * 1024)
            if not chunk:
                break
            digest_dest.update(chunk)
        if digest_source.digest() != digest_dest.digest():
            raise OSError("A integridade da cópia não pôde ser confirmada.")
        os.fsync(output_fd)
        _stage_and_remove_linux_at(root_fd, source.name, source_stat)
    except Exception:
        if created and source_stat is not None:
            try:
                current = os.stat(source.name, dir_fd=root_fd, follow_symlinks=False)
                same = (current.st_dev, current.st_ino) == (source_stat.st_dev, source_stat.st_ino)
            except OSError:
                same = False
            if same:
                try:
                    os.unlink(destination.name, dir_fd=category_fd)
                except OSError:
                    logger.exception("Não foi possível remover cópia incompleta: %s", sanitize_text(destination.name))
        raise
    finally:
        if output_fd >= 0:
            os.close(output_fd)
        if category_fd >= 0:
            os.close(category_fd)
        os.close(root_fd)


def _stage_and_remove_linux_at(root_fd: int, source_name: str, expected: os.stat_result) -> None:
    """Move a entrada para nome aleatório via renameat2 e confere inode antes do unlinkat."""
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise OSError(errno.ENOSYS, "renameat2 indisponível")
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    for _ in range(20):
        staged_name = f".fileflow_pending_{secrets.token_hex(12)}"
        result = renameat2(root_fd, os.fsencode(source_name), root_fd, os.fsencode(staged_name), 1)
        if result == 0:
            break
        code = ctypes.get_errno()
        if code == errno.EEXIST:
            continue
        raise OSError(code, os.strerror(code), source_name)
    else:
        raise OSError(errno.EEXIST, "não foi possível reservar nome temporário")
    staged = os.stat(staged_name, dir_fd=root_fd, follow_symlinks=False)
    if (staged.st_dev, staged.st_ino, staged.st_nlink) != (expected.st_dev, expected.st_ino, expected.st_nlink):
        result = renameat2(root_fd, os.fsencode(staged_name), root_fd, os.fsencode(source_name), 1)
        if result != 0:
            logger.critical("Entrada substituída preservada em %s", sanitize_text(staged_name))
        raise OSError("A origem foi substituída durante a movimentação; arquivo preservado.")
    os.unlink(staged_name, dir_fd=root_fd)


def _start_journal(plan: OrganizationPlan) -> tuple[Path, int]:
    """Cria diário durável antes da primeira movimentação."""
    path = plan.directory / ".fileflow_operation.jsonl"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError as error:
        raise FileFlowError("Existe um diário de operação anterior nesta pasta. Confira-o antes de iniciar outra organização.") from error
    try:
        _journal_write(descriptor, {"evento": "inicio", "criado_em": datetime.now().isoformat(timespec="seconds"), "total_planejado": len(plan.moves)})
    except BaseException:
        os.close(descriptor)
        raise
    return path, descriptor


def _journal_write(descriptor: int, event: dict[str, object]) -> None:
    payload = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
    offset = 0
    while offset < len(payload):
        offset += os.write(descriptor, payload[offset:])
    os.fsync(descriptor)


def _close_journal(descriptor: int, path: Path, keep: bool) -> None:
    should_remove = False
    try:
        if not keep:
            try:
                current = path.lstat()
                opened = os.fstat(descriptor)
                should_remove = (current.st_dev, current.st_ino) == (opened.st_dev, opened.st_ino)
            except (FileNotFoundError, OSError):
                should_remove = False
    finally:
        try:
            os.close(descriptor)
        finally:
            if should_remove:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    # Conservador: se não for possível remover, manter o diário.
                    pass


def _names_in_category(target_dir: Path) -> set[str] | None:
    if is_link_or_reparse(target_dir):
        return None
    if not target_dir.exists():
        return set()
    if not target_dir.is_dir():
        return None
    try:
        return {entry.name.casefold() for entry in target_dir.iterdir()}
    except OSError as error:
        logger.warning("Falha ao listar a pasta de categoria %s: %s", sanitize_text(target_dir.name), type(error).__name__)
        return None


def _revalidate(move: PlannedMove, directory: Path) -> str | None:
    if move.source.parent != directory or move.destination.parent.parent != directory:
        return "operação fora da pasta selecionada"
    try:
        if is_link_or_reparse(move.source):
            return "o arquivo foi substituído por um link após a simulação"
        info = move.source.lstat()
        if not stat.S_ISREG(info.st_mode):
            return "a entrada deixou de ser um arquivo comum"
        current = FileSnapshot.capture(move.source)
        if current.links > 1:
            return "arquivo possui hard links e foi ignorado por segurança"
    except FileNotFoundError:
        return "o arquivo não existe mais (removido ou movido após a simulação)"
    except OSError:
        return "não foi possível verificar o arquivo antes de movê-lo"
    if current != move.snapshot:
        return "o arquivo foi modificado após a simulação"
    return None


def _prepare_destination(move: PlannedMove) -> Path:
    target_dir = move.destination.parent
    root = move.source.parent
    if is_link_or_reparse(target_dir) or (target_dir.exists() and not target_dir.is_dir()):
        raise FileFlowError(f"a pasta '{sanitize_text(target_dir.name)}' não pode ser usada com segurança")
    target_dir.mkdir(exist_ok=True)
    try:
        if target_dir.resolve(strict=True).parent != root.resolve(strict=True):
            raise FileFlowError("a pasta de destino saiu do diretório autorizado")
    except (OSError, ValueError, RuntimeError) as error:
        raise FileFlowError("não foi possível validar a pasta de destino") from error
    if not os.path.lexists(move.destination):
        return move.destination
    names = {entry.name.casefold() for entry in target_dir.iterdir()}
    return unique_destination(target_dir, move.source.name, names)


def _revalidate_root(plan: OrganizationPlan, check_protected: bool = True) -> None:
    directory = plan.directory
    if is_link_or_reparse(directory):
        raise UnsafeDirectoryError("A pasta selecionada foi substituída por link ou junction.")
    try:
        resolved = directory.resolve(strict=True)
        current_id = directory_identity(directory)
    except (OSError, ValueError, RuntimeError) as error:
        raise UnsafeDirectoryError("A pasta selecionada não está mais disponível.") from error
    if resolved != directory or (check_protected and is_protected_directory(resolved)):
        raise UnsafeDirectoryError("A pasta selecionada deixou de ser segura.")
    if plan.directory_id is not None and current_id != plan.directory_id:
        raise UnsafeDirectoryError("A pasta selecionada foi substituída após a simulação.")


def _describe_failure(error: Exception) -> str:
    if isinstance(error, FileExistsError):
        return "já existe um arquivo com o mesmo nome no destino"
    if isinstance(error, PermissionError):
        return "sem permissão ou arquivo em uso por outro programa"
    if isinstance(error, FileNotFoundError):
        return "o arquivo não foi encontrado no momento da movimentação"
    if isinstance(error, FileFlowError):
        return str(error)
    return "falha inesperada ao movimentar o arquivo (detalhes no log)"
