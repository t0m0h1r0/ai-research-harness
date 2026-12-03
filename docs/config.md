# 設定の形式（#6）

- 実装と正本の定義：`arh/config.py` の `SCHEMA`（この文書は説明。食い違えばコードが正しい）
- 例：`profiles/basilisk-cupy/project.toml`
- 検証：`python3 -m arh config-check <profile.toml> [--local <local.toml>]`（誤りは終了の状態 1。版を固定していない依存は「未固定」と表示）
- 要求：R-CFG-1〜6、R-ORC-6・7、R-SEC-2・3・7

## 2 つの層
| 層 | 置き場所 | 中身 | 検査 |
| --- | --- | --- | --- |
| プロファイル | `profiles/<project>/project.toml`（public） | 一般化した値だけ | スキーマ＋漏えいの型（トークン・メール・IP・セッションや定期の起動の ID・利用者のホームの絶対パス） |
| ローカルの上書き | `profiles/<project>/local.toml` など（`.gitignore`。リポジトリの外に置いてもよい） | ホストの実際の値（パス、CPU の数、現行の環境のセッションの名前 `session_name`） | 重ねた後に、同じスキーマ（ホームのパスは許す）。秘密の値（`value`）は拒む |

表は再帰で重なり、それ以外の値は置き換わる。

## 表
| 表 | 主な項目 | 備考 |
| --- | --- | --- |
| `project` | `name`、`rules_repo`、`rules_path`、`dashboard_issue` | 規約の正本の場所。**役割の責務の文章は持たない**（R-CFG-6） |
| `repositories.<key>` | `url`、`default_branch`、`clone` | キューの対象（研究と基盤の 2 つ） |
| `deploy` | `root`、`state`、`config`、`git_author_name`・`git_author_email`（**ローカルの上書きだけ**。email は noreply の形だけ） | 役割の作業の場所は `<root>/<workdir>`。クローンは `<root>/<workdir>/<key>`、環境は `<root>/<workdir>/.venv-<runtime>`（#61） |
| `dispatch` | `interval`、`lease_branch` | 判定の間隔、稼働の権利のブランチ |
| `resources` | `cpu_cores_max`、`memory_max`、`gpus`、`gpu_exclusive_for_perf` | |
| `dependencies` | `python`、`claude_code`、`reference_solver`、`pin_exceptions`、`install_timeout`（既定 30min） | `unpinned` は「未固定」 |
| `runtimes.<name>` | `kind`（venv・none）、`requirements`、`extras` | 役割ごとの実行の環境。監修・品質保証は実装の環境を借りない |
| `secrets.<name>` | `kind`、`file` | 種類とファイルの名前だけ（値は書かない） |
| `audits.<name>` | `role`、`triggers` | 戦略監査の時点 |
| `verification.models`・`permissions`・`research_tests`・`reproduction` | (d) `prompt`・`timeout`・`roles`（照らす役割。**省略・空は NOT RUN**：既定で全ての役割〔Fable を含む〕を起こさない）／(g) `allowed`（照らす役割の `allow` に当たる、読み取りだけの命令）・`denied`（どの `allow` にも当たらない、無害な命令）・`timeout`・`roles`（シェルの記号は受けない。対照が逆なら設定の検査で誤り）／(e) `repo`・`role`・`argv`・`timeout`／(f) `repo`・`role`・`argv`（`{out}` が要る）・`expect_sha256`・`timeout` | 動作の確認（R-DEP-9）の (d)(e)(f)。どれも省略できる（省略は NOT RUN）。`argv` の `python` は役割の実行の環境の解釈系に置き換わる。参照の値を変えると (f) が FAIL（#57、`docs/verification/deploy-skeleton.md`） |
| `roles.<英小文字 1 字>` | `title`、`model`、`effort`、`fallback`、`workdir`、`memory`、`runtime`、`write`、`queue`、`wake`、`heartbeat`、`priority`、`gpu`、`session_name` | 下 |

