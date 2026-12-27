"""32cd6271 の直し（待ちの回・鍵の中の数え・壊れた行）と、鍵を持ったまま落ちた時を見る。hook は本物の入口から流す。
「継ぎ」の節だけは、決まった行で止めるために、hook の中の関数 1 つを替えてから main を呼ぶ。"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from lib import *
import fcntl, random, resource
now = time.time(); REC, RL, UL = "nudge-record.jsonl", "nudge-record.lock", "nudge-usage.lock"
day = lambda a: dt.datetime.fromtimestamp(a, dt.timezone(dt.timedelta(hours=9))).date()
ten = [it(i * 10, r) for i, r in enumerate("pktnv", 1)]
def rows(p):
    out = []
    for x in open(p.place + "/" + REC, errors="replace") if os.path.exists(p.place + "/" + REC) else []:
        try: out.append(json.loads(x))
        except ValueError: pass
    return [d for d in out if isinstance(d, dict)]
def shift(p, s):                 # 記録と持ち回りを s 秒だけ昔にする
    r = rows(p); p.w(REC, "".join(json.dumps({**d, "at": d["at"] - s}) + "\n" for d in r)); f = p.place + "/nudge-usage.json"
    if os.path.exists(f): c = json.load(open(f)); c["at"] -= s; json.dump(c, open(f, "w"))
def tm(f): t = time.time(); g = f(); return g, time.time() - t
def short(g): return g[:3] + ("" if g[:3] in ("止めた", "通した") and len(g) < 90 and "終了" not in g else g[3:])
def free(p, name):               # 鍵が空いているか
    fd = os.open(p.place + "/" + name, os.O_WRONLY | os.O_CREAT, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); return True
    except BlockingIOError: return False
    finally: os.close(fd)
def full(p, items, roles): p.items(items); ps = [(r, p.start(r)) for r in roles]; return [(r, *p.end(x)) for r, x in ps]
only = set(sys.argv[2:]); on = lambda k: not only or k in only

if on("N1"):
    T("N1 待っている回（返さない筈。gh も読まない筈）")
    B = lambda s: dict(background_tasks=[dict(id="a", type="local_bash", status=s, description="x")])
    for name, d in {"running": B("running"), "pending": B("pending"), "終わった物と pending": dict(background_tasks=B("completed")["background_tasks"] + B("pending")["background_tasks"]),
                    "起こしの予約 1 回": dict(session_crons=[dict(id="c", schedule="7 * * * *", recurring=False, prompt="x")]), "起こしの予約 定期": dict(session_crons=[dict(id="c", schedule="7 * * * *", recurring=True, prompt="x")]),
                    "（返す筈）completed": B("completed"), "（返す筈）両方が空": {}, "（返す筈）両方が null": dict(background_tasks=None, session_crons=None), "形が違う（数）": dict(background_tasks=3), "形が違う（字）": dict(session_crons="x")}.items():
        p = P([it(1)]); g = p.go(**d); print(name, "→", short(g), "gh", os.path.exists(p.log + "/gh.log"), "claude", p.n(), "記録", len(rows(p)))

if on("N2"):
    T("N2 同じ役の同時")
    bad = 0; worst = 0; got = []
    for k in range(25):
        p = P([it(9 + i) for i in range(1, 5)]); p.past((now - 86400 * 2, "k", 20)); t = time.time(); g = many(p, "kkkk"); worst = max(worst, time.time() - t)
        got.append((sum(bool(o) for _, o, _ in g), len(rows(p)) - 1, p.n())); bad += any(e or c for c, _, e in g)
    print("同じ役 4 つ × 25 組：（返した数・記録・claude）の種類", sorted({x: got.count(x) for x in got}.items()), "異常", bad, f"最も長い組 {worst:.1f} 秒")
    b0 = [(now - 60 * m, "k", 20 + j) for j, m in enumerate((185, 65))]; b = sum(1 for a, _, _ in b0 if day(a) == day(now)); got = []
    for k in range(15):
        p = P([it(9 + i) for i in range(1, 5)]); p.past(*b0); many(p, "kkkk"); got.append(sum(1 for d in rows(p) if day(d["at"]) == day(now)))
    print(f"今日は前に {b} 回の後、同じ役 4 つ × 15 組：今日の合計", sorted(set(got)), "（線は 3）")
    p = P(ten); most = []
    for k in range(6):
        full(p, [it(i * 10 + k, r) for i, r in enumerate("pktnv", 1)], "pktnv" * 3); shift(p, 3601)
    r = rows(p); print("1 つの場所で、5 役 × 3 の同時を 6 回（間に 3601 秒）：役と日ごとの最大", max(sum(1 for d in r if d["role"] == x and day(d["at"]) == q) for x in "pktnv" for q in {day(d["at"]) for d in r}), "総数", len(r), "同じ日の同じ票の重なり", len(r) - len({(day(d["at"]), d["role"], d["item"]) for d in r}))
    for n in (1, 4, 8):
        got = []; worst = 0
        for k in range(6 if n < 8 else 3):
            p = P(ten); t = time.time(); g = full(p, ten, "pktnv" * n); worst = max(worst, time.time() - t)
            got.append(({r: sum(1 for a, _, o, _ in g if a == r and o) for r in "pktnv"} == dict.fromkeys("pktnv", 1), len(rows(p)), p.n(), sum(1 for _, c, _, e in g if c or e)))
        print(f"5 役 × {n} の同時：（5 役とも 1 回だけ・記録・claude・異常）", sorted(set(got)), f"最も長い組 {worst:.1f} 秒")
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))}); got = []; worst = 0
    for k in range(4):
        p = P(ten); t = time.time(); g = full(p, ten, "pktnv" * 2); worst = max(worst, time.time() - t); got.append((sum(1 for _, _, o, _ in g if o), len(rows(p)), p.n()))
    print("コア 1 つに絞った 5 役 × 2：（返した数・記録・claude）", sorted(set(got)), f"最も長い組 {worst:.1f} 秒"); os.sched_setaffinity(0, range(os.cpu_count()))

if on("N3"):
    T("N3 一番長い待ち（設定の上限は 25 秒）")
    for name, tail in (("記録の鍵が 1.6 秒で空く", 1.6), ("記録の鍵が空かない", 60)):
        p = P([it(1)]); p.on("gh", "sleep 3.7"); fd = [os.open(p.place + "/" + x, os.O_WRONLY | os.O_CREAT, 0o600) for x in (UL, RL)]
        for f in fd: fcntl.flock(f, fcntl.LOCK_EX)
        t = time.time(); x = p.start(); time.sleep(7.6 + 12.6 - (time.time() - t))
        u = json.loads(usage())["rate_limit_info"]["unifiedWindows"]["seven_day"]; p.w("nudge-usage.json", json.dumps(dict(at=time.time(), seven_day=dict(used=10, resets_at=u["resetsAt"])))); os.close(fd[0])
        t1 = time.time()
        while x.poll() is None and time.time() - t1 < tail: time.sleep(.02)
        os.close(fd[1]); c, o, e = p.end(x); print("gh 7.4 秒・利用枠の鍵 20.2 秒まで・" + name, "→", "止めた" if o else "通した", f"{time.time() - t:.1f} 秒 終了 {c} {e}", "記録", len(rows(p)))

if on("N4"):
    T("N4 記録の鍵を持ったまま止まる・落ちる（本物の hook。gh の間に記録を名前つきパイプに替え、鍵の中の読みで止める）")
    def hold(role="k"):
        """記録の鍵を持ったまま止まった hook を作る。止まった後はパイプの名を消すので、ほかの回は普通の記録を見る。"""
        p = P(ten); p.on("gh", "sleep .5"); x = p.start(role); time.sleep(.5); os.mkfifo(p.place + "/" + REC)
        end = time.time() + 10
        while time.time() < end:
            time.sleep(.05)
            if os.path.exists(p.place + "/" + RL) and not free(p, RL): break
        time.sleep(.3); os.remove(p.place + "/" + REC); os.remove(p.log + "/on-gh"); assert x.poll() is None and not free(p, RL), "鍵を持って止まっていない"; return p, x
    for name, s in (("SIGKILL", signal.SIGKILL), ("SIGTERM", signal.SIGTERM), ("SIGINT", signal.SIGINT), ("SIGHUP", signal.SIGHUP)):
        p, x = hold(); a, ta = tm(lambda: p.go("t")); b, tb = tm(lambda: p.go("k")); x.send_signal(s); c = x.wait(5); f = free(p, RL); g, tg = tm(lambda: p.go("k")); h, th = tm(lambda: p.go("t"))
        print(f"{name}：持たれている間 ほかの役 {short(a)} {ta:.1f} 秒・同じ役 {short(b)} {tb:.1f} 秒 ／落とした後 終了 {c}・鍵は空き {f}・次の同じ役 {short(g)} {tg:.1f} 秒・次のほかの役 {short(h)} {th:.1f} 秒 記録 {len(rows(p))}")
    p, x = hold(); x.send_signal(signal.SIGSTOP); a, ta = tm(lambda: many(p, "pktnv")); x.send_signal(signal.SIGKILL); x.wait(5); g, tg = tm(lambda: many(p, "pktnv")); print(f"SIGSTOP で凍った持ち主：5 役の同時 返した {sum(bool(o) for _, o, _ in a)} {ta:.1f} 秒 ／その後に落とすと 返した {sum(bool(o) for _, o, _ in g)} {tg:.1f} 秒")
    p = P([it(1)]); p.on("gh", "sleep .5"); env = {"PATH": "/mnt/bin:/usr/bin:/bin", "HOME": "/tmp/home", "LANG": "C.UTF-8", "ARH_TOOL": TREE, "FAKELOG": p.log, "TMPDIR": p.d + "/t"}
    x = subprocess.Popen(["timeout", "-k", "1", "5", sys.executable, "-I", HOOK], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env); x.stdin.write(json.dumps({"cwd": p.place + "/session-k"})); x.stdin.close(); time.sleep(.5); os.mkfifo(p.place + "/" + REC); time.sleep(2); h = not free(p, RL); os.remove(p.place + "/" + REC); o = x.stdout.read(); c = x.wait(); g, tg = tm(p.go); print("時間切れ（timeout 5 秒）で止められる：鍵を持っていた", h, "終了", c, "出力", repr(o), f"→ 次 {short(g)} {tg:.1f} 秒 記録 {len(rows(p))}")

if on("N5"):
    T("N5 鍵の中の決まった行で落とす（継ぎ：関数 1 つを替えて SIGKILL）")
    pre = "import sys,os;sys.path[:0]=[sys.argv[1]+'/tools/ops/hooks'];import nudge_check as N\nK=lambda *a,**k: os.kill(os.getpid(),9)\n"
    cases = {"記録を足す直前": "N.append=K", "記録の行の途中（20 字まで書いた所）": "w=os.write\ndef W(fd,b):\n  if b[:5]!=b'{\"at\"': return w(fd,b)\n  w(fd,b[:20]);K()\nN.os.write=W", "記録を足した後、返す直前": "import builtins;builtins.print=K",
             "「不明」を書く前（利用枠の鍵）": "N.store=K", "「不明」の一時のファイルの途中": "N.json.dump=K", "問いの答えを書く直前": "s=N.store\nn=[0]\ndef S(*a):\n  n[0]+=1\n  s(*a) if n[0]==1 else K()\nN.store=S"}
    for name, code in cases.items():
        p = P([it(1), it(2)]); env = {"PATH": "/mnt/bin:/usr/bin:/bin", "HOME": "/tmp/home", "LANG": "C.UTF-8", "ARH_TOOL": TREE, "FAKELOG": p.log, "TMPDIR": p.d + "/t"}
        c = subprocess.run([sys.executable, "-c", pre + code + "\nN.main()", TREE], input=json.dumps({"cwd": p.place + "/session-k"}), text=True, capture_output=True, env=env)
        fr = free(p, RL), free(p, UL); r0 = len(rows(p)); a, ta = tm(p.go); shift(p, 1801); b, tb = tm(p.go); shift(p, 1801); d, td = tm(p.go); shift(p, 86400); e, te = tm(p.go)
        print(f"{name}：終了 {c.returncode} 出力 {c.stdout!r} 鍵は空き {fr} 記録 {r0} → すぐ {short(a)} {ta:.1f} 秒・30 分後 {short(b)} {tb:.1f} 秒・60 分後 {short(d)}・次の日 {short(e)} ／場所の残り {[x[:18] for x in sorted(os.listdir(p.place)) if x.startswith('nudge-usage.json') and x != 'nudge-usage.json']}")

if on("N6"):
    T("N6 でたらめな時に落とす")
    random.seed(316); silent = slow = over = hang = 0; worst = 0; rec = []; killed = 0
    for k in range(60):
        p = P(ten); p.on("claude", "sleep .2"); ps = [p.start(r) for r in "kkkktv"]; ts = sorted((random.uniform(0, 1.0), i) for i in range(6)); t0 = time.time()
        for at, i in ts:
            time.sleep(max(0, at - (time.time() - t0)))
            if ps[i].poll() is None: ps[i].send_signal(random.choice((signal.SIGKILL, signal.SIGTERM))); killed += 1
        out = [p.end(x) for x in ps]; rec.append(sum(1 for d in rows(p) if d["role"] == "k")); over += rec[-1] > 1 or sum(bool(o) for _, o, _ in out[:4]) > 1
        sweep(); hang += not (free(p, RL) and free(p, UL)); os.remove(p.log + "/on-claude"); a, t = tm(p.go); worst = max(worst, t); shift(p, 86400); b, t = tm(p.go); worst = max(worst, t); silent += b[:3] != "止めた"
    print(f"60 組（hook 6 つずつ、落とした数 {killed}）：k が 2 回以上 {over}・鍵が残った {hang}・次の日も黙る {silent}・落とした後の 1 回の最長 {worst:.1f} 秒 k の記録の数の種類 {sorted(set(rec))}")

if on("N7"):
    T("N7 記録の壊れた行")
    good = lambda a=now - 90000, i=9, **k: json.dumps({**dict(at=a, role="k", item=f"{R}#{i}", mode="send"), **k})
    near = good(now - 600)
    for name, t in {"壊れた行だけ": "{x\n", "空の行": "\n\n", "NaN": good().replace(str(now - 90000), "NaN") + "\n", "Infinity": good().replace(str(now - 90000), "Infinity") + "\n", "1e400": good().replace(str(now - 90000), "1e400") + "\n", "欄が無い": '{"at":1}\n', "字でない": "\x00\n", "深い入れ子": "[" * 200000 + "\n",
                    "桁の多い数": '{"at":' + "9" * 5000 + "}\n", "負の時刻": good(-5) + "\n", "ミリ秒の時刻": good(now * 1000) + "\n", "BOM つき": "﻿" + near + "\n", "壊れた行の前に 10 分前の行": near + "\n{x\n", "壊れた行の後に 10 分前の行": "{x\n" + near + "\n", "10 分前の行、末の改行なし": near, "CRLF の 10 分前の行": near + "\r\n",
                    "先の時刻の 1 行（1 時間先）": good(now + 3600) + "\n", "先の時刻の 1 行（9e9）": good(9e9) + "\n", "今日 3 回（最後が 70 分前）": "".join(good(now - 60 * m, 20 + m) + "\n" for m in (210, 140, 70)), "今日 3 回のうち 1 行が壊れた": good(now - 12600, 21) + "\n{x\n" + good(now - 4200, 23) + "\n"}.items():
        p = P([it(1)]); p.w(REC, t); g, s = tm(p.go); print(name, "→", short(g), f"{s:.1f} 秒")
    p = P([it(1)]); open(p.place + "/" + REC, "wb").write(b"\xff\xfe\n\x80{\n" + near.encode() + b"\n"); print("UTF-8 でない行と 10 分前の行 →", short(p.go()))
    p = P([it(1), it(2)]); p.w(REC, good() + "\n{cut"); a = short(p.go()); b = short(p.go()); n = open(p.place + "/" + REC).read(); print("途中で切れた末の後：1 回目", a, "すぐ次", b, "行", n.count("\n"), "切れた行は", repr(n.split("\n")[1]))
    p = P([it(1)]); p.w(REC, (good() + "\n") * 100000); g, s = tm(p.go); print("10 万行の記録（ふつうの 10 年分より多い） →", short(g), f"{s:.1f} 秒")
    p = P([it(1)]); base = (good() + "\n") * 40; p.w(REC, base); size = len(base)
    env = {"PATH": "/mnt/bin:/usr/bin:/bin", "HOME": "/tmp/home", "LANG": "C.UTF-8", "ARH_TOOL": TREE, "FAKELOG": p.log, "TMPDIR": p.d + "/t"}
    for lim in (size + 10, size + 10):
        x = subprocess.run([sys.executable, "-I", HOOK], input=json.dumps({"cwd": p.place + "/session-k"}), text=True, capture_output=True, env=env, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (lim, lim)))
        print("書き切れない（大きさの上限で本物の短い書き込み） → 終了", x.returncode, "出力", repr(x.stdout), "足された字", os.path.getsize(p.place + "/" + REC) - size)
    print("  その次（上限なし） →", short(p.go()), "読める k の行", len(rows(p)) - 40)

if on("N8"):
    T("N8 記録の鍵の形")
    for name, f in {"リンク": lambda q: os.symlink("x", q), "読むだけ": lambda q: (open(q, "w").close(), os.chmod(q, 0o400)), "ディレクトリ": os.mkdir, "中身の在るファイル": lambda q: open(q, "w").write("old\n")}.items():
        p = P([it(1)]); f(p.place + "/" + RL); g, s = tm(p.go); print(name, "→", short(g), f"{s:.1f} 秒 記録", len(rows(p)))
    p = P([it(1)], "record"); print("record の形：", short(p.go()), "記録", [d["mode"] for d in rows(p)], "claude", p.n(), "／場所の中", sorted(x for x in os.listdir(p.place) if "session" not in x), "権限", oct(os.stat(p.place + "/" + RL).st_mode & 0o777))
    p = P([it(1)]); os.umask(0o077); print("umask 077 →", short(p.go())); os.umask(0o022)
