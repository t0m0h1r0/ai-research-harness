# 長時間の計算のジョブ `arh job`（#27、M3）

- 対象：`arh/job.py`（標準ライブラリだけ。単独で `python3 -I <道具>/arh/job.py --state <状態の場所> …` で起動する）
- 要求：R-JOB-1〜3、R-RES-1〜3、R-REC-8 の一部

## 動き
| 操作 | 内容 |
| --- | --- |
| `run` | 利用者の systemd の transient unit（`systemd-run --user --unit=<ジョブの ID> --collect`）で起動。`CPUQuota`・`MemoryMax`（スワップ 0）・`RuntimeMaxSec`・`KillMode=control-group`。**BLAS・OpenMP のスレッドの数は既定で 1**（`OMP_NUM_THREADS` など 5 つ）。unit の中身は `python3 -I <道具>/arh/job.py … _exec <ID>` |
| 重複の拒否 | ジョブの要約＝コマンド・作業の場所・コミット・未コミットの有無・入力のファイルの内容。同じ要約のジョブが動いていれば拒む（終了 3）。投入は要約ごとの flock で直列にする。systemd の状態を確かめられなければ起動しない（終了 2）。**異常終了・中断の後の再投入は拒まない** |
| GPU の排他 | `--gpu` のジョブは、unit の中のプロセスが `<状態の場所>/locks/gpu` の flock を持つ（同時に 1 つ）。待つ時間は `--gpu-wait`（既定 0 = 待たずに `gpu-busy` で終わる）。保持者が終われば OS が解放する |
| `stop` | **unit の名前（`arh-job-<ラベル>-<12 桁の 16 進>` の形だけ）か PID だけ**。PID は、その PID の cgroup がジョブの unit であるか、記録の pid と開始の時刻が一致することを確かめてから SIGTERM。名前の一致では止めない |
| `status` | 記録の一覧。`running` のままプロセスが無い記録は `interrupted` と読む |
| `resume` | 正常に終わっていない・動いていないジョブを、同じコマンド・同じ場所で起動し直す口（途中の保存と再開はジョブの側の責任） |

記録 `<状態の場所>/jobs/<ID>.json`：コマンドの先頭の名前と要約、コミット、未コミットの有無、入力の要約、投入・開始・終了の時刻、終わり方（completed・failed・killed・interrupted・gpu-busy・launch-failed）、終了の状態。**作業の場所のパスやコマンドの全体を入れない。** 再開のためのコマンドの全体は `<ID>.argv`（0600、ローカルだけ）。

## 試験（`tests/test_job.py`。直接の起動〔`--launcher direct`〕と、systemd の起動の引数の確認。systemd そのものは使わない）
スレッドの数が 1、記録に作業の場所のパスが無い、`.argv` が 0600、**動いている同じジョブの重複の拒否と、異常終了の後の再投入**（`interrupted` と読む）、入力の内容で要約が変わる、コミットと未コミットの記録、ラベル・空のコマンドの誤り、**GPU の排他（同時に 1 つ、保持者の強制終了の後に解放、待つ場合、GPU でないジョブは鍵を取らない）**、**PID の停止はジョブだけ**、unit の名前の形の検査（ワイルドカード・不完全な名前・命令の連結を拒む）、systemd の引数（上限・スレッド・`-I`）、systemd で動いている重複・確かめられない場合・起動の失敗の記録、正常に終わったジョブは再開しない、引数の誤りで値を出さない。

## 限界・未実施
- **実機の systemd での試験は、試験用の LXC で、root でない利用者の linger（#23 の操作 B）の後**（このホストの systemd には触れない）。確かめること：`systemd-run --user` の上限が効く（メモリの上限で OOM、CPUQuota の使用率）、`KillMode=control-group` で子まで止まる、`stop --unit` と `stop --pid`。
- 今のホストの研究の計算には使わない（研究の計算への導入は、M3 の完成と B の判断の後）。
- 性能の測定の占有（ほかの GPU のジョブが無いことを確かめて占有）は、今は同じ GPU の鍵（GPU は 1 枚なので常に排他）。
