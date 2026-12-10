"""Validação de segurança da pasta escolhida pelo usuário."""

import logging
import errno
import os
import sys
from pathlib import Path

from fileflow.classifier import category_names
from fileflow.config import PROJECT_ROOT
from fileflow.exceptions import InvalidDirectoryError, UnsafeDirectoryError
from fileflow.filesystem import has_link_component

logger = logging.getLogger(__name__)

_POSIX_SYSTEM_DIRECTORIES = (
    "/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/proc",
    "/root", "/run", "/sbin", "/srv", "/sys", "/usr", "/var", "/opt",
    "/private/var", "/System", "/Library", "/Applications", "/private/etc",
)

_WINDOWS_SYSTEM_VARIABLES = (
    "SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)",
    "ProgramW6432", "ProgramData", "APPDATA", "LOCALAPPDATA",
)


def validate_directory(raw_path: str) -> Path:
    """Valida o caminho informado e retorna a pasta absoluta e resolvida."""
    if not isinstance(raw_path, str):
        raise InvalidDirectoryError("Informe o caminho de uma pasta válido.")
    cleaned = raw_path.strip(" \t\r\n")
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"\"", "'"}:
        unquoted = cleaned[1:-1]
        # Só interpreta aspas como delimitadores quando o caminho sem aspas
        # existe e o caminho literal com aspas não existe.
        if not os.path.lexists(Path(cleaned).expanduser()) and os.path.lexists(Path(unquoted).expanduser()):
            cleaned = unquoted
    if not cleaned:
        raise InvalidDirectoryError("Informe o caminho de uma pasta.")
    if os.name == "nt" and cleaned.startswith(("\\\\?\\", "\\\\.\\")):
        raise UnsafeDirectoryError("Caminhos especiais do Windows não são aceitos.")

    candidate = Path(cleaned).expanduser()
    try:
        if has_link_component(candidate):
            raise UnsafeDirectoryError(
                "O caminho contém um link simbólico, junction ou atalho especial."
            )
        directory = candidate.resolve(strict=True)
    except UnsafeDirectoryError:
        raise
    except FileNotFoundError as error:
        raise InvalidDirectoryError("O caminho informado não existe.") from error
    except (OSError, RuntimeError, ValueError) as error:
        logger.warning("Falha ao resolver o caminho informado: %s", type(error).__name__)
        raise InvalidDirectoryError("Não foi possível acessar o caminho informado.") from error

    if not directory.is_dir():
        raise InvalidDirectoryError(
            "O caminho informado aponta para um arquivo, não para uma pasta."
        )
    if is_protected_directory(directory):
        raise UnsafeDirectoryError(
            "Por segurança, o FileFlow não organiza esta pasta (raiz do disco, pasta "
            "do sistema, pasta pessoal principal ou pasta do próprio FileFlow)."
        )
    _check_permissions(directory)
    return directory


def is_protected_directory(directory: Path) -> bool:
    """Indica se a pasta é crítica e não deve ser organizada."""
    directory = _safe_resolve(directory)
    if directory == Path(directory.anchor):
        return True
    home = _home_directory()
    if home is not None and _is_same_or_inside(home, directory):
        return True
    inside_current_home = home is not None and _is_same_or_inside(directory, home)
    for protected in _protected_directories():
        # Em sistemas como Fedora Silverblue, o diretório pessoal pode estar
        # dentro de /var; no Windows, dentro de C:\Users. Não bloqueie a pasta
        # do próprio usuário apenas por compartilhar um ancestral protegido.
        if inside_current_home and home is not None and _is_same_or_inside(home, protected):
            continue
        if _is_same_or_inside(directory, protected):
            return True
    return False


def looks_like_category_folder(directory: Path) -> bool:
    names = {name.casefold() for name in category_names()}
    return directory.name.casefold() in names


def _check_permissions(directory: Path) -> None:
    """Valida somente leitura/listagem; não cria arquivos durante a análise.

    A permissão de escrita é confirmada naturalmente na execução real. Isso
    permite simular e detectar duplicados em pastas somente leitura sem efeitos.
    """
    if not os.access(directory, os.R_OK | os.X_OK):
        raise InvalidDirectoryError("Você não tem permissão de leitura nesta pasta.")


def _protected_directories() -> list[Path]:
    paths = [] if os.name == "nt" else [Path(p) for p in _POSIX_SYSTEM_DIRECTORIES]
    if os.name != "nt":
        paths.extend(Path(p) for p in ("/Volumes", "/mnt/c/Windows", "/mnt/c/Program Files", "/mnt/c/Program Files (x86)"))
    for variable in _WINDOWS_SYSTEM_VARIABLES:
        value = os.environ.get(variable)
        if value:
            item = Path(value)
            paths.append(item)
            if variable in {"APPDATA", "LOCALAPPDATA"}:
                paths.append(item.parent)
    if os.name == "nt":
        system_drive = os.environ.get("SystemDrive", "C:")
        drive_root = Path(system_drive + os.sep)
        paths.extend((drive_root / "$Recycle.Bin", drive_root / "Windows.old", drive_root / "Users"))
    try:
        paths.append(Path(sys.executable).resolve().parent)
    except OSError:
        pass
    paths.append(PROJECT_ROOT)
    return [_safe_resolve(path) for path in paths]


def _home_directory() -> Path | None:
    try:
        return _safe_resolve(Path.home())
    except (OSError, RuntimeError):
        return None


def _safe_resolve(path: Path) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path.absolute()


def _normalize_for_compare(path: Path) -> Path:
    raw = str(path)
    if os.name == "nt":
        slash = chr(92)
        unc_prefix = slash * 2 + "?" + slash + "UNC" + slash
        device_prefix = slash * 2 + "?" + slash
        if raw.startswith(unc_prefix):
            raw = slash * 2 + raw[len(unc_prefix):]
        elif raw.startswith(device_prefix):
            raw = raw[len(device_prefix):]
    return Path(os.path.normcase(os.path.normpath(raw)))


def _is_same_or_inside(path: Path, parent: Path) -> bool:
    normalized_path = _normalize_for_compare(path)
    normalized_parent = _normalize_for_compare(parent)
    if normalized_path == normalized_parent or normalized_parent in normalized_path.parents:
        return True
    # Confere equivalência física para caminhos com aliases/namespace diferentes.
    try:
        target = normalized_path
        while True:
            if os.path.samestat(target.stat(), normalized_parent.stat()):
                return True
            if target.parent == target:
                break
            target = target.parent
    except FileNotFoundError:
        # Diretórios protegidos que não existem neste sistema não devem
        # bloquear pastas comuns.
        return False
    except PermissionError:
        # Se não for possível inspecionar um caminho existente, falha fechada.
        return True
    except OSError as error:
        if error.errno in {errno.ENOENT, errno.ENOTDIR}:
            return False
        return True
    return False
