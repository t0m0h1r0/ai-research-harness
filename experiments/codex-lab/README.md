# Codex 5役の隔離Lab

Linux x86_64、CPython 3.13、GNU coreutils・tar、curl、git、flock、bash が必要。
信頼できる完全なコミットIDを指定して checkout --detach し、リポジトリ直下から実行する。

    bash experiments/codex-lab/verify
    bash experiments/codex-lab/install "$HOME/lab"

verify は一時領域で新規構築2回、再適用、状態保持、改変時の停止と模擬試験を行う。
install は専用の未作成ディレクトリを指定する。再適用時は同じ版・同じ配布物を確認し、差異があれば停止する。
別版への更新は別ディレクトリに構築する。稼働中の領域に上書きしない。
依存物は Codex CLI 0.180.0、同梱 bwrap、websockets 15.0.1。取得元の可用性に依存する。
MANIFEST は配布ファイルの内容を比較する。OS、権限全体、動的な状態、モデル応答は比較対象外。

構築時はログイン、会話作成、サービス起動、SSH設定変更をしない。
実運用には専用ユーザー、名前空間の利用許可、専用の CODEX_HOME（構築先/home）での認証が別途必要。
既存会話を復元する場合は停止時に保護して別管理した home と remote-lab/state を対で戻し、対応を確認してから remote-lab/start を実行する。
状態がないまま起動すると新規会話が作成される。作成直後の障害時は再起動前に履歴を確認する。
remote-lab/codex はSSH用の限定ラッパー。wait-lab.sh は LAB_LEDGER に既存の計算台帳の絶対パスを指定する。
模擬課題専用。Claude本番の制御や切替は行わない。秘密情報や履歴をGitに入れない。

## 5会話の復旧演習
構築先と稼働元は分ける。信頼できる同一ユーザー専用の領域で実行する。
稼働元はこの版と同じ5会話構成で、全ターン完了後に使う。

    python3 -B "$HOME/lab/remote-lab/recovery.py" "$LIVE_LAB_ROOT"

通信を遮断した名前空間を使い、認証ファイルを渡さない。
SQLiteのバックアップと会話履歴は一時的に非公開領域に複製し終了時に削除する。
元のターンIDと最終回答を2回の再開結果に照合する。再適用は再開前の同一スナップショットに限定し、変更済みの領域は上書きしない。
この試験は恒久バックアップを作らない。サーバー喪失時には別途保護したデータと認証が必要。
オンライン認証、ペアリング、送受信、稼働中の全DBの同時点スナップショットは保証しない。
各復元後に独立した模擬課題でClaude→Codex→Claudeの担当変更を繰り返し、結果を比較する。
実サービスの停止・起動や本番の書き込み権限の移譲は含まない。

## 実行前の制限

- 本番のログインで流すと、更新により本番側の認証が失効し得る。オンライン演習の両経路で、構築先直下の drill-auth/（0700）に独立した演習用ログインから作った claude.json と codex.json（0600）が必要。既存のログインのコピーも禁止。ファイルの中身から発行元は判定できない。リンク・権限不備・欠落時はモデル呼び出し前に停止。LIVE はオンライン認証の取得に使わない。
- Mac 保存と定期保存は同じ許可一覧・登録表の行削除・VACUUM・鍵の形の検査を通す。既存の暗号文は遡って変わらない。旧版の保存物は登録情報を含む可能性があるため、保護を維持し、運用への復元には使わない。
- 一時コピーは Linux の /dev/shm に作る。十分な空きとスワップの保護が必要。強制終了後は crest-drill- で始まる残留物を管理者が確認する。進行中の物を消さない。
- Claude が本番の間は wait-lab.sh に本番の台帳を指定しない。N 計算が許可した隔離用のみ LAB_LEDGER_SCOPE=isolated を指定する。指定は自己申告である。
- schedule はサービスを変更する。研究のホストではユーザーの承認なしに流さない。既存の保全対象を研究会話へ拡張しない。
- authority.py は tests/test_ops_envmark.py の模擬 API に依存する。基盤側の試験変更時は実行対象を再確認する。

