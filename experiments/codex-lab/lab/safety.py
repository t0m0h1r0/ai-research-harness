"""Lab-only credentials and volatile storage for drills."""
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def scratch():
    return tempfile.TemporaryDirectory(dir='/dev/shm', prefix='crest-drill-')


def credentials():
    """No HOME, caller-selected path or fallback to the source installation."""
    directory = ROOT / 'drill-auth'
    paths = (directory/'claude.json', directory/'codex.json')
    if not directory.is_dir() or directory.resolve() != directory:
        raise RuntimeError('separate drill-auth directory required')
    for p in (directory, *paths):
        try:
            st = p.lstat()
        except OSError as exc:
            raise RuntimeError('missing drill credentials') from exc
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise RuntimeError('private ownership required')
        if p != directory and (p.is_symlink() or not p.is_file() or st.st_nlink != 1 or not st.st_size):
            raise RuntimeError('dedicated regular credential file required')
    return paths
