# 設計（初版）

- 版：0.1（2026-11-29、G 基盤開発が起草。**C の設計レビュー前**。未確認の公式の機能の挙動に依存する箇所は「要確認 V-n」と書き、10 節の実機の試験で確かめてから確定する）
- 対応する要求：[requirements.md](requirements.md)

## 1. 方針
1. **GitHub がタスクの正本、systemd が常駐・排他・復帰の正本、Claude Code の CLI が LLM の実行。** 自作するのは、その間をつなぐ小さいプログラム（`arh`）だけにする（REQ-NF-1、2）。
2. **役割 = OS の利用者。** 役割ごとに root でない利用者を作り、ホームディレクトリを分ける。これで、作業ディレクトリ、Claude の自動の記憶と会話の履歴（`~/.claude`）、実行環境、認証情報の読み取りが、OS の権限で分かれる（REQ-SEC-1〜3）。Claude Code の設定による分離（`autoMemoryDirectory` など）より、OS の分離を先に置く。
3. **起動は「判定（安い）→ 実行（高い）」の 2 段。** 判定は LLM を使わない通常のプログラムで行い、実行は systemd のユニットとして 1 役割 1 本に限る（REQ-ORC-2〜4）。
4. **モデルは起動のたびに明示して、応答で確かめる。** 設定の継承や作成時の値に頼らない（REQ-MDL）。

## 2. 全体の構成
```
運用者（SSH / Mac・iPhone のアプリ）
   │  arh status / attach / start / stop …          Remote Control（人の確認・指示、7 節）
   ▼
ホスト（root：deploy・update だけ）
 ├─ /etc/arh/<project>/            設定（root の所有、役割は読むだけ）
 │    project.toml                 プロファイルから生成した、検証済みの設定
 │    roles/<r>/settings.json      役割ごとの Claude Code の設定（--settings で渡す）
 │    secrets/                     認証情報（0640、役割のグループだけが読める）
 ├─ systemd
 │    arh-dispatch.timer → arh-dispatch.service   （利用者 arh-orch：判定だけ。LLM を起動しない）
 │    arh-role@<r>.service                        （利用者 arh-<r>：1 回の起動 = 1 ターン）
 │    arh-job-<id>（役割の利用者の transient unit）  長時間の計算（6 節）
 ├─ /srv/arh/<project>/<r>/        役割の作業ディレクトリ（研究のリポジトリのクローン、venv）
 ├─ /srv/arh/<project>/shared/     読み取り専用の共有物（参照用のソルバーのビルドなど）
 └─ /var/lib/arh/<project>/        状態（会話の ID、最後のキューの要約、起動の記録、利用枠の停止の時刻）
GitHub：研究のリポジトリ（Issue・PR・ラベル = キュー、稼働の権利 = 8 節）
```

## 3. 方式の比較：Remote Control を維持する方式と、CLI による条件付きの実行の方式
現行は、1 つの `claude remote-control`（tmux の中）が全てのセッションを同じ作業ディレクトリに作り、セッション間の連絡と定期の起動はクラウドの機能（`send_message`、scheduled tasks）で行っている（研究のリポジトリ #255 の調査）。

| 観点 | (R) Remote Control を維持 | (C) CLI の条件付きの実行 | 本設計 |
| --- | --- | --- | --- |
| 条件付きの起動（REQ-ORC-2） | 定期の起動は、仕事の有無にかかわらずモデルを起こす。起動の前の検査の公式の機能は無い | 判定のプログラムが `gh` でキューを見て、仕事があるときだけ `claude -p --resume` を起動 | (C) |
| モデルの固定（REQ-MDL） | `remote-control` に `--model` は無い（2.1.332 の `--help` で確認）。`--settings` のファイルは起動の時に 1 回だけ読まれ、作られる全てのセッションに共通。役割ごとのモデルには、役割ごとのサーバが要る。作られたセッションに設定の `model` が効くかは **要確認 V-1** | 起動のたびに `--model <完全な ID>` を渡す。応答のモデルを出力（stream-json）で確かめられる（**要確認 V-2**） | (C) |
| 重複の防止（REQ-ORC-4） | 同じセッションへの同時の指示を防ぐ公式の機能は、文書に無い | systemd のユニット（同じインスタンスは同時に 1 つ）と `flock` | (C) |
| 再起動からの復帰（REQ-REC-1） | 公式の文書に記載が無い。ネットワークの断が約 10 分で終了。tmux も自動起動しない | systemd の timer（`Persistent=true`）。会話は `--resume` で続く | (C) |
| 利用枠の停止の検出（REQ-RES-3） | セッションが止まっても、外から分からない（実例：約 1 時間 45 分の停止） | 終了の状態と出力から検出し、解除の時刻まで判定を止める（**要確認 V-3**） | (C) |
| 人の確認・指示（REQ-ORC-7、OPS-4） | アプリから見える・指示できる | 端末（SSH）からだけ | (R) を併用（7 節） |
| 公式の機能だけで済む量 | 多い（ただし上の欠けを自作で補えない） | 判定のプログラムを自作 | — |

