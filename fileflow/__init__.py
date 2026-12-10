"""FileFlow — organizador inteligente de arquivos baseado em regras locais."""

import logging

from fileflow.config import APP_VERSION as __version__

__all__ = ["__version__"]

logging.getLogger(__name__).addHandler(logging.NullHandler())
