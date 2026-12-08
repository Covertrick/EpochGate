"""Reuse real process-tree kill and native resume controller."""
import runpy
from bridge import FORMAL
if __name__ == "__main__":
    runpy.run_path(str(FORMAL / "controller.py"), run_name="__main__")
