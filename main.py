"""Ponto de entrada do FileFlow."""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fileflow.cli import run
from fileflow.config import LOG_FILE_NAME, LOGS_DIR
from fileflow.filesystem import is_link_or_reparse


def configure_logging(log_dir: Path) -> None:
    """Direciona os registros técnicos para um arquivo local de log."""
    try:
        if is_link_or_reparse(log_dir.parent) or is_link_or_reparse(log_dir):
            raise OSError("A pasta de logs não é segura.")
        log_dir.mkdir(parents=True, exist_ok=True)
        if is_link_or_reparse(log_dir) or not log_dir.is_dir():
            raise OSError("A pasta de logs não é segura.")
        log_file = log_dir / LOG_FILE_NAME
        if is_link_or_reparse(log_file):
            raise OSError("O arquivo de log não pode ser um link.")
        handler = RotatingFileHandler(
            log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError:
        print("[AVISO] Não foi possível criar o arquivo de log. O programa seguirá sem ele.")
        return
    try:
        if os.name != "nt":
            for existing_log in log_dir.glob(LOG_FILE_NAME + "*"):
                os.chmod(existing_log, 0o600)
    except OSError:
        handler.close()
        print("[AVISO] Não foi possível proteger as permissões do log. O programa seguirá sem ele.")
        return
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    logger = logging.getLogger("fileflow")
    logger.setLevel(logging.INFO)
    for existing in tuple(logger.handlers):
        if isinstance(existing, RotatingFileHandler):
            logger.removeHandler(existing)
            existing.close()
    logger.addHandler(handler)


def main() -> int:
    """Inicia a interface textual e trata a interrupção pelo usuário."""
    if os.name != "nt":
        os.umask(0o077)
    configure_logging(LOGS_DIR)
    try:
        run()
    except KeyboardInterrupt:
        print("\n[AVISO] Execução interrompida. Consulte o relatório e o histórico antes de repetir.")
        return 130
    except EOFError:
        print("\n[INFO] Entrada encerrada pelo usuário.")
        return 0
    except Exception:
        logging.getLogger("fileflow").exception("Falha não tratada na aplicação")
        print("[ERRO] Ocorreu uma falha inesperada. Consulte o arquivo de log.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
