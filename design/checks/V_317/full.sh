# 全部の試験と、直した行を 1 つずつ外した形
cp -r /mnt/tree2 /tmp/w; cd /tmp/w; export GIT_CONFIG_NOSYSTEM=1; git config --global --add safe.directory '*'; git log --oneline -1; git status --porcelain | wc -l
python3 -m unittest discover -s tests -v > /tmp/out 2>&1; echo "全部の試験 終了 $? $(grep '^Ran' /tmp/out) $(grep -E '^(OK|FAILED)' /tmp/out)"; grep -E '^(FAIL|ERROR)' /tmp/out; grep -oE "skipped ['\"].*" /tmp/out | sort | uniq -c | sort -rn
for i in 1 2 3 4 5; do python3 -m unittest -q tests.test_nudge_hook 2>&1 | tail -1; done | sort | uniq -c
F=tools/ops/hooks/nudge_check.py; cp $F /tmp/f
m(){ cp /tmp/f $F; sed -i "$1" $F; cmp -s /tmp/f $F && { echo "替わっていない：$2"; return; }; python3 -m py_compile $F || { echo "字の誤り：$2"; return; }; echo "$2 → $(python3 -m unittest -q tests.test_nudge_hook 2>&1 | tail -1)"; }
m 's/ or not has_card(who\[0\])//' "札を見ない"
m 's/shlex.quote(PLAN)/PLAN/' "道を引用しない"
m 's/ --brief --role/ --role/' "--brief を落とす"
m 's/--role {role}/--role k/' "役の字を固定にする"
m 's/^PLAN = .*/PLAN = os.path.join(HERE, "plan.py")/' "道の誤り"
m 's/^PLAN = .*/PLAN = "\/opt\/arh-tool\/tools\/ops\/plan.py"/' "道を固定にする"
m 's/python3 -I {shlex/python3 {shlex/' "-I を落とす"
m 's/role.upper() + ".md"/role + ".md"/' "札の名を小文字で見る"
