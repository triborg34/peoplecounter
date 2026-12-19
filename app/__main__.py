"""Package entry point: ``python -m app`` starts the API server."""
from __future__ import annotations

import sys

from .server import main

if __name__ == "__main__":
    sys.exit(main())
