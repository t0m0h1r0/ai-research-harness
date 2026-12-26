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
| `project` | `name`、`rules_repo`、`rules_path`、`dashboard_issue` | 決まりの文書（`rules.md`）の場所。体制の正本はプロファイルのディレクトリに 1 つ（R-CFG-6）。役割の責務の文章は `project.toml` でなく `roles/<ID>.md` |
| `repositories.<key>` | `url`、`default_branch`、`clone` | キューの対象（研究と基盤の 2 つ） |
| `deploy` | `root`、`state`、`config`、`git_author_name`・`git_author_email`（**ローカルの上書きだけ**。email は noreply の形だけ） | 役割の作業の場所は `<root>/<workdir>`。クローンは `<root>/<workdir>/<key>`、環境は `<root>/<workdir>/.venv-<runtime>`（#61） |
| `dispatch` | `interval`、`lease_branch` | 判定の間隔、稼働の権利のブランチ |
| `resources` | `cpu_cores_max`、`memory_max`、`gpus`、`gpu_exclusive_for_perf` | |
| `dependencies` | `python`、`claude_code`、`reference_solver`、`pin_exceptions`、`install_timeout`（既定 30min） | `unpinned` は「未固定」 |
| `runtimes.<name>` | `kind`（venv・none）、`requirements`、`extras` | 役割ごとの実行の環境。監修・品質保証は実装の環境を借りない |
| `secrets.<name>` | `kind`、`file` | 種類とファイルの名前だけ（値は書かない） |
| `audits.<name>` | `role`、`triggers` | 戦略監査の時点 |
| `verification.models`・`permissions`・`research_tests`・`reproduction` | (d) `prompt`・`timeout`・`roles`（照らす役割。**省略・空は NOT RUN**：既定で全ての役割〔Fable を含む〕を起こさない）／(g) `allowed`（照らす役割の `allow` に当たる、読み取りだけの命令）・`denied`（どの `allow` にも当たらない、無害な命令）・`timeout`・`roles`（シェルの記号は受けない。対照が逆なら設定の検査で誤り）／(e) `repo`・`role`・`argv`・`timeout`／(f) `repo`・`role`・`argv`（`{out}` が要る）・`expect_sha256`・`timeout` | 動作の確認（R-DEP-9）の (d)(e)(f)。どれも省略できる（省略は NOT RUN）。`argv` の `python` は役割の実行の環境の解釈系に置き換わる。参照の値を変えると (f) が FAIL（#57、`docs/verification/deploy-skeleton.md`） |
| `roles.<英小文字 1 字>` | `title`、`model`、`effort`、`fallback`、`workdir`、`memory`、`runtime`、`write`、`queue`、`wake`、`heartbeat`、`priority`、`gpu`、`session_name`、`former`、`duties`、`subagents` | 下 |

