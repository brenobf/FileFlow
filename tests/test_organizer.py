import errno
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fileflow.organizer import OrganizationPlan, build_plan, execute_plan, safe_move
from fileflow.scanner import scan_directory
from tests.helpers import TempDirTestCase


class OrganizerTestCase(TempDirTestCase):
    def plan(self) -> OrganizationPlan:
        return build_plan(scan_directory(self.root))


class BuildPlanTests(OrganizerTestCase):
    def test_simulation_does_not_move_or_create_anything(self) -> None:
        names = ["trabalho.pdf", "imagem.png", "musica.mp3", "video.mp4", "LEIAME"]
        for name in names:
            self.create(name)
        before = sorted(path.name for path in self.root.iterdir())

        plan = self.plan()

        self.assertEqual(sorted(path.name for path in self.root.iterdir()), before)
        self.assertEqual(len(plan.moves), len(names))

    def test_destinations_follow_categories(self) -> None:
        self.create("trabalho.pdf")
        self.create("planilha.XLSX")
        self.create("sem_extensao")
        destinations = {m.source.name: m.destination for m in self.plan().moves}
        self.assertEqual(destinations["trabalho.pdf"], self.root / "Documentos" / "trabalho.pdf")
        self.assertEqual(destinations["planilha.XLSX"], self.root / "Planilhas" / "planilha.XLSX")
        self.assertEqual(destinations["sem_extensao"], self.root / "Outros" / "sem_extensao")

    def test_conflict_with_existing_file_is_renamed(self) -> None:
        self.create("Documentos/trabalho.pdf")
        self.create("Documentos/trabalho_1.pdf")
        self.create("trabalho.pdf")
        plan = self.plan()
        self.assertEqual(plan.moves[0].destination.name, "trabalho_2.pdf")
        self.assertEqual(len(plan.conflicts), 1)

    def test_conflict_detection_ignores_case(self) -> None:
        self.create("Documentos/TRABALHO.pdf")
        self.create("trabalho.pdf")
        self.assertEqual(self.plan().moves[0].destination.name, "trabalho_1.pdf")

    def test_category_name_taken_by_a_file_is_skipped(self) -> None:
        self.create("Documentos")
        self.create("relatorio.pdf")
        plan = self.plan()
        self.assertEqual([m.source.name for m in plan.moves], ["Documentos"])
        self.assertEqual([issue.path.name for issue in plan.skipped], ["relatorio.pdf"])

    def test_empty_directory_has_no_moves(self) -> None:
        plan = self.plan()
        self.assertEqual(plan.moves, ())
        self.assertEqual(plan.total_found, 0)

    def test_directory_with_only_subdirectories_has_no_moves(self) -> None:
        (self.root / "projetos").mkdir()
        self.assertEqual(self.plan().moves, ())