## Macでの暗号保管と実モデル演習
信頼できる同一コミットのMac用コードとLinux構築先を使用する。Macの専用非公開ディレクトリを VAULT、SSHホスト名を HOST、構築先の絶対パスを NEW、稼働元を LIVE とする。
初回のみ次の実行ファイルを作成し、同じバイナリを保持する。鍵はログインキーチェーンの CREST.CodexLab.Backup.v1 に保存する。別のMacへの鍵移行は含まない。

    mkdir -m 700 "$VAULT"
    swiftc vault.swift -o "$VAULT/vault"
    python3 transfer.py backup "$HOST" "$NEW" "$LIVE" "$VAULT" run01
    python3 transfer.py restore "$HOST" "$NEW" "$LIVE" "$VAULT" run01

バックアップ名は英数字。変更済みのデータは別名で保管する。同じ内容・同じ名前なら暗号文を再生成しない。AES-256-GCM。鍵を失うと復元不能。認証ファイル、ログ、キュー、ペアリング情報を収集しない。会話内の機密情報は含み得る。
復元は一時コピーを使用する演習で、終了後に平文コピーを削除する。演習専用の独立したログインが必要。オンライン演習は既存の会話文脈をCodexに、模擬結果をClaudeに送る。利用枠を消費する。
同じ構築先・同じ名前の再実行は保存済み工程を照合し、新たなモデルターンを送らない。未確定の送信は保留。別の構築先では新しい試験になる。
排他制御はこの演習内でのみ有効。本番サービスを停止せず、権限の変更や切り替えを行わない。

## サーバー喪失・定期保存・書き込み権限の演習
Linux amd64、GitHub CLI（指定の非公開保全先のみ）、Git、systemdが必要。保全先の codex-lab-vault ブランチは暗号文と日時・暗号文ハッシュを含む署名付き目録だけを入れる独立した履歴。既定枝にしない。復旧には鍵と保全先へのアクセスが別途必要。初回の age-keygen の出力は安全な経路で別端末の vault seal に保存し、公開受信者1行だけを TOOLS/recipient として配置する。TOOLS は専用の0700ディレクトリ。鍵の出力や認証を記録しない。

**模擬会話専用。実際の会話・鍵の追加・既存の署名なしの枝の移行は承認前に行わない。**
署名なしは拒否する。OpenSSH の署名用 signing と、別経路で固定した allowed_signers
（lab-backup と公開鍵）を TOOLS に置く。復元側には署名秘密鍵は不要。
2個目の age 公開鍵は任意の recovery-recipient。復号鍵はサーバーに置かない。
失敗は標準エラーと backup-status に記録する。外部監視用の daily.py status TOOLS
は失敗・記録なし・48時間超過で異常終了する。通知先の接続は別途必要。
UTC 日ごとに再確認して署名し、内容が同じなら暗号文を再利用。同日再実行では更新しない。
復元時は既定で48時間より古い物と5分を超える未来を拒否。latest-verified は別途信頼できる
場所にも保持する。全損でこれも無い場合、期限内の巻き戻しを完全には検出できない。

    bash age-install "$TOOLS"
    python3 -B "$NEW/remote-lab/daily.py" backup "$PRIVATE_REPO" "$TOOLS" "$LIVE"
    bash schedule "$NEW" "$TOOLS" "$LIVE" "$PRIVATE_REPO"
    python3 -B authority.py

schedule は管理権限で既存設定と一致する時だけ再適用できる。毎日18:15 UTC、停止中の分は起動後に実行。失敗時は systemctl status crest-codex-lab-vault.service を確認する。
復元試験は別途GitHubから構築し、daily.py restore PRIVATE_REPO TOOLS の標準入力に保護したage秘密鍵を直接パイプする。元環境・ログインは使わない。隔離した一時領域で照合後にコピーを削除。新規ログインや実運用への反映は行わない。

### 旧版の保全と移行（ユーザーの承認後のみ）

**模擬会話専用**。会話の種類はコードで判別できない。既存の保全方針は会話履歴を
対象外としている。実会話の保存可否・鍵の追加・通知先は #357 に残す。
マージだけでは稼働中の定期保存を変更しない。

1. 管理者が現行の実行版・設定・保存先の先端を記録する。署名なしの
   snapshot.age だけの保存はこの版での保存・復元とも不可。
   旧版は main の祖先にない。GitHub から次のように取得し、版を確認してから、
   ディスク上に平文を一時展開してよい専用の隔離環境でのみ試す。
   旧版の daily.py restore は復号した会話を導入先直下のディスクに一時展開する。
   旧版も新版も照合後に一時の写しを消し、会話を利用できる形では残さない。
   旧版には署名による保証がない。
   信頼済みの保存先・版と照合できない場合は中断する。旧枝を削除・上書きしない。

       git init unsigned-test
       cd unsigned-test
       rev=f0c0d7927f449af5fe9637327e0335910c30a7eb
       git fetch --depth=1 https://github.com/t0m0h1r0/ai-research-harness.git "$rev" &&
         test "$(git rev-parse FETCH_HEAD)" = "$rev" &&
         git checkout --detach "$rev" &&
         bash experiments/codex-lab/install "$OLD_TEST_DEST"

   取得できない場合は中止する。移行前にこの版のソースも信頼できる場所に保管する。

