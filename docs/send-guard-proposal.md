# G から試験用のホストのセッションへの限定的な連絡（#69）：提案

> **注意（最初に）：この仕組みは許可を広げる。** フック `arh/hooks/send_guard.py` が `allow` を返した呼び出しは、Claude Code の自動の許可の判定を飛ばして送られる（公式の文書の要旨：許可の規則か PreToolUse のフックの `allow` に当たれば、判定の手順を飛ばせる）。そのため**既定は deny**：決まった相手・決まった中身に全て当たるときだけ `allow`、判断できない入力は全て `deny`。設定に入れるのは**ユーザーの操作**（F → B → ユーザー）。この文書と道具は、設定に入れていない。

- 版：0.1（2026-11-30、G 基盤開発）。判定：C・E。公開の場所にセッションの ID・ホスト名・パスを書かない。

## 1. 公式の文書で分かったこと（2026-11-30）
| 問い | 答え | 出典 |
| --- | --- | --- |
| 許可の規則で、相手・中身（MCP の道具の引数）を絞れるか | **絞れない**。MCP の道具の allow の規則は名前だけ。括弧つきの `mcp__` の規則は設定のファイルでは読み飛ばされる | [permissions](https://code.claude.com/docs/en/permissions) |
| 引数で絞る公式の手段 | **PreToolUse のフック**（`tool_name` と `tool_input` を受け、`hookSpecificOutput.permissionDecision` に `allow`・`deny`・`ask`。終了 2 も拒否） | [hooks](https://code.claude.com/docs/en/hooks) |
| フックと規則の強さ | 拒否のフックは allow の規則より強い。deny・ask の規則はフックに依らず効く。複数のフックは deny > defer > ask > allow | hooks・permissions |
| 自動の許可の判定との関係 | 許可の規則かフックの `allow` に当たれば判定の手順を飛ばせる（要旨。全文の確かめは実機の確認で） | [permission-modes](https://code.claude.com/docs/en/permission-modes) |
| 置き場所 | ユーザー・共有のプロジェクト・ローカルのプロジェクト（`.claude/settings.local.json`）・管理。フックは段をまたいで合わさる | [settings](https://code.claude.com/docs/en/settings) |

## 2. 道具（`arh/hooks/send_guard.py`）
- 対象：`mcp__claude-code-remote__send_message` だけ（設定の matcher でこの名前に当てる）。
- `allow` の条件（全て）：引数が `session_id` と `message` だけ（`priority` などは deny）／`session_id` がローカルの設定のファイル（`~/.config/arh/send-guard.json` か `ARH_SEND_GUARD_CONFIG`、公開しない。`{"allowed_session", "repo", "issue"}`）の 1 つと同じ／`message` が**固定の依頼の文**に、決まったリポジトリ・Issue のコメントの URL を 1 つ入れた文と**完全に同じ**。
- **外への通信をしない**（F の条件）：URL の先のコメントの作者・編集の有無は確かめない。**受ける側（root 専用のセッション）が、命令を動かす前に作者・本文の先頭・作成と更新の時刻を確かめる**（今の約束のとおり。固定の依頼の文にもそう書いてある）。
- 理由の文にセッションの ID を入れない。標準ライブラリだけ、`python3 -I` で動かす。設定が無い・読めない・形が違う・入力が読めない・想定外の例外は、全て deny。

## 3. 設定の例（入れるのはユーザーの操作。今は入れていない）
G の作業の場所の `.claude/settings.local.json`：
```json
{"hooks": {"PreToolUse": [{"matcher": "mcp__claude-code-remote__send_message",
  "hooks": [{"type": "command", "command": "python3 -I /opt/arh-tool/arh/hooks/send_guard.py"}]}]}}
```
- 道具は root の所有の固定のコミットの場所（`/opt/arh-tool`）から動かす（G が書き換えられない場所）。
- 相手の ID を書いた `send-guard.json` は G のセッションの手元（0600）。

## 4. 小さい実機の確認の案
1. 手元だけ（済み）：`tests/test_send_guard.py`（許す形 1 つ、相手が違う・`priority`・1 語足す・先頭を変える・URL が 2 つ・別の Issue・別のリポジトリ・コメントでない URL・別の道具・型・引数の欠け・設定の欠けと形の違い・想定外の誤り → 全て deny。道具が通信・子のプロセスの部品を読み込まないこと）。
2. ユーザーが設定を入れた後：(a) 許した相手・決まった本文 → 届く、(b) 別の（試験用の）セッション → フックが止める、(c) 本文に 1 語足す → 止める、を各 1 回。届いた先では**命令を動かさない段**（「受け取ったことだけを返す」を #23 に用意）を使う。
3. 記録は #23 に（ID・ホスト名を書かない）。

## 5. 限界・危険
- フックの `allow` は、受ける側のセッションの判断を代わらない（受ける側は今の確かめを続ける）。
- 受ける側で、入ってくる連絡を 1 つのセッションに限る設定は、文書で見つからなかった（未確認）。
- 道具そのものが書き換えられると守りが外れる（3 の置き場所で防ぐ）。
- 自動の許可の判定がフックの `allow` で飛ぶ範囲は、要旨で読んだ。実機の確認 2 で確かめる。
