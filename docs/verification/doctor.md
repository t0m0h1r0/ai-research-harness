# 前提の検査 `arh doctor`（#13）

- 対象：`arh/doctor.py`、`python3 -I <道具>/bin/arh doctor [--profile <profile>] [--local <local>] [--json] [--offline]`
  （**起動の入口は `bin/arh`**：`-I` でカレントのディレクトリ・`PYTHONPATH` を読まず、`bin` の親の道具の根だけを読み込みの経路に足す。作業の場所の同名のパッケージや偽の標準ライブラリに差し替えられない。試験 `tests/test_launcher.py`。道具のリポジトリの中で手で試すときは `python3 -m arh doctor …` でもよい）
- 要求：R-DEP-1 (1)(3)、R-DEP-5、R-DEP-8、R-OPS-2、R-SEC-5・7
- **読み取りだけ**：ファイルを書かない。プロセスに信号を送らない（`/proc/*/cmdline` を読むだけ）。GitHub には読み取りの API だけ（`--offline` で無し）。
- 終了の状態：FAIL か UNKNOWN が 1 つでもあれば 1、無ければ 0（WARN は 0）。デプロイの検証（R-DEP-6）では、1 なら自律の研究を開始しない。**0 でも開始の条件は満たさない**（未固定の依存・動いている既存の環境・クラウドの定期の起動は WARN のまま）。開始には、R-DEP-9 の動作の確認の全ての PASS と、旧の起動の停止の確認（R-REC-7）が要る。

## 検査
| 名前 | PASS | WARN | FAIL | UNKNOWN |
| --- | --- | --- | --- | --- |
| `python` | 3.11 以上 | — | それ未満 | — |
| `os` | `/etc/os-release` と仮想化（`systemd-detect-virt`）を読めた | — | — | 読めない |
| `systemd` | PID 1 が systemd | — | ほかの init | 読めない |
| `polkit` | polkit の本体（`/usr/bin/pkaction`）と D-Bus（`dbus-daemon`・`dbus-broker`）がある | 無いが apt がある（デプロイの管理者の段が入れる） | 無く、apt も無い（先に入れる。判定の利用者が役割の unit を始めるのに要る） | — |
| `command:<git・gh・systemctl・flock>` | 実行に成功（版は成功したときだけ読む） | — | 無い・終了の状態が 0 でない | 実行できない・時間切れ |
| `config` | 設定が正しい（#6） | — | 誤り | 指定なし |
| `pin:<項目>` | — | 版が未固定 | — | — |
| `claude:version` | 設定の版と一致 | 設定が未固定 | 無い・実行の失敗・版が違う（`claude install <版>` を示す） | 実行できない・版を読めない |
| `claude:auth` | 認証済み（方式・期限だけ） | — | 未認証（U-1） | 出力を読めない |
| `github:auth` | 認証済み（範囲の名前だけ） | 研究に要らない広い範囲（`admin:org`・`delete_repo`・`workflow` など） | 未認証（U-2） | 実行できない |
| `github:repo:<key>` | 読み書きできる | 読めるが書けない | 読めない | — |
| `gpu` | 設定の枚数以上 | — | 足りない・`nvidia-smi` が無い・失敗（U-3） | 実行できない・時間切れ |
| `cpu` | 設定の上限以下 | 設定の上限が論理 CPU より多い | — | — |
| `disk` | 空き 20 GB 以上 | 20 GB 未満 | 2 GB 未満 | 読めない |
| `workdirs` | デプロイ先に既存の作業の場所が無い | ある（deploy は上書きしない） | — | — |
| `cloud-triggers` | — | 常に WARN：クラウドの定期の起動はホストから見えない（Claude のセッションの中で確かめる） | — | — |
| `existing-environment` | 動いている Claude Code の環境が無い（既定の `~/.claude` が無い＝新規のホスト、登録の場所が無い、を区別して書く） | Remote Control のサーバか、生きているセッションがある（deploy は明示の指示なしに止めない・書き換えない） | — | 読めない登録・生存の不明な登録がある、指定の `--claude-home` が無い |

**誤りの出力**（E の判定 298610b）：設定の誤りは、件数と「プロファイル／ローカルの上書き」の別だけを出す（誤りの文はファイルの絶対パスや鍵・値を含みうるので出さない。内容は手元で `arh config-check` で確かめる）。TOML の形の誤り、外部の道具の UTF-8 でない出力、登録の巨大な pid などの想定外の誤りは、その検査だけを FAIL か UNKNOWN にして、残りを報告する（例外の中身は出さない）。セッションの登録の場所・一覧を権限で読めないときは UNKNOWN。`claude auth status` は終了の状態が 0 でなければ FAIL（ほかの道具とそろえる）。認証の方式と期限の値は形を確かめて、外れたら「未知の値」。

**出力に入れないもの**：`claude auth status` の出力のうち `loggedIn`・`authMethod`・`loginExpiresAt` 以外（メール・組織の ID など）、`gh auth status` の出力のうち範囲の名前以外（アカウント名・トークンの一部）、ホスト名。

## 試験
- 単体：`tests/test_doctor.py`（一時のディレクトリと、`PATH` を偽の道具だけにした合成の環境）。全ての分岐、**偽の道具の出力に入れたメール・アカウント名・組織の ID・トークンの型が、出力に現れないこと**、読み取りだけであること、終了の状態。
- 今のホスト（2026-11-29、G）：FAIL・UNKNOWN は 0。WARN は、未固定の依存 6 件・Claude Code の版の未固定・クラウドの定期の起動・既存の環境（Remote Control のサーバ 1 個、生きているセッション 8 個）。出力は F が手元で見る。

## 限界
- 役割ごとの OS の利用者に分けた後（M4）、検査する利用者が読めない場所（ほかの役割の `~/.claude`）は、管理者の権限で動かすか、読めないことを UNKNOWN にする必要がある（M1 の deploy の設計で決める）。
- Remote Control のサーバの検出は、プロセスの引数の形（`claude remote-control`・`claude rc`）に依る。
