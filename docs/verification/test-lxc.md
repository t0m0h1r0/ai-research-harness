# 結合の試験用の LXC の確認（#23）

> **再起動の範囲の注（2026-12-02、ユーザーの指示その 35）**：この文書の試験用のホストでの「再起動」「ホストの再起動」は、全て**試験用の LXC の再起動**（物理のサーバの再起動ではない）。試験用の LXC は本番と同じ物理のサーバの上の別の LXC で、GPU を含む物理の資源を共有する。結果は「LXC の再起動の後の復帰」として読む（要求仕様 7.2 節）。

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

## 5. root での構築と試験（2026-11-29 17 時台。段 1〜4）
- 方法：試験用の LXC の **root 専用のセッション**が、ユーザーの承認（そのセッションの会話に貼った文。範囲は「#23 に所有者のアカウントで先に書かれ、URL が示された【G 基盤開発】の命令」と「この LXC の中」）の後に、#23 の「構築を始める」のコメントの命令を実行した。G は会話の記録を読んだ。**自動の許可の判定の拒否は 0 件。** そのセッションは返事・GitHub への書き込みをしていない。認証情報は読んでいない。
- 識別の値は書かない。

### 5.1 段 1：準備（`arh deploy` の os-users・layout の段の候補）
| 命令（root） | 終了 | 結果 |
| --- | --- | --- |
| `id arh-t1 >/dev/null 2>&1 \|\| useradd -m -s /bin/bash arh-t1`（arh-t2 も） | 0・0 | **arh-t1 は前から在った**（作成は飛ばされた。`users` の群）。arh-t2 は新しく作った |
| `loginctl enable-linger arh-t1 arh-t2` | 0 | `Linger=yes`、`State=lingering` |
| `install -d -m 700 -o $u -g $u <ホーム>/.config <ホーム>/.config/arh` | 0 | 中身は置かない（トークンはユーザーの操作） |
| `git clone -q --depth 1 --branch <枝> …ai-research-harness.git /opt/arh-tool`（と `/opt/arh-job`） | 0 | 版 26e892a（デプロイの入口）、7e110b7（job） |
| `install -d -m 755 /var/lib/arh/test`、役割ごとに `install -d -m 700 -o $u` | 0 | — |
| 群の確認（`id -nG`） | 0 | どちらも sudo・adm に無い（管理者の権限なし） |

**デプロイの管理者の段への入力**：os-users の段は、既にある利用者を信じない（管理者の群に無いこと・ホームの権限を確かめてから使う。合わなければ止めて報告）。

### 5.2 段 2：V-6 の残り
| 項目 | 結果 |
| --- | --- |
| `systemctl --user is-system-running`（linger の後） | **running**（3 節の 1 を確認） |
| `systemd-run --user --wait --pipe -p MemoryMax=64M …` | **失敗**：利用者の D-Bus（`dbus-user-session`）が無く、`/run/user/<uid>/bus` が無い。制限は未確認 |
| `systemd-run --user --wait -p CPUQuota=20% …` | 同じ理由で失敗 |

- `systemctl --user` と `systemd-run --user --no-block`（`arh job` の起動の形）は D-Bus なしで動く（私用の口を使う）。`--wait`・`--pipe` だけが D-Bus を要る。
- **設計への入力**：基盤は `--wait`・`--pipe` に頼らない（終わりは unit の状態から読む）。`dbus-user-session` を依存に入れるかは未決（入れれば `--wait` が使える）。

### 5.3 段 3：`arh job` で子まで止まるか
| 操作 | 結果 |
| --- | --- |
| `run --label v6kill -- sh -c 'sleep 300 & sleep 300 & wait'`（arh-t1） | 終了 0、systemd で起動 |
| 起動の後の子の sleep の数（数えるだけ） | 2 |
| `stop --unit <ジョブの ID>` | 終了 0 |
| 止めた後の子の sleep の数 | **0（子は残らない）**。記録は `ended`・`killed`・終了の状態 -15 |

### 5.4 段 4：`arh doctor`（`python3 -I /opt/arh-tool/bin/arh doctor … --offline --json`）
| 利用者 | 終了 | 数 | FAIL・UNKNOWN |
| --- | --- | --- | --- |
| root | 1 | PASS 11・WARN 10・FAIL 1 | GPU（`nvidia-smi`）なし（条件のとおり不要。U-3） |
| arh-t1 | 1 | PASS 10・WARN 9・FAIL 2・UNKNOWN 1 | GPU なし、claude が無い（役割の利用者には未導入。U-1）、claude の認証は確かめられない |

