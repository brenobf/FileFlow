"""Helpers de inspeção segura de caminhos e entradas do sistema de arquivos."""

from __future__ import annotations

import os
import stat
from pathlib import Path

# Tags de placeholders de nuvem conhecidos no Windows. Outros reparse points
# permanecem bloqueados por segurança.
_WINDOWS_CLOUD_REPARSE_TAGS = {
    0x9000001A, 0x9000101A, 0x9000201A, 0x9000301A,
    0x9000401A, 0x9000501A, 0x9000601A, 0x9000701A,
}


def is_link_or_reparse(path: Path) -> bool:
    """Detecta symlinks/junctions e reparse points não reconhecidos como cloud."""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(os.path, "isjunction", None)
        if is_junction is not None and is_junction(path):
            return True
        info = path.lstat()
        attributes = getattr(info, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if not attributes & reparse_flag:
            return False
        tag = getattr(info, "st_reparse_tag", None)
        return tag not in _WINDOWS_CLOUD_REPARSE_TAGS
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True


def directory_identity(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino


def has_link_component(path: Path) -> bool:
    """Inspeciona componentes na ordem lexical, sem apagar '..' antes da checagem."""
    expanded = Path(path).expanduser()
    if not expanded.is_absolute():
        expanded = Path.cwd() / expanded
    current = Path(expanded.anchor)
    for part in expanded.parts[1:]:
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent
            continue
        current = current / part
        if os.path.lexists(current) and is_link_or_reparse(current):
            if not _is_trusted_system_alias(current):
                return True
    return False


def _is_trusted_system_alias(path: Path) -> bool:
    """Permite aliases de diretórios padrão somente quando apontam ao destino esperado."""
    aliases = {
        Path("/tmp"): Path("/private/tmp"),
        Path("/var"): Path("/private/var"),
        Path("/etc"): Path("/private/etc"),
        Path("/home"): Path("/var/home"),
    }
    expected = aliases.get(path)
    if expected is None:
        return False
    try:
        return path.resolve(strict=True) == expected.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return False


def sanitize_text(value: object) -> str:
    """Neutraliza controles, ESC e marcas bidi em telas e logs."""
    text = str(value)
    bidi = {chr(code) for code in (
        0x061C, 0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
        0x2066, 0x2067, 0x2068, 0x2069,
    )}
    return "".join(
        ch if ch not in bidi and ch not in "\x1b\x00" and (ch.isprintable() or ch == "\t") else "�"
        for ch in text
    )
