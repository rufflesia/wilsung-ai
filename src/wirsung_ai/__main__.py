import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    src_root = str(Path(__file__).resolve().parent.parent)
    if src_root not in sys.path:
        sys.path.insert(0, src_root)

from wirsung_ai.ui.widget_app import main


if __name__ == "__main__":
    main()
