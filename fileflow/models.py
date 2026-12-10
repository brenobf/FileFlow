"""Estruturas de dados compartilhadas entre os módulos."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileIssue:
    """Arquivo que não foi processado e o motivo, em linguagem acessível."""

    path: Path
    reason: str
