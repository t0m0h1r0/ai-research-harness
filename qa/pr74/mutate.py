import subprocess, sys
def run():
    try:
        p = subprocess.run([sys.executable, "-u", "-m", "unittest", "tests.test_deploy_system", "tests.test_admin", "tests.test_dispatch", "tests.test_job"], capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return "timeout (detected)"
    return "pass (SURVIVED)" if p.returncode == 0 else "fail (killed)"
D, M, A, J, S = "arh/deploy.py", "arh/__main__.py", "arh/admin.py", "arh/job.py", "arh/dispatch.py"
for name, f, old, new in [
 ("no-op control", D, "pre = stop(root)", "pre = stop(root)"),
 ("pre-stop on dry-run too", D, "if live and (root !=", "if (kw.get('system')) and (root !="),
 ("pre-stop failure ignored", D, 'if not pre["ok"]:', 'if False:'),
 ("interrupt: re-raised without stop", D, "    except BaseException as e:", "    except Exception as e:"),
 ("SIGTERM handler not restored", M, "_signal.signal(_signal.SIGTERM, old_term)", "pass"),
 ("handler also on dry-run", M, "if a.system and a.apply:\n        # SIGTERM", "if True:\n        # SIGTERM"),
 ("no default timeout in Sys.call", A, 'kw.setdefault("timeout", CMD_TIMEOUT)', 'pass'),
 ("stop_timer: timeout not caught", A, 'except subprocess.TimeoutExpired:\n        problems.append("systemctl disable --now が時間切れ")', 'except ZeroDivisionError:\n        pass'),
 ("ask: timeout not caught", A, "except (OSError, subprocess.SubprocessError):\n            return \"unknown\"", "except OSError:\n            return \"unknown\""),
 ("job: timeout not caught", J, "    except (OSError, subprocess.SubprocessError):\n        return subprocess.CompletedProcess(argv, 1, \"\", \"\")", "    except OSError:\n        return subprocess.CompletedProcess(argv, 1, \"\", \"\")"),
 ("dispatch: timeout not caught", S, "except (OSError, subprocess.SubprocessError):\n                    p = subprocess.CompletedProcess([], 1", "except OSError:\n                    p = subprocess.CompletedProcess([], 1")]:
    s = open(f).read()
    if s.count(old) < 1: print("%-36s NOT FOUND" % name); continue
    open(f, "w").write(s.replace(old, new, 1)); print("%-36s %s" % (name, run()), flush=True); open(f, "w").write(s)
