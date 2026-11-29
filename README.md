# ai-research-harness

複数の Claude Code セッションが役割を分担して研究開発を進める環境を、まっさらな Linux サーバへ再現・デプロイするための基盤。

**目標**：Claude Code を導入して認証した後、Claude への 1 回の指示で、環境の検査・構築・検証・研究の開始（再開）までを行う。

- 状態：**設計の初版**（実装は段階的に追加する。[docs/requirements.md](docs/requirements.md)、[docs/architecture.md](docs/architecture.md)）
- 開発のタスク：このリポジトリの Issue（ラベルは [docs/development.md](docs/development.md)）
- 研究プロジェクト固有の設定は `profiles/` に分ける。研究の運用規約の正本は、研究のリポジトリの側に置く（この基盤では複製しない）。

## public リポジトリとしての制約
認証情報、セッションの ID、定期の起動の ID、ホスト名・IP、アカウントの識別子・メール、内部の絶対パス、会話の履歴を置かない。例では `<WORK>`、`<HOST>` などの置き換えを使う。

ライセンスは未定（決まるまでファイルを置かない）。
