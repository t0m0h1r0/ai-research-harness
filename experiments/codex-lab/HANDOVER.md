# 計算を再投入しない引き継ぎ（隔離試験）

両環境が同じ世代を指定して `python3 -IB tools/ops/handover.py WORK GEN` を実行する。
標準出力は非公開の照合用。GitHub の開いた票・PR、判定と依頼、作業場所の
Git の状態、origin の枝を読む。取得失敗・未確定投稿・未送信や先端不一致の
枝・未記録ファイル・枝から外れた状態は停止。先端が古いだけでも停止する。

管理者が WORK/.arh-handover.json に state、ledger_show の絶対パス、repos
（role.REPOS の各リポジトリ名から対応する作業場所への対応表）を置く。
state と ledger_show は信頼する読み取り専用の収集元から別々に渡す。
以下は形式例。observed_at は観測時の Unix 秒で、5 分を超えると停止する。

    {"ledger_id":"one","observed_at":0,"reserved":{"slot":[3,1,2]},"paused":null}
    {"ledger_id":"one","observed_at":0,"generation":1,"running":[{"id":"42","reservation":"slot","output_revision":"rev1"}],"approvals":["ticket1"],"verdicts":["check1"],"posts":[]}

ledger_show は既存の台帳 show の reserved に観測日時と台帳識別子を付けた物。
走行中の一覧と予約が一対一でない場合は停止。実環境の収集元の設置は別作業。
識別子の一致だけでは実際に同じ台帳を使っていることを保証できない。

1. 両者の自動起動と新規投入を止め、処理中の投稿は送信済みか照合して解消する。
   未送信の枝は担当中に整理する。承認・判定待ちは ID を残し、未承認のまま渡す。
2. 旧担当の release が照合値を印に残す。新担当は同じ旧世代を独立に読み直す。
   claim 時の不一致は担当なしのまま停止。記録を補って再照合する。対象自体が
   変化したら旧担当で安全を確認して release --cancel 後に採り直す。
   一度設定すると次の移譲でも必須。災害時の強制取得には使わない。
3. 取得後は次世代に結び直し、N だけが既存の計算番号を追う。予約を取り直さない。
   結果の版を照合するまで再投入しない。復帰にも同じ手順を使う。

試験は tests/test_ops_handover.py。台帳・GitHub は模擬し、Git の枝は一時的な
ローカルリポジトリでも確認する。照合値は時点比較であり分散ロックではない。
