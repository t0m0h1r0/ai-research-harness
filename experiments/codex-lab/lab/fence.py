from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0,str((ROOT/'harness' if (ROOT/'REVISION').exists() else ROOT.parents[1])/'tools/ops'))
from writer_guard import Writer


def current():
    return Writer(ROOT,'codex')


if __name__ == '__main__':
    current()