**結論（案）：自律の起動は (C)、人の確認・指示は (R) を役割ごとに必要なときだけ使う併用。** 同じ会話を (C) と (R) が同時に動かさないよう、`attach` は役割のロックを取る（7 節）。この結論は V-1〜V-5 の結果で見直す。

## 4. 起動の判定（`arh dispatch`）
systemd の timer で数分ごと（既定 5 分）に、利用者 `arh-orch`（Claude の認証情報を持たない。GitHub は読み取りの権限だけ）が実行する。

1. **稼働の権利**（8 節）を持っていなければ、何もしない。
2. 役割ごとに、設定の**起動の条件**を評価する。条件の材料は、ラベルと状態と更新の時刻だけ（REQ-ORC-6。本文の文言は見ない）。
   - `queue`：`owner:<r>`（C・E は `needs:<r>` も）の開いている Issue・PR の一覧の**要約**（番号・ラベル・更新の時刻のハッシュ）が、前回の起動の後に変わった。
   - `job_done`：その役割のジョブが終わった（6 節の終了の記録）。
   - `resume_after_limit`：利用枠で止まった起動の、解除の時刻が過ぎた。
   - `heartbeat`：最後の起動から一定の時間（役割ごと。**B・D は設定しない**）が過ぎ、かつキューに `status:doing` がある。
   - `manual`：運用者の `arh start <r>`。
3. 起動するなら `systemctl start arh-role@<r>.service`。既に動いていれば systemd が二重に起動しない。起動の理由を記録に書く。
4. 利用枠の停止の時刻の中なら、優先度の低い役割から控える（設定の `priority`）。

キューが空のとき、B・D は 1 回も起動しない（AC-07）。

## 5. 役割の起動（`arh-role@<r>.service`）
利用者 `arh-<r>` で、作業ディレクトリ `/srv/arh/<project>/<r>/` で、次を 1 回実行する（`Type=oneshot`、`RuntimeMaxSec`、`CPUQuota`・`MemoryMax` は設定から）。

```
flock -n /run/arh/<project>/role-<r>.lock \
  claude -p "<定型の起動の指示>" \
    --resume <保存した会話の ID>  # 初回は付けない。出力の session_id を保存する
    --model <完全な ID> --effort <設定> \
    --settings /etc/arh/<project>/roles/<r>/settings.json \
    --permission-mode dontAsk \
    --output-format stream-json --verbose
```
- 定型の起動の指示：役割の名前、規約の正本（研究のリポジトリの `docs/operations.md`）の参照、起動の理由（`queue` と変わった番号など）。指示の内容は GitHub にある（REQ-ORC-5）。
- **モデルの検査**：出力の最初の初期化の記録のモデルと、終わりの使用量の記録のモデルが、設定と一致するかを確かめる（**要確認 V-2**。補助の処理に別のモデルが使われる場合の扱いを含む）。不一致なら、記録して、その役割の自動の起動を止め（`/var/lib/arh/<project>/<r>/hold`）、`status` に出す。代替のモデル（`--fallback-model`）は渡さない（REQ-MDL-2）。
- **利用枠**：終了の記録から利用枠・レート制限を判別し、解除の時刻を保存する（**要確認 V-3**）。
- **権限**：`dontAsk`（許可の一覧に無い操作は拒否）＋ 役割ごとの `permissions`（書いてよい場所を Edit・Write の規則で限る。危険な Bash（`pkill -f` など）を deny）＋ Bash の sandbox。最終の境界は OS の利用者の権限（Bash の規則は文字列の照合で、安全の境界ではない）。**要確認 V-4**。
- 会話の履歴が消えた場合（`--resume` が失敗）：新しい会話で起動し、起動の指示に「GitHub のキューと規約から状態を再構成すること」を入れる（REQ-REC-2）。

