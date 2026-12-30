"""Start Shortstop's screens: `uv run streamlit run streamlit_app.py`.

With nothing else set, this plays a recording. It needs no database, key or login.
"""

import sys
from pathlib import Path

# A host that only copies the files hasn't installed the package.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from shortstop.app.main import run_app  # noqa: E402

run_app()