2. 新版は同じ固定枝名 codex-lab-vault を使うので、旧枝がある間は同じ保存先へ導入できない。
   保存先の名前も ai-research-preserve 固定。同じ所有者には同名の 2 つ目を作れない。
   このまま移すなら別の所有者と、その非公開リポジトリを読み書きできる gh の権限が必要。
   分離した新たな非公開の保存先と権限、または別枝に対応する変更を承認・準備できるまで、
   現行の定期設定を維持する。古い暗号文をその場で署名し直さない。
3. 承認後、管理者が新しい導入先と空の TOOLS に age、recipient、必要なら
   recovery-recipient、専用の署名鍵 signing、別経路で確認した allowed_signers の順で用意する。
   定期実行の利用者で OpenSSH の ssh-keygen（-Y 対応）を使う。下の手順は新設時だけ。
   無人で使うため合言葉なしの専用署名鍵とし、書き換え権限を定期実行の利用者に限定する。

       umask 077
       chmod 700 "$TOOLS"
       test ! -e "$TOOLS/signing" && test ! -e "$TOOLS/signing.pub" &&
         ssh-keygen -q -t ed25519 -N '' -f "$TOOLS/signing" -C lab-backup &&
         chmod 600 "$TOOLS/signing" &&
         ssh-keygen -lf "$TOOLS/signing.pub"

   別経路で指紋を確認した公開鍵だけを使って、保存側と復元側で
   `lab-backup ssh-ed25519 公開鍵のBase64部分` の 1 行を TOOLS/allowed_signers に
   0600 で新規配置する。署名秘密鍵を復元先や保全先に送らない。
   復号鍵は別々の機器と場所に保管する。新しい保存先で模擬保存・別環境への復元を先に試す。
   署名鍵や信頼する公開鍵が欠ける時は schedule を実行しない。
4. 管理者が旧 crest-codex-lab-vault.timer を停止・無効化し、実行中の service が
   終わるのを待つ。旧 .timer と .service の両ファイルを設定ディレクトリ外へ退避し、
   systemd を再読込する。schedule は既存ファイルが異なると止まるため上書きしない。
   旧導入先、旧 TOOLS、旧 unit の HOME と権限はそのまま保管する。
   旧 unit と同じ HOME で新版の schedule を実行し、次回予定、初回の完了、status、復元を確認する。
   失敗時は新 timer を停止・無効化し、実行終了を待ち、新しい両ファイルを退避する。
   旧ファイルと保存先を戻し、ExecStart・HOME が旧版を指すことを照合する。
   `systemctl daemon-reload` 後に `systemctl enable --now crest-codex-lab-vault.timer`
   で旧 timer のみ再開し、次回予定と直近の保存結果を確認する。

### 復旧時の確認と限界

- 初回を含め、保存が成功するたびに、別の管理者が独立した保管先にリポジトリ名・枝名、
  commit、署名済み目録の作成日時（UTC）、目録の SHA-256、署名公開鍵の指紋と
  latest-verified の原本の写しを追記する。manifest.json と写しの一致・署名を独立に
  確かめてから採用する。復元前にこの控えで対象の版を確認し、最新版の写しを
  復元側の TOOLS/latest-verified に 0600 で置く。既にある新しい記録を古い物で上書きしない。
- 復元側の時計に依存する。時刻同期を確認し、表示された署名済み UTC 日時と目録の
  SHA-256 を独立の保管記録と照合する。48時間を超える時だけ、人がその目録を指定して
  `daily.py restore PRIVATE_REPO TOOLS --accept-stale MANIFEST_SHA256` とする。
  自動で付けない。署名、暗号文、保存先、未来時刻、巻き戻しの検査は残る。
  allowed_signers を失った場合は独立に保管した信頼済みの写しを取り戻すまで停止する。
