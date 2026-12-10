import unittest

from fileflow.scanner import scan_directory
from tests.helpers import TempDirTestCase


class ScanDirectoryTests(TempDirTestCase):
    def test_empty_directory(self) -> None:
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertEqual(result.total_found, 0)

    def test_directory_with_only_subdirectories(self) -> None:
        (self.root / "a").mkdir()
        (self.root / "b").mkdir()
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertEqual(result.skipped, ())

    def test_lists_only_top_level_files(self) -> None:
        self.create("trabalho.pdf")
        self.create("sub/interno.txt")
        result = scan_directory(self.root)
        self.assertEqual([path.name for path in result.files], ["trabalho.pdf"])

    def test_results_are_sorted_ignoring_case(self) -> None:
        for name in ("b.txt", "A.txt", "c.txt"):
            self.create(name)
        names = [path.name for path in scan_directory(self.root).files]
        self.assertEqual(names, ["A.txt", "b.txt", "c.txt"])

    def test_hidden_files_are_ignored_by_default(self) -> None:
        self.create(".oculto.txt")
        self.create("visivel.txt")
        result = scan_directory(self.root)
        self.assertEqual([path.name for path in result.files], ["visivel.txt"])
        self.assertEqual([issue.path.name for issue in result.skipped], [".oculto.txt"])
        self.assertEqual(result.total_found, 2)

    def test_hidden_files_can_be_included(self) -> None:
        self.create(".oculto.txt")
        result = scan_directory(self.root, include_hidden=True)
        self.assertEqual([path.name for path in result.files], [".oculto.txt"])

    def test_temporary_and_partial_files_are_ignored(self) -> None:
        self.create("video.mp4.crdownload")
        self.create("~$relatorio.docx")
        self.create("filme.part")
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertEqual(len(result.skipped), 3)

    def test_symlinks_are_ignored(self) -> None:
        target = self.create("sub/real.txt")
        self.try_symlink(self.root / "link.txt", target)
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertIn("link", result.skipped[0].reason)

    def test_hardlinked_files_are_ignored(self) -> None:
        original = self.create("original.txt", b"conteudo")
        alias = self.root / "alias.txt"
        try:
            alias.hardlink_to(original)
        except (OSError, NotImplementedError):
            self.skipTest("Hard links não estão disponíveis neste ambiente.")
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertEqual(len(result.skipped), 2)
        self.assertTrue(all("hard links" in issue.reason for issue in result.skipped))

    def test_symlinked_directory_is_not_traversed(self) -> None:
        target = self.root / "fora"
        target.mkdir()
        (target / "segredo.txt").write_text("não deve ser lido", encoding="utf-8")
        link = self.root / "atalho"
        self.try_symlink(link, target, is_dir=True)
        result = scan_directory(self.root)
        self.assertEqual(result.files, ())
        self.assertTrue(any("link" in issue.reason for issue in result.skipped))


if __name__ == "__main__":
    unittest.main()