- WARN：版の未固定 6 件、論理 CPU 8 が設定の上限 32 より少ない、定期の起動（クラウド）がこのホストから見えない、**Remote Control のサーバ**（root で 1 件。この LXC の root のセッション自身と見られる）。
- **設計への入力**：この LXC の root のセッションは Remote Control のサーバとして数えられる。`arh dispatch` はここでは R-DEP-8 で起動を拒む（正しい動き）。役割の unit の確認は `systemctl start` で直接起こす。
- 片付け：doctor の出力は消した。ジョブの記録は `/var/lib/arh/test/arh-t1` に残る。

### 5.5 段 5：V-6 の残り（D-Bus を使わず、unit の後の状態から読む）
| 命令（arh-t1。`runuser … env XDG_RUNTIME_DIR=…`） | 結果 |
| --- | --- |
| `systemd-run --user --unit=arh-v6-mem -p RemainAfterExit=yes -p MemoryMax=64M -p MemorySwapMax=0 python3 -c "b=bytearray(128*1024*1024)"` | `Result=oom-kill`、`ExecMainStatus=9`、`MemoryPeak` は 64M ちょうど |
| `systemd-run --user --unit=arh-v6-cpu -p RemainAfterExit=yes -p CPUQuota=20% python3 -c <5 秒の計算>` | `CPUUsageNSec` は約 1.00 秒 |

**V-6 の結論**：**この LXC で、root でない利用者の unit に cgroup の制限（メモリ・CPU）が効く。VM に替える必要はない。** 残り：コンテナの再起動の後の linger（3 節の 3。ユーザーの判断で行う。未実施）。

### 5.6 段 6：デプロイの入口（`--prefix` の下だけ。root）
| 実行 | 終了 | 結果 |
| --- | --- | --- |
| `arh deploy … --offline --dry-run` | 1 | 前提の確認の FAIL（GPU なし）。**何も書かない** |
| `arh deploy … --offline` | 1 | 前提の確認（arh doctor の FAIL）で止まる（設計どおり） |
| `arh deploy … --offline --skip-doctor`（1 回目） | 3 | layout「作った 58、同じ 0」。研究は開始しない（動作の確認の 6 項目は NOT RUN） |
| 同じ（2 回目） | 3 | layout「作った 0、同じ 58」：**冪等** |

展開先の下は 59 個、誰でも書けるものは 0。

### 5.7 段 7：判定の unit（PR #30。偽の claude）
- 雛形の `@…@` は全て埋まった（`unfilled=0`）。`role-record init` は終了 0。
- **7-1〜7-4：本体が失敗**（終了 2）。雛形の `--stderr %h/…` が、**system の unit では `%h` が `User=` の利用者ではなくサービスの管理者のホーム**になり、役割の利用者が書けなかった。→ 雛形を `LogsDirectory=arh-role-%i`（0700、systemd が役割の利用者の所有で作る）と `%L` に替えた（PR #30、73cde1b）。段 8 でやり直す。
- **7-5：記録が無ければ `ExecStartPre` が拒み、claude は呼ばれず、記録も保留も作られない**（開始が拒まれた後の `ExecStopPost` は記録を変えない。de9d431 の直しが効いた）。

### 5.8 段 8：判定の unit のやり直し（73cde1b。`LogsDirectory=` に直した版）
| | 結果 |
| --- | --- |
| 8-1 | unit は success・終了 0。記録・保留は root の所有（0644）、`session` は arh-t1 の所有の 0600、ログの場所 `/var/log/arh-role-a` は arh-t1 の所有の 700、**本体は役割の権限**（`uid_is_root=false`）。**ただし記録は failed** |
| 8-2 | 2 回目の起動に `--resume`（会話の続き）。記録は failed |
| 8-3 | 記録は failed、**保留なし**（設定と違うモデルを見逃した） |
| 8-4 | 保留が無いので起動した（8-3 の結果による） |
| 8-5 | 記録が無ければ `ExecStartPre` が拒み、claude は呼ばれず、記録も保留も作らない |

