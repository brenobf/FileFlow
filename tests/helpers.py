"""Utilitários compartilhados pelos testes."""

import os
import tempfile
import unittest
from pathlib import Path


def _preferred_test_base() -> Path | None:
    # Em Windows, o TEMP padrão pode ficar dentro de AppData (protegido pelo
    # validador). Usamos uma base local segura fora de diretórios protegidos.
    candidates = []
    env = os.environ.get("FILEFLOW_TEST_TMP")
    if env:
        candidates.append(Path(env))
    if os.name == "nt":
        # Documentos/Downloads ficam dentro do perfil do usuário, mas o
        # validador permite subpastas do home (exceto a raiz/home em si e
        # locais protegidos como AppData).
        candidates.append(Path.home() / "Documents" / "_fileflow_testtmp")
        candidates.append(Path.home() / "Downloads" / "_fileflow_testtmp")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return None


class TempDirTestCase(unittest.TestCase):
    """Caso de teste com uma pasta temporária isolada em self.root."""

    def setUp(self) -> None:
        base = _preferred_test_base()
        temp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def create(self, relative: str, content: bytes = b"conteudo") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def try_symlink(self, link: Path, target: Path, is_dir: bool = False) -> None:
        try:
            link.symlink_to(target, target_is_directory=is_dir)
        except (OSError, NotImplementedError):
            self.skipTest("Este ambiente não permite criar links simbólicos.")
