import unittest
from pathlib import Path

from fileflow.classifier import (
    build_extension_map,
    category_names,
    classify_file,
    list_categories,
    normalize_extension,
)
from fileflow.config import CATEGORIES, OTHERS_CATEGORY


class ClassifyFileTests(unittest.TestCase):
    def test_pdf_is_document(self) -> None:
        self.assertEqual(classify_file(Path("trabalho.pdf")), "Documentos")

    def test_images(self) -> None:
        for name in ("foto.jpg", "foto.jpeg", "icone.png", "anim.gif", "logo.svg", "scan.tiff"):
            with self.subTest(name=name):
                self.assertEqual(classify_file(Path(name)), "Imagens")

    def test_videos(self) -> None:
        for name in ("filme.mp4", "aula.mkv", "clipe.mov", "gravacao.webm"):
            with self.subTest(name=name):
                self.assertEqual(classify_file(Path(name)), "Vídeos")

    def test_unknown_extension_goes_to_others(self) -> None:
        self.assertEqual(classify_file(Path("arquivo.xyz")), OTHERS_CATEGORY)

    def test_file_without_extension_goes_to_others(self) -> None:
        for name in ("LEIAME", "Makefile", "arquivo."):
            with self.subTest(name=name):
                self.assertEqual(classify_file(Path(name)), OTHERS_CATEGORY)

    def test_uppercase_and_mixed_case_extensions(self) -> None:
        for name in ("TRABALHO.PDF", "trabalho.Pdf", "Foto.JpG"):
            with self.subTest(name=name):
                self.assertNotEqual(classify_file(Path(name)), OTHERS_CATEGORY)
        self.assertEqual(classify_file(Path("TRABALHO.PDF")), "Documentos")

    def test_compound_extension_uses_last_suffix(self) -> None:
        self.assertEqual(classify_file(Path("backup.tar.gz")), "Compactados")


class ExtensionMapTests(unittest.TestCase):
    def test_normalize_extension(self) -> None:
        self.assertEqual(normalize_extension(".PDF"), ".pdf")
        self.assertEqual(normalize_extension("pdf"), ".pdf")
        self.assertEqual(normalize_extension("  .Txt "), ".txt")
        self.assertEqual(normalize_extension(""), "")

    def test_custom_category_can_be_added(self) -> None:
        mapping = build_extension_map({"Livros": ("epub", ".MOBI")})
        self.assertEqual(classify_file(Path("livro.EPUB"), mapping), "Livros")
        self.assertEqual(classify_file(Path("livro.mobi"), mapping), "Livros")

    def test_extension_in_two_categories_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_extension_map({"A": (".txt",), "B": (".TXT",)})

    def test_empty_extension_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_extension_map({"A": ("",)})

    def test_default_configuration_is_consistent(self) -> None:
        build_extension_map(CATEGORIES)
        self.assertEqual(category_names()[-1], OTHERS_CATEGORY)
        self.assertEqual(set(list_categories()), set(CATEGORIES))


if __name__ == "__main__":
    unittest.main()