**原因**：journal の出力が欠けた。起動の ID で後から読んだ行の数は 8-1：20005（結果の行あり）、8-2：17495（結果なし）、8-3：0、8-4：16684。journald は「22515 行を抑制した」と記録した（unit に `LogRateLimitIntervalSec=0` を指定していた。journald の設定は既定のまま）。8-1 は後から全ての行が揃ったのに failed なので、`ExecStopPost` の時点で行が届いていなかった。長い行は 49152 字で分けられた（つなぎ直しで読めた）。

**確かめたこと**：`+` の段は管理者の権限、本体は `User=` の権限。`ExecStopPost` に終わり方の環境の変数が渡る。会話の ID のファイルの所有と権限。開始が拒まれた後の `ExecStopPost` は記録を変えない。

**判定の設計の誤り 2 つ**（PR #30、950048f。設計の文書は PR #12、0c18ddf）：
1. journal は出力の正本にならない → 本体の標準出力を `StandardOutput=append:<state>/<r>/out/stream.jsonl` に（systemd が管理者の権限で開く。書き込みは同期。`out` は 0700）。
2. 出力が欠けた起動を保留にしていなかった（R-SAFE-1 に反する）→ 初期化の行が無い、または時間切れでないのに結果の行が無ければ、失敗でも保留。

段 9 で、直した版を同じ形で確かめる。

### 5.9 段 9：直した版で同じ確認（950048f。`StandardOutput=append:`、不完全な出力の保留）
準備：`out` は root の 700、`StandardOutput=append:<state>/%i/out/stream.jsonl`、雛形は全て埋まった。

| | 結果 | 期待との一致 |
| --- | --- | --- |
| 9-1 | unit は success。記録は **completed・失敗 0**、保留なし。`record.json` は root の 0644、`session` は arh-t1 の 0600、**出力のファイルは root の 0600 で 20,003 行**（欠け・分割なし）、**役割の利用者は出力のファイルを読めない**。本体は役割の権限 | 一致 |
| 9-2 | completed・失敗 0。`--resume` あり。出力は 20,003 行（前回と混ざらない） | 一致 |
| 9-3 | 設定と違うモデル → failed・失敗 1、**保留**（「設定と違うモデルが使われた」） | 一致 |
| 9-4 | 保留の間は `ExecStartPre` が拒む（終了 1）。claude は呼ばれない。記録は 9-3 と同じ | 一致 |
| 9-5 | 記録が無ければ拒む。claude は呼ばれない。記録も保留も作らない | 一致 |

**判定の unit の結論（実機）**：記録を書く段だけが管理者の権限で動き、本体は役割の権限で動く。出力の正本は判定の側のファイルで、欠けない。モデルの不一致・保留・記録が無い場合の扱いは設計どおり。
- C の判定への対応（PR #30 の 669b91d）は 5.10 節で実機で確かめた。**未確認**：`arh dispatch` の本体から unit を起こす流れは、この LXC では R-DEP-8（root のセッションが Remote Control のサーバ）で拒まれるので未実施。コンテナの再起動の後の linger。
- 残っている物（片付けは保留。以後の試験で使う見込み）：試験の利用者 arh-t1・arh-t2 と linger、`/opt/arh-tool`・`/opt/arh-job`・`/opt/arh-dispatch`・`/opt/arh-fake`、`/var/lib/arh/test`、`/etc/systemd/system/arh-role@.service` と drop-in、`/var/log/arh-role-a`。片付けの命令は #23 に書いてある。

### 5.10 段 10：C の判定への対応（669b91d）の実機の確認
`arh dispatch` は動かさず、判定の内部の読み取りだけの関数 `build_state` を、実際の unit の状態と役割の鍵で呼んだ（起動しない。R-DEP-8 は緩めない）。

| | 結果 | 期待との一致 |
| --- | --- | --- |
| 10-1 | 1 回の起動で completed・失敗 0。判定は `idle` | 一致 |
| 10-2 | arh-t1 が役割の鍵を `flock` で持つ間（attach の模擬）、判定は **`running`**。その間に unit を起こすと本体は **75** で終わり、**記録は変わらず**（ハッシュが同じ）、保留なし。鍵を放すと `idle` | 一致 |
| 10-3 | 利用枠（解除の時刻は 1 時間後）：記録は `rate_limited`・失敗 0。判定は今 `reset_passed: false`、1 時間後 `true` | 一致 |
| 10-4 | 利用枠（解除の時刻なし）：記録の `resets_at` は null。判定は**終わりの時刻 + 5 時間**を解除とみなす（今 `false`、5 時間後 `true`） | 一致 |
| 10-5 | 出力の場所が無い：起動は失敗（終了 1）、記録は変わらず、判定は **`unknown`** | 一致 |