class ExecutePlanTests(OrganizerTestCase):
    def test_creates_categories_and_moves_files(self) -> None:
        self.create("trabalho.pdf", b"pdf")
        self.create("imagem.png", b"png")
        self.create("programa.py", b"py")

        result = execute_plan(self.plan())

        self.assertEqual(len(result.moved), 3)
        self.assertEqual((self.root / "Documentos" / "trabalho.pdf").read_bytes(), b"pdf")
        self.assertTrue((self.root / "Imagens" / "imagem.png").is_file())
        self.assertTrue((self.root / "Programas" / "programa.py").is_file())
        self.assertFalse((self.root / "trabalho.pdf").exists())
        self.assertEqual(result.categories_used, ("Documentos", "Imagens", "Programas"))

    def test_same_name_different_content_keeps_both(self) -> None:
        self.create("Documentos/trabalho.pdf", b"versao antiga")
        self.create("trabalho.pdf", b"versao nova")

        execute_plan(self.plan())

        self.assertEqual((self.root / "Documentos" / "trabalho.pdf").read_bytes(), b"versao antiga")
        self.assertEqual((self.root / "Documentos" / "trabalho_1.pdf").read_bytes(), b"versao nova")

    def test_never_overwrites_file_created_after_simulation(self) -> None:
        self.create("trabalho.pdf", b"original")
        plan = self.plan()
        self.create("Documentos/trabalho.pdf", b"criado depois")

        result = execute_plan(plan)

        self.assertEqual((self.root / "Documentos" / "trabalho.pdf").read_bytes(), b"criado depois")
        self.assertEqual((self.root / "Documentos" / "trabalho_1.pdf").read_bytes(), b"original")
        self.assertEqual(result.moved[0].destination.name, "trabalho_1.pdf")

    def test_file_modified_after_simulation_is_skipped(self) -> None:
        path = self.create("trabalho.pdf", b"original")
        plan = self.plan()
        path.write_bytes(b"conteudo alterado e maior")

        result = execute_plan(plan)

        self.assertEqual(result.moved, ())
        self.assertIn("modificado", result.skipped[0].reason)
        self.assertTrue(path.exists())

    def test_replaced_file_with_same_size_and_timestamp_is_skipped(self) -> None:
        path = self.create("trabalho.pdf", b"mesmo tamanho")
        plan = self.plan()
        original_stat = path.stat()
        replacement = self.root / "replacement.tmp"
        replacement.write_bytes(b"outro conteudo")
        os.utime(replacement, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        os.replace(replacement, path)
        os.utime(path, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
        result = execute_plan(plan)
        self.assertEqual(result.moved, ())
        self.assertIn("modificado", result.skipped[0].reason)
        self.assertEqual(path.read_bytes(), b"outro conteudo")

    def test_file_removed_after_simulation_is_skipped(self) -> None:
        path = self.create("trabalho.pdf")
        plan = self.plan()
        path.unlink()

        result = execute_plan(plan)

        self.assertEqual(result.moved, ())
        self.assertEqual(result.failed, ())
        self.assertIn("não existe mais", result.skipped[0].reason)

    def test_permission_error_preserves_original(self) -> None:
        path = self.create("trabalho.pdf", b"dados")

        def failing_move(source: Path, destination: Path) -> None:
            raise PermissionError(errno.EACCES, "Acesso negado")

        with patch("fileflow.organizer.safe_move", side_effect=failing_move):
            result = execute_plan(self.plan())

        self.assertEqual(result.moved, ())
        self.assertIn("permissão", result.failed[0].reason)
        self.assertEqual(path.read_bytes(), b"dados")

    def test_category_folder_replaced_by_file_after_simulation(self) -> None:
        self.create("trabalho.pdf")
        plan = self.plan()
        self.create("Documentos", b"um arquivo, nao uma pasta")

        result = execute_plan(plan)

        self.assertEqual(len(result.failed), 1)
        self.assertTrue((self.root / "trabalho.pdf").exists())

    def test_hidden_files_are_not_moved(self) -> None:
        self.create(".configuracao.json")
        self.create("dados.json")

        execute_plan(self.plan())

        self.assertTrue((self.root / ".configuracao.json").exists())
        self.assertTrue((self.root / "Programas" / "dados.json").exists())

    def test_selected_directory_replaced_by_symlink_is_rejected(self) -> None:
        if os.name == "nt":
            self.skipTest("Este teste usa symlink de diretório POSIX.")
        self.create("trabalho.pdf", b"pdf")
        plan = self.plan()
        moved_root = self.root.with_name(self.root.name + "_original")
        self.root.rename(moved_root)
        external = moved_root.parent / (moved_root.name + "_externo")
        external.mkdir()
        try:
            self.root.symlink_to(external, target_is_directory=True)
        except OSError:
            moved_root.rename(self.root)
            self.skipTest("Não foi possível criar symlink neste ambiente.")
        def restore_directory() -> None:
            self.root.unlink(missing_ok=True)
            if moved_root.exists():
                moved_root.rename(self.root)
            external.rmdir()
        self.addCleanup(restore_directory)
        from fileflow.exceptions import UnsafeDirectoryError
        with self.assertRaises(UnsafeDirectoryError):
            execute_plan(plan)
        self.assertTrue((moved_root / "trabalho.pdf").exists())
        self.assertEqual(list(external.iterdir()), [])

    def test_cross_volume_replacement_during_copy_preserves_both_files(self) -> None:
        source = self.create("a.txt", b"original")
        destination = self.root / "dest" / "a.txt"
        destination.parent.mkdir()
        if os.name == "nt":
            real_stage = __import__("fileflow.organizer", fromlist=["_stage_and_remove_source"])._stage_and_remove_source
            def replace_then_stage(source_path: Path, expected) -> None:
                replacement = source.with_name("replacement.tmp")
                replacement.write_bytes(b"novo do usuario")
                os.replace(replacement, source)
                real_stage(source_path, expected)
            patch_target = "fileflow.organizer._stage_and_remove_source"
        else:
            real_stage = __import__("fileflow.organizer", fromlist=["_stage_and_remove_linux_at"])._stage_and_remove_linux_at
            def replace_then_stage(root_fd: int, name: str, expected) -> None:
                replacement = source.with_name("replacement.tmp")
                replacement.write_bytes(b"novo do usuario")
                os.replace(replacement, source)
                real_stage(root_fd, name, expected)
            patch_target = "fileflow.organizer._stage_and_remove_linux_at"

        with patch(patch_target, side_effect=replace_then_stage):
            with self.assertRaises(OSError):
                from fileflow.organizer import _copy_then_remove_source
                _copy_then_remove_source(source, destination)
        self.assertEqual(source.read_bytes(), b"novo do usuario")
        self.assertEqual(destination.read_bytes(), b"original")

    def test_keyboard_interrupt_during_copy_does_not_delete_destination(self) -> None:
        source = self.create("a.txt", b"original")
        destination = self.root / "dest" / "a.txt"
        destination.parent.mkdir()
        patch_target = "fileflow.organizer._stage_and_remove_source" if os.name == "nt" else "fileflow.organizer._stage_and_remove_linux_at"
        with patch(patch_target, side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                from fileflow.organizer import _copy_then_remove_source
                _copy_then_remove_source(source, destination)
        self.assertTrue(source.exists())
        self.assertEqual(destination.read_bytes(), b"original")

    def test_long_filename_conflict_stays_within_255_bytes(self) -> None:
        from fileflow.organizer import unique_destination
        name = "a" * 250 + ".txt"
        result = unique_destination(self.root, name, {name.casefold()})
        self.assertLessEqual(len(os.fsencode(result.name)), 255)

    def test_compound_archive_suffix_is_preserved(self) -> None:
        from fileflow.organizer import unique_destination
        result = unique_destination(self.root, "backup.tar.gz", {"backup.tar.gz"})
        self.assertEqual(result.name, "backup_1.tar.gz")

    def test_protected_directory_check_is_cached_per_execution(self) -> None:
        self.create("a.pdf")
        self.create("b.pdf")
        self.create("c.pdf")
        with patch("fileflow.organizer.is_protected_directory", return_value=False) as check:
            execute_plan(self.plan())
        self.assertEqual(check.call_count, 1)

    def test_interrupt_keeps_recovery_journal_and_accounts_for_remaining_files(self) -> None:
        self.create("a.pdf")
        self.create("b.pdf")
        plan = self.plan()
        with patch("fileflow.organizer.safe_move", side_effect=KeyboardInterrupt):
            result = execute_plan(plan)
        self.assertTrue(result.interrupted)
        self.assertEqual(len(result.failed), 1)
        self.assertEqual(len(result.skipped), 1)
        self.assertIsNotNone(result.journal_path)
        self.assertTrue(result.journal_path.exists())
        journal = result.journal_path.read_text(encoding="ascii")
        self.assertIn('"evento":"pendente"', journal)
        self.assertIn('"evento":"interrompido"', journal)

    def test_cross_volume_copy_preserves_extended_attributes_when_available(self) -> None:
        if not all(hasattr(os, name) for name in ("setxattr", "getxattr")):
            self.skipTest("xattrs indisponíveis")
        source = self.create("a.txt", b"conteudo")
        try:
            os.setxattr(source, "user.fileflow_test", b"metadata")
        except OSError:
            self.skipTest("xattrs não permitidos neste filesystem")
        destination = self.root / "dest" / "a.txt"
        destination.parent.mkdir()
        with patch("fileflow.organizer._rename_no_replace", side_effect=OSError(errno.EXDEV, "outro volume")):
            safe_move(source, destination)
        self.assertEqual(os.getxattr(destination, "user.fileflow_test"), b"metadata")

    def test_hardlink_fallback_uses_verified_copy_when_links_are_unavailable(self) -> None:
        source = self.create("a.txt", b"conteudo")
        destination = self.root / "sub" / "b.txt"
        destination.parent.mkdir()
        with patch("fileflow.organizer._rename_no_replace", side_effect=OSError(errno.ENOSYS, "indisponivel")), \
             patch("fileflow.organizer.os.link", side_effect=OSError(errno.EPERM, "sem hardlink")):
            safe_move(source, destination)
        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), b"conteudo")

    def test_atomic_rename_detects_source_replacement_before_syscall(self) -> None:
        if not __import__("sys").platform.startswith("linux"):
            self.skipTest("Teste específico do caminho renameat2 Linux")
        source = self.create("a.txt", b"original")
        destination = self.root / "sub" / "a.txt"
        destination.parent.mkdir()
        from fileflow.organizer import _rename_at_no_replace as real_rename

        swapped = False
        def replace_then_rename(renameat2, src_fd, src_name, dst_fd, dst_name, display):
            nonlocal swapped
            if not swapped:
                replacement = self.root / "replacement.tmp"
                replacement.write_bytes(b"novo do usuario")
                os.replace(replacement, source)
                swapped = True
            real_rename(renameat2, src_fd, src_name, dst_fd, dst_name, display)

        with patch("fileflow.organizer._rename_at_no_replace", side_effect=replace_then_rename):
            with self.assertRaises(OSError):
                safe_move(source, destination)
        self.assertEqual(source.read_bytes(), b"novo do usuario")
        self.assertFalse(destination.exists())

    def test_hardlink_fallback_source_swap_preserves_replacement_and_original_copy(self) -> None:
        if os.name == "nt":
            self.skipTest("Fallback por hard link não é usado no caminho Windows")
        source = self.create("a.txt", b"original")
        destination = self.root / "sub" / "a.txt"
        destination.parent.mkdir()
        real_stage = __import__("fileflow.organizer", fromlist=["_stage_and_remove_source"])._stage_and_remove_source
        swapped = False

        def replace_then_stage(path: Path, expected) -> None:
            nonlocal swapped
            if not swapped:
                replacement = self.root / "replacement.tmp"
                replacement.write_bytes(b"novo do usuario")
                os.replace(replacement, source)
                swapped = True
            real_stage(path, expected)

        with patch("fileflow.organizer._rename_no_replace", side_effect=OSError(errno.ENOSYS, "indisponivel")), \
             patch("fileflow.organizer.os.link", side_effect=OSError(errno.EPERM, "sem hardlink")), \
             patch("fileflow.organizer._stage_and_remove_source", side_effect=replace_then_stage):
            with self.assertRaises(OSError):
                safe_move(source, destination)
        self.assertEqual(source.read_bytes(), b"novo do usuario")
        self.assertEqual(destination.read_bytes(), b"original")

    def test_destination_swapped_to_symlink_before_rename_is_not_followed(self) -> None:
        if os.name == "nt":
            self.skipTest("Teste de symlink de diretório POSIX")
        source = self.create("a.pdf", b"pdf")
        plan = self.plan()
        category = self.root / "Documentos"
        outside = self.root.parent / (self.root.name + "_outside")
        outside.mkdir()
        real_rename = __import__("fileflow.organizer", fromlist=["_rename_no_replace"])._rename_no_replace
        swapped = False

        def swap_then_rename(src: Path, dst: Path, expected=None) -> None:
            nonlocal swapped
            if not swapped:
                category.rmdir()
                category.symlink_to(outside, target_is_directory=True)
                swapped = True
            real_rename(src, dst, expected)

        with patch("fileflow.organizer._rename_no_replace", side_effect=swap_then_rename):
            result = execute_plan(plan)
        self.assertEqual(len(result.failed), 1)
        self.assertEqual(source.read_bytes(), b"pdf")
        self.assertEqual(list(outside.iterdir()), [])
        category.unlink(missing_ok=True)
        outside.rmdir()


class SafeMoveTests(TempDirTestCase):
    def test_moves_file(self) -> None:
        source = self.create("a.txt", b"abc")
        destination = self.root / "b.txt"
        safe_move(source, destination)
        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), b"abc")

    def test_refuses_to_overwrite(self) -> None:
        source = self.create("a.txt", b"origem")
        destination = self.create("b.txt", b"destino")
        with self.assertRaises(FileExistsError):
            safe_move(source, destination)
        self.assertEqual(source.read_bytes(), b"origem")
        self.assertEqual(destination.read_bytes(), b"destino")

    def test_cross_volume_fallback_copies_and_removes_source(self) -> None:
        source = self.create("a.txt", b"conteudo entre volumes")
        destination = self.root / "sub" / "a.txt"
        destination.parent.mkdir()
        cross_volume = OSError(errno.EXDEV, "outro volume")
        with patch("fileflow.organizer._rename_no_replace", side_effect=cross_volume):
            safe_move(source, destination)
        self.assertFalse(source.exists())
        self.assertEqual(destination.read_bytes(), b"conteudo entre volumes")

    def test_failed_cross_volume_copy_keeps_source(self) -> None:
        source = self.create("a.txt", b"importante")
        destination = self.root / "sub" / "b.txt"
        destination.parent.mkdir()
        cross_volume = OSError(errno.EXDEV, "outro volume")
        if os.name == "nt":
            patch_target = "fileflow.organizer._stage_and_remove_source"
            rename_patch = patch("fileflow.organizer.os.rename", side_effect=cross_volume)
        else:
            patch_target = "fileflow.organizer._stage_and_remove_linux_at"
            rename_patch = patch("fileflow.organizer._rename_no_replace", side_effect=cross_volume)
        with rename_patch, patch(patch_target, side_effect=OSError("disco cheio")):
            with self.assertRaises(OSError):
                safe_move(source, destination)
        self.assertEqual(source.read_bytes(), b"importante")
        self.assertFalse(os.path.lexists(destination))


if __name__ == "__main__":
    unittest.main()
