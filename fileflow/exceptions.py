"""Exceções específicas do FileFlow."""


class FileFlowError(Exception):
    """Erro base do FileFlow, com mensagem adequada para o usuário."""


class InvalidDirectoryError(FileFlowError):
    """O caminho informado não é uma pasta utilizável."""


class UnsafeDirectoryError(FileFlowError):
    """A pasta informada é protegida e não pode ser organizada."""


class HistoryError(FileFlowError):
    """O histórico de operações não pôde ser lido ou está corrompido."""