**10-5 で分かったこと**：`StandardOutput=append:` は全ての `Exec*` の行に効くので、出力の場所が無いと、`ExecStartPre` も `ExecStopPost` も**起動する前に**失敗する（journal に `Failed to set up standard output`、`status=209/STDOUT`）。記録が変わらないのは「終わりの段が開始の記録の無さを見た」からではなく、記録の段が動かないから。保留も作られない。分かるのは、判定の `unknown` と、unit の 209 だけ → 判定が `unknown` を続けて報告する（R-ORC-5：不明が 3 回で報告）ことで運用者に届く。


### 5.11 段 11：案 C（判定の `--dry-run` を実際の unit の状態と試験のキューで。R-DEP-8 は緩めない）
| | 結果 | 期待との一致 |
| --- | --- | --- |
| 11-1 | 初期の記録・unit は停止：a は `(True, queue-changed)`、`launched` は `dry-run`（起動しない）。ほかの役割は記録が無いので `session-unknown` | 一致 |
| 11-2 | 役割の鍵が使われている：a は `(False, running)` | 一致 |
| （書き込み） | **dry-run が判定の鍵のファイル `locks/dispatch` を初回に作った**（記録・保留・会話の ID は書いていない） | **不一致** → dry-run は鍵のファイルが無ければ作らないように直した（PR #30、fa3d2ed） |
| 11-3 | unit が動作中：a は `(False, running)`。unit は success で終わった | 一致 |
| 11-4 | 起動ありの `arh dispatch`：終了 3、**「既存の Remote Control のサーバが動いている」で拒否**、起動 0、書き込み 0 | 一致（R-DEP-8 が実機で働く） |

**残る隙間**：判定が `pending` を書いて `systemctl start` で unit を起こす受け渡しは、この LXC では R-DEP-8 で（正しく）拒まれるので、単体の試験だけ。#23 の 1 回の機会（案 A：Claude のセッションを止めた間に timer で判定を動かす）で確かめる（ユーザーの合図を待つ）。


### 5.12 段 12・13：判定から unit を起こす流れ（案 A）と、再起動の後の linger
ユーザーの合図（#23 の B の 21:11）の後に段 12 を仕掛け（21:13:22 UTC、timer は 21:33:23 UTC）、ユーザーがコンテナの再起動と root 専用のセッションの再開を済ませた後（B の 23:31）に段 13 を読んだ。自動の許可の判定の拒否は 0 件。

| 項目 | 結果 | 期待との一致 |
| --- | --- | --- |
| 判定の報告（timer は 21:34:01 に動き、終了 3） | **R-DEP-8 で拒否**：「既存の Remote Control のサーバが動いている」。起動 0 | **不一致**（安全側の結果）。timer の時刻に、この LXC の Claude のセッションがまだ動いていた。判定が unit を起こす受け渡しは**確かめられていない** |
| 役割 a の記録 | `initial` のまま | 不一致（拒否の結果） |
| 出力のファイル | 20,003 行 | **証拠にならない**（段 11 の 11-3 の名残） |
| linger（再起動の後、ログインなし） | `Linger=yes`、`user@` は active、`/run/user/<uid>` あり、`is-system-running` は running | **一致** |
| 再起動の前のジョブ（`reboot`） | `alive: false`、終わり方は **`killed`** | **一部の一致**（期待は `interrupted`） |

**分かったこと**
- 安全装置（R-DEP-8）は、自律の起動の時刻に既存のセッションが残っていれば、本当に起動を拒む（拒否の報告を残し、何も書かない）。
- 停止の時に systemd が利用者の unit に SIGTERM を送り、ジョブはそれを受けた子の終わりを `killed` と記録する。**再起動による中断と、運用者の意図した停止を区別できない** → #27 に足す（案：SIGTERM を受けた時に系が停止中〔`systemctl is-system-running` が `stopping`〕なら `interrupted` と記録する）。
- 段 13 で、root 専用のセッションは、書いた命令に加えて、前の起動の journal を読む命令（読み取りだけ）を自分で動かした（timer の起動と終了の時刻の確認）。#23 に先に書いていない命令である。


