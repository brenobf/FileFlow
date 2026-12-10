import os
import unittest
from pathlib import Path

from fileflow.config import PROJECT_ROOT
from fileflow.exceptions import InvalidDirectoryError, UnsafeDirectoryError
from fileflow.validator import looks_like_category_folder, validate_directory
from tests.helpers import TempDirTestCase


class ValidateDirectoryTests(TempDirTestCase):
    def test_valid_absolute_directory(self) -> None:
        self.assertEqual(validate_directory(str(self.root)), self.root)

    def test_relative_directory(self) -> None:
        (self.root / "pasta").mkdir()
        previous = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        self.assertEqual(validate_directory("pasta"), self.root / "pasta")

    def test_quotes_are_removed(self) -> None:
        self.assertEqual(validate_directory(f'"{self.root}"'), self.root)

    def test_empty_path_is_rejected(self) -> None:
        for value in ("", "   ", '""'):
            with self.subTest(value=value), self.assertRaises(InvalidDirectoryError):
                validate_directory(value)

    def test_nonexistent_directory(self) -> None:
        with self.assertRaises(InvalidDirectoryError):
            validate_directory(str(self.root / "nao_existe"))

    def test_path_to_file_is_rejected(self) -> None:
        file_path = self.create("arquivo.txt")
        with self.assertRaises(InvalidDirectoryError):
            validate_directory(str(file_path))

    def test_filesystem_root_is_protected(self) -> None:
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(self.root.anchor)

    def test_home_directory_is_protected(self) -> None:
        if not Path.home().is_dir():
            self.skipTest("A pasta pessoal não existe neste ambiente.")
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(str(Path.home()))

    def test_project_directory_is_protected(self) -> None:
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(str(PROJECT_ROOT))
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(str(PROJECT_ROOT / "fileflow"))

    def test_symlink_is_rejected(self) -> None:
        target = self.root / "real"
        target.mkdir()
        link = self.root / "atalho"
        self.try_symlink(link, target, is_dir=True)
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(str(link))

    @unittest.skipIf(os.name == "nt", "Permissões POSIX não se aplicam ao Windows.")
    def test_directory_without_permission(self) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("O usuário root ignora permissões de arquivo.")
        locked = self.root / "bloqueada"
        locked.mkdir()
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o700)
        with self.assertRaises(InvalidDirectoryError):
            validate_directory(str(locked))

    def test_category_folder_detection(self) -> None:
        self.assertTrue(looks_like_category_folder(Path("Downloads") / "documentos"))
        self.assertFalse(looks_like_category_folder(Path("Downloads")))

    def test_path_with_symlinked_parent_is_rejected(self) -> None:
        real = self.root / "real"
        real.mkdir()
        (real / "child").mkdir()
        link = self.root / "atalho"
        self.try_symlink(link, real, is_dir=True)
        with self.assertRaises(UnsafeDirectoryError):
            validate_directory(str(link / "child"))

    def test_validation_does_not_create_probe_files(self) -> None:
        before = set(self.root.iterdir())
        validate_directory(str(self.root))
        self.assertEqual(set(self.root.iterdir()), before)

    def test_path_with_quote_characters_is_preserved(self) -> None:
        quoted = self.root / "'folder'"
        quoted.mkdir()
        self.assertEqual(validate_directory(str(quoted)), quoted.resolve())

    def test_symlink_component_before_dotdot_is_rejected(self) -> None:
        if os.name == "nt":
            self.skipTest("Teste de symlink POSIX")
        external = self.root.parent / (self.root.name + "_external")
        external.mkdir()
        link = self.root / "link"
        try:
            link.symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink indisponível")
        from fileflow.filesystem import has_link_component
        self.assertTrue(has_link_component(self.root / "link" / ".." / self.root.name))

    def test_wsl_system_paths_are_protected_by_policy(self) -> None:
        import fileflow.validator as validator
        from unittest.mock import patch

        class _P:
            def __init__(self, s):
                self._s = str(s).replace("\\", "/")
            def __str__(self):
                return self._s
            def __fspath__(self):
                return self._s
            @property
            def parent(self):
                s = self._s.rstrip("/")
                head = s.rsplit("/", 1)[0]
                return _P(head or "/")
            def resolve(self, strict=False):
                return self

        with patch.object(validator.os, "name", "posix"), \
             patch.object(validator, "Path", _P), \
             patch.object(validator, "_safe_resolve", lambda p: p), \
             patch.object(validator.sys, "executable", "/usr/bin/python"):
            paths = {str(path) for path in validator._protected_directories()}
        self.assertIn("/mnt/c/Windows", paths)
        self.assertIn("/mnt/c/Program Files", paths)

    def test_user_home_inside_protected_ancestor_remains_usable(self) -> None:
        from unittest.mock import patch
        from fileflow.validator import is_protected_directory
        home = Path("/var/home/student")
        selected = home / "Downloads"
        with patch("fileflow.validator._home_directory", return_value=home), \
             patch("fileflow.validator._protected_directories", return_value=[Path("/var")]):
            self.assertFalse(is_protected_directory(selected))

    def test_relative_directory_named_with_quotes_is_not_stripped(self) -> None:
        import os
        previous = Path.cwd()
        try:
            os.chdir(self.root)
            quoted = self.root / "'literal'"
            quoted.mkdir()
            self.assertEqual(validate_directory("'literal'"), quoted.resolve())
        finally:
            os.chdir(previous)

    def test_windows_extended_path_prefixes_are_normalized(self) -> None:
        from unittest.mock import patch
        from fileflow.validator import _normalize_for_compare
        with patch("fileflow.validator.os.name", "nt"):
            # normcase no Windows pode normalizar caixa; comparamos de forma casefold.
            self.assertEqual(str(_normalize_for_compare(Path(r"\\?\C:\Users\student"))).casefold(), r"C:\Users\student".casefold())
            self.assertEqual(str(_normalize_for_compare(Path(r"\\?\UNC\server\share\folder"))).casefold(), r"\\server\share\folder".casefold())


if __name__ == "__main__":
    unittest.main()
