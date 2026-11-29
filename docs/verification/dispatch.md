# 起動の判定の本体 `arh dispatch`（#26、M2）

- 対象：`arh/dispatch.py`、`python3 -m arh dispatch …`、`python3 -m arh role-run <役割> …`
- 設計：`docs/architecture.md` の 4 節（前回の実行の記録、起動の経路を止める指定、モデルの照合）。判定の規則はキューの判定（`docs/verification/queue-judge.md`、#11）。
- 要求：R-ORC-2〜5・9、R-REC-2・3・8、R-SAFE-1、R-DEP-8

## 流れ
1. **起動を拒む条件**（R-SAFE-1、R-DEP-8）：既存の Remote Control のサーバが動いている（本番の研究の環境の可能性）、プロセスの一覧を読めない、設定に稼働の権利（`dispatch.lease_branch`）があるのに `--no-lease`（単一のホストの試験であることの明示）が無い（世代の番号の検査は M4 で未実装）、ほかの判定が動いている（`<state>/locks/dispatch`）。`--dry-run` は判定だけを出し、何も書かず起動しない。
2. 役割ごとの記録（`<state>/roles/<r>.json`）から、判定に渡す前回の実行の記録とセッションの状態を作る：役割の排他（`<state>/locks/role-<r>`）が使われている → 動作中。記録が `running` のまま排他が空いている → **中断（失敗として数える）**。記録が読めない → 不明。保留（`<r>.hold`）→ 不明。
3. `arh queue` の判定（#11）で `wake` が真の役割だけを、1 つずつ起動する。不明が 3 回続いた役割は報告する（R-ORC-5）。報告は `<state>/notifications.jsonl`（GitHub への投稿は後の段階）。
4. 起動：`--launcher systemd`（既定）は `systemctl start --no-block arh-role@<r>.service`（理由と要約を `<r>.pending` に置く）。`--launcher inline` は同じ処理をその場で行う（試験用）。

## 1 役割の 1 回の起動（`role-run`）
- 役割の排他が取れなければ何もしない（**二重の起動の拒否**）。
- 起動の前に記録を `running`（開始の時刻・理由・要約）にする。
- `claude -p <定型の指示> --model <完全な ID> --effort … --settings <config>/roles/<r>/settings.json --permission-mode dontAsk --output-format stream-json --verbose --strict-mcp-config [--resume <前回の会話の ID>]`。代替のモデルは渡さない。
- 出力の検査：**設定と違うモデル**（初期化の記録・各応答・`modelUsage` のどれか）、**正常に終わったのに実際のモデルを読めない**、**起動の経路を増やす道具の残り**（初期化の記録の道具・MCP のサーバの一覧。名前は未確認 V-10）のどれかがあれば、失敗にして**保留**（`<r>.hold`。運用者が確かめるまで起こさない）。
- 終わり方：completed・rate_limited（`rate_limit_event` の rejected、利用枠の誤り。解除の時刻を記録。失敗に数えない）・failed（終了の状態・結果の誤り・読めない行）・timeout。連続の失敗の回数を数える（完了で 0）。
- 会話の続きの ID は、記録とは別のファイル（`<r>.session`、0600）に置く。記録には識別の情報を入れない。

## 試験（`tests/test_dispatch.py`、偽の `claude` を `PATH` に置く）
仕事のある役割だけの起動と引数（`--model`・`--strict-mcp-config`、代替のモデルなし）、空のキューで誰も起動しない、変化の無いキューで起こし直さない・2 回目に `--resume`、記録にセッションの ID が無い、読めないリポジトリで起動せず 3 回で報告、稼働の権利の明示なしで拒否、dry-run、同時の判定の拒否、**既存の Remote Control のサーバで拒否**（プロセスの一覧を読めない場合も）、**同じ役割の二重の起動の拒否**（並行の 2 回で 1 回だけ）、`running` のまま排他が空いている記録 = 中断（再試行の間隔の前は起こさない）、**失敗の再試行が上限（3）で止まり F に知らせる**、モデルの不一致・読めない出力・起動の経路の道具（予約の道具、接続の MCP）の保留、利用枠の記録と解除の後の起動、壊れた記録 = 不明、時間切れ、systemd の起動の形。

今のホスト（2026-11-29、G）：dry-run で全ての役割の判定を出した（起動・書き込みなし）。dry-run でない実行は「既存の Remote Control のサーバ」で拒否された。

## 限界・未実装
- 稼働の権利（世代の番号）の検査（M4）。
- 報告の GitHub への投稿（F への通知の Issue のコメントなど）。
- systemd の unit の定義・polkit（V-11）・利用者の分離（#20）は、デプロイの管理者の段で。
- 既存の環境の検出は、#15 の doctor と同じ判定を小さく持っている（#15 のマージの後にまとめる）。
- **実機の起動は、試験用のホスト（#23）と試験用のリポジトリでだけ行う**（#26 の完了の条件）。
