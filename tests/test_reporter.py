import json
import os
from pathlib import Path
import unittest

from fileflow.exceptions import HistoryError
from fileflow.organizer import build_plan, execute_plan
from fileflow.reporter import (
    append_history,
    build_execution_report,
    build_history_entry,
    build_plan_report,
    export_report,
    format_categories,
    format_execution,
    format_plan,
    load_history,
)
from fileflow.scanner import scan_directory
from tests.helpers import TempDirTestCase


class ReporterTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.target = self.root / "alvo"
        self.target.mkdir()
        (self.target / "trabalho.pdf").write_bytes(b"pdf")
        (self.target / ".oculto").write_bytes(b"x")

    def test_plan_text_lists_destinations_and_ignored(self) -> None:
        text = format_plan(build_plan(scan_directory(self.target)))
        self.assertIn("trabalho.pdf  ->  Documentos/trabalho.pdf", text)
        self.assertIn(".oculto", text)
        self.assertIn("2 arquivos encontrados", text)

    def test_execution_report_uses_relative_paths(self) -> None:
        result = execute_plan(build_plan(scan_directory(self.target)))
        report = build_execution_report(result)
        self.assertEqual(report["movimentados"][0]["destino"], "Documentos/trabalho.pdf")
        self.assertEqual(report["resumo"]["arquivos_organizados"], 1)
        self.assertEqual(report["resumo"]["arquivos_ignorados"], 1)
        self.assertIn("[SUCESSO]", format_execution(result))

    def test_export_creates_valid_json_without_overwriting(self) -> None:
        report = build_plan_report(build_plan(scan_directory(self.target)))
        reports_dir = self.root / "relatorios"
        first = export_report(report, reports_dir, "simulacao")
        second = export_report(report, reports_dir, "simulacao")
        self.assertNotEqual(first, second)
        with first.open(encoding="utf-8") as stream:
            self.assertEqual(json.load(stream)["tipo"], "simulação")

    def test_history_round_trip(self) -> None:
        history = self.root / "data" / "history.json"
        self.assertEqual(load_history(history), [])
        append_history(build_history_entry("Simulação", self.target, {"a": 1}, None), history)
        append_history(build_history_entry("Organização", self.target, {"b": 2}, None), history)
        entries = load_history(history)
        self.assertEqual([entry["operacao"] for entry in entries], ["Simulação", "Organização"])

    def test_corrupted_history_raises(self) -> None:
        history = self.root / "history.json"
        history.write_text("{ isto nao e json", encoding="utf-8")
        with self.assertRaises(HistoryError):
            load_history(history)

    def test_categories_text(self) -> None:
        text = format_categories()
        self.assertIn("Documentos: .pdf", text)
        self.assertIn("Outros", text)

    def test_history_rejects_non_object_entries(self) -> None:
        history = self.root / "history.json"
        history.write_text('["entrada inválida"]', encoding="utf-8")
        with self.assertRaises(HistoryError):
            load_history(history)

    def test_history_rejects_invalid_utf8(self) -> None:
        history = self.root / "history.json"
        history.write_bytes(b"\xff\xfe\xfa")
        with self.assertRaises(HistoryError):
            load_history(history)

    def test_report_prefix_cannot_escape_reports_directory(self) -> None:
        with self.assertRaises(ValueError):
            export_report({"ok": True}, self.root / "reports", "../outside")

    def test_history_symlink_is_rejected(self) -> None:
        if not hasattr(Path, "symlink_to"):
            self.skipTest("Symlinks indisponíveis")
        target = self.root / "external.json"
        target.write_text("[]", encoding="utf-8")
        history = self.root / "history.json"
        try:
            history.symlink_to(target)
        except OSError:
            self.skipTest("Não foi possível criar symlink")
        with self.assertRaises(HistoryError):
            load_history(history)

    def test_deeply_nested_history_raises_history_error(self) -> None:
        history = self.root / "history.json"
        history.write_text("[" * 2000 + "0" + "]" * 2000, encoding="utf-8")
        with self.assertRaises(HistoryError):
            load_history(history)

    def test_non_utf8_filename_can_be_exported_as_json(self) -> None:
        if os.name == "nt":
            self.skipTest("Nomes POSIX com bytes não UTF-8")
        raw_name = os.fsdecode(b"nome_\xff.pdf")
        path = self.target / raw_name
        path.write_bytes(b"pdf")
        result = execute_plan(build_plan(scan_directory(self.target)))
        report = build_execution_report(result)
        exported = export_report(report, self.root / "reports", "organizacao")
        with exported.open(encoding="utf-8") as stream:
            loaded = json.load(stream)
        self.assertEqual(loaded["tipo"], "organização")

    def test_history_lock_is_created_with_private_permissions(self) -> None:
        history = self.root / "history.json"
        append_history(build_history_entry("Simulação", self.target, {"a": 1}, None), history)
        lock = self.root / "history.json.lock"
        self.assertTrue(lock.exists())
        if os.name != "nt":
            self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def test_report_file_has_private_permissions(self) -> None:
        report = export_report({"ok": True}, self.root / "reports", "teste")
        if os.name != "nt":
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)

    def test_sanitize_text_neutralizes_log_injection_controls(self) -> None:
        from fileflow.filesystem import sanitize_text
        value = "arquivo.pdf\n[CRITICAL] falso\x1b[31m"
        cleaned = sanitize_text(value)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\n", cleaned)


if __name__ == "__main__":
    unittest.main()