### 5.13 段 14：本物の計算機への展開と管理者の段（`arh deploy --system` → `arh deploy-admin`、main 78856bb）
`--python`（既定の系の python）・`--enable-timer`・`--no-lease` は使わず、前提の検査は `--skip-doctor --offline`（GPU なし）。root 専用のセッションは、書いた命令だけを 1 つの bash で動かした。自動の許可の判定の拒否は 0 件。**14-1〜14-8 の全てが期待どおり。**

| | 結果 | 期待との一致 |
| --- | --- | --- |
| 14-1 `deploy --system`（既定） | dry-run、失敗なし、`/etc/arh` は作られない、終了 3 | 一致 |
| 14-2 `--apply` | prefix・inspect・apply・verify が全て成功、layout は「作った 70」、**役割のホームは作らない**、終了 3（研究を開始しない） | 一致 |
| 14-3 `deploy-admin --dry-run` | 5 段とも計画どおり（os-users 15・ownership 15・trust 0・units 8・scheduling 4 の操作）、timer は実機の状態（`not-found`） | 一致 |
| 14-4 `deploy-admin` | 5 段とも済み、**timer は `disabled`**、終了 0 | 一致 |
| 14-5 確かめ | `arh-orch`・`arh-a`・`arh-g` は自分の群だけ（管理者の群に無い）。`<state>`・`locks`・`gpu`・`a`・`out`・`record.json`・`local.toml` は root（`out` は 700、ほかは 755・644）、`dispatch` は `arh-orch` の 755、`a/jobs` は `arh-a` の 755、作業の場所 `/srv/…/a` は `arh-a` の 700。役割の unit は `User=arh-%i`・**`ExecStart=/usr/bin/python3.13 -I …`（系の python の実体の絶対パス）**、drop-in に作業の場所。判定の unit は `User=arh-orch`。timer は `disabled`、polkit の規則は root の 644 | 一致 |
| 14-6 `deploy-admin` の 2 回目 | 操作は scheduling の段の 1 つだけ（毎回の `daemon-reload`。役割の unit の段では呼ばない作り）、timer は `disabled` | 一致 |
| 14-7 `deploy --system --apply` の 2 回目 | 全て成功、layout は「作った 0、同じ 68」 | 一致 |
| 14-8 偽の claude で役割 a の unit | 起動の終了 0、unit は success、**記録は `ended completed 0`**、出力は 20,003 行、`session` は `arh-a` の 600 | 一致：展開した場所で、役割の利用者が自分の作業の場所に入って動く |

**数の食い違いの説明**（そのセッションの指摘。コードから）：1 回目の計画には、まだ無かった途中の親 `/etc/arh`・`/srv/arh` の 2 つが入る（「作った 70」。`find` で数えた 3 つの場所の外）。2 回目はこれらが既にある系のディレクトリになるので計画に入らない（70 − 2 = 「同じ 68」）。`find` の 69 は、その 68 に展開の完了の印 `.arh-deployed`（計画の物でない）を足した数。

**残った物**：利用者 `arh-orch`・`arh-a`〜`arh-g`、`/etc/arh`・`/var/lib/arh/basilisk-cupy`・`/srv/arh/basilisk-cupy`、unit（timer は無効）と polkit の規則、`/opt/arh-tool14`。段 7〜11 で手で置いた `arh-role@.service` は、展開した版（`User=arh-%i`）に置き換わった（偽の claude への `PATH` の drop-in は残る）。


### 5.14 段 15：`arh job` の実機の試験（**実行されず**。書き直しの段 15b を #23 に置いた）
root 専用のセッションの、Claude Code の組み込みの安全の確認が、命令の全体を止めた。**何も実行されていない**（利用者・ファイル・unit の変化なし）。そのセッションは回避・書き換え・分割をせずに止まり、事実と選択肢（A：ユーザーが承認、B：G が書き直す）を返した。

| | 結果 | 期待との一致 |
| --- | --- | --- |
| 15-1〜15-6 | 未実行 | **確かめていない**（一致・不一致のどちらでもない） |
| 止められた行 | `sh -c` の中で、変数のパスに `rm -rf '$W'` を使う行（作業の場所の作り直し） | — |
| 理由（安全の確認の文の要旨） | `sh -c` の文字列の中の `rm` は、消す範囲を確かめられない。読んだ上でだけ承認する | — |

**原因**：G の命令の作りの誤り（消さなくてよい所で、変数のパスを消していた）。**直し**：段 15b（#23 の issuecomment-7264784239）。止められた形を言い換えて通すのでなく、**消す操作そのものを無くした**：作業の場所は毎回 `mktemp -d` で新しい一意の場所を作る。ほかの命令と期待は段 15 と同じ（加えて `work_created=yes`）。段 15b は F に知らせてから送る。

