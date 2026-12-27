. /mnt/lib.sh
iso >/tmp/iso.txt || { cat /tmp/iso.txt; exit 3; }; echo "== 隔離：$(grep -c ' ok ' /tmp/iso.txt) 項目とも通った"
cd /tmp; echo 'while :; do sleep 60; done' > rc; (exec -a claude bash rc) & CP=$!; cd /
sleep 0.3; ps -eo args | grep '^claude rc'
V=v0.8.1; hv(){ git -C $A show $1:tools/ops/hooks/session_start.py; }

T "1 控えが今の形（v0.6.3）：貼る→貼る→戻す→戻す→貼る"; cp $ST /tmp/set0; git -C $A cat-file -e c3299e931daabc0347a2d791b17e7c1fcd8de998 2>/dev/null && echo "  新しい版は手元に既に在る" || echo "  新しい版は手元に無い（取得が要る）"
show; paste; echo "  -- 設定の差"; diff /tmp/set0 $ST | sed 's/^/     /'; paste; back; back; paste
T "2 控えが無い"; rm $HK.before-team; paste; back; paste
T "3 古い控えと .v063 が両方在る"; cp $HK.before-team $HK.before-team.v063; paste; back; rm $HK.before-team.v063; echo "  （.v063 を除いた）"; paste
T "3b .v063 だけ在る"; mv $HK.before-team $HK.before-team.v063; paste; back; paste
T "4 控えが知らない中身"; echo junk > $HK.before-team; paste; back; paste
T "4b 控えが空"; : > $HK.before-team; paste; back
T "4c 控えがディレクトリ"; rm $HK.before-team; mkdir $HK.before-team; paste; back
T "4d 控えが切れたリンク"; rm $HK.before-team; ln -s /nonexist $HK.before-team; paste; back
T "5 hook の段の途中（控えだけ v0.8.0、本体はまだ v0.8.0）で落ちた形"; mv $HK.before-team $HK.before-team.v063; cp $HK $HK.before-team; paste; echo "  もう 1 度"; paste; back; paste
T "5b hook の段の書きかけ（.arh-new）が残る"; : > $HK.arh-new; paste; echo "  もう 1 度"; paste; back; paste
T "6 設定の段の途中（名を替えた後、書く前）で落ちた形"; paste >/dev/null; rm $ST; echo "  （設定を無くした。.before-1 は在る）"; show; back; paste
T "6b 設定の書きかけ（settings.json.arh-new）が残る"; : > $ST.arh-new; paste; back; paste
T "7 場所に settings.local.json（余り）が在る"; echo '{}' > @H@/team/.claude/settings.local.json; paste; back
T "7b 場所の設定が、始めから v0.8.0 の物と違う"; echo ' ' >> $ST; paste; back
T "8 承認の記録が無い"; touch /tmp/no-approval; paste; back
T "8b GitHub の読みが落ちている"; touch /tmp/api-down; paste
T "9 門の本体が通らない（一覧が壊れている）"; echo 'broken = [' > $L/leak-local.toml; paste; back
T "10 checkout の後、pin の前で落ちた形"; paste >/dev/null; echo a20a042bd9b9cd66d947731abcd7021def409bca > $L/pin; show; paste; back; paste
T "11 写しに手の変更"; echo x >> $A/README.md; paste; back
T "12 門の無いクローンが在る"; rm @H@/work/session-a/basilisk-cupy/.git/hooks/pre-push; paste
T "13 ここが研究のホストでない形（.arh-env が無い）"; rm @H@/work/.arh-env; paste; echo "  -- その場所で戻す文（v0.8.1 が入った所）"; touch @H@/work/.arh-env; paste >/dev/null; rm @H@/work/.arh-env; back
T "13b claude rc の処理が無い"; kill $CP; sleep 0.3; paste
(cd /tmp; exec -a claude bash rc) & sleep 0.3
T "14 戻す文：v0.8.0 の控えが壊れている（道具と hook は v0.8.1）"; paste >/dev/null; echo junk > $HK.before-team; back
T "15 戻す文：別の控え .before-2 が後から在る・余計な中身の .before-1"; paste >/dev/null; mv $ST.before-1 $ST.before-3; echo j > $ST.before-1; back
T "16 端末の形（bash -i に貼る）と HOME が空"; bash --norc --noprofile -i < /mnt/p1.sh 2>&1 | grep '^==' ; show; back >/dev/null; HOME= bash /mnt/p1.sh; show
T "17 mv が mv -i の別名の端末"; paste >/dev/null; (echo "alias mv='mv -i'"; cat /mnt/p2.sh; echo) > /tmp/i.sh; bash --norc --noprofile -i < /tmp/i.sh 2>&1 | grep -E '==|mv:'; show
T "18 混ざった間の門（team_gate）：道具 v0.8.1・hook と設定は v0.8.0、とその逆"
g(){ echo '{"cwd":"@H@/team/session-k","tool_name":"Bash","tool_input":{"command":"ls"},"model":"claude-opus-5-6"}' | python3 -I $A/tools/ops/hooks/team_gate.py @H@/team; echo "  門の出力の終了 $?（出力が無ければ許す）"; }
g; git -C $A checkout -q v0.8.1 2>/dev/null || git -C $A fetch -q origin c3299e931daabc0347a2d791b17e7c1fcd8de998 && git -C $A checkout -q c3299e931daabc0347a2d791b17e7c1fcd8de998; g; mv @H@/team/CLAUDE.md /tmp/c; echo "  （わざと CLAUDE.md を外す）"; g
echo; echo "== 偽の送り先に来た問い合わせの種類"; sort /tmp/srv.log | sed 's/objects\/.*/objects\/…/' | uniq -c