## 6. 長時間の計算と資源（`arh job`、`arh lock`）
- `arh job run [--gpu] [--cpus N] [--mem M] [--timeout T] -- <コマンド>`：役割の利用者の systemd（`systemd-run --user`、利用者の linger を有効にする）の transient unit として起動する。unit 名 = ジョブの ID（`arh-job-<r>-<日時>-<短いハッシュ>`）。起動の前に、作業ツリーの写し（`git worktree` か、コミットの固定）と、コミット・コマンド・環境の記録を残す。会話が終わっても止まらない（REQ-JOB-1、2）。
- `arh job stop <ID>`：unit 名で止める。名前の一致による停止はしない（REQ-JOB-3）。
- GPU：`--gpu` のジョブは `/run/arh/locks/gpu` の `flock` を取ってから動く。性能の測定は `--gpu-exclusive`（ほかの GPU のジョブが無いことを確かめて占有）。マージは `arh lock merge -- <コマンド>`。
- 終了のとき、終了の記録（`/var/lib/arh/<project>/<r>/events/`）を書く → 判定の `job_done`。
- ホストの再起動の後：実行中だったジョブは「中断」として記録し、役割を起こす（再開は、ジョブの逐次の書き出しを使って役割が判断する）。

## 7. 人の確認・指示（`arh status`、`arh attach`、Remote Control）
- `arh status`：読み取りだけ。役割ごとのモデルの一致、最後の起動（日時・理由・結果）、キューの件数、ロック、停止（hold・利用枠）、ジョブ。
- `arh attach <r>`：役割のロックを取り、その役割の利用者で `claude --resume <会話の ID>` を対話で開く（SSH から）。ロックの間、判定は起動しない。
- Mac・iPhone：`arh attach <r> --remote` で、同じ会話を Remote Control つきで開く（`claude --resume <ID> --remote-control <名前>`。**要確認 V-5**：CLI で続けた会話を、アプリから続けられるか）。B への指示は、B の会話をこの形で開くか、GitHub の Issue に書く（B の起動の条件 `queue` が拾う）。

## 8. 障害復旧・移行
- 再起動：timer は `Persistent=true`。状態は `/var/lib/arh` と GitHub にあり、プロセスに無い。
- **稼働の権利（lease）**：研究のリポジトリの専用のブランチ（例：`arh-lease`）の 1 つのファイルに、保持者（デプロイのときに乱数で作るホストの別名。ホスト名は使わない）と期限を書く。更新は `git push --force-with-lease=<ブランチ>:<読んだコミット>` による比較と交換（同時の更新の片方だけが成功する）。判定のたびに更新し、期限の切れていないほかの保持者がいれば起動しない（REQ-MIG-2）。移行は `arh migrate release`（旧）→ `arh migrate acquire`（新）。旧ホストに到達できない場合は、期限の切れを待つ（U-6）。**C の監修の重点**：期限の長さと時計のずれ、更新の失敗のときの安全側の動作（起動しない）。
- バックアップ（`arh backup`）：役割ごとの `~/.claude`（会話の履歴・記憶）、`/var/lib/arh`、作業ディレクトリの未コミット・未 push の差分（`git stash` ではなく、差分と未追跡のファイルを書き出す）、ジョブの出力の索引。暗号化してホストの外へ（置き場所は運用者が決める。public のリポジトリには置かない）。
- 認証の失効：判定の段で `claude` の認証の状態と `gh auth status` を確かめ、失効なら全ての起動を止めて `status` に出す。