### 5.15 段 15d：`arh job` の実機の試験（段 15・15b・15c の後。main 01db1e9）
段 15 は `sh -c` の中の `rm -rf` で止められ（5.14）、段 15b は取り下げ、段 15c は C・E の指摘で段 15d に直した（#23）。段 15d は B の要件 5 つ（作業の場所の作成の失敗で中断、パイプラインを含む失敗の検出、SHA の固定と照合、上限つきの状態の確認、識別の値の無い結果の形式）を満たす形で、C・E の OK と F の承認の後に、**ユーザーが root 専用のセッションに渡し**、そのセッションが書かれたとおり 1 回で実行した。拒否 0 件、中断なし。結果は G が読み取りだけで読み、**報告の JSON の sha256 をホストの出した値と照らして一致**を確かめた（issuecomment-7269204029）。

| 場合 | 観測 | 期待との一致 |
| --- | --- | --- |
| 15-1 写しの中の実行 | `ended completed 0`、`out=v1`（投入の後に v2 にしても写しの v1） | 一致 |
| 15-2 メモリの上限（64M で 256M） | `ended killed -9` | 一致（子が SIGKILL） |
| 15-3 `stop --unit` | 子 2 → 0、`stop_exit=0`、`ended stopped -15` | 一致（PR #50 の `stopped` が実機で出た） |
| 15-4 GPU の鍵 | 2 つ目は `gpu-busy`、1 つ目は `completed` | 一致 |
| 15-5 環境の受け渡し | `completed`、`threads=1`、`same_python=yes` | 一致（`same_python` は `PATH` の受け渡しの確認にならない：E の注意。受け渡しの確認は `threads` の範囲） |
| 15-6 投入し直しの拒否 | 終了 3 | 一致 |
| 残った子 | 0 | 一致 |

**分かったこと**：`arh job` の実機の振る舞い（写しの中の実行、メモリの上限、unit の停止で子まで止まること、GPU の鍵、投入し直しの拒否、停止の記録 `stopped`）は、この版で期待どおり。`env -i` の空の環境でも利用者の systemd に届いて投入できた。**未確認**：再起動での `interrupted`（#27、次の再起動の機会）、`PATH` の受け渡し、包むプロセスごと止まる形（`running … False`）の実機での出方（C の狭い窓の注意。今回は全て `ended …` の形）。

## 6. 設計への入力のまとめ（この LXC の結果から）
| 結果 | 入力 | 反映 |
| --- | --- | --- |
| 既にある利用者がいた | os-users の段は既にある利用者を信じない（群・ホームの権限を確かめる） | デプロイの管理者の段（未実装）で |
| 利用者の D-Bus が無い | `systemd-run --wait`・`--pipe` に頼らない | `arh job` は `--no-block`（済み） |
| root のセッションが Remote Control のサーバに数えられる | 試験用のホストでは `arh dispatch` が R-DEP-8 で拒む | 正しい動き。unit は直接起こして確かめた |
| system の unit の `%h` は管理者のホーム | 役割の書き先は `LogsDirectory=` | PR #30（73cde1b） |
| journal は遅れ・抑制で欠ける | 出力の正本は `StandardOutput=append:` のファイル | PR #30（950048f）、設計 PR #12（0c18ddf） |
| 出力が欠けた起動で、設定と違うモデルを見逃した | 不完全な出力は失敗でも保留 | PR #30（950048f） |
| 開始が拒まれた後も `ExecStopPost` が動く | 開始の記録の無い終わりは記録を変えない | PR #30（de9d431） |
| dry-run が判定の鍵のファイルを作る | dry-run は何も作らない | PR #30（fa3d2ed） |
| root 専用のセッションへの命令で、`sh -c` の中の `rm -rf` が安全の確認に止められた | 試験の命令は消す操作を使わない（一意の新しい場所を作る）。拒否は回避しない | #23 の段 15b |
| 再起動の前のジョブが `killed` と記録される | 系の停止による中断を `interrupted` と区別する | #27（未実装） |
| 出力の場所が無いと、記録の段も含め全ての `Exec*` が 209 で失敗する | 判定は出力の場所が無ければ `unknown`（不明の報告で運用者に届く）。場所はデプロイが作る | PR #30（669b91d）。デプロイの管理者の段で作る（未実装） |
