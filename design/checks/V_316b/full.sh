# 全部の試験と、守りを 1 つずつ外した形（試験が落ちる筈）
cp -r /mnt/tree2 /tmp/w; cd /tmp/w; export GIT_CONFIG_NOSYSTEM=1; git log --oneline -1; git status --porcelain | wc -l
python3 -m unittest discover -s tests -v > /tmp/out 2>&1; echo "全部の試験 終了 $? $(grep '^Ran' /tmp/out) $(grep -E '^(OK|FAILED)' /tmp/out)"; grep -E '^(FAIL|ERROR)' /tmp/out; grep -oE "skipped ['\"].*" /tmp/out | sort | uniq -c | sort -rn
for i in 1 2 3 4 5 6 7 8; do python3 -m unittest -q tests.test_nudge_hook 2>&1 | tail -1; done | sort | uniq -c
for i in 1 2 3; do taskset -c 0 python3 -m unittest -q tests.test_nudge_hook 2>&1 | tail -1; done | sort | uniq -c | sed 's/$/ （コア 1 つ）/'
F=tools/ops/hooks/nudge_check.py; G=tools/ops/plan.py; T=tools/ops/team.py; cp $F /tmp/f; cp $G /tmp/g; cp $T /tmp/t0
m(){ cp /tmp/f $F; cp /tmp/g $G; cp /tmp/t0 $T; a=$(cat $1 | sha256sum); sed -i "$2" $1; [ "$a" = "$(cat $1 | sha256sum)" ] && echo "替わっていない：$3" && return; python3 -m py_compile $1 || { echo "字の誤り：$3"; return; }; r=$(python3 -m unittest -q tests.test_nudge_hook tests.test_ops_plan tests.test_ops_team 2>&1 | tail -1); echo "$3 → $r"; }
echo "替えない形 → $(python3 -m unittest -q tests.test_nudge_hook tests.test_ops_plan tests.test_ops_team 2>&1 | tail -1)"
m $F 's/ or d.get("stop_hook_active") is True//' "同じ回の 2 度目を通さない"
m $F 's/t.get("status") in ("running", "pending")/False/' "背後の処理を見ない"
m $F 's/in ("running", "pending")/in ("running",)/' "M1：pending を見ない"
m $F 's/    if d.get("session_crons"):/    if False:/' "M1：起こしの予約を見ない"
m $F 's/    if os.environ.get(MARK):/    if False:/' "印を見ない"
m $F 's/                fcntl.flock(fd, .*/                pass/' "鍵を取らない"
m $F 's/        item = None if past is None else choose(past, word, role, own, now)/        item = choose([], word, role, own, now)/' "M2：鍵の中で数え直さない"
m $F 's/        past = history(path) if held else None/        past = history(path)/' "M2：鍵が取れなくても進む"
m $F 's/^            store(place, {"at": now}) .*//' "先に不明を置かない"
m $F 's/len(today) >= PER_DAY/False/' "1 日 3 回を外す"
m $F 's/now - mine\[-1\]\["at"\] < GAP_MIN \* 60/False/' "60 分を外す"
m $F 's/ and not compute\]/]/' "計算の要る票を外さない"
m $F 's/o == role and/True and/' "ほかの役の票も拾う"
m $F 's/ID.fullmatch(str(r\["id"\]))/True/' "番号の形を見ない"
m $F 's/os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW/os.O_RDWR | os.O_APPEND | os.O_CREAT/' "記録のリンクをたどる"
m $F 's/^                    continue$/                    return None/' "M7：壊れた 1 行で黙る"
m $F 's/^            data = b"\\n" + data/            pass/' "M7：切れた行の後に改行しない"
m $F 's/        return os.write(fd, data) == len(data)/        os.write(fd, data); return True/' "M7：短い書き込みを見ない"
m $F 's/                if 0 <= row\["at"\] < 1e11: .*/                if True:/' "M7：日付にできない数を通す"
m $G 's/ and t\["id"\] in trusted and not any/ and not any/' "書き手を見ない"
m $G 's/ and not any(n == "needs-user" or n.startswith("needs:") for n in t\["labels"\])//' "確かめ待ちを外さない"
m $T 's/^                          "Stop": .*//' "M5：Stop の登録を消す"
m $T 's/shlex.quote(nudge)}", "timeout": 25/shlex.quote(nudge)}", "timeout": 5/' "M5：上限を 5 秒にする"
m $T 's/"nudge_check.py")  /"nudge_chek.py")  /' "M5：無いファイルを指す"
