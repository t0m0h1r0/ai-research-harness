# M1 の結合の試験用の使い捨てのホストの条件（#19）

- 版：0.3（2026-11-29、G 基盤開発。E の判定 cbe96bb に対応）。F が確かめて B に上申し、B が利用者に示す。0.2 で、未確認の 3 点（作業の方法、接続先の名前、トークンの権限）を公式の文書で埋めた（#24）。
- 根拠：要求仕様（PR #7）と、実装（`arh doctor`〔PR #15〕・`arh deploy`〔PR #16〕・漏えいの検査〔PR #18〕）で実際に要るもの。**推測で多めに要求しない。** 分からない項目は「未確認」。
- 識別の情報（ホスト名・IP・アカウント）は書かない。
- 用意する時期：M1 のデプロイの入口（#14 / PR #16）が、管理者の段（OS の利用者の作成）を含めて試せる段階。

## 1. ホスト
| 項目 | 条件 | 根拠 |
| --- | --- | --- |
| 形 | LXC か VM のどちらでもよい。**作り直しが簡単なこと**（作った直後の状態のスナップショットか、テンプレートからの作り直し） | 冪等・中断の後の再実行・まっさらな状態からの試験（R-DEP-2〜4、AC-01・12） |
| OS | Debian 13 か Ubuntu 24.04 LTS（どちらも Python 3.11 以上と systemd を持つ） | 設定の読み込みは標準ライブラリの `tomllib`（Python 3.11 以上）。起動の判定・排他・復帰は systemd（PID 1 が systemd であること。`arh doctor` の検査） |
| CPU | 2 vCPU 以上 | 道具と単体の試験は数秒。モデルの計算はホストの外 |
| メモリ | 4 GB 以上 | 同上。研究の計算はしない（初期の結合の試験） |
| ディスク | 30 GB 以上の空き | `arh doctor` は空きが 20 GB 未満で警告。研究のリポジトリの取得と、役割ごとの作業の場所（7 役） |
| GPU | **不要** | 初期の結合の試験では計算をしない。GPU の排他の試験は M3・M4 で別に決める |
| LXC の場合の機能 | **未確認**：管理者でない利用者の `systemd --user`（linger）と cgroup の制限が、入れ子の機能（nesting）なしで動くか | 要求仕様の V-6。長時間の計算のジョブと資源の上限（R-JOB-1、R-RES-2）。分からなければ、最初は VM が確実 |
| 入っているべき物 | `git`、`util-linux`（`flock`）、`curl`、Python 3.11 以上 | `arh doctor` の検査の対象。`gh` と Claude Code は導入の手順で入れる（下の 3） |

## 2. ネットワーク（外への通信の要る先）
| 先 | 用途 | 根拠 |
| --- | --- | --- |
| GitHub（Web・API・git の通信） | 試験用のリポジトリの取得と push、Issue・PR・ラベルの読み書き | キューの判定（PR #11）、デプロイの取得の段 |
| Anthropic（Claude のログインと API） | Claude Code の認証と、モデルの短い起動（役割ごとのモデルの一致の確認） | R-DEP-9 の (d)、V-2 |
| Claude Code の配布元 | Claude Code の導入と版の固定 | R-DEP-5 |
| OS のパッケージの配布元 | `gh` などの導入 | — |

受け入れる側の通信（外から入る通信）は要らない（Remote Control も「外への HTTPS だけで、受け入れのポートを開かない」と文書にある）。

