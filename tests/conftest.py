"""Ensure the repository root is importable in all pytest invocation modes."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
root_string = str(ROOT)
if root_string not in sys.path:
    sys.path.insert(0, root_string)
