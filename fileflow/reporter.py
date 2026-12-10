"""Relatórios em texto, exportação em JSON e histórico de operações."""

import json
import os
import tempfile
import contextlib
import re
import stat
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from fileflow.classifier import list_categories
from fileflow.config import OTHERS_CATEGORY
from fileflow.duplicate_detector import DuplicateResult
from fileflow.exceptions import HistoryError
from fileflow.filesystem import is_link_or_reparse, sanitize_text
from fileflow.models import FileIssue
from fileflow.organizer import ExecutionResult, OrganizationPlan

SEPARATOR = "-" * 40


def format_plan(plan: OrganizationPlan) -> str:
    """Relatório legível da simulação."""
    lines = [
        SEPARATOR,
        "RELATÓRIO DE SIMULAÇÃO",
        SEPARATOR,
        f"Pasta analisada: {sanitize_text(plan.directory)}",
        f"[INFO] {_plural(plan.total_found, 'arquivo encontrado', 'arquivos encontrados')}.",
        "[INFO] "
        f"{_plural(len(plan.categories), 'categoria identificada', 'categorias identificadas')}.",
    ]
    if plan.moves:
        lines += ["", "Operações planejadas:"]
        lines += [
            f"  {sanitize_text(move.source.name)}  ->  {sanitize_text(_relative(move.destination, plan.directory))}"
            for move in plan.moves
        ]
    if plan.conflicts:
        lines += ["", "Conflitos de nome (o arquivo será renomeado, nada será sobrescrito):"]
        lines += [f"  {sanitize_text(move.source.name)}  ->  {sanitize_text(move.destination.name)}" for move in plan.conflicts]
    lines += _format_issues("Arquivos ignorados:", plan.skipped)
    lines += [
        "",
        "[INFO] "
        f"{_plural(len(plan.moves), 'arquivo seria movimentado', 'arquivos seriam movimentados')}.",
        SEPARATOR,
    ]
    return "\n".join(lines)


def format_execution(result: ExecutionResult) -> str:
    """Relatório legível da organização realizada."""
    lines = [
        SEPARATOR,
        "RELATÓRIO DE ORGANIZAÇÃO",
        SEPARATOR,
        f"Pasta organizada: {sanitize_text(result.directory)}",
        f"Total de arquivos encontrados: {result.total_found}",
        f"Arquivos organizados: {len(result.moved)}",
        f"Arquivos ignorados: {len(result.skipped)}",
        f"Arquivos com erro: {len(result.failed)}",
        f"Categorias utilizadas: {len(result.categories_used)}",
    ]
    if result.moved:
        lines += ["", "Arquivos movimentados (origem -> destino):"]
        lines += [
            f"  {sanitize_text(_relative(item.source, result.directory))}  ->  "
            f"{sanitize_text(_relative(item.destination, result.directory))}"
            for item in result.moved
        ]
    lines += _format_issues("Arquivos ignorados:", result.skipped)
    lines += _format_issues("Arquivos com erro:", result.failed)
    lines.append("")
    if result.journal_path is not None:
        lines.append(f"Diário de recuperação: {sanitize_text(result.journal_path.name)}")
    if result.failed:
        lines.append(
            "[AVISO] Organização concluída com erros. Os arquivos com erro não foram alterados."
        )
    else:
        lines.append("[SUCESSO] Organização concluída.")
    lines.append(SEPARATOR)
    return "\n".join(lines)


def format_duplicates(result: DuplicateResult, directory: Path) -> str:
    """Relatório legível dos arquivos duplicados."""
    lines = [
        SEPARATOR,
        "ARQUIVOS DUPLICADOS",
        SEPARATOR,
        f"[INFO] {_plural(result.files_analyzed, 'arquivo analisado', 'arquivos analisados')}.",
    ]
    if not result.groups:
        lines.append("[INFO] Nenhum arquivo duplicado encontrado.")
    for index, group in enumerate(result.groups, start=1):
        lines += ["", f"Grupo {index} ({len(group)} arquivos idênticos):"]
        lines += [f"  {sanitize_text(_relative(path, directory))}" for path in group]
    lines += _format_issues("Arquivos que não puderam ser lidos:", result.errors)
    lines += [
        "",
        "[INFO] A detecção é apenas informativa: nenhum arquivo foi alterado.",
        SEPARATOR,
    ]
    return "\n".join(lines)


