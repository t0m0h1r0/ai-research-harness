# 研究のホストの共有の道具の写しを、承認済みの版に上げる（ai-research-harness #1 の B 7499590483 の 4）

**人の操作は 1 回です。時刻の条件はありません（いつ行ってもよい）。** 研究は止めません。
1. **今の研究のホスト**の root の端末に、下の文を 1 回貼る。

終わったら、最後に出た行（`== 共有の道具を上げた：…` と、その後の確かめの行）を、そのまま B に伝えてください。困った時は、止まった行（`=== 止めた …`）をそのまま B に伝えてください。

## 道具の置き場の分け（B の決め）
| 場所 | 誰が書く | 誰が流す |
| --- | --- | --- |
| G の開発のクローン | G だけ | G だけ（開発と試験） |
| C・E の検証のクローン | C・E それぞれ | その本人だけ |
| **承認済みの道具の写し 1 つ**（`/opt/arh-tool`。マージ済みの版を名指した物） | この型の文でだけ替わる | 全ての役割（運用の道具：待ち・計測・漏えいの検査など） |
| 研究の成果の置き場（各役割のクローンと GitHub） | 各役割 | ― |
- 役割は、共有の写しを書き換えない。今は全ての役割が同じ OS の利用者なので、機械では止まらない（#20 の表に入れる）。

## 上げる版
- 今の写し：`6373b66`（2026-11-30 の版）。上げる版：main `d2c88bb`。
- 差：運用の道具 `tools/ops/` の 19 本が新たに入る（待ち `waits.py`・計測 `meter.py`・`ghview.py` など）。漏えいの検査 `arh/leakcheck.py` の差は 3 行（gzip の見出しの欄を UTF-8 でも検査）。
- 研究のホストの hook・systemd・定期の起動は、この写しを参照していない（読んで確かめた）ので、それらの動きは替わらない。役割の道具（F の投稿の包みなど）は、この写しの漏えいの検査を流すので、替えた後は新しい版を使う（差は上の 3 行）。

## 貼る文で起きる事
- **最初に、このホストが今の研究のホストかを確かめます**（v0.5 の貼る文 R と同じ条件）。どれか 1 つでも当たらなければ、何も変えずに止まります。
  - 予備の LXC の立ち上げの写しが無い。
  - ローカルの禁止の値の一覧と、環境の名が在る。
  - 試験用のホストの印・Proxmox の印が無い。
  - Remote Control の橋が動いている。
  - `/opt/arh-tool` が、基盤のリポジトリの git の場所である。
- **手の変更が在れば、何も替えずに止まります。**
- 今の版を画面に出してから、`/opt/arh-tool` を版 `d2c88bb14459cfea40bc677d269e532a1b13ab0c`（main `d2c88bb`：#220〜#222 のマージの後）に替えます。git が版を照らします。
- 替えないもの：hook の本体（`/opt/arh-hooks`）・ローカルの禁止の値の一覧（`/opt/arh-tool-local`）・端末の設定。
- 替えた後、読むだけの確かめを 2 つ流します。
  - 漏えいの検査：短い文 1 つで「当たり無し」を見る。
  - 待ちの記録：`waits.py check`。
- 役割が漏えいの検査を流している最中に替わると、その 1 回が読めずに失敗しえます。失敗の向きは「止まる」なので、その役割が流し直します。

## 今の研究のホストの root の端末に、次の文を 1 回貼る
```
W="$HOME/work"; A=/opt/arh-tool; S=d2c88bb14459cfea40bc677d269e532a1b13ab0c; if [ ! -e /var/tmp/arh-bootstrap.sh ] && [ ! -e /var/tmp/arh-role.py ] && [ -f /opt/arh-tool-local/leak-local.toml ] && [ -f "$W/.arh-env" ] && [ -e "$W/CLAUDE.md" ] && [ ! -e /etc/arh-test-host ] && [ ! -e /etc/pve ] && ps -eo args | grep -qE '^([^ ]*/)?(claude|[0-9][0-9.]*) (rc|remote-control)( |$)' && [ "$(git -C "$A" remote get-url origin 2>/dev/null)" = https://github.com/t0m0h1r0/ai-research-harness.git ]; then if [ -n "$(git -C "$A" status --porcelain 2>/dev/null)" ]; then echo "=== 止めた：$A に手の変更が在る（何も替えていない） ==="; else P=$(git -C "$A" rev-parse HEAD); echo "== 今の版：$P（戻す時は git -C $A checkout -q $P）"; if git -C "$A" fetch -q origin "$S" && git -C "$A" checkout -q "$S" && [ "$(git -C "$A" rev-parse HEAD)" = "$S" ]; then echo "== 共有の道具を上げた：$A → $S"; printf '%s\n' "確かめの短い文" | python3 -I "$A/arh/leakcheck.py" --local /opt/arh-tool-local/leak-local.toml text /dev/stdin | grep -q '"findings": \[\]' && echo "== 漏えいの検査：当たり無し（動く）" || echo "=== 漏えいの検査が動かない（上の行を B に） ==="; python3 -I "$A/tools/ops/waits.py" --work "$W" check >/dev/null && echo "== 待ちの記録：読めた" || echo "=== 待ちの記録が読めない（上の行を B に） ==="; else echo "=== 止めた：版 $S に替えられない（上の行を B に） ==="; fi; fi; else echo "=== 止めた：このホストは今の研究のホストでない（何も変えていない） ==="; fi
```

## してはならないこと
- この文を、予備の LXC や試験用のホストで貼らない（最初の確かめで止まりますが、貼らないでください）。
- トークンやパスワードを、会話・GitHub・メモに書かない。

## 次に替える時（2 行）
1. G が、上げる版（マージ済みの main の SHA）と前の版からの差の要約を #1 に出し、この文の型で `S` を替えた本文に、C の OK・E の OK・F の承認を、同じ SHA-256 でそろえる。
2. B がユーザーに渡し、ユーザーが 1 回貼る（役割は写しを替えない。戻す時は、画面に出た「今の版」の行の命令を、B の指示の後に）。
