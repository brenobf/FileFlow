"""Classificação centralizada de arquivos por extensão."""

from collections.abc import Iterable, Mapping
from pathlib import Path

from fileflow.config import CATEGORIES, OTHERS_CATEGORY


def normalize_extension(extension: str) -> str:
    """Converte uma extensão para o formato padrão: minúscula e com ponto inicial."""
    cleaned = extension.strip().lower()
    if not cleaned:
        return ""
    return cleaned if cleaned.startswith(".") else f".{cleaned}"


def build_extension_map(categories: Mapping[str, Iterable[str]]) -> dict[str, str]:
    """Cria o mapa extensão -> categoria, rejeitando configurações ambíguas."""
    mapping: dict[str, str] = {}
    for category, extensions in categories.items():
        for extension in extensions:
            normalized = normalize_extension(extension)
            if not normalized:
                raise ValueError(f"Extensão vazia na categoria '{category}'.")
            existing = mapping.get(normalized)
            if existing is not None and existing != category:
                raise ValueError(
                    f"A extensão '{normalized}' está em '{existing}' e em '{category}'."
                )
            mapping[normalized] = category
    return mapping


EXTENSION_MAP: Mapping[str, str] = build_extension_map(CATEGORIES)


def get_extension(path: Path) -> str:
    """Retorna a extensão final do arquivo em letras minúsculas."""
    return path.suffix.lower()


def classify_file(path: Path, extension_map: Mapping[str, str] | None = None) -> str:
    """Retorna a categoria do arquivo; extensões desconhecidas vão para 'Outros'."""
    mapping = EXTENSION_MAP if extension_map is None else extension_map
    return mapping.get(get_extension(path), OTHERS_CATEGORY)


def list_categories() -> dict[str, tuple[str, ...]]:
    """Retorna as categorias configuradas e suas extensões normalizadas."""
    return {
        category: tuple(normalize_extension(ext) for ext in extensions)
        for category, extensions in CATEGORIES.items()
    }


def category_names() -> tuple[str, ...]:
    """Retorna o nome de todas as pastas de categoria, incluindo 'Outros'."""
    return (*CATEGORIES.keys(), OTHERS_CATEGORY)
