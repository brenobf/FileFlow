"""Interface textual (menu no terminal) do FileFlow."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fileflow.config import (
    CONFIRMATION_WORD,
    DATA_DIR,
    HISTORY_DISPLAY_LIMIT,
    HISTORY_FILE_NAME,
    REPORTS_DIR_NAME,
)
from fileflow.duplicate_detector import find_duplicates
from fileflow.exceptions import FileFlowError, HistoryError
from fileflow.organizer import OrganizationPlan, build_plan, execute_plan
from fileflow.reporter import (
    append_history,
    build_duplicates_report,
    build_execution_report,
    build_history_entry,
    build_plan_report,
    export_report,
    format_categories,
    format_duplicates,
    format_execution,
    format_history,
    format_plan,
    load_history,
)
from fileflow.scanner import scan_directory
from fileflow.filesystem import sanitize_text
from fileflow.validator import looks_like_category_folder, validate_directory

logger = logging.getLogger(__name__)

MENU = """
========================================
               FILEFLOW
        INTELLIGENT FILE ORGANIZER
========================================

1 - Organizar arquivos
2 - Simular organização
3 - Identificar arquivos duplicados
4 - Consultar categorias
5 - Consultar histórico de operações
0 - Sair
"""

YES_ANSWERS = frozenset({"s", "sim"})


@dataclass
class Console:
    """Entrada, saída e local de dados da interface (substituíveis nos testes)."""

    ask: Callable[[str], str] = input
    show: Callable[[str], None] = print
    data_dir: Path = DATA_DIR

    @property
    def history_file(self) -> Path:
        return self.data_dir / HISTORY_FILE_NAME

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / REPORTS_DIR_NAME


def run(console: Console | None = None) -> None:
    """Exibe o menu principal até o usuário escolher sair."""
    console = console or Console()
    actions: dict[str, Callable[[Console], None]] = {
        "1": organize_files,
        "2": simulate_organization,
        "3": find_duplicate_files,
        "4": show_categories,
        "5": show_history,
    }
    while True:
        console.show(MENU)
        choice = console.ask("Escolha uma opção: ").strip()
        if choice == "0":
            console.show("[INFO] Até logo!")
            return
        action = actions.get(choice)
        if action is None:
            console.show("[AVISO] Opção inválida. Digite um número de 0 a 5.")
            continue
        try:
            action(console)
        except FileFlowError as error:
            console.show(f"[ERRO] {error}")
        except OSError:
            logger.exception("Falha inesperada de acesso a arquivos")
            console.show("[ERRO] Falha inesperada ao acessar arquivos. Detalhes no log.")
        console.ask("\nPressione Enter para voltar ao menu...")


def organize_files(console: Console) -> None:
    """Simula, pede confirmação explícita e só então organiza a pasta."""
    plan = _analyze(console)
    if not plan.moves:
        console.show("[INFO] Não há arquivos para organizar nesta pasta.")
        return
    console.show("[SIMULAÇÃO] Nenhum arquivo foi movimentado até aqui.")
    if not _confirm_organization(console, plan):
        console.show("[CANCELADO] Operação cancelada. Nenhum arquivo foi movimentado.")
        return
    result = execute_plan(plan)
    console.show(format_execution(result))
    report = build_execution_report(result)
    report_path = _save_report(console, report, "organizacao")
    _record_history(console, "Organização", plan.directory, report, report_path)
    if result.interrupted:
        raise KeyboardInterrupt


def simulate_organization(console: Console) -> None:
    """Mostra o que seria feito, sem movimentar nenhum arquivo."""
    plan = _analyze(console)
    console.show("[SIMULAÇÃO] Nenhum arquivo foi movimentado.")
    report = build_plan_report(plan)
    report_path = None
    if _ask_yes_no(console, "Deseja exportar o relatório da simulação em JSON? (s/n): "):
        report_path = _save_report(console, report, "simulacao")
    _record_history(console, "Simulação", plan.directory, report, report_path)


def find_duplicate_files(console: Console) -> None:
    """Lista arquivos com conteúdo idêntico, sem alterar nada."""
    directory = _request_directory(console)
    scan = scan_directory(directory)
    console.show("[INFO] Comparando o conteúdo dos arquivos (SHA-256)...")
    result = find_duplicates(scan.files)
    console.show(format_duplicates(result, directory))
    report = build_duplicates_report(result, directory)
    report_path = None
    if _ask_yes_no(console, "Deseja exportar o relatório em JSON? (s/n): "):
        report_path = _save_report(console, report, "duplicados")
    _record_history(console, "Detecção de duplicados", directory, report, report_path)


def show_categories(console: Console) -> None:
    """Exibe as categorias e extensões reconhecidas."""
    console.show(format_categories())


def show_history(console: Console) -> None:
    """Exibe as operações mais recentes."""
    entries = load_history(console.history_file)
    console.show(format_history(entries[-HISTORY_DISPLAY_LIMIT:]))


def _request_directory(console: Console) -> Path:
    raw_path = console.ask("Informe o caminho da pasta: ")
    directory = validate_directory(raw_path)
    if looks_like_category_folder(directory):
        console.show(
            "[AVISO] Esta pasta tem o nome de uma categoria do FileFlow. "
            "Confira se é realmente a pasta que deseja organizar."
        )
    return directory


def _analyze(console: Console) -> OrganizationPlan:
    directory = _request_directory(console)
    console.show("[INFO] Analisando diretório...")
    plan = build_plan(scan_directory(directory))
    console.show(format_plan(plan))
    return plan


def _confirm_organization(console: Console, plan: OrganizationPlan) -> bool:
    console.show(
        "[CONFIRMAÇÃO] A pasta abaixo será modificada:\n"
        f"  {sanitize_text(plan.directory)}\n"
        f"  {len(plan.moves)} arquivo(s) serão movidos para subpastas. Nada será excluído."
    )
    # Entrada redirecionada/pipe nunca pode confirmar uma operação destrutiva.
    if console.ask is input and not sys.stdin.isatty():
        console.show("[CANCELADO] Confirmação exige terminal interativo (TTY).")
        return False
    answer = console.ask(
        f"Digite exatamente {CONFIRMATION_WORD} para confirmar ou pressione Enter para cancelar: "
    )
    return answer.strip() == CONFIRMATION_WORD


def _ask_yes_no(console: Console, question: str) -> bool:
    return console.ask(question).strip().lower() in YES_ANSWERS


def _save_report(console: Console, report: dict[str, Any], prefix: str) -> Path | None:
    try:
        path = export_report(report, console.reports_dir, prefix)
    except (OSError, ValueError, UnicodeError, RecursionError):
        logger.exception("Falha ao exportar relatório")
        console.show("[AVISO] Não foi possível salvar o relatório em JSON.")
        return None
    console.show(f"[INFO] Relatório salvo em: {path}")
    return path


def _record_history(
    console: Console,
    operation: str,
    directory: Path,
    report: dict[str, Any],
    report_path: Path | None,
) -> None:
    entry = build_history_entry(operation, directory, report["resumo"], report_path)
    try:
        append_history(entry, console.history_file)
    except (OSError, HistoryError, ValueError, UnicodeError, RecursionError):
        logger.exception("Falha ao atualizar o histórico")
        console.show("[AVISO] Não foi possível atualizar o histórico de operações.")
