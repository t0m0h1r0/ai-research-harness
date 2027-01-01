# 隔離試験の書き手

Claude と Codex は別の環境名・別の作業ディレクトリを使う。管理者が取得済みの
環境の .arh-env と同じ場所に .arh-engine を置く。例
`{"env":"env-12345678","engine":"codex","generation":2}`。
Lab ではインストール先直下。起動中は置き換えない。自動更新はしない。
role_start は印のない従来の Claude 環境を維持する。Lab は印が無ければ起動しない。
旧 role.py の単独運用は .arh-engine で参加する。

管理された呼び出し元は仕事を受けた時の Writer を保持し、Operations の push、
post、reserve を使う。失敗は保留し、再送前に外部の記録を確認する。
同一作業場所の release と書き込みは同じロックを使う。停止・定期起動の解除を
確認してから release する。別ホストの強制取得、直接の Git・API・台帳、
既に接続済みの Remote Control 自体をこのライブラリでは遮断できない。
本番での強制には資格情報の出口の一本化と受け側での世代検査が別途必要。
試験は authority.py と tests/test_ops_writer_guard.py。実際の印は使わない。
