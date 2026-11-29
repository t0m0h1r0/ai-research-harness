# 結合の試験用の LXC の確認（#23、V-6 の前半）

- 日付：2026-11-29（G。試験用の LXC のセッションに読み取りだけの確認を依頼し、その会話の記録を読んだ。そのセッションは返事・GitHub への書き込みをしていない。認証情報は読んでいない。何も変えていない）
- 識別の値（ホスト名・IP・利用者の名前・uid・セッションや環境の ID）は書かない。

## 1. 環境
| 項目 | 結果 |
| --- | --- |
| OS・仮想化 | Debian 13、Proxmox のカーネル 7.0 系、`lxc` |
| セッションの利用者 | root でない |
| systemd | PID 1 は systemd 257、`running` |
| 資源 | CPU 8、メモリ 32 GB、`/` の空き約 100 GB（`docs/test-host.md` の条件を満たす） |
| 道具 | git・gh・python3 3.13・flock・curl あり。GPU（nvidia-smi）なし（条件のとおり不要） |
| gh の認証 | 未認証 |
| claude | 2.1.332（利用者のホームの下に導入） |
| 入れ子の手がかり | AppArmor は unconfined。利用者の名前空間の作成は成功 |

## 2. V-6（コンテナの中の、root でない利用者の systemd と cgroup の制限）
| 項目 | 結果 | 判断 |
| --- | --- | --- |
| cgroup の版 | cgroup2。ルートの subtree_control に cpu・memory・pids | 制限に要る制御器はある |
| `user@<uid>.service` の委任 | `Delegate=yes`、`DelegateControllers=cpu memory pids` | **利用者のユニットに cpu・memory・pids を委ねる設定になっている** |
| 利用者の systemd（`systemctl --user`） | 今は使えない：`user@` は inactive、`/run/user/<uid>` が無い、linger なし、login の記録なし | linger を有効にすれば起動する見込み（**未確認**） |
| 対話なしの sudo | 使えない | 管理者の操作は、このセッションからはできない（別の方法で通さない） |
| 自分で linger を有効にする権限（polkit の `set-self-linger`） | 調べられない（`pkaction` が無い）。許されない見込み | **未確認** |
| 制限が実際に効くか（`systemd-run --user -p MemoryMax=…`） | **未実施**（利用者の systemd が無いため） | 下の利用者の操作の後に行う |

**結論（今の時点）**：LXC の設定（委任）は、root でない利用者のユニットに cgroup の制限を与えられる形になっている。**root での linger の有効化（利用者の操作）の後に、実際に効くかを確かめる。** 今の結果では、VM に替える必要は見えていない。

## 3. 次に確かめること（利用者の操作の後）
1. `systemctl --user is-system-running` が running になる。
2. `systemd-run --user --scope -p MemoryMax=64M <128 MB を取る小さい Python>` が、制限で止まる（OOM）。`-p CPUQuota=20%` の下の CPU の使用率。
3. ホストの再起動（コンテナの再起動）の後も、linger で `user@` が起動する。

## 4. `arh doctor`（#23 の (3)）：**未実施**
- 試験用の LXC のセッションに、公開のリポジトリ（PR #15 の枝）を一時の場所に取得して `python3 -I -m arh doctor … --offline --json` を流すよう依頼した。
- 結果：**`-I` では `arh` のパッケージが見つからない**（`-I` はカレントのディレクトリを読み込みの経路に入れない。G の指示の誤り）。そのセッションが `-I` なしで再実行しようとしたが、**そのセッションの自動の許可の判定で拒否された**。別の方法では通していない（F の条件のとおり）。取得した物と出力は片付け済み。
- **設計への入力**：`-I` で起動できる入口が要る。今の `python3 -m arh` は、カレントのディレクトリにある `arh` を読む前提で、漏えいの検査で採った「道具の絶対の場所を `-I` で起動する」形（R-SEC-7a）と合わない。案：道具の場所を自分で読み込みの経路に足す小さい起動の命令（例 `bin/arh`、`python3 -I <道具>/bin/arh doctor …`）を、#15・#16 の次の修正で足す。
- 次：利用者がそのセッションでの実行を承認する（3.5 節の G）か、上の起動の命令ができた後に、利用者の承認の下で流す。