def format_categories() -> str:
    """Lista as categorias e extensões reconhecidas."""
    lines = [SEPARATOR, "CATEGORIAS", SEPARATOR]
    for category, extensions in list_categories().items():
        lines.append(f"{category}: {', '.join(extensions)}")
    lines.append(f"{OTHERS_CATEGORY}: extensões não reconhecidas e arquivos sem extensão")
    lines.append(SEPARATOR)
    return "\n".join(lines)


def format_history(entries: list[dict[str, Any]]) -> str:
    """Lista as operações registradas no histórico."""
    if not entries:
        return "[INFO] Nenhuma operação registrada."
    lines = [SEPARATOR, "HISTÓRICO DE OPERAÇÕES", SEPARATOR]
    for entry in entries:
        lines.append(
            f"{sanitize_text(entry.get('data_hora', '?'))} | "
            f"{sanitize_text(entry.get('operacao', '?'))} | "
            f"{sanitize_text(entry.get('diretorio', '?'))}"
        )
        summary = entry.get("resumo", {})
        if isinstance(summary, dict):
            details = ", ".join(
                f"{sanitize_text(key.replace('_', ' '))}: {sanitize_text(value)}"
                for key, value in summary.items()
            )
            lines.append(f"  {details}")
    lines.append(SEPARATOR)
    return "\n".join(lines)


def build_plan_report(plan: OrganizationPlan) -> dict[str, Any]:
    """Relatório da simulação em formato serializável."""
    return {
        "tipo": "simulação",
        "gerado_em": _now(),
        "diretorio": plan.directory.name,
        "resumo": {
            "arquivos_encontrados": plan.total_found,
            "arquivos_a_movimentar": len(plan.moves),
            "arquivos_ignorados": len(plan.skipped),
            "conflitos_de_nome": len(plan.conflicts),
            "categorias": len(plan.categories),
        },
        "operacoes_planejadas": [
            {
                "origem": move.source.name,
                "destino": _relative(move.destination, plan.directory),
                "categoria": move.category,
                "renomeado": move.renamed,
            }
            for move in plan.moves
        ],
        "ignorados": _issues_to_dicts(plan.skipped, plan.directory),
    }


def build_execution_report(result: ExecutionResult) -> dict[str, Any]:
    """Relatório da organização em formato serializável."""
    return {
        "tipo": "organização",
        "gerado_em": _now(),
        "diretorio": result.directory.name,
        "resumo": {
            "arquivos_encontrados": result.total_found,
            "arquivos_organizados": len(result.moved),
            "arquivos_ignorados": len(result.skipped),
            "arquivos_com_erro": len(result.failed),
            "categorias_utilizadas": len(result.categories_used),
        },
        "movimentados": [
            {
                "origem": _relative(item.source, result.directory),
                "destino": _relative(item.destination, result.directory),
                "categoria": item.category,
            }
            for item in result.moved
        ],
        "ignorados": _issues_to_dicts(result.skipped, result.directory),
        "erros": _issues_to_dicts(result.failed, result.directory),
        "interrompido": result.interrupted,
        "diario_recuperacao": result.journal_path.name if result.journal_path else None,
    }


def build_duplicates_report(result: DuplicateResult, directory: Path) -> dict[str, Any]:
    """Relatório de duplicados em formato serializável."""
    return {
        "tipo": "duplicados",
        "gerado_em": _now(),
        "diretorio": directory.name,
        "resumo": {
            "arquivos_analisados": result.files_analyzed,
            "grupos_de_duplicados": len(result.groups),
            "arquivos_com_erro": len(result.errors),
        },
        "duplicados": [[_relative(path, directory) for path in group] for group in result.groups],
        "erros": _issues_to_dicts(result.errors, directory),
    }


