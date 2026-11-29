# 起動の判定の本体 `arh dispatch`（#26、M2）

- 対象：`arh/dispatch.py`、`python3 -m arh dispatch …`、`python3 -m arh role-run <役割> …`、`python3 -m arh role-record init|start|end <役割> …`、unit の雛形 `arh/units/arh-role@.service`
- 設計：`docs/architecture.md` の 4 節（前回の実行の記録、起動の経路を止める指定、モデルの照合）と **8.1 節（誰が書き、誰が読むか。設計 0.5）**。判定の規則はキューの判定（`docs/verification/queue-judge.md`、#11）。
- 要求：R-ORC-2〜5・9、R-REC-2・3・8、R-SAFE-1、R-DEP-8

## 置き場所と書き手（設計 0.5 の 8.1 節）
| 物 | 置き場所 | 書く | 読む |
| --- | --- | --- | --- |
| 前回の実行の記録 | `<state>/<r>/record.json`（0644） | `role-record`（init はデプロイ、start・end は unit の `ExecStartPre=+`・`ExecStopPost=+`。管理者の権限） | 判定・その役割 |
| 保留 | `<state>/<r>/hold`（0644） | `role-record end` | 判定・`role-record start` |
| 判定が渡す起動の理由 | `<state>/<r>/pending`（0644） | 判定 | `role-record start`（取り込んで消す） |
| 会話の続きの ID | `<state>/<r>/session`（0600、役割の利用者の所有） | `role-record end --owner <役割の利用者>` | 本体（役割） |
| 役割の排他・判定の排他 | `<state>/locks/role-<r>`・`dispatch` | — | flock は**読み取りの開き方**で取る（役割の利用者は鍵のファイルを書けない） |
| 不明の回数・報告 | `<state>/dispatch/unknown-<r>`・`notifications.jsonl` | 判定 | 判定・運用者 |

**本体の `role-run`（役割の権限）は記録を書かない。** claude を動かし、出力を標準出力にそのまま流すだけ（unit が `StandardOutput=append:<state>/<r>/out/stream.jsonl` で判定の側のファイルに向ける。ファイルは systemd が管理者の権限で開き、`out` は root の 0700 で役割は読めない）。claude の標準エラーは出力に混ぜない（`--stderr` のファイルへ。unit では systemd が役割の利用者の所有で作る `LogsDirectory=`（`/var/log/arh-role-<r>`、0700）の下。既定は捨てる）。

## 流れ
1. **起動を拒む条件**（R-SAFE-1、R-DEP-8）：既存の Remote Control のサーバが動いている（本番の研究の環境の可能性）、プロセスの一覧を読めない（**doctor の `count_rc_servers` が -1**。検出は doctor の `is_rc_server` と同じもの）、設定に稼働の権利（`dispatch.lease_branch`）があるのに `--no-lease`（単一のホストの試験であることの明示）が無い（世代の番号の検査は M4 で未実装）、ほかの判定が動いている。`--dry-run` は判定だけを出し、何も書かず起動しない。
2. 役割ごとの状態（**材料は役割の unit の状態と記録だけ**。役割の `~/.claude` は読まない）：保留がある → 不明。unit が `active`・`activating`・`deactivating` など → 動作中。unit の状態を読めない・知らない値 → **不明**。**記録が無い → 不明**（デプロイの直後の初期の記録 `status=initial` だけは「前回の実行なし」）。記録が `running` のまま unit が動いていない → **中断（失敗として数える）**。記録が読めない → 不明。
3. `arh queue` の判定（#11）で `wake` が真の役割だけを、1 つずつ起動する。不明が 3 回続いた役割は報告する（R-ORC-5）。
4. 起動：`--launcher systemd`（既定）は理由と要約を `<state>/<r>/pending` に置いて `systemctl start --no-block arh-role@<r>.service`。`--launcher inline` は開始の記録・本体・終わりの記録をその場で順に行う（試験と単一のホストの確認用。この場合は役割の排他で動作中を判定する）。

## 1 役割の 1 回の起動（unit）
- `ExecStartPre=+ … role-record start <r>`：保留がある・記録が無い・壊れていれば**起動しない**（終了 1）。判定の理由を取り込み、記録を `running`（開始の時刻・理由・要約・**unit の起動の ID**）にする。前回が `running` のままなら、中断として失敗の回数を足す。
- `ExecStart= … role-run <r>`（役割の権限）：役割の排他が取れなければ何もしない（終了 75）。`claude -p <定型の指示> --model <完全な ID> --effort … --settings <config>/roles/<r>/settings.json --permission-mode dontAsk --output-format stream-json --verbose --strict-mcp-config [--resume <前回の会話の ID>]`。代替のモデルは渡さない。
- `ExecStopPost=+ … role-record end <r> --owner <役割の利用者>`：**本体の出力のファイル `out/stream.jsonl` を読み**、systemd が渡す終わり方（`SERVICE_RESULT`・`EXIT_CODE`・`EXIT_STATUS`）と合わせて記録を書く。`ExecStartPre` が毎回このファイルを空にする（前回の出力と混ぜない）。**journal は使わない**：試験用のホストで、`ExecStopPost` の時点で行が届いていない・`LogRateLimitIntervalSec=0` でも抑制で欠けることを確かめた（#23 の段 8）。
  - 保留にする（失敗にして、運用者が確かめるまで起こさない）：**設定と違うモデル**（初期化の記録・各応答・`modelUsage` のどれか）、**正常に終わったのに実際のモデルを読めない**、**出力が不完全**（初期化の行が無い、または時間切れでないのに結果の行が無い。**終わり方が失敗でも保留**：#23 の段 8 で、出力が欠けた起動を保留にせず、設定と違うモデルを見逃した）、**起動の経路を増やす道具の残り**（名前は未確認 V-10）、**出力のファイルを読めない**。
  - **この起動の開始の記録が無い**（記録が `running` でない・起動の ID が違う・記録が無い）場合は、**何も書かない**：`ExecStartPre` が拒んで本体は動いていない（systemd は開始の失敗の後も `ExecStopPost` を動かす。役割の利用者は記録を書けない）。保留・失敗の回数を変えず、記録が無ければ作らない。
  - 終わり方：completed・rate_limited（失敗に数えない。解除の時刻を記録）・failed・timeout（`SERVICE_RESULT=timeout`）。
  - **長い行の分割への備え**：読めない行は続く行とつないで読み直す。最後まで読めない分だけを読めない行として数える（ファイルへの出力では分けられないが、運び方を替えたときのため）。
