"""Keep legacy standalone imports working for package CLI entry points."""
from pathlib import Path
import sys

scripts = str(Path(__file__).resolve().parent)
if scripts not in sys.path:
    sys.path.insert(0, scripts)
