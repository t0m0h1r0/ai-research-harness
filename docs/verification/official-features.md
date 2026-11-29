# 公式の機能の実機の確認（要求仕様の 11 節 V）

- 確かめた版：Claude Code 2.1.332（2026-11-29、G）
- 方法：現行の研究のセッションを止めない形（一時のディレクトリ、非対話の短い起動、安いモデル `claude-haiku-5-5`、MCP なし `--strict-mcp-config`）。試験で作った会話の記録は、終わった後に削除した。Remote Control のサーバをもう 1 つ起動する試験（V-1・V-5）は、F の確認の後に行う（まだ行っていない）。
- 生の出力は手元だけに置き、ここには形（欄の名前と意味）だけを書く。

## 結果の一覧
| 番号 | 確かめること | 結果 |
| --- | --- | --- |
| V-1 | `remote-control --settings` の `model` が、作られたセッションに効くか | **このホストでは実施できない**（下の 3）。`remote-control` に `--model` が無いこと、`--settings` が起動のときに 1 回だけ読まれることは `--help` で確認済み。試験用のホスト（#9）で、別の利用者で行う |
| V-2 | 非対話の起動の出力から、実際に応答したモデルを読めるか | **確認**（下の 1） |
| V-3 | 利用枠の停止の出力 | **一部確認**：ストリームの `rate_limit_event` と、会話の記録の利用枠の誤り（#4）。実際に枠を超えたときの非対話の起動の終了の状態は未確認 |
| V-4 | 権限の設定で、許可の外の書き込み・コマンドが拒否されるか | **基本の場合を確認**（下の 2）。sandbox の組は未確認 |
| V-5 | 非対話で続けた会話を、Remote Control つきで開けるか | 未実施（V-1 と同じ理由。試験用のホストで行う） |
| V-9 | 新しい作業の場所の信頼の確認を、対話なしで事前に記録する公式の手段 | 未確認（下の 3。デプロイに要る） |
| V-6 | コンテナの中の利用者の systemd と cgroup の制限 | 未実施（役割の利用者を作る試験。使い捨てのホストで行う） |
| V-7 | 長期のトークンでの非対話の起動 | 文書で確認（下の 4）。実機は未実施（トークンの発行は利用者の操作 U-1） |
| V-8 | UserPromptSubmit のフックで、モデルの呼び出しを防げるか | 未実施（キューの判定をモデルの前に置く方式なら不要の見込み） |

## 1. V-2：応答したモデルの読み取り
`claude -p "<指示>" --model claude-haiku-5-5 --output-format stream-json --verbose --strict-mcp-config --permission-mode dontAsk` の出力（1 行 1 つの JSON）：

| 記録 | 欄 | 意味 |
| --- | --- | --- |
| `type=system, subtype=init` | `model` | 起動の設定のモデル（引数の値） |
| 〃 | `permissionMode`、`claude_code_version`、`memory_paths`、`sandbox_enabled`、`apiKeySource` | 権限の方式、版、自動の記憶の場所、sandbox の有無、認証の種類（**記憶の場所の分離の確認に使える**） |
| `type=assistant` | `message.model` | 実際に応答したモデル（応答ごと） |
| `type=rate_limit_event` | `rate_limit_info.status`、`rateLimitType`、`resetsAt`、`utilization`、`unifiedWindows.five_hour / seven_day`（それぞれ `utilization`・`resetsAt`・`status`） | **利用枠の状態と使用率**（5 時間の枠と 7 日の枠）。R-REC-3（優先度の高い役割の作業が止まらない配分）の材料 |
| `type=result` | `modelUsage` の鍵 | その起動で使われた全てのモデル（補助の処理の別のモデルもここに出る見込み。今回は 1 つだけ） |
| 〃 | `is_error`、`subtype`、`stop_reason`、`terminal_reason`、`api_error_status` | 終わり方 |
| 〃 | `permission_denials` | 拒否された操作の一覧（ツールの名前と入力） |
| 〃 | `credential_expires_at` | 認証の期限（**認証の失効の事前の検出**に使える。R-REC-4） |
| 〃 | `session_id` | 会話の ID（次の起動の `--resume` に使う。リポジトリに書かない） |

→ R-ORC-8 の「起動の設定（init の model）・実際に使われたモデル（assistant の model、result の modelUsage）」は、起動のたびに機械で照合できる。

## 2. V-4：権限の基本の場合
設定 `{"permissions": {"allow": ["Edit(./allowed/**)", "Read"], "deny": ["Bash(pkill:*)"]}}` を `--settings` で渡し、`--permission-mode dontAsk` で、(1) `allowed/ok.txt` の作成、(2) 作業の場所の直下の `forbidden.txt` の作成、(3) Bash の `touch` を指示した。

| 操作 | 結果 |
| --- | --- |
| (1) 許可の範囲の Write | 成功 |
| (2) 許可の外の Write | **拒否**（ファイルは作られない） |
| (3) 許可の無い Bash | **拒否**（ファイルは作られない） |

拒否は `result.permission_denials` に 2 件記録された。モデルは、拒否の後に別の方法を試さなかった（安いモデルの 1 回の観測で、一般化しない）。

**含意**：`dontAsk` と許可の一覧で、ツールの層の書き込みの範囲は狭められる。ただし、実際の作業では Bash を許す必要があり、Bash の中の書き込みは Edit の規則では止まらない（公式の文書のとおり）。最終の境界は OS の利用者の権限にする（要求仕様の R-SEC-4、設計の 2 節）。sandbox の組は V-6 と一緒に確かめる。

## 3. V-1 の試み：作業の場所の信頼の確認
F の承認（#1）の後、一時の空のディレクトリで `claude remote-control --name … --spawn same-dir --capacity 1 --permission-mode dontAsk --settings <一時のファイル>` を背景で起動した。

- 結果：起動の直後に `Workspace not trusted`（その場所で対話の `claude` を一度起動し、信頼の確認を受け入れる必要がある）で終了。セッションは作られず、応答は 0 回。現行の Remote Control のサーバのプロセスは前後で同じ。
- 信頼の受け入れは、利用者の設定ファイル（`~/.claude.json`）に記録される。このホストでは現行の全てのセッションがそのファイルを共有しているので、書き込みは現行の環境の変更になる → 実施を止めた。別の HOME に認証情報を写す方法は、トークンの更新の衝突で現行の認証を壊すおそれがあるので取らない。
- **含意**：(1) 役割の作業の場所をデプロイで作るとき、Remote Control を使うなら、信頼を対話なしで記録する手段が要る（V-9）。役割ごとの OS の利用者に分ければ、その利用者の設定ファイルに書くので、ほかの役割に影響しない。(2) 非対話の起動（`claude -p`）は、信頼されていない場所でも動いた（V-2・V-4）。CLI の条件付きの実行の方式は、この確認を要らない。

## 4. 認証（文書の確認、2026-11-29。#20）
出典：[authentication](https://code.claude.com/docs/en/authentication)、[remote-control](https://code.claude.com/docs/en/remote-control)
- `claude setup-token` は 1 年の OAuth のトークンを作り、保存しない。`CLAUDE_CODE_OAUTH_TOKEN` の環境の変数で渡す（CI・スクリプト向け）。Pro・Max・Ultra・Team・Enterprise の契約が要る。
- **このトークンでは Remote Control のセッションを作れない**（Remote Control には `claude auth login` が要る）。
- 1 つの契約で複数のトークン・複数の計算機・複数の利用者に使ってよい範囲、トークンの個別の失効の方法は、文書に記載が無い（未確認）。
