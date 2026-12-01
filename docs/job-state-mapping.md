# 計算の仕事の状態の対応：研究の側の `job_state` と基盤の `arh job`（#92 の 1）

- 版：0.1（2026-12-01、G 基盤開発）。**#92 の「検討すること」の 1（対応の表）だけ**（F の指示、ユーザーの指示その 15 の 6）。実装はしない。2（基盤に足すかの判断）は、この表を C・E が確かめた後に F に上げる。
- 読んだ物（読むだけ。試験用のホストには触れていない）：
  - 研究の側：`tools/ops/job_state.py`（研究のリポジトリの main の、この道具の最後のコミット `82e084f2a53a`。#310、PR #323）
  - 基盤の側：`arh/job.py`（今の main）
- 判定の材料の違い：
  - `job_state`：仕事のディレクトリのファイル（プロセスの番号・終了の状態・ログ）と、プロセスの群を読む。**進みの印**（ログの行。既定は traceback の外の空でない行、`--progress` で型を指定）と、**ログの更新の時刻**も見る。
  - `arh job`：記録（`<state>/<r>/jobs/<ID>.json`）の `status` と `end_reason` を読む。生存は、プロセスの番号と開始の時刻の一致で確かめる（`running()`）。ログや出力の中身・更新の時刻は見ない。
  - **基盤は仕事のログをファイルに残さない**（C の軽微 1）：`systemd-run` の引数（`systemd_argv`）に `StandardOutput` の指定が無く、仕事の標準の出力・誤りは journal に行く。仕事が書く物は `ARH_JOB_OUTPUT`（`<ID>.out/`）だけ。

## 1. 対応の表（研究の側の 8 つの状態 → 基盤の側）
| `job_state` | 意味（研究の側） | 基盤の `arh job` の対応 | 区分 |
| --- | --- | --- | --- |
| `NOT RUN` | 仕事のディレクトリにプロセスの番号が無い（起動の失敗） | `end_reason=launch-failed`（`systemd-run` の失敗）、`spec-missing`（起こし直しの材料が無い）。投入の猶予（`SUBMIT_GRACE`、300 秒）を過ぎても `status=submitted` のままの物（生存 False、`end_reason` 無し）も、これに近い | **一部**：基盤は理由ごとに分ける。猶予の後の `submitted` には名前が無い。`systemd-run` が時間切れで unit の状態が分からなければ、記録に `launch: unknown` を足して `submitted` のまま（終わりにしない。C の軽微 2） |
| `SUBMITTED` | 生きているが、進みの印がまだ無い | `status=running`（生存 True）。投入の直後は `status=submitted`（猶予の中は生存 True） | **基盤に区別が無い**：`running` は SUBMITTED・STARTED・RUNNING をまとめる。ただし基盤の記録には `phase`（`waiting-gpu`・`starting`・`running`）と `started_at` があり、GPU の待ちと計算中は記録の上では分けられる。**逆に、研究の側の停滞の判定（進みの印の無い時間）をそのまま当てると、GPU の待ちは STALLED になる**（C の軽微 2）。`arh job status` の出力に出るのは `started_at` だけで、`phase` は出ない（E の軽微 2。#92 の 2 の材料） |
| `STARTED` | 生きていて、進みの印がちょうど 1 つ | 同上 | **基盤に無い** |
| `RUNNING` | 生きていて、進みの印が 2 つ以上、最後の更新が停滞の時間の中 | 同上 | **基盤に無い**（区別として） |
| `STALLED` | 生きているが、停滞の時間（既定 1800 秒）ログ・出力が更新されない、または起動の時間の中に最初の印が無い | 無い。基盤は `--timeout`（unit の `RuntimeMaxSec`）で時間の上限を超えた仕事を止めるだけで、その終わり方は `killed`（停止の印が無く、系が停止中でない） | **基盤に無い** |
| `ERRORED` | 生きているが、ログに Python の traceback がある（一部が失敗） | 無い（基盤はログを読まない） | **基盤に無い** |
| `DONE` | 終了の状態 0（`--done` の型を指定すれば、その型もログにある） | `end_reason=completed`（終了の状態 0。ただし包むプロセスがシグナルを受けていない場合だけ：C の軽微 3） | **一部**：基盤に「完了の型」の確かめが無い（0 で終わっても完了の印が無い物を、基盤は `completed` と読む）。**成否が逆になる場合**（E の軽微 1）：`job_state` は、終了の状態が無くても、プロセスが死んでいて `--done` の型がログにあれば DONE にする（`--pid` で調べる形や、型を出した後に殺された仕事）。基盤では同じ仕事は `killed`・`interrupted`。また、子が SIGTERM の後に 0 で終わると、`job_state` は終了の状態 0 で DONE、基盤は停止の経路の `stopped`・`killed`・`interrupted` |
| `FAILED` | 0 でない終了、終了の状態の無い終わり（殺された）、0 でも完了の型が無い | `end_reason=failed`（0 でない終了）、`killed`（包むプロセスがシグナルを受けて終わった：停止の印が無く、系が停止中でない。**子が 0 で終わっていても、包むプロセスが SIGTERM を受けた後は `completed` にならない**：`exec_job`。C の軽微 3）、`interrupted`（系の停止中のシグナル、または包むプロセスごと止まった） | **一部**：基盤は理由ごとに分ける。「0 でも完了の型が無い」は基盤では `completed`。逆に、基盤の `killed`・`interrupted`・`stopped` の一部は `job_state` では DONE（上の行） |