- `role-record` は成功のときに何も出さない（unit の標準出力は本体の出力のファイルなので、それに混ぜないため）。

## 試験（`tests/test_dispatch.py`、偽の `claude` を `PATH` に置く。systemd は模擬）
仕事のある役割だけの起動と引数、空のキューで誰も起動しない、変化の無いキューで起こし直さない・2 回目に `--resume`、記録にセッションの ID が無い、読めないリポジトリで起動せず 3 回で報告、稼働の権利の明示なしで拒否、dry-run（記録・報告を書かない）、同時の判定の拒否、既存の Remote Control のサーバで拒否（プロセスの一覧を読めない場合も）、同じ役割の二重の起動の拒否、`running` のまま排他が空いている・unit が止まっている記録 = 中断、失敗の再試行が上限で止まる、モデルの不一致・読めない出力・起動の経路の道具の保留、利用枠の記録と解除の後の起動、壊れた記録 = 不明、時間切れ。

設計 0.5 で足した試験：
- **記録が無い = 不明（起こさない）**、初期の記録の後は起こす、初期の記録は冪等で既存の記録を消さない
- `start`：記録が無い・保留があれば書かずに拒む、理由の取り込みと起動の ID、記録の権限 0644
- `end`：完了と、会話の ID のファイル（0600、指定の持ち主）。**出力を読めない → 保留**（会話の ID も書かない）。**出力が不完全（結果なし・空・初期化なし）→ 失敗でも保留**、時間切れは結果の行が無くてよい。**開始が拒まれた後の `end`・別の起動の ID の `end` は何も変えない**（記録が無ければ作らない）
- 分割の行（48K ずつ）のつなぎ直し、壊れた行は 1 件の読めない行
- `start` が出力のファイルを空にし 0600 にする、`out` は 0700（init が作る：unit がファイルを開く前に要る）
- **本体は記録を書かない**、claude の終了の状態を返す、二重の起動で 75
- 書けない鍵のファイルでも flock を取れる
- コマンドの入口：`role-record start`・`end` は何も出さない、`SERVICE_RESULT=timeout` で timeout
- unit の雛形：記録の段だけが `+`、本体は役割の権限、全ての段で `-I`、`StandardOutput=append:@STATE@/%i/out/stream.jsonl`、`%h` を使わない、`LogsDirectory=`
- unit の状態：動作中・止まりかけ → 起こさない、読めない・知らない値 → 不明
- Remote Control の検出は doctor のもの（重複の関数が無い）

壊して確かめた（2026-11-29、G）：記録が無い場合を idle にする、分割の行のつなぎ直しを外す、起動の ID の照合を外す（開始が拒まれた後の end で記録が変わる）、知らない unit の状態を動作中にする → どれも試験が失敗した。

今のホスト（2026-11-29、G）：dry-run で全ての役割の判定を出した（起動・書き込みなし。設計 0.5 の前の版で）。dry-run でない実行は「既存の Remote Control のサーバ」で拒否された。

## 限界・未実装・未確認
- **試験用のホストで確かめたこと（#23 の段 7・8、2026-11-29）**：`+` の段は管理者の権限、本体は `User=` の権限（偽の claude で `uid_is_root=false`）。`ExecStopPost` に `EXIT_CODE`・`EXIT_STATUS` が渡る（unit は success、終了 0）。会話の ID のファイルは役割の利用者の所有の 0600、2 回目の起動に `--resume`。記録が無ければ `ExecStartPre` が拒み、記録も保留も作らない。**`%h` は system の unit では管理者のホーム → `LogsDirectory=` と `%L` に替えた**。**journal は出力の正本にならない → `StandardOutput=append:` に替えた（実機の確認は次の段）**。
- 既知の抜け道（設計 4 節）：本体と、モデルが動かす Bash は同じ利用者なので、Bash から本体の標準出力（`/proc/<pid>/fd/1`）に偽の行を書けば出力を偽れる（journal でもファイルでも同じ）。
- unit の雛形の `@…@` を埋めて置く処理と、`<state>/<r>`・`<state>/locks` の所有（判定の利用者）・初期の記録の作成は、デプロイの管理者の段で（未実装）。
- 稼働の権利（世代の番号）の検査（M4）。報告の GitHub への投稿。polkit（V-11）・利用者の分離（#20）。
- **実機の起動は、試験用のホスト（#23）と試験用のリポジトリでだけ行う**（#26 の完了の条件）。
