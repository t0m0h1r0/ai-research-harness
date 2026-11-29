"""E (QA): mutations of the leak filters and the abnormal-input verdicts of arh/doctor.py (a044118).
Usage: python mutate.py <tree> <scratch>"""
import os, shutil, subprocess, sys
D = "arh/doctor.py"
M = [
 ('scopes = [x for x in scopes if _SCOPE_NAME.match(x)]', 'pass', "gh: scope-name filter removed"),
 ('detail = f"認証済み（範囲：{\', \'.join(scopes)}）"', 'detail = f"認証済み（範囲：{\', \'.join(scopes)}）" + p.stdout', "gh: raw output in detail"),
 ('return Check("claude:auth", PASS, f"認証済み（方式 {method}、期限 {exp_s}）")', 'return Check("claude:auth", PASS, f"認証済み {d}")', "claude: whole auth JSON in detail"),
 ('return Check("claude:auth", FAIL, "未認証', 'return Check("claude:auth", PASS, "未認証', "claude: logged out passes"),
 ('return Check("claude:auth", UNKNOWN, "認証の状態の欄が無い")', 'return Check("claude:auth", PASS, "認証の状態の欄が無い")', "claude: missing field passes"),
 ('if errors or unknown:', 'if False:', "registry errors ignored"),
 ('if errors or unknown:', 'if errors:', "unknown liveness ignored"),
 ('return Check("github:auth", FAIL, "未認証（利用者の操作 U-2）")', 'return Check("github:auth", PASS, "未認証")', "gh: logged out passes"),
 ('if p is None or p.returncode != 0:\n        return Check(f"github:repo:{key}", FAIL', 'if p is None:\n        return Check(f"github:repo:{key}", FAIL', "repo: API error ignored"),
 ('return {"ok": counts[FAIL] == 0 and counts[UNKNOWN] == 0', 'return {"ok": counts[FAIL] == 0', "summary: UNKNOWN passes"),
 ('if p.returncode != 0:   # ほかの道具とそろえる', 'if False:   # ほかの道具とそろえる', "claude auth: nonzero exit accepted"),
 ('if isinstance(am, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,30}", am) else', 'if isinstance(am, str) else', "claude: method not filtered"),
 ('if isinstance(exp, str) and re.fullmatch(', 'if isinstance(exp, str) or re.fullmatch(', "claude: expiry not filtered"),
 ('return Check("config", FAIL, f"誤り {len(e.errors)} 件（', 'return Check("config", FAIL, f"{e.errors[0]} 誤り {len(e.errors)} 件（', "config error text echoed again"),
 ('return Check("existing-environment", UNKNOWN, "セッションの登録の場所を確かめられない（権限が無い）")', 'pass', "denied stat not UNKNOWN"),
 ('return Check("existing-environment", UNKNOWN, "セッションの登録の一覧を読めない（権限が無い）")', 'pass', "denied listing not UNKNOWN"),
 ('return Check(name, UNKNOWN, f"検査の中の想定外の誤り', 'return Check(name, PASS, f"検査の中の想定外の誤り', "unexpected error passes"),
 ('text=True, errors="replace", timeout=timeout', 'text=True, timeout=timeout', "non-UTF-8 output not replaced"),
 ('PASS, WARN, FAIL, UNKNOWN = ', 'PASS, WARN, FAIL, UNKNOWN =  ', "(control: no-op, must survive)"),
]
tree, scratch = sys.argv[1], sys.argv[2]
for i, (a, b, what) in enumerate(M):
    d = os.path.join(scratch, "k%d" % i); shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(tree, d, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    s = open(os.path.join(d, D)).read()
    if s.count(a) != 1: print("SKIP(%d) %s" % (s.count(a), what)); continue
    open(os.path.join(d, D), "w").write(s.replace(a, b))
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=d, capture_output=True, timeout=200)
    print("%-8s %s" % ("killed" if r.returncode else "SURVIVED", what), flush=True); shutil.rmtree(d)
