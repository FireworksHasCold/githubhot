"""Zero-config entry script so users never hit PYTHONPATH issues on Windows."""
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from githubhot.main import main  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(main())
