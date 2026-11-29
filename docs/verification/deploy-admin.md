# デプロイの管理者の段 `arh deploy-admin`（#37）

- 対象：`arh/admin.py`、`python3 -I <道具>/bin/arh deploy-admin --profile <profile> [--local …] [--dry-run] [--root DIR]`
- 設計：`docs/architecture.md` の 8.1 節（誰が書き、誰が読むか。設計 0.6）。`--prefix` の展開（layout の段。`arh deploy`）の後に行う。
- **root で動かす**（それ以外は拒む）。`--dry-run` は誰でも：確かめて、行う操作を出すだけで、何も変えない。

## 段（全て冪等。確かめてから変える）
| 段 | 内容 |
| --- | --- |
| os-users | 役割の利用者 `arh-<r>` と判定の利用者 `arh-orch`。**先に全員を確かめる**：既にある利用者が管理者の群（root・sudo・adm・wheel・admin・lxd・docker・systemd-journal・disk・shadow）にいれば、**何も作らずに止める**（既にある利用者を信じない。#23 の段 1）。無ければ `useradd -m -s /bin/bash -U`。役割の利用者の linger を有効にする（`/var/lib/systemd/linger/<利用者>` があれば何もしない） |
| ownership | **`<state>` とその上の全ての階層が root の所有で、群・ほかの利用者が書けないこと**を確かめる（書ければ止める：名前の付け替えで下の場所を置き換えられるため。PR #36 の E の Minor 1）。下の物が全てあり、リンクでなく、種類が合うことを確かめる（違えば何も変えずに止める）。その後、所有と権限を設計 0.6 の表にする：`<state>`・`locks/`・鍵のファイル・`<r>/`・`out/`・`record.json` は root、`dispatch/` は `arh-orch`、`<r>/jobs/` は `arh-<r>`（0755） |
| units | `/etc/systemd/system/arh-role@.service`（雛形の `@…@` を埋める。`User=arh-%i`、`--owner arh-%i`）と、役割ごとの drop-in `arh-role@<r>.service.d/10-arh.conf`（`WorkingDirectory=<deploy.root>/<workdir>`）。内容が同じなら置かない。**変えたときだけ** `systemctl daemon-reload` |

報告：段ごとに、行った（dry-run では行う）操作・設計どおりだった物の数・止めた理由。止めた段の後には進まない。終了の状態：0 = 済み（または計画どおり）、1 = 止めた。

## 試験（`tests/test_admin.py`。`arh deploy` で一時の場所に展開し、その場所を根にする。利用者の作成・命令は偽物、所有の付け替えは本物〔root の試験だけ〕）
dry-run は命令を動かさず、所有も unit も変えない。実行すると利用者・linger・所有・unit・drop-in ができ、`daemon-reload` は 1 回。**2 回目は何もしない**（命令も 0 回）。既にある利用者が管理者の群にいれば止め、**ほかの利用者も作らない**。`<state>` の上の階層をほかの利用者が書ければ止める。`out` がリンクなら止める。root でなければ実行を拒む（dry-run は通す）。

壊して確かめた（2026-11-29、G）：管理者の群の検査を外す、先に全員を確かめるのをやめる、上の階層の検査を外す、リンクの検査を外す、設計どおりの物を飛ばさない、変えないときも `daemon-reload` する、root の検査を外す、linger の確認を外す → どれも試験が失敗した。

## 限界・未実施
- **実機（root）での実行は未実施**：試験用の LXC（#23）で、命令を #23 に先に書いてから行う。確かめること：`useradd`・`loginctl enable-linger` が通る、`User=arh-%i` の展開、drop-in の `WorkingDirectory`、`daemon-reload` の後に `systemctl start arh-role@<r>` が動く。
- 判定の unit と timer（scheduling の段）、polkit で判定の利用者に役割の unit の起動を許す設定（V-11）は、まだ置かない。
- `arh deploy` の段の報告（os-users など）は、まだ `deploy-admin` を呼ばない（別の入口）。1 回の指示でのデプロイ（R-DEP-10）にまとめるのは次の段階。
- 作業の場所（`deploy.root` の下）の所有と、役割の `~/.claude` の配置は、まだ扱わない。