def export_report(report: dict[str, Any], reports_dir: Path, prefix: str) -> Path:
    """Salva o relatório em um novo arquivo JSON, sem sobrescrever relatórios antigos."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", prefix):
        raise ValueError("Prefixo de relatório inválido.")
    if is_link_or_reparse(reports_dir.parent) or is_link_or_reparse(reports_dir):
        raise OSError("A pasta de relatórios não é segura.")
    reports_dir.mkdir(parents=True, exist_ok=True)
    if is_link_or_reparse(reports_dir) or not reports_dir.is_dir():
        raise OSError("A pasta de relatórios não é segura.")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    path = reports_dir / f"{prefix}_{stamp}.json"
    descriptor, temporary = tempfile.mkstemp(dir=reports_dir, prefix=".report_", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            # ASCII escaping preserva nomes com surrogates/bytes não UTF-8.
            json.dump(report, stream, ensure_ascii=True, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        # O nome final é único; os.replace publica o relatório completo de uma vez.
        try:
            os.link(temporary, path)
        except (AttributeError, NotImplementedError):
            if os.name != "nt" or os.path.lexists(path):
                raise
            os.rename(temporary, path)  # Windows rename não substitui destino existente.
        except OSError:
            if os.name != "nt" or os.path.lexists(path):
                raise
            os.rename(temporary, path)
        else:
            os.unlink(temporary)
        _fsync_directory(reports_dir)
        return path
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def build_history_entry(
    operation: str, directory: Path, summary: dict[str, int], report_path: Path | None
) -> dict[str, Any]:
    """Cria um registro resumido para o histórico (sem listas de arquivos)."""
    return {
        "data_hora": _now(),
        "operacao": operation,
        "diretorio": directory.name,
        "resumo": summary,
        "relatorio": report_path.name if report_path else None,
    }


def load_history(history_file: Path) -> list[dict[str, Any]]:
    """Lê histórico limitado, rejeitando links, arquivos especiais e JSON profundo."""
    if not os.path.lexists(history_file):
        return []
    try:
        if is_link_or_reparse(history_file):
            raise HistoryError("O arquivo de histórico não pode ser um link.")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        descriptor = os.open(history_file, flags)
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise HistoryError("O arquivo de histórico não é um arquivo comum.")
            max_size = 5 * 1024 * 1024
            if info.st_size > max_size:
                raise HistoryError("O histórico excede o tamanho máximo permitido.")
            raw = stream.read(max_size + 1)
            if len(raw.encode("utf-8")) > max_size:
                raise HistoryError("O histórico excede o tamanho máximo permitido.")
            data = json.loads(raw)
    except HistoryError:
        raise
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError, ValueError) as error:
        raise HistoryError("O arquivo de histórico está corrompido ou possui estrutura inválida.") from error
    except OSError as error:
        raise HistoryError("Não foi possível ler o histórico de operações.") from error
    if not isinstance(data, list) or any(
        not isinstance(entry, dict)
        or not isinstance(entry.get("resumo", {}), dict)
        for entry in data
    ):
        raise HistoryError("O arquivo de histórico está corrompido.")
    return data[-1000:]


@contextlib.contextmanager
def _history_lock(history_file: Path):
    """Lock cooperativo entre instâncias do FileFlow (POSIX e Windows)."""
    lock_path = history_file.with_name(history_file.name + ".lock")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0)
    if is_link_or_reparse(lock_path):
        raise HistoryError("O arquivo de bloqueio do histórico não é seguro.")
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise HistoryError("O arquivo de bloqueio do histórico não é um arquivo comum.")
        if os.name == "nt":
            import msvcrt
            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        if os.name == "nt":
            import msvcrt
            os.lseek(descriptor, 0, os.SEEK_SET)
            try:
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def append_history(entry: dict[str, Any], history_file: Path) -> None:
    """Acrescenta registro sob lock e publica JSON completo atomicamente."""
    if is_link_or_reparse(history_file.parent):
        raise HistoryError("A pasta do histórico não é segura.")
    history_file.parent.mkdir(parents=True, exist_ok=True)
    with _history_lock(history_file):
        entries = load_history(history_file)
        entries.append(entry)
        entries = entries[-1000:]
        descriptor, temp_name = tempfile.mkstemp(dir=history_file.parent, prefix=".history_", suffix=".tmp")
        try:
            os.chmod(temp_name, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                json.dump(entries, stream, ensure_ascii=True, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, history_file)
            _fsync_directory(history_file.parent)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _format_issues(title: str, issues: Iterable[FileIssue]) -> list[str]:
    items = [f"  {sanitize_text(issue.path.name)} ({sanitize_text(issue.reason)})" for issue in issues]
    return ["", title, *items] if items else []


def _issues_to_dicts(issues: Iterable[FileIssue], base: Path) -> list[dict[str, str]]:
    return [{"arquivo": _relative(issue.path, base), "motivo": issue.reason} for issue in issues]


def _relative(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.name


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