### 2.1 ファイアウォールで限る場合の接続先の名前（公式の文書で確かめた分。2026-11-29）
**Claude Code**（出典：[network-config の「Network access requirements」](https://code.claude.com/docs/en/network-config)、[setup](https://code.claude.com/docs/en/setup)、[remote-control](https://code.claude.com/docs/en/remote-control)。全て HTTPS の 443）

| 名前 | 用途（文書の記載） | この試験で |
| --- | --- | --- |
| `claude.ai` | claude.ai のアカウントの認証。導入の命令（`https://claude.ai/install.sh`）の取得 | 要 |
| `claude.com` | ブラウザでのログインの画面（`claude.ai` に移る） | 要（ログインのとき） |
| `platform.claude.com` | OAuth のトークンの交換・更新・失効（claude.ai のアカウントも使う） | 要 |
| `sso.claude.com` | SSO を使う組織のログイン | SSO を使う場合だけ |
| `api.anthropic.com` | Claude の API、機能の旗の取得、計測のイベント。Remote Control も使う | 要 |
| `downloads.claude.ai` | ネイティブの導入・自動の更新・版の確認、apt・dnf・apk のリポジトリ | 要（導入と版の固定） |
| `storage.googleapis.com` | 2.1.116 より前の版のネイティブの導入・更新 | 新しい版に固定するなら不要 |
| `mcp-proxy.anthropic.com` | claude.ai の MCP のコネクタ | 不要（`ENABLE_CLAUDEAI_MCP_SERVERS=false` で止められる） |
| `http-intake.logs.us5.datadoghq.com`、`browser-intake-us5-datadoghq.com` | 動作の計測・誤りの報告（API を直接使う場合） | 不要（`DISABLE_TELEMETRY`・`DISABLE_ERROR_REPORTING` で止められる） |
| `code.claude.com`、`raw.githubusercontent.com` | 文書の参照、リリースノート | 任意 |

注意（文書の記載）：`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` などで機能の旗の評価を止めると、**Remote Control が使えない**（「Remote Control requires feature-flag evaluation」）。

**GitHub**（出典：[About GitHub's IP addresses](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-githubs-ip-addresses)、[Meta の API](https://docs.github.com/en/rest/meta/meta)）
- 文書は名前を列挙せず、「Meta の API を直接問い合わせて最新の値を得る」とする。2026-11-29 の Meta の API の `domains.website` の値：`*.github.com`、`*.githubusercontent.com`、`*.githubassets.com`、`*.github.dev`、`*.github.io`（**ワイルドカード**。ファイアウォールが名前のワイルドカードを扱えるか、利用者の確認が要る）。
- ポート：文書は 22・80・443 を挙げる。この試験の git の通信を HTTPS にすれば 443 だけ（細かい権限のトークンは HTTPS の git にだけ使える：下の 3.1）。

**OS のパッケージの配布元**：配布（Debian・Ubuntu）の鏡の名前は**未確認**（利用者の環境の設定による）。Python のパッケージの配布元は不要（道具は標準ライブラリだけ）。

## 3. 権限と、利用者の操作
| 項目 | 条件 | 利用者の操作 |
| --- | --- | --- |
| 管理者の権限 | 初期のデプロイだけで使う（root か sudo）。役割の OS の利用者の作成、systemd のユニットの登録、`/etc`・`/srv`・`/var/lib` の下の作成 | 作業の方法（下の 3.2）による |
| 通常の運用の利用者 | 管理者でない利用者（デプロイが作る役割の利用者とは別に、操作の入口の利用者が 1 人） | 作成は利用者かデプロイ |
| Claude Code の導入と認証 | 公式の手順で導入し、Claude のアカウントでログインする（要求仕様の U-1） | **利用者の操作**。ログインした Claude Code に「1 回の指示」を出すのが最終の試験（AC-02） |
| 役割ごとの OS の利用者の認証 | #20 の計画と文書の確認：長期のトークン（`claude setup-token`、`CLAUDE_CODE_OAUTH_TOKEN`）は非対話の起動に使えるが、**Remote Control のセッションは作れない**（[authentication](https://code.claude.com/docs/en/authentication)）。Remote Control が要る利用者は `claude auth login` が要る。1 つの契約での複数のトークン・同時の複数のログインの範囲は**未確認**。既存の認証情報を別の利用者に写さない | #20 の判断（F → B）で決める |
| GitHub の認証 | **試験用の private のリポジトリ `ai-research-harness-sandbox` だけに効く**、細かい権限のトークン（権限の一覧は 3.1）。研究のリポジトリ・基盤のリポジトリへの**書き込みの権限**は与えない（細かい権限のトークンは public のリポジトリを常に読める見込み：**未確認**） | **利用者の操作**（トークンの発行。要求仕様の U-2）。`gh` には環境の変数 `GH_TOKEN` で渡す（gh の文書の推奨） |
| 秘密の置き場所 | ホストの上だけ（デプロイの設定の `secrets` の場所、使う利用者だけが読める） | GitHub・Issue・チャットに貼らない |

### 3.1 細かい権限のトークンの権限（試験用のリポジトリだけ）
出典：[Permissions required for fine-grained personal access tokens](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens)、[Managing your personal access tokens](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)、[gh の環境の変数](https://cli.github.com/manual/gh_help_environment)、[gh auth login](https://cli.github.com/manual/gh_auth_login)。

| 権限（リポジトリの権限） | 水準 | 使う操作 |
| --- | --- | --- |
| Metadata | 読み取り（必須。読み取りの水準だけがある） | リポジトリの情報（`GET /repos/{owner}/{repo}`。`arh doctor` の検査） |
| Issues | 読み書き | Issue・PR の一覧（`GET …/issues`）、コメントの一覧と作成、**ラベルの付け替え**（`…/issues/{番号}/labels`） |
| Pull requests | 読み書き | PR の作成・更新 |
| Contents | 読み書き | 取得（clone）と push（HTTPS の git） |

- これ以外（Administration、Workflows、Actions、Secrets、組織の権限など）は与えない。
- Contents の読み書きは、試験用のリポジトリの main への直接の push も許す（ブランチの保護をしない限り）。中身は合成のデータだけなので許容する。
- **リポジトリの限定**：「各トークンは、特定のリポジトリだけに限れる」。**期限**：設定できる（1〜366 日。試験の期間だけにする）。作れる数の上限は 50。
- **HTTPS の git にだけ使える**（SSH の鍵ではない）。
- `gh` には `GH_TOKEN` で渡す（gh の文書：「細かい権限のトークンには `GH_TOKEN` を勧める」）。
- **未確認（最初の試験で確かめる）**：
  - PR のラベルの付け替えが Issues の権限で足りるか（文書の表は Issue の端点だけを挙げる。GitHub の作りでは PR のラベルも Issue の端点だが、文書の逐語では確かめていない）。
  - PR のマージに要る権限（試験の手順でマージをするなら）。
  - 確かめ方：最初の読み取りの呼び出しの応答の `X-Accepted-GitHub-Permissions` のヘッダー（文書の記載：要る権限を示す）を記録する。上の表のうち 3 行（Issues・Pull requests・Contents）は、文書の一部を要約で読んだので、このヘッダーで逐語に確かめる。

### 3.2 G が使い捨てのホストで作業する方法（案）
| 案 | 方法 | 利用者の操作 | 危険 | 片付け |
| --- | --- | --- | --- | --- |
| **W1（開発の反復に推奨）** | 利用者が使い捨てのホストに Claude Code を入れ、**管理者でない通常の利用者**で `claude auth login` でログインし、作業のディレクトリで `claude remote-control` を起動する（初回は作業の場所の信頼の確認が要る。管理者の利用者で起動すると、セッションがホストの全権を持つので避ける。管理者の操作が要る段は、手順を示して利用者が行うか、別に承認する）。アプリからそのホストの新しいセッションを作り、**試験用のホストの専用のセッション**として、GitHub の Issue の指示で作業する（今のホストの G のセッションとは別の会話。引き継ぎは GitHub） | 導入・ログイン（長期のトークンでは Remote Control を作れない）、信頼の確認、`remote-control` の起動、セッションの作成 | (1) **利用者の Claude のアカウントの認証情報が、使い捨てのホストに置かれる**（本番の研究と同じアカウント。別のアカウントを使わない限り）。(2) そのホストのセッションが、**同じアカウントのほかのセッションに届く道具**（セッションの一覧、ほかのセッションへの連絡など）を使えるかは**未確認**：最初に確かめて記録する。届くなら、その道具を止める設定、W2 の限定した形、別のアカウントのどれかを検討する（5 節の「本番に接続しない」は、それまで技術的には担保されない）。(3) **利用枠は本番の研究と共有**（試験が研究を止めうる。安いモデル・短い試験にする）。(4) そのホストの上では、起動した利用者の権限を持つ | `remote-control` を PID で止める、作ったセッションを片付ける、**ログアウトと認証の失効（必須。ホストの破棄では失効しない）**、GitHub のトークンの失効、ホストの破棄 |
| **W2（最終の試験に必須）** | 利用者が使い捨てのホストの対話の `claude`（管理者でない利用者）に、手順書の「1 回の指示」をそのまま出す。結果は試験用のリポジトリの Issue に記録させ、G が読む | 導入・ログイン、指示の貼り付け | 反復が遅い。W1 の危険の (1)〜(3)（アカウントの認証情報が置かれる、ほかのセッションに届きうる、利用枠の共有）は同じ | **ログアウトと認証の失効（必須）**、GitHub のトークンの失効、ホストの破棄 |
| W3（勧めない） | 今のホストから SSH で使い捨てのホストを操作する | SSH の鍵の配置 | 鍵が今のホストの共有の管理者の利用者に置かれ、全てのセッションが読める（最小権限に反する） | 鍵の削除 |

推奨：開発の反復は W1、AC-02（1 回の指示）の最終の試験は W2。

## 4. 破棄と作り直し
1. 作った直後（OS の導入と、利用者の操作の前）の状態を保存する（スナップショットかテンプレート）。
2. 試験の後は、ホストごと破棄して 1 から作り直す。**試験用のリポジトリの中身（合成のデータ）は、試験の手順が片付ける。**
3. 破棄の前に、試験の記録（識別の情報を除いたもの）を G が取り出して `docs/verification/` に書く。**破棄の前に、Claude のアカウントのログアウトと認証の失効、GitHub のトークンの失効を行う**（利用者の操作。ホストの破棄では失効しない）。

## 5. このホストでしないこと
- 本番の研究の環境（今のホストの役割のセッション、研究のリポジトリ）に接続しない。同じアカウントのほかのセッションに届く道具が使えるかは未確認（3.2 節の W1 の危険の (2)）で、確かめるまでは手順の規約で守る。試験は試験用のリポジトリだけで行う（R-DEP-8）。
- 研究の計算・GPU の試験はしない（初期）。