- latest-verified の外部保管分で保証できるのは、その時点より古い物と同時刻の
  異なる物の拒否まで。写し以後の巻き戻しは判別できない。保管先だけを信用しない。
  署名鍵と push 権限は同じサーバーにあり、署名秘密鍵と push 用の資格情報が両方とも漏れると偽造を排除できない。
- 署名付き目録の第 3 版は受信者ごとの公開鍵の SHA-256 と受信者数を含む。
  追加時でも元の受信者が 1 人でも抜けると保存しない。試験用の旧署名形式も拒否する。
  鍵の更新は別途計画する。開始時に backup-status は未成功になり、正常終了時だけ成功に戻る。
- 未対応（#357）。ファイルを照合後に差し替える競合の完全な排除、SQLite の未知の列を
  含む厳密なスキーマ固定、実際の新規ログインでの継続。通常ファイルの固いリンク、
  SQLite の view・trigger や既知の秘密の形式は拒否するが、任意の秘密の検出は保証しない。
- 未対応（#357、実会話に使う前）。実際の DB の view・trigger で毎回停止しないかの照合、
  会話に秘密の形式の例文が残り保存が停止し続けた時の対処、進んだ時計で保存した後の復旧手順、
  復元側で latest-verified を照合したかの表示、新規枝を作る条件の強制。
  V の Minor 7 の残り（CLI の引数からの呼び分け、保存先の取り違え、status の期限などに
  対する検査の個別削除試験）も未対応。
- test_local_vault は一時的なローカル Git と代替の age で必ず実行する。test_signed_drill
  は age と age-keygen の両方があれば実際に暗号化・復号する。無い場合は模擬の受け渡しであり、
  暗号の試験にはならない。署名はどちらも使い捨ての OpenSSH 鍵で確認する。

実モデルを使う別試験では、既存の transfer.py と同様に vault open の復号済み会話を SSH 経由で python3 -B live.py NEW LIVE JOB の標準入力に送る。GitHub API はテスト用に差し替え、基盤の envmark と role.writer_state で送信直前に権限を照合する。解放中・旧世代の許可判定が偽になることを検査する。書き込み先での拒否は未検証。Git・SQLite は演習専用、予約・成果等は合成データ。外部の実計算台帳・定期処理・既存セッションを強制停止する仕組みは含まない。

## モデルの初期配分
Codexの5役は P・T が gpt-6.3-astra medium、N・K が gpt-6.2-sol medium、V が gpt-6.2-sol high。V は独立した副が使えない前提で深くする。Claude の統括演習は claude-opus-5-6 high。
稼働済みLabは remote-lab 内で python3 -B model_policy.py を実行する。利用可能モデルと5会話の待機を事前確認し、不一致の設定だけ更新する。同一設定なら更新ゼロ。API障害時の全件同時更新は保証しない。
副の対応表は将来用で、起動は無効のまま。異なるモデル間の性能同等性は未測定。

## 共通化の検証
基盤の project.toml、CLAUDE.md、rules.md、roles/*.md が原本。既存の Claude の入口とファイル名は維持する。engines.toml の区分で副の枠を対応づける。枠の増設、実際の副の許可、本番への自動反映は行わない。最終検証の代替能力は未評価。

リポジトリのルートから実行する。比較対象は信頼できる別のチェックアウトに限る。

    python3 -IB tools/ops/engine_profile.py /path/to/new-profile
    python3 -IB experiments/codex-lab/compat.py /path/to/trusted-main
    bash experiments/codex-lab/verify
    python3 -B experiments/codex-lab/authority.py

install は shared/ に2系統の起動文、5役の AGENTS.md、設定、検査用のハッシュを作る。
ホスト固有の注意は展開しない。AGENTS.md は配布候補であり、隔離演習に本番の作業指示を与えない。
本番の権限・計算台帳・定期処理の設定はこの手順では変更しない。

live.py は同一の合成課題を Claude の5役、Codexの5役、Claudeの統括の順に実行する。
共通の役割札から使命を取り出し、合成課題用の制約と一緒に与える。Claude は使い切り、Codex は復元された会話。
モデル起動前に役割・世代・担当権限を照合する。管理対象はこの実験の送信のみ。GitHubの書き込み先と外部ジョブは模擬。
同じジョブ名と入力で再実行すると、完了済みの応答は再送しない。未確定送信、旧形式の記録、異なる原本は保留する。
以前の7工程の実験から移行するときは記録を保存し、別名で新規演習を開始する。
