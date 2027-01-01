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
