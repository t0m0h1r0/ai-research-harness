# キューの判定（#5）：規則と確かめた範囲

- 対象：`arh/queue.py`、`python3 -m arh queue --profile <profile> [--local …] [--with-sessions]`
- 要求：R-ORC-2〜5、R-ORC-12、R-SEC-6（AC-07 の土台）
- **読み取りだけ・dry-run**：GitHub に書かない。セッションを起こさない（起動は M2 の後半の別のタスク）。

## 1. 入力と呼び出し
- 設定（#6 の形式）の `roles.<r>.queue`（各項目 `{repo, labels_all, kind?}`）と `dispatch.anomaly_role`。キューの定義は研究の規約（`docs/operations.md` の 3 節・6 節）の取り方を、機械が読む値にしたもの。
- GitHub：**リポジトリごとに 1 回の一覧**（`gh api --paginate repos/<o>/<r>/issues?state=open&per_page=100`。Issue と PR の両方が返る）。使う欄は 番号・ラベル・更新の時刻・PR か だけ。**本文と題名は読まない**（`--jq` で落とす。R-ORC-4、R-SEC-6）。
- 通信の失敗・読めない応答は、そのリポジトリを「読めない」とする（例外にしない）。

## 2. 規則（ユーザーの指示その 6 による改訂。PR #11 の F のコメント）
**原則（R-SAFE-1）：確かめられないときは起こさない。** `wake` は `true`（起こす）・`false`（起こさない）・`null`（不明のため起こさない）。`reason_kind` に理由の種類を出す。

項目の扱い（上から順）

| # | 条件 | 扱い |
| --- | --- | --- |
| Q1 | `type:epic` | 除く |
| Q2 | **構造の不整合**（担当のラベルが無い・複数、状態のラベルが無い・複数・未知、**優先度のラベルが複数**） | **どの役割の根拠にもしない**（`excluded_anomalous` に数える）。`anomalies`（`kind=structural`）に出し、`dispatch.anomaly_role`（F）を起こす根拠にする |
| Q2′ | **Q2 の例外（K3、F 7452920152 の (1)）**：役割の `needs:<役割>` の札で当たった項目 | 担当・状態のラベルの不整合でも、**その役割からは**除かない（担当が別・複数でも、判定を頼まれた側の仕事）。状態のラベルが無ければ review の順位（`status` の欄は `needs:<役割>（状態のラベルが無い）`）。待ち・親タスク・未知の状態だけの物は今までどおり除く。`anomalies` には今までどおり出す（F が付け替える） |
| Q3 | `status:blocked`・`status:backlog` | 除く（待ち） |
| Q4 | `status:doing`(1)・`decision`(2)・`review`(3)・`ready`(4) | 仕事。並びは（状態の順、優先度 p0→p1→p2→なし、リポジトリ、番号）＝規約の 6 節 |
| — | `status:doing` のまま 48 時間更新が無い | 注意（`kind=stale`）として出すが、仕事からは除かない（再開の対象） |

**判定の外（K3、F 7453092493）**：判定はラベル・状態・時刻だけを読む（R-ORC-4・R-SEC-6）。ラベルの無い仕事（Issue のコメントで進む試作、コメントでの判定・承認、終わった段の `status:doing` のままの物）は判定に表れない。食い違いを減らすのは、判定を出した側が自分の `needs:*` を外すこと、状態のラベル（`status:ready`・`status:blocked`・閉じる）の付け替え（研究の運用の規約 5 節）で、判定の道具はコメントの文を読まない。

役割の判定（上から順。最初に当たったもの）