## 9. 設定ファイル
- 形式は TOML（Python 3.11 以上の標準ライブラリ `tomllib` で読める。初回のデプロイの前に追加の依存が要らない。REQ-CFG-2）。
- `profiles/<project>/project.toml`：プロジェクト・リポジトリ・役割・起動の条件・資源・依存の版。秘密は種類と置き場所の名前だけ（REQ-CFG-5）。例：[profiles/basilisk-cupy/project.toml](../profiles/basilisk-cupy/project.toml)。
- **正本の一本化（REQ-CFG-6）**：役割の責務・規約の文章は研究のリポジトリの `docs/operations.md` が正本で、プロファイルは参照（パス）だけを持つ。役割のモデル・権限・起動の条件は機械が読む値なので、プロファイルが正本。**`docs/operations.md` にもモデルの構成が書かれているため、二重の管理になる**。案：`arh doctor` が両者の一致を検査する（不一致を警告）。最終の形は、研究のリポジトリの規約の担当（B）と決める（未決 Q-1）。

## 10. 実機の試験で確かめる公式の機能（V）
現行の研究のセッションを止めない方法（別の利用者・別のディレクトリ・短い試験・安いモデル）で行う。結果は `docs/verification/` に、確かめた Claude Code の版と一緒に記録する。

| 番号 | 確かめること | 判断に使う節 |
| --- | --- | --- |
| V-1 | `remote-control --settings` の `model` が、作られたセッションに効くか | 3 |
| V-2 | `-p --output-format stream-json` の出力から、実際に応答したモデルを読めるか。補助の処理（要約など）の別のモデルの現れ方 | 5 |
| V-3 | 利用枠・レート制限に達したときの、終了の状態と出力（解除の時刻を読めるか） | 4、5 |
| V-4 | `--permission-mode dontAsk` と `--settings` の `permissions`・`sandbox` の組で、許可の外の書き込み・コマンドが拒否されるか | 5 |
| V-5 | `-p --resume` で続けた会話を、`--remote-control` つきの対話で開き、アプリから続けられるか。`remote-control --session-id` との関係 | 7 |
| V-6 | LXC の中で、root でない利用者の `systemd --user`（linger）と cgroup の制限（`CPUQuota`・`MemoryMax`）が効くか | 5、6 |
| V-7 | 長期のトークン（`claude setup-token`）を、役割の利用者の環境の変数で渡して `-p` が動くか。会話の ID ごとの保存の場所 | 5、8 |

## 11. 段階の計画
| 段階 | 内容 | 終わりの条件（試験） |
| --- | --- | --- |
| M0 | 要求仕様・設計・設定の形・`arh doctor`（読み取りだけの検査）・`arh config check` | C の設計レビュー、E の要求の試験可能性のレビュー。`doctor` の単体試験 |
| M1 | 1 ホスト・1 役割の条件付きの起動（試験用のリポジトリ、安いモデル）：判定、`arh-role@`、モデルの検査、ロック、記録 | 空のキューで起動 0 回、ラベルの変化で起動 1 回、同時の起動で 1 回 |
| M2 | 役割の分離と `deploy` の冪等化（利用者・ディレクトリ・venv・設定・認証情報） | 2 回目の `deploy` の差分が無い。C・E の利用者から A の領域への書き込みの拒否 |
| M3 | ジョブ・GPU のロック・利用枠・再起動からの復帰 | 異常系の試験（E） |
| M4 | バックアップ・復元・移行・稼働の権利 | 2 ホストで二重の起動が起きない |
| M5 | 新しい VM か LXC でのデプロイの試験、現行環境との比較、利用者の手順書と 1 回のデプロイの指示 | AC-01〜13 |

## 12. 未決の事項
- Q-1 役割のモデルの構成の正本（9 節）。
- Q-2 役割ごとの GitHub の認証情報（同じアカウントの 1 つのトークンでは、C・E が main に push できないことを技術的に担保できない。ブランチの保護・GitHub App・アカウントの分離の比較が要る）。
- Q-3 M1 以降の試験用の GitHub のリポジトリ（研究のリポジトリでは試験しない）と、試験用のホスト（新しい LXC か VM）の用意。どちらも運用者の操作が要る。
- Q-4 現行の環境（Remote Control の 1 本のサーバ）からの切り替えの手順と時期（REQ-DEP-6）。