## 役割の項目
- `model`：完全な ID（`claude-<系列>-<版>`、日付つきも可）。別名（`opus` など）、修飾（`[1m]`）は誤り。
- `fallback`：`"none"` だけ（代替のモデルを使わない。使えなければ待つか報告。R-ORC-7）。
- `memory`：`"per-role"` だけ（自動の記憶を役割ごとに分ける。実現は役割ごとの OS の利用者。R-SEC-2）。
- `queue`：起こす条件のキューの一覧。各項目 `{repo, labels_all, kind?}` は「`repo` の開いている Issue・PR のうち、`labels_all` を全て持つもの」。どれか 1 つに当たれば候補になる。状態（`status:blocked` など）による除外の規則は、判定の道具（#5）が持つ。
- `wake`：`queue`、`job_done`、`resume_after_limit`、`heartbeat`、`manual` の組。`heartbeat` を入れたら期間 `heartbeat` が要る（逆も）。**B・D は `heartbeat` を持たない**（Fable を確認だけで起こさない。R-ORC-3）。
- `gpu`：その役割が GPU のジョブを投入してよいか（GPU の排他の対象になる）。A（実験）、C・E（独立の再現・ビット一致・性能の確認）が true。
- `workdir`：単一の名前（英小文字・数字・`_`・`-`）。役割どうしで重ならない（作業の場所の分離。R-SEC-2）。
- `dispatch.retry_max`・`retry_backoff`・`resume_after`・`doing_stale`：キューの判定の再試行の上限と最初の間隔（倍々）、未完了の再開の間隔、長い `status:doing` の注意のしきい値（`docs/verification/queue-judge.md`）。
- `repositories.<鍵>.test_argv`・`test_timeout`（省略できる）：`arh pr-test <鍵> <PR の番号>` が PR の試験として流す命令と時間の上限（既定 20 分）。`arh pr-test` は役割の利用者で動き、自分のクローンに PR の頭を `refs/arh-pr-test/<番号>` として取り、一時の作業の木（`<workdir>/pr-test/` の下）に取り出して、**トークンを含まない最小の環境**（`PATH`・`HOME`・`LANG`・ディスクの `TMPDIR`・`PYTHONDONTWRITEBYTECODE`）でこの命令だけを流す。時間切れはプロセスの群ごと止める。出力は最後の 80 行。終わったら作業の木・参照・一時の場所を消す（自分のクローンの作業の木は変えない）。役割の許可の一覧には `Bash(arh pr-test:*)` を入れる（生の `pytest`・自分の台本は入れない）。流す前に、PR の頭のリポジトリが同じ（フォークでない）で作者がリポジトリの持ち主であることを GitHub で確かめ、外れれば流さない。**これは隔離ではない**：試験のコードは役割の利用者で動くので、親のプロセスの環境（役割のトークン）と役割のホームの Claude の認証情報を読める。環境から外すのは、うっかり漏らすことへの衛生だけ。悪意を想定する PR のコードを流すには、別の OS の利用者・ホームを見せない・通信を切る、の隔離が要る（未実装。C の #155 の重要 1）。役割の起動（`arh role-run`）は、`claude` の環境の `PATH` の先頭に基盤の `bin` を足し、`ARH_PROFILE`・`ARH_LOCAL` を渡す（K4-1：harness #20）。
- `dispatch.disable_slash_commands`（真偽、既定は偽）：真なら、役割の起動（判定の本体と検証 (d)）に `--disable-slash-commands` を付け、全てのスキル・コマンドを外す。Skill の deny は初期化の `skills`・`slash_commands` の一覧から消さず、残ると判定が保留にするため（#128 S2i）。試験用の resume-test だけ真。
- `write`：書いてよい場所（研究のリポジトリの中のパス）。最終の境界は OS の利用者の権限（M4）。
- `allow`（省略できる）：役割の Claude Code の許可の一覧（デプロイが役割の `settings.json` の `permissions.allow` に書く。#128 S3d）。形は Bash の命令の頭の規則 `Bash(<語> <語>…:*)`（2 語以上、英小文字・数字・`-`）だけ。`--permission-mode dontAsk` では、この一覧に無い命令（例 `gh`）は拒まれる。`&&`・`;`・`|`・`$()`・`>`・逆引用符でつないだ命令は、頭が当たっても Claude Code が拒む（2.1.332 の実機で確かめた）。**書き込みの範囲の最後の境界は、役割のトークンの権限**（規則はリポジトリの指定〔`-R`〕までは縛れない）。省略した役割の生成物は前と同じ。研究のプロファイルは空のまま（K4 で役割ごとに決める）。**形の検査は誤りを防ぐだけで、危険な頭（例 `Bash(git push:*)`）を拒まない**：`allow` の中身の最後の関門は、プロファイルの変更の審査（C・E）と役割のトークンの権限（例：`gh issue edit`・`comment` は、トークンが許す全てのリポジトリに書ける）。

## 二重の管理（R-CFG-6）
役割のモデルの構成は、研究の規約（`docs/operations.md` 2 節）にも書かれている。機械が読む値の正本はこのプロファイルとし、規約との一致は今後の `arh doctor` で検査する案（要求仕様の 14 節 5。決めるのは F・B）。

## 後の段階で足す項目（今は未知の項目として誤りになる）
要求仕様が「設定で変えられる」とする値の置き場所の予定。足すときは、この表を消して `SCHEMA` と試験に移す。

| 項目（予定の場所） | 意味 | 段階 |
| --- | --- | --- |
| `dispatch.unknown_report_after` | 「不明」が続いたら報告する回数・時間（R-ORC-5） | M2 |
| `dispatch.session_stale` | セッションの停滞のしきい値（`arh sessions --stale` の既定 2h） | M2 |
| `dispatch.lease_ttl` | 稼働の権利の期限（`lease_branch` と組で要る） | M4 |
| `dispatch.restart_max` | 異常終了の後の再起動の回数の上限 | M3 |
| `roles.<r>.cpu_max`・`memory_max`、ジョブの既定の上限 | 役割・ジョブごとの CPU・メモリの上限（R-RES-2） | M4 |
| `dependencies.pin_exceptions` | 未固定を許す項目と理由（R-DEP-5） | M1（#16 で追加） |
