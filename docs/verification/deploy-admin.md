# デプロイの管理者の段 `arh deploy-admin`（#37）

- 対象：`arh/admin.py`、`python3 -I <道具>/bin/arh deploy-admin --profile <profile> [--local …] [--dry-run] [--root DIR]`
- 設計：`docs/architecture.md` の 8.1 節（誰が書き、誰が読むか。設計 0.6）。`--prefix` の展開（layout の段。`arh deploy`）の後に行う。
- **root で動かす**（それ以外は拒む）。`--dry-run` は誰でも：確かめて、行う操作を出すだけで、何も変えない。
- **`--root`（代わりの根）は `--dry-run` と一緒だけ**：パスだけを置き換え、命令（`useradd` など）は本物の計算機に対して動くため（E の判定 PR #40）。試験は命令と利用者を偽物に差し替えた `Sys(fake=True)` だけで動かす。**試験の既定は偽物**（網を確かめる試験も、破壊的な命令を引数にしない：網が差し替わっていることを関数の同一で確かめ、呼ぶ確認は `true`）：`tests/test_admin.py` は試験の全体で `subprocess.run` を「呼ばれたら失敗」に差し替える（`Sys` の命令は呼ぶときに引くので、偽物を渡し忘れた試験も、守りが壊れた場合も、本物の命令に届かない。root の権限で動く道具の試験の条件：F、PR #40）。

## 段（全て冪等。確かめてから変える）
| 段 | 内容 |
| --- | --- |
| os-users | 役割の利用者 `arh-<r>` と判定の利用者 `arh-orch`。**先に全員を確かめる**：既にある利用者の **uid が 0**（別名）、または管理者の群（root・sudo・adm・wheel・admin・lxd・docker・systemd-journal・disk・shadow）にいれば、**何も作らずに止める**（既にある利用者を信じない。#23 の段 1）。無ければ `useradd -m -s /bin/bash -U`。役割の利用者の linger を有効にする（`/var/lib/systemd/linger/<利用者>` があれば何もしない） |
| ownership | **`<state>` とその上の全ての階層が root の所有で、群・ほかの利用者が書けないこと**を確かめる（書ければ止める：名前の付け替えで下の場所を置き換えられるため。PR #36 の E の Minor 1）。下の物が全てあり、リンクでなく、種類が合うことを確かめる（違えば何も変えずに止める）。その後、所有と権限を設計 0.6 の表にする：`<state>`・`locks/`・鍵のファイル・`<r>/`・`out/`・`record.json` は root、`dispatch/` は `arh-orch`、`<r>/jobs/` は `arh-<r>`（0755）、**`<deploy.root>` は root の 0755、役割の作業の場所 `<deploy.root>/<workdir>` は `arh-<r>` の 0700**（展開は root の所有で置くので、付け替えないと役割の unit が作業の場所に入れない。C の判定 PR #44 の軽微 2。`<deploy.root>` の上の階層も root の所有で書けないことを確かめる） |
| trust | **root が動かす・読む物を確かめる**：道具の木の全体・解釈系（`--python`）・`<config>` の全体と、それぞれの上の階層が root の所有で、群・ほかの利用者が書けないこと。**道具と設定の木の中のリンク、リンクを経る道具の場所は、たどらずに拒む**（リンクを経ると書ける場所の物を root が動かす。C・E の判定 PR #40）。**解釈系は `deploy-admin` の入口で 1 回だけ実体の絶対パスに解き、その値を trust・役割の unit・判定の unit の全ての段に使う**（確かめた後の張り替えで、確かめていない物が unit に入らない。C・E の判定 PR #43）。**解釈系の標準ライブラリと `site-packages`（`dist-packages`）の場所と、その中の `.pth` も、root の所有で書けないこと**を確かめる（解釈系は実行しない。E の判定 PR #43 の Minor 1）。**標準ライブラリは木の全体**（`site-packages`・`dist-packages` の下を除く。リンクはリンク先とその場所を確かめる：Debian の `sitecustomize.py` → `/etc/…`）。**版の番号を割り出せない解釈系（実体の名前が `python3.N` でない）は使わない**（E の判定 PR #44 の Minor 2）。**標準ライブラリの場所の上の階層**（`<prefix>/lib` が書ければ木ごと差し替えられる）と、`sys.path` で標準ライブラリより前の **`<prefix>/lib/pythonXY.zip`** も確かめる。標準ライブラリの中の**ディレクトリへのリンクは拒む**（中を確かめられない。系の python には無い）（E の判定 PR #46 の Minor）。系の python の版が上がると unit の実体のパスが変わるので、**更新の後に `deploy-admin` を流し直す**。unit にはその実体を書く（途中のリンク・ディレクトリのリンクを張り替えられても、unit が指すのは確かめた実体。C・E の判定 PR #40 の軽微・Minor）。実体とその上の全ての階層（リンクでないこと）を確かめる。**仮想環境の python は使わない**（実体にすると環境が変わり、`site-packages` の `.pth` も root の実行に入るため）。違えば unit を置かずに止める（書ければ役割・判定の利用者から root への経路。C・E の判定 PR #40） |
| units | `/etc/systemd/system/arh-role@.service`（雛形の `@…@` を埋める。`User=arh-%i`、`--owner arh-%i`）と、役割ごとの drop-in `arh-role@<r>.service.d/10-arh.conf`（`WorkingDirectory=<deploy.root>/<workdir>`）。内容と権限（0644）が同じなら置かない（権限は umask に依らず固定）。`systemctl daemon-reload` は**毎回**呼ぶ（前の実行の reload の失敗の後に、同じ内容のまま成功を報告しないため。C の軽微） |
| scheduling | 判定の unit `arh-dispatch.service`（`User=arh-orch`、`Type=oneshot`、`arh dispatch --launcher systemd`）と timer `arh-dispatch.timer`（`OnUnitInactiveSec=<dispatch.interval>`）、**polkit の規則 `/etc/polkit-1/rules.d/50-arh.rules`：判定の利用者に `arh-role@<役割>.service` の start だけを許す**（V-11）。**timer は置くだけで、`--enable-timer` の明示のときだけ有効にする**（有効にすると自動の起動が始まる）。止めるのは `--disable-timer`。**今の状態（`systemctl is-enabled`）を毎回報告する**（前に有効にした timer は、明示が無ければそのまま。読むだけの命令なので dry-run でも動かす。**代わりの根では本物の計算機に聞かず「unknown（代わりの根）」**。E の判定 PR #41 の Minor）。稼働の権利（M4）が未実装の間、判定は `--no-lease` が無ければ拒む：単一のホストの試験だけ `--no-lease` を明示する。役割の unit・判定の unit のどれかを**変えたときだけ、`systemctl daemon-reload` を 1 回** |

