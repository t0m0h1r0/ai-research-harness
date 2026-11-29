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
| `deploy` | `root`、`state`、`config` | 役割の作業の場所は `<root>/<workdir>` |
| `dispatch` | `interval`、`lease_branch` | 判定の間隔、稼働の権利のブランチ |
| `resources` | `cpu_cores_max`、`memory_max`、`gpus`、`gpu_exclusive_for_perf` | |
| `dependencies` | `python`、`claude_code`、`reference_solver` | `unpinned` は「未固定」 |
| `runtimes.<name>` | `kind`（venv・none）、`requirements`、`extras` | 役割ごとの実行の環境。監修・品質保証は実装の環境を借りない |
| `secrets.<name>` | `kind`、`file` | 種類とファイルの名前だけ（値は書かない） |
| `audits.<name>` | `role`、`triggers` | 戦略監査の時点 |
| `roles.<英小文字 1 字>` | `title`、`model`、`effort`、`fallback`、`workdir`、`memory`、`runtime`、`write`、`queue`、`wake`、`heartbeat`、`priority`、`gpu`、`session_name` | 下 |

## 役割の項目
- `model`：完全な ID（`claude-<系列>-<版>`、日付つきも可）。別名（`opus` など）、修飾（`[1m]`）は誤り。
- `fallback`：`"none"` だけ（代替のモデルを使わない。使えなければ待つか報告。R-ORC-7）。
- `memory`：`"per-role"` だけ（自動の記憶を役割ごとに分ける。実現は役割ごとの OS の利用者。R-SEC-2）。
- `queue`：起こす条件のキューの一覧。各項目 `{repo, labels_all, kind?}` は「`repo` の開いている Issue・PR のうち、`labels_all` を全て持つもの」。どれか 1 つに当たれば候補になる。状態（`status:blocked` など）による除外の規則は、判定の道具（#5）が持つ。
- `wake`：`queue`、`job_done`、`resume_after_limit`、`heartbeat`、`manual` の組。`heartbeat` を入れたら期間 `heartbeat` が要る（逆も）。**B・D は `heartbeat` を持たない**（Fable を確認だけで起こさない。R-ORC-3）。
- `write`：書いてよい場所（研究のリポジトリの中のパス）。最終の境界は OS の利用者の権限（M4）。

## 二重の管理（R-CFG-6）
役割のモデルの構成は、研究の規約（`docs/operations.md` 2 節）にも書かれている。機械が読む値の正本はこのプロファイルとし、規約との一致は今後の `arh doctor` で検査する案（要求仕様の 14 節 5。決めるのは F・B）。
