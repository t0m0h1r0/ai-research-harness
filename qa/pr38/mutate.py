"""E (QA): remove each new guard of arh/dispatch.py (bf4e3fe). Usage: python3 mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
F = "arh/dispatch.py"
M = [
 ('    except Exception as e:        # 想定外の形で落ちても', '    except ZeroDivisionError as e:        # 想定外の形で落ちても', "record end: exception not caught"),
 ('        elif chk["shape_errors"]:', '        elif False:', "shape errors ignored"),
 ('if not isinstance(tools, list) or not isinstance(servers, list):\n                res["shape_errors"] += 1', 'if not isinstance(tools, list) or not isinstance(servers, list):\n                pass', "missing tool lists accepted"),
 ('and _EPOCH_MIN <= ra <= _EPOCH_MAX:', ':', "reset time range not checked"),
 ('    if resets is not None and (resets <= now', '    if False and (resets <= now', "past reset kept in the record"),
 ('if ra is None or (ended is not None and (ra <= ended', 'if ra is None or (False and (ra <= ended', "past reset used by the judge"),
 ('if end == "rate_limited" and limits >= RATE_LIMIT_MAX and not problems:', 'if False:', "no cap on consecutive rate limits"),
 ('except (TypeError, ValueError, AttributeError, KeyError, OverflowError):\n            st["roles"].pop', 'except ZeroDivisionError:\n            st["roles"].pop', "one damaged record stops all roles"),
 ('res["forbidden"] += sorted(f"skill:{n}"', 'res["forbidden"] += [] and sorted(f"skill:{n}"', "skills not detected"),
 ('os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK', 'os.O_RDONLY | os.O_NONBLOCK', "pending link followed"),
 ('if stat.S_ISREG(st_.st_mode) else b""', 'if True else b""', "non-regular pending read"),
 ('0 < len(raw) <= PENDING_MAX', '0 < len(raw)', "pending size unlimited"),
 ('if os.path.islink(out) or os.path.islink(os.path.dirname(out)):', 'if False:', "linked out accepted"),
 ('os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)', 'os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)', "record temp follows links"),
 ('if now - since >= LOCK_REPORT_AFTER:', 'if False:', "long lock not reported"),
 ('lock_cm = (nullcontext(True) if dry_run and not os.path.exists', 'lock_cm = (nullcontext(True) if False and not os.path.exists', "dry-run creates the lock file"),
 ('ra <= ended or ra > ended + RATE_LIMIT_WINDOW_MAX', 'ra <= ended', "far reset used by the judge"),
 ('resets <= now or resets > now + RATE_LIMIT_WINDOW_MAX', 'resets <= now', "far reset kept in the record"),
 ('except (TypeError, ValueError, AttributeError, KeyError, OverflowError):', 'except (TypeError, ValueError, AttributeError, KeyError):', "Infinity stops all roles"),
 ('and (reported is None or now - reported >= LOCK_REPORT_AFTER)', '', "lock reported every cycle"),
 ('LOCK_BUSY = 75 ', 'LOCK_BUSY = 75  ', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
src = open(os.path.join(tree, F)).read()
def one(i):
    a, b, what = M[i]
    if src.count(a) != 1: return "SKIP(%d)" % src.count(a), what
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    open(os.path.join(d, F), "w").write(src.replace(a, b))
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_dispatch"], cwd=d, capture_output=True, timeout=300)
        st = "killed" if r.returncode else "SURVIVED"
    except subprocess.TimeoutExpired: st = "TIMEOUT"
    shutil.rmtree(d); return st, what
with ThreadPoolExecutor(6) as ex:
    for st, what in ex.map(one, range(len(M))): print("%-9s %s" % (st, what), flush=True)