報告：段ごとに、行った（dry-run では行う）操作・設計どおりだった物の数・止めた理由。止めた段の後には進まない。終了の状態：0 = 済み（または計画どおり）、1 = 止めた。

## 試験（`tests/test_admin.py`。`arh deploy` で一時の場所に展開し、その場所を根にする。利用者の作成・命令は偽物、所有の付け替えは本物〔root の試験だけ〕）
dry-run は命令を動かさず（読むだけの `systemctl is-enabled` を除く）、所有も unit も変えない。判定の unit・timer・polkit の規則ができ、timer は明示が無ければ有効にしない・`--no-lease` を渡さない、明示すれば有効にして渡す。**出荷の形（命令を渡さない）で CLI から全ての段を dry-run で通す**（命令を 1 つも動かさない）。命令を渡さない適用は呼ぶときに命令を引く。**polkit の規則の全文を固定**（この環境に JavaScript の実行系が無いので、評価の代わり）。polkit の規則の正規表現は役割の unit だけに当たる（判定の unit・ほかの unit・名前の後ろの付け足しに当たらない）。実行すると利用者・linger・所有・unit・drop-in ができ、`daemon-reload` は 1 回。**2 回目は `daemon-reload` だけ**。**ローカルの上書きの指定が無い展開でも、unit の `ExecStartPre` の引数をそのまま流して記録が「実行中」になる**（`local.toml` は空で 0644）。代わりの根で偽物でない命令なら、命令を 1 つも動かさずに拒む（CLI も。守りの試験の命令は「呼ばれたら記録するだけ」の偽物で、守りが壊れても本物の計算機を変えない）。道具の木・設定の場所が書ければ止め、unit を置かない。uid 0 の別名を拒む。umask 077 でも unit のファイルは 0644・親は 0755、権限だけ違えば直す。既にある利用者が管理者の群にいれば止め、**ほかの利用者も作らない**。`<state>` の上の階層をほかの利用者が書ければ止める。`out` がリンクなら止める。root でなければ実行を拒む（dry-run は通す）。

壊して確かめた（2026-11-29、G）：timer を常に有効にする、`--no-lease` を常に渡す、polkit の規則の start の限定・正規表現を緩める、`daemon-reload` を段ごとに呼ぶ、管理者の群の検査を外す、先に全員を確かめるのをやめる、上の階層の検査を外す、リンクの検査を外す、設計どおりの物を飛ばさない、変えないときも `daemon-reload` する、root の検査を外す、linger の確認を外す → どれも試験が失敗した。

## 限界・未実施
- **実機（root）での実行は未実施**：試験用の LXC（#23）で、命令を #23 に先に書いてから行う。確かめること：`useradd`・`loginctl enable-linger` が通る、`User=arh-%i` の展開、drop-in の `WorkingDirectory`、`daemon-reload` の後に `systemctl start arh-role@<r>` が動く。
- 判定の unit・timer・polkit の規則の**実機の確認は未実施**（V-11：polkit が判定の利用者の `systemctl start arh-role@<r>` を許し、ほかを拒むこと）。判定の利用者の GitHub の認証（キューの読み取り）は、まだ扱わない（読めないリポジトリは不明で、起こさない）。
- `arh deploy` の段の報告（os-users など）は、まだ `deploy-admin` を呼ばない（別の入口）。1 回の指示でのデプロイ（R-DEP-10）にまとめるのは次の段階。
- 作業の場所（`deploy.root` の下）の所有と、役割の `~/.claude` の配置は、まだ扱わない。