## 2. 基盤にだけある物
| 基盤の `arh job` | 意味 | 研究の側の近い物 |
| --- | --- | --- |
| `end_reason=stopped` | `arh job stop` の印つきの停止（運用者の意図した停止） | `FAILED`（殺された）に入る。意図した停止と異常を分けない |
| `end_reason=interrupted` | 系の停止中（`manager_state` が `stopping`）のシグナル、または包むプロセスごと止まった | `FAILED` |
| `end_reason=gpu-busy` | GPU の鍵がほかの仕事に持たれていて、待ちの時間で取れなかった | 無い（研究の側の道具は GPU の鍵を持たない） |
| `end_reason=gpu-lock-missing` | GPU の鍵のファイルが無い（デプロイが作る） | 無い |
| `end_reason=inputs-changed` | 入力のファイル（`--input`）が、投入の時と実行の直前（GPU の鍵を取った後）とで違っていたので、動かさなかった | 無い |
| `end_reason=spec-missing` | 起こし直しの材料（`<ID>.argv`）が無い | `NOT RUN` に近い |
| 記録の `term_signal`・`manager_state`・`inputs_changed_during_run` | 終わり方の根拠 | 無い（研究の側は `facts` に、残ったプロセスの数などを出す） |
| 写し（作業のツリーのコミット・未コミットの差分の要約）と、重複の投入の拒否 | 同じ仕事を 2 回流さない | 無い（研究の側は「1 つのディレクトリは 1 回の実行」で、`launch` が既にある物を拒む） |

## 3. 表から言えること（判断の材料。判断は 2 で F に上げる）
- 基盤の `running` は、研究の側の `SUBMITTED`・`STARTED`・`RUNNING` の 3 つをまとめていて、`STALLED`・`ERRORED` も見分けない。**#310 の見逃し（開始の直後の異常終了を「動いている」と読んだ）と同じ形は、基盤の側でも起こりうる**：生きているが進まない仕事、ログに traceback が出ているが生きている仕事を、基盤は `running` と出す。
- 終わった後は、基盤の方が細かい（`stopped`・`interrupted`・`gpu-busy` などを分ける）。研究の側の `DONE` の「完了の型」は、基盤に無い。
- 研究の側の状態を基盤に足すなら、既存の `status`・`end_reason` は変えず、`arh job status` に**欄を足す**形が前提（M5 の期待・判定の読み方を壊さない。#92 の 2）。
- **欄を足すだけでは足りない**（C の軽微 1）：基盤は仕事のログをファイルに残さない（journal に行く）ので、進み・停滞・traceback を見るには、**出力の取り込み**（unit の `StandardOutput` をファイルにする）か、仕事が `ARH_JOB_OUTPUT` に進みの印を書く約束が要る。どちらにするかは、#92 の 2 の費用にかかわる。
- 停滞の判定を足すなら、GPU の待ち（`phase=waiting-gpu`）を停滞に数えない区別が要る。