| # | 条件 | `wake` / `reason_kind` |
| --- | --- | --- |
| W1 | 役割のキューのリポジトリのどれかを読めない（ほかのリポジトリに仕事があっても） | `null` / `unread` |
| W2 | セッションの状態を確かめていない（`--no-sessions`）・不明・登録が無い・**列挙に無い値**（起こしてよい状態 idle・running・rate_limited・failed 以外。R-SAFE-1） | `null` / `session-unknown` |
| W3 | セッションが動作中 | `false` / `running` |
| W3′ | 利用枠で停止して、解除の前か解除の時刻が不明 | `false` / `rate-limited` |
| W2′ | 同じ役割の生きたセッションが複数 | `null` / `session-duplicate`（`notifications` で F に知らせる） |
| W4 | 前回の実行の記録（`--state`）の形が違う・読めない（全体・`roles`・役割の値のどれか）、**指定のファイルが無い**（初回と扱わない。初回は `--state` を付けない） | `null` / `state-invalid` |
| W4′ | セッションの最後のターンが失敗で、前回の実行の記録が失敗でない（再試行の記録が無い） | `null` / `session-failed` |
| W5 | 前回が失敗（failed・timeout）で、連続の失敗が `retry_max`（既定 3）に達した | `false` / `retry-limit`。`notifications` で F に知らせる |
| W5′ | 前回が失敗で、再試行の間隔の前 | `false` / `retry-wait`。**ほかのどの理由（キューの変化など）でも起こさない** |
| W6 | 起こす理由（優先の順。ほかに当たったものは `other_reasons`）：`retry`（前回が失敗、上限の前、間隔 `retry_backoff`×2^(回数−1) を過ぎた）、`limit-lifted`（前回が利用枠で止まり、解除の時刻を過ぎた）、`job-done`（前回の後にジョブが終わった）、`queue-changed`（仕事の集合の要約が前回と違う。記録なしを含む）、`unfinished`（要約は同じだが `status:doing` があり、前回が完了でないか、`resume_after`〔既定 2h〕を過ぎた）、`anomaly`（F だけ：構造の不整合の集合が前回と違う） | `true` |
| W7 | どれにも当たらない（仕事が無い、または前回の後に変化が無い） | `false` / `none` |

前回の実行の記録（`--state`。将来の起動の判定のプログラムが書く。この道具は読むだけ）：
```json
{"roles": {"a": {"last_run": {"ended_at": "…Z", "end_reason": "completed|interrupted|rate_limited|failed|timeout",
                              "signature": "…", "consecutive_failures": 0, "resets_at": "…Z", "jobs_done_since": []},
                 "anomaly_signature": "…"}}}
```
設定（`dispatch`）：`anomaly_role`、`retry_max`、`retry_backoff`、`resume_after`、`doing_stale`（長い `status:doing` の注意。既定 48h）。

## 3. 試験
- 単体：`tests/test_queue.py`（一般化した合成のデータ）。改訂の後：状態と優先度の並び、構造の不整合を根拠にしない・F に知らせる・複数の担当を起こさない、読めないリポジトリ・セッションの不明・記録の破損で起こさない、前回の実行の記録による理由の区別（変化なし・変化・未完了・ジョブ・利用枠の解除・再試行の間隔と上限）。改訂の前：規則の全ての分岐、B・D がほかの役割の仕事で起こされないこと（AC-07）、`needs:*` だけが残る PR、`status:blocked`、親タスク、読めないリポジトリ、セッションの状態による抑止、ラベルの不整合と F の起動、**付け替えの途中で止まった Issue の検出**、本文に命令の文があっても判定が変わらないこと、呼び出しが読み取りの一覧だけであること。
- 実機（2026-11-29、G）：研究と基盤の 2 つのリポジトリのキューを読み、全ての役割の判定を出した（1 回の実行で GitHub の呼び出しは 2 回、約 1 秒）。出力は手元だけ。**ラベルの不整合を実際に 2 件検出した**（担当のラベルの無い開いている PR）。

## 4. 限界・未決
- 起動そのものと、前回の実行の記録を書くことは、M2 の後半（この道具は記録を読むだけ）。
- 不明（W3）が続く場合の報告（R-ORC-5 の「連続 3 回か 30 分」）は、状態を保存する判定のプログラムで行う。
- B の戦略監査の時点（`audits`）は、ラベルでは表せないもの（段階の移行など）がある。今はキュー（`owner:b` かつ `status:decision`）だけで判定する。
