import hashlib
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fileflow.duplicate_detector import compute_sha256, find_duplicates
from tests.helpers import TempDirTestCase


class ComputeSha256Tests(TempDirTestCase):
    def test_matches_hashlib_with_small_chunks(self) -> None:
        content = b"FileFlow" * 1000
        path = self.create("dados.bin", content)
        self.assertEqual(compute_sha256(path, chunk_size=7), hashlib.sha256(content).hexdigest())

    def test_invalid_chunk_size_is_rejected(self) -> None:
        path = self.create("dados.bin", b"abc")
        for chunk_size in (0, -1, True):
            with self.subTest(chunk_size=chunk_size), self.assertRaises(ValueError):
                compute_sha256(path, chunk_size=chunk_size)
            with self.subTest(find_duplicates_chunk_size=chunk_size), self.assertRaises(ValueError):
                find_duplicates([path], chunk_size=chunk_size)

    def test_symlink_is_not_hashed(self) -> None:
        target = self.create("real.bin", b"mesmo")
        link = self.root / "link.bin"
        self.try_symlink(link, target)
        with self.assertRaises(OSError):
            compute_sha256(link)


class FindDuplicatesTests(TempDirTestCase):
    def test_identical_content_is_detected(self) -> None:
        a = self.create("foto.png", b"mesmo conteudo")
        b = self.create("copia de foto.png", b"mesmo conteudo")
        self.create("outro.png", b"conteudo diferente!")

        result = find_duplicates([a, b, self.root / "outro.png"])

        self.assertEqual(len(result.groups), 1)
        self.assertEqual(set(result.groups[0]), {a, b})

    def test_same_name_different_content_is_not_duplicate(self) -> None:
        a = self.create("pasta1/trabalho.pdf", b"versao A")
        b = self.create("pasta2/trabalho.pdf", b"versao B")
        self.assertEqual(find_duplicates([a, b]).groups, ())

    def test_detection_does_not_change_files(self) -> None:
        a = self.create("a.txt", b"igual")
        b = self.create("b.txt", b"igual")
        find_duplicates([a, b])
        self.assertEqual(a.read_bytes(), b"igual")
        self.assertEqual(b.read_bytes(), b"igual")

    def test_empty_files_are_ignored(self) -> None:
        a = self.create("vazio1.txt", b"")
        b = self.create("vazio2.txt", b"")
        self.assertEqual(find_duplicates([a, b]).groups, ())

    def test_unique_sizes_are_not_hashed(self) -> None:
        a = self.create("a.txt", b"1")
        b = self.create("b.txt", b"22")
        with patch("fileflow.duplicate_detector.compute_sha256") as hasher:
            find_duplicates([a, b])
        hasher.assert_not_called()

    def test_unreadable_file_is_reported(self) -> None:
        a = self.create("a.txt", b"igual")
        b = self.create("b.txt", b"igual")
        real_hash = compute_sha256

        def flaky_hash(path: Path, chunk_size: int) -> str:
            if path == b:
                raise PermissionError("bloqueado")
            return real_hash(path, chunk_size)

        with patch("fileflow.duplicate_detector.compute_sha256", side_effect=flaky_hash):
            result = find_duplicates([a, b])

        self.assertEqual(result.groups, ())
        self.assertEqual([issue.path for issue in result.errors], [b])

    def test_missing_file_is_reported(self) -> None:
        result = find_duplicates([self.root / "nao_existe.txt"])
        self.assertEqual(len(result.errors), 1)

    def test_fifo_is_rejected_without_blocking(self) -> None:
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO indisponível")
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        with self.assertRaises(OSError):
            compute_sha256(fifo)

    def test_zero_chunk_size_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            compute_sha256(self.create("a.txt"), chunk_size=0)


if __name__ == "__main__":
    unittest.main()
