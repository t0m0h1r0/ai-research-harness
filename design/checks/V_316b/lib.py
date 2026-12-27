"""PR #316 の hook を、偽の claude・gh の中で、本物の入口（python3 -I nudge_check.py）から流す道具。使うのは scen.py と ochi.py。"""
import concurrent.futures as cf, datetime as dt, glob, json, os, shutil, signal, subprocess, sys, tempfile, time
TREE = sys.argv[1] if len(sys.argv) > 1 else "/mnt/tree"
HOOK = TREE + "/tools/ops/hooks/nudge_check.py"
R = "ccd-two-phase"
BODY = "**依存**：無し\n**終わりの条件**：x\n**重さ**：軽\n**モデルと理由**：Sonnet\n**上限**：{}\n"
def it(n, role="k", assoc="OWNER", limit="半日", title="t", body=None, more=()):
    return dict(number=n, title=title, body=BODY.format(limit) if body is None else body, author_association=assoc,
                labels=[{"name": x} for x in ([f"owner:{role}"] if role else []) + list(more)])
def usage(used=.1, left=3 * 86400):
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": used, "resetsAt": time.time() + left}}}}) + "\n"
class P:
    def __init__(s, items, word="send", use=None, **env):
        s.d = tempfile.mkdtemp(prefix="v316-", dir="/tmp"); s.place = s.d + "/team"; s.log = s.d + "/log"; os.makedirs(s.log); os.makedirs(s.d + "/t")
        for r in "pktnv": os.makedirs(f"{s.place}/session-{r}")
        s.w(".arh-team", "x\n"); s.items(items); s.env = env
        if word is not None: s.w(".arh-nudge", word)
        open(s.log + "/usage", "w").write(usage() if use is None else use)
    def items(s, items, arh=()):
        json.dump(items, open(s.log + "/ccd.json", "w")); json.dump(list(arh), open(s.log + "/arh.json", "w"))
    def w(s, n, t): open(f"{s.place}/{n}", "w").write(t)
    def on(s, what, sh): open(f"{s.log}/on-{what}", "w").write(sh); os.chmod(f"{s.log}/on-{what}", 0o755)
    def start(s, role="k", cwd=None, raw=None, **d):
        env = {"PATH": "/mnt/bin:/usr/bin:/bin", "HOME": "/tmp/home", "LANG": "C.UTF-8", "ARH_TOOL": TREE, "FAKELOG": s.log, "TMPDIR": s.d + "/t", **s.env}
        p = subprocess.Popen([sys.executable, "-I", HOOK], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        p.stdin.write(raw if raw is not None else json.dumps({"cwd": cwd or f"{s.place}/session-{role}", "stop_hook_active": False, "background_tasks": [], "session_crons": [], **d})); p.stdin.close(); return p
    def end(s, p):
        o, e = p.stdout.read(), p.stderr.read(); return p.wait(), o.strip(), e.strip()
    def go(s, *a, **k):
        c, o, e = s.end(s.start(*a, **k)); return "止めた " + json.loads(o)["reason"] if o else f"通した" + (f" 終了{c} {e}" if c or e else "")
    def rec(s): return [json.loads(x) for x in open(s.place + "/nudge-record.jsonl")] if os.path.exists(s.place + "/nudge-record.jsonl") else []
    def past(s, *rows): s.w("nudge-record.jsonl", "".join(json.dumps(dict(at=a, role=r, item=f"{R}#{i}", mode="send")) + "\n" for a, r, i in rows))
    def n(s): return len(glob.glob(s.log + "/claude.*"))
def T(x): print("\n### " + x, flush=True)
def many(p, roles): ps = [p.start(r) for r in roles]; return [p.end(x) for x in ps]
def pids(): return {int(x) for x in os.listdir("/proc") if x.isdigit()}
KEEP = pids()
def sweep():
    """この名前空間で、始めの後に起きた処理（自分の子と子の子だけが在る）を番号で止める。"""
    for i in pids() - KEEP - {os.getpid()}:
        try: os.kill(i, signal.SIGKILL)
        except (ProcessLookupError, PermissionError): pass