## 役割の項目
- `model`：完全な ID（`claude-<系列>-<版>`、日付つきも可）。別名（`opus` など）、修飾（`[1m]`）は誤り。
- `fallback`：`"none"` だけ（代替のモデルを使わない。使えなければ待つか報告。R-ORC-7）。
- `memory`：`"per-role"` だけ（自動の記憶を役割ごとに分ける。実現は役割ごとの OS の利用者。R-SEC-2）。
- `queue`：起こす条件のキューの一覧。各項目 `{repo, labels_all, kind?}` は「`repo` の開いている Issue・PR のうち、`labels_all` を全て持つもの」。どれか 1 つに当たれば候補になる。状態（`status:blocked` など）による除外の規則は、判定の道具（#5）が持つ。
- `wake`：`queue`、`job_done`、`resume_after_limit`、`heartbeat`、`manual` の組。`heartbeat` を入れたら期間 `heartbeat` が要る（逆も）。**B・D は `heartbeat` を持たない**（Fable を確認だけで起こさない。R-ORC-3）。
- `gpu`：その役割が GPU のジョブを投入してよいか（GPU の排他の対象になる）。A（実験）、C・E（独立の再現・ビット一致・性能の確認）が true。
- `workdir`：単一の名前（英小文字・数字・`_`・`-`）。役割どうしで重ならない（作業の場所の分離。R-SEC-2）。
- `dispatch.retry_max`・`retry_backoff`・`resume_after`・`doing_stale`：キューの判定の再試行の上限と最初の間隔（倍々）、未完了の再開の間隔、長い `status:doing` の注意のしきい値（`docs/verification/queue-judge.md`）。
- `deploy.roles`（省略できる。役割の名前の一覧）：展開・判定の対象にする役割を、これに絞る（K4 の段階的な適用：最初は 1 役。harness #20）。読み込みの時に `roles` を絞るので、ほかの役割の利用者・作業の場所・設定・unit を作らず、判定も読まない・起こさない（その役割は今のセッションのまま）。絞った外の `dispatch.anomaly_role` と、絞った外の役割が担当の監査（`audits`）は外す（起こす役割がいない）。確かめの節（`verification.*`）が絞った外の役割を指していれば誤り。**書いて空（`[]`）は誤り**（全ての役割に倒さない）。省略は全ての役割。読み込みの順：プロファイルとローカルの上書きを重ねて検査した後に絞る（確かめの節の検査は、絞る前の全ての役割に対しても通る必要がある）。
- `dispatch.disable_slash_commands`（真偽、既定は偽）：真なら、役割の起動（判定の本体と検証 (d)）に `--disable-slash-commands` を付け、全てのスキル・コマンドを外す。Skill の deny は初期化の `skills`・`slash_commands` の一覧から消さず、残ると判定が保留にするため（#128 S2i）。試験用の resume-test だけ真。
- `write`：書いてよい場所（研究のリポジトリの中のパス）。最終の境界は OS の利用者の権限（M4）。
- `prompt_note`（省略できる、1000 字まで）：役割の今の段の追加の指示。判定の起動の文の最後に「この役割の今の段の追加の指示（規約より先に守る）：…」として付く（K4-1 の影：「GitHub に書かない・結果の文の先頭を【C 役割・影】に・判定の語を含めない」など。harness #20）。**役割を縛る側の指示だけを書く**（許可・権限を広げる文を書かない：権限は `allow` とトークンが決める。C の #154 の軽微）。
- `allow`（省略できる）：役割の Claude Code の許可の一覧（デプロイが役割の `settings.json` の `permissions.allow` に書く。#128 S3d）。形は Bash の命令の頭の規則 `Bash(<語> <語>…:*)`（2 語以上、英小文字・数字・`-`）だけ。`--permission-mode dontAsk` では、この一覧に無い命令（例 `gh`）は拒まれる。`&&`・`;`・`|`・`$()`・`>`・逆引用符でつないだ命令は、頭が当たっても Claude Code が拒む（2.1.332 の実機で確かめた）。**書き込みの範囲の最後の境界は、役割のトークンの権限**（規則はリポジトリの指定〔`-R`〕までは縛れない）。省略した役割の生成物は前と同じ。研究のプロファイルは空のまま（K4 で役割ごとに決める）。**形の検査は誤りを防ぐだけで、危険な頭（例 `Bash(git push:*)`）を拒まない**：`allow` の中身の最後の関門は、プロファイルの変更の審査（C・E）と役割のトークンの権限（例：`gh issue edit`・`comment` は、トークンが許す全てのリポジトリに書ける）。

- `duties`（受け持ちの一覧）：`direct`（決めと割り当て）・`user`（ユーザーとの窓口）・`merge`（マージと承認）・`tools`（基盤の道具）・`compute`（計算）・`theory`（理論）・`review_math`（数学の検証）・`review_quality`（測りと道具の検証）。**運用の道具（`tools/ops/`）は、役割の文字を決め打ちせず、`tools/ops/roles.py` を通してここから読む。** 1 つの役でも書いたら、全部の受け持ちに今の役が要る。
- `former`（前の役の字の一覧）：その役が引き継いだ、前の役。前の役への頼みに、引き継いだ役が答えてよい。
- `subagents`：同時に動かしてよい副の数（`opus`・`sonnet`・`fable`）。和は `[subagents]` の合計を超えられない。
- `[former]`・`[former.roles.<字>]`：前の役（`title`・`duties`）。過去の記録はいつも読む。`accept = true` の間だけ、前の役の起動・待ち・判定も受ける。今の役と同じ字は使えない。
- `[verdicts]`：判定の重さ（`重・定理`・`重・測り`・`中`・`軽`）ごとに、根拠として要る行の組（どれか 1 組）。監修が 1 役の体制では必須。形は `tools/ops/verdict.py` の頭。

役割を足す・減らす時に直すのは、`project.toml` と役の札（`roles/<ID>.md`）だけ。

## 正本は 1 つ（R-CFG-6）
役割・モデル・ラベル・枠は `project.toml` だけに書く。責務の文章は `roles/<ID>.md`、仕事の進め方は `rules.md`、全員に共通の決まりは `CLAUDE.md`。研究のリポジトリには写さない。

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
