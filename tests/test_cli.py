import unittest
from collections.abc import Callable

from fileflow.cli import Console, run
from tests.helpers import TempDirTestCase


def scripted(answers: list[str]) -> Callable[[str], str]:
    iterator = iter(answers)
    return lambda prompt: next(iterator)


class CliTests(TempDirTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.target = self.root / "Downloads"
        self.target.mkdir()
        (self.target / "trabalho.pdf").write_bytes(b"pdf")
        self.output: list[str] = []

    def run_with(self, answers: list[str]) -> str:
        console = Console(
            ask=scripted(answers), show=self.output.append, data_dir=self.root / "data"
        )
        run(console)
        return "\n".join(self.output)

    def test_cancelled_organization_moves_nothing(self) -> None:
        text = self.run_with(["1", str(self.target), "nao", "", "0"])
        self.assertIn("[CANCELADO]", text)
        self.assertTrue((self.target / "trabalho.pdf").exists())
        self.assertFalse((self.target / "Documentos").exists())

    def test_empty_confirmation_cancels(self) -> None:
        self.run_with(["1", str(self.target), "", "", "0"])
        self.assertTrue((self.target / "trabalho.pdf").exists())

    def test_confirmed_organization_moves_and_saves_report(self) -> None:
        text = self.run_with(["1", str(self.target), "SIM", "", "0"])
        self.assertIn("[SUCESSO]", text)
        self.assertTrue((self.target / "Documentos" / "trabalho.pdf").exists())
        self.assertEqual(len(list((self.root / "data" / "reports").glob("*.json"))), 1)
        self.assertTrue((self.root / "data" / "history.json").exists())

    def test_simulation_moves_nothing(self) -> None:
        text = self.run_with(["2", str(self.target), "n", "", "0"])
        self.assertIn("[SIMULAÇÃO] Nenhum arquivo foi movimentado.", text)
        self.assertTrue((self.target / "trabalho.pdf").exists())

    def test_invalid_option_and_invalid_path_do_not_crash(self) -> None:
        text = self.run_with(["9", "abc", "2", str(self.root / "nao_existe"), "", "0"])
        self.assertIn("[AVISO] Opção inválida", text)
        self.assertIn("[ERRO] O caminho informado não existe.", text)

    def test_duplicates_and_history_options(self) -> None:
        (self.target / "copia.pdf").write_bytes(b"pdf")
        text = self.run_with(["3", str(self.target), "n", "", "5", "", "4", "", "0"])
        self.assertIn("Grupo 1 (2 arquivos idênticos)", text)
        self.assertIn("Detecção de duplicados", text)
        self.assertIn("CATEGORIAS", text)

    def test_lowercase_confirmation_does_not_authorize_move(self) -> None:
        text = self.run_with(["1", str(self.target), "sim", "", "0"])
        self.assertIn("[CANCELADO]", text)
        self.assertTrue((self.target / "trabalho.pdf").exists())

    def test_confirmation_path_is_sanitized(self) -> None:
        from fileflow.cli import _confirm_organization
        from fileflow.organizer import OrganizationPlan
        from fileflow.models import FileIssue
        malicious = self.root / "pasta\x1b[31mFAKE"
        plan = OrganizationPlan(malicious, (), (), 0)
        output = []
        console = Console(ask=lambda _: "", show=output.append, data_dir=self.root / "data")
        _confirm_organization(console, plan)
        self.assertNotIn("\x1b", "".join(output))


if __name__ == "__main__":
    unittest.main()
