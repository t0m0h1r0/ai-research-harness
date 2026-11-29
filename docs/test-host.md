# M1 の結合の試験用の使い捨てのホストの条件（#19）

- 版：0.4（2026-11-29、G 基盤開発。E の判定 cbe96bb に対応。ユーザーの判断〔#20 の (A+B)〕による利用者の操作の一覧と検証の項目〔3.3・3.4 節〕）。F が確かめて B に上申し、B が利用者に示す。0.2 で、未確認の 3 点（作業の方法、接続先の名前、トークンの権限）を公式の文書で埋めた（#24）。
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
| LXC の場合の機能 | 試験用の LXC で一部を確認（`docs/verification/test-lxc.md`）：cgroup2、`user@` の委任は cpu・memory・pids。root でない利用者の `systemd --user` は linger の有効化（root の操作）の後に確かめる | 要求仕様の V-6。長時間の計算のジョブと資源の上限（R-JOB-1、R-RES-2）。分からなければ、最初は VM が確実 |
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
| 役割ごとの OS の利用者の認証 | **(A+B) に決まった（ユーザーの判断。3.3 節）**。#20 の計画と文書の確認：長期のトークン（`claude setup-token`、`CLAUDE_CODE_OAUTH_TOKEN`）は非対話の起動に使えるが、**Remote Control のセッションは作れない**（[authentication](https://code.claude.com/docs/en/authentication)）。Remote Control が要る利用者は `claude auth login` が要る。1 つの契約での複数のトークン・同時の複数のログインの範囲は**未確認**。既存の認証情報を別の利用者に写さない | #20 の判断（F → B）で決める |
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

## 3.3 利用者の操作の一覧（1 回にまとめた手順。2 役 `arh-t1`・`arh-t2` の最小の構成）
ユーザーの判断（#20）：認証は (A+B)（自律の起動の利用者は役割ごとの長期のトークン、Remote Control が要る利用者だけ対話のログイン）。API の従量の課金には移らない。まず 2 役で成立を確かめてから広げる。

| 順 | 操作 | 回数 | 手順（要点） | 根拠・未確認 |
| --- | --- | --- | --- | --- |
| 1 | ホストの作成と、作った直後の状態の保存 | 1 | 1 節の条件の VM（か LXC）を作り、OS の導入の直後にスナップショットかテンプレートを保存する | 4 節 |
| 2 | 操作の入口の利用者（管理者でない）の作成と、管理者の権限の渡し方の決定 | 1 | 例：`adduser <名前>`。初期のデプロイの管理者の段（役割の利用者の作成など）は、G が手順を示し、利用者が実行するか承認する | 3 節。G に管理者の権限を常に渡さない |
| 3 | Claude Code の導入と版の固定 | 1（利用者ごとの導入が要るかは**未確認**） | 公式の導入の命令（`https://claude.ai/install.sh`）の後、`claude install <固定の版>`。ネイティブの導入が利用者ごとか全体かは最初に確かめる | [setup](https://code.claude.com/docs/en/setup) |
| 4 | **長期のトークンの発行**（自律の起動の利用者。`arh-t1`・`arh-t2` に 1 つずつ。**保留：3.4 節の個別の失効の実機の確認の後**） | **2** | 手元の対話の端末で `claude setup-token` を 2 回（役割ごとに別のトークン）。表示されたトークンを、チャット・Issue に貼らず、下の 6 の手順でホストの役割の利用者だけが読めるファイルに置く | [authentication](https://code.claude.com/docs/en/authentication)。1 つの契約で複数のトークンを使う範囲は**未確認**（下の 3.4 で確かめる） |
| 5 | **対話のログイン**（Remote Control が要る利用者だけ） | **1**（手順 6 の Remote Control の試験に使う `arh-t2`）＋ W1 を使うなら操作の入口の利用者で **1** | その利用者で `claude auth login --claudeai`。初回の `claude remote-control` で作業の場所の信頼の確認（対話）を受け入れる | 長期のトークンでは Remote Control を作れない（文書）。V-9 |
| 6 | 長期のトークンの置き場所 | 2 | 例：`read -rs T; printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" \| sudo install -m 600 -o arh-t1 -g arh-t1 /dev/stdin <config>/secrets/claude-arh-t1.env; unset T`（端末の履歴に残さない）。`arh-t2` も同じ | ファイルの形はこの設計の案（最初の試験で確かめる） |
| 7 | **GitHub のトークンの発行**（試験用のリポジトリだけ） | **2**（役割ごとに 1 つ。個別の失効を試すため。最小なら 1） | 細かい権限のトークン：リポジトリは `ai-research-harness-sandbox` だけ、権限は 3.1 節の 4 つ、期限は試験の期間。6 と同じ形で `GH_TOKEN` として役割の利用者だけが読めるファイルに置く | 3.1 節 |
| 8 | 作業の方法の開始 | 1 | W1：操作の入口の利用者で `claude remote-control` を起動し、アプリから試験用のセッションを作る。W2：対話の `claude` に「1 回の指示」を貼る | 3.2 節 |
| 9 | 片付け | 1 式 | 長期のトークンの個別の削除（Settings > Claude Code。3.4 節の確認の結果による。**全体のサインアウトは本番の認証も切るので使わない**）、試験用のホストの対話のログインは Settings > Account の Active sessions で個別に Terminate、ログアウト（`claude auth logout`）、GitHub のトークンの失効、ホストの破棄 | 4 節 |

**合計（W1 を使う場合）**：ホストの作成と保存 1、利用者の作成 1、Claude Code の導入 1、長期のトークン 2、対話のログイン 2（`arh-t2` と操作の入口の利用者）、信頼の確認 2、GitHub のトークン 2、作業の開始 1、片付け 1 式。W2 だけなら、対話のログインと信頼の確認が 1 回ずつ減る。

## 3.4 #20 の検証で確かめて記録する項目（利用者の操作の結果を使う）
| 項目 | 確かめ方 | 契約の制約が分かったら |
| --- | --- | --- |
| 長期のトークンの一覧・個別の失効の方法 | **公式のヘルプと文書の記載（2026-11-29、B・G が確かめた）**：(1) Settings > Account の Active sessions に、ログイン中の端末・ブラウザの一覧があり、**個別に Terminate できる**（その端末だけがログアウトされる）（[Managing your active sessions](https://support.claude.com/en/articles/13124001-managing-your-active-sessions)）。(2) Claude のアカウントで Claude Code に認証したサインインは Settings > Account に出る。**無ければ Settings > Claude Code で authorization tokens を管理し、ごみ箱の印で個別に削除できる**。「Claude Code からだけログアウトし、ほかはサインインのままにするには、その authorization token を削除する」（[How do I log out of all active sessions?](https://support.claude.com/en/articles/10310342-how-do-i-log-out-of-all-active-sessions)）。(3) 「全てのセッションからログアウト」は、**`setup-token` で作ったトークンを含めて全てを失効させる**（API キーには影響しない）（同上）。(4) **`setup-token` のトークンが Settings > Claude Code の一覧に出て個別に削除できる、とはどのページにも明記されていない**（[authentication](https://code.claude.com/docs/en/authentication) は発行と渡し方だけ）。→ **利用者が実機で 1 回だけ確かめる**（下の手順）。結果が出るまで E は保留 | 結果を F に（F → B） |

**実機で 1 回だけ確かめる手順（利用者の操作。B が示した。G・F はトークンを発行しない）**：
1. 手元の端末で `claude setup-token` を 1 回だけ実行する（表示されたトークンは、どこにも置かない・貼らない）。
2. claude.ai の Settings > Claude Code（無ければ Settings > Account）に、新しい項目が増えたかを見る。
3. 増えていれば、その 1 つだけを削除し、本番のセッション（A〜G）が動き続けることと、削除したトークンが使えなくなることを確かめる（使えないことの確認は、そのトークンを置かずにできる範囲で。例：削除の前後で一覧の項目が消えたこと）。
4. 増えていなければ、個別の失効はできないと読み、E は行わない（そのトークンはどこにも保存していないので、端末の表示を消して終える）。
| 利用枠が役割ごとに共有か分かれるか | 2 つの役割の利用者で続けて短い起動をし、出力の `rate_limit_event` の使用率（5 時間・7 日の枠）が同じ値を指すか（＝共有）を記録する。値は記録の手元のファイルだけに置き、公開の文書には「共有／別」の結論だけを書く | 同上 |
| 1 つの契約で複数のトークン・同時の対話のログイン | 文書に記載が無い（**未確認**）。試験の中で拒否・警告が出たら、その事実を記録する。推測で「使ってよい」としない | 同上 |

## 3.5 用意された試験用の LXC で、追加で要る利用者の操作（#23。1 回にまとめる）
LXC の確認（`docs/verification/test-lxc.md`）の結果：セッションの利用者は root でなく、対話なしの sudo は使えない。そのため、管理者の操作は利用者に行ってもらう。G は、行う内容を先に #23 に書き、利用者が root の端末で実行する。

| 順 | 操作（root の端末で） | 目的 | 回数 |
| --- | --- | --- | --- |
| A | 今の状態のスナップショットを取る（Proxmox の画面か `pct snapshot <番号> <名前>`）。**済み**（2026-11-29、利用者） | 作り直しの起点（4 節） | 1 |
| B | `loginctl enable-linger <セッションの利用者>` | V-6 の続き（その利用者の `systemd --user` と cgroup の制限）。G はその後、root の権限なしで確かめる | 1 |
| C | 試験用の 2 人の利用者の作成：`useradd -m -s /bin/bash arh-t1`、`useradd -m -s /bin/bash arh-t2`、`loginctl enable-linger arh-t1 arh-t2`（sudo の権限は与えない） | #20 の 2 役の検証 | 1 |
| D | GitHub のトークン（3.1 節の権限、試験用のリポジトリだけ）の発行と置き場所：各役割の利用者のファイル `~arh-tN/.config/arh/github.env`（0600、その利用者の所有）に `GH_TOKEN=…` を、3.3 節の 6 の手順（端末の履歴に残さない）で置く | 試験用のリポジトリの読み書き | 2（最小 1） |
| E | 長期のトークン（3.3 節の 4）の発行と置き場所：各役割の利用者の `~arh-tN/.config/arh/claude.env`（0600）に `CLAUDE_CODE_OAUTH_TOKEN=…`。**保留**：3.4 節の 1 行目の実機の確認（`setup-token` のトークンが Settings > Claude Code の一覧に出て、個別に削除できるか）の結果まで行わない。全体のサインアウトは本番の認証も切るので使わない | 自律の起動の認証 | 2 |
| F | 対話のログイン：`arh-t2` で `claude auth login --claudeai`（Remote Control の試験用）。その作業の場所で `claude remote-control` を 1 回起動して、信頼の確認を受け入れて止める | #20 の手順 6 | 1 |
| G | **基盤の道具の置き場所と、狭い許可の規則**（そのセッションの自動の許可の判定で、道具の実行が拒否されたため）。(1) root で道具を取得する：`git clone --depth 1 --branch g/doctor https://github.com/t0m0h1r0/ai-research-harness.git /opt/arh-tool`（root の所有のまま。セッションの利用者は読むだけで、道具を書き換えられない）。(2) そのセッションの利用者の設定（`/permissions` か `~/.claude/settings.json` の `permissions.allow`）に、**次の 2 行だけ**を足す（ワイルドカードなしの完全な一致。読み取りの下位の命令だけ）：`Bash(python3 -I /opt/arh-tool/bin/arh doctor --profile /opt/arh-tool/profiles/basilisk-cupy/project.toml --offline --json)`、`Bash(python3 -I /opt/arh-tool/bin/arh config-check /opt/arh-tool/profiles/basilisk-cupy/project.toml)`。(3) 道具の更新（G が別の版を頼むとき）は、利用者が root で `git -C /opt/arh-tool fetch --depth 1 origin <枝> && git -C /opt/arh-tool checkout FETCH_HEAD` を行う（更新の許可の規則は足さない＝レビューされていない版が自動で動かない）。(4) **取得元**：未マージの枝（今の `g/doctor`）は、この試験用のホストに限る。PR がマージされたら、main の固定のコミットに替える：`git -C /opt/arh-tool fetch --depth 1 origin <main のコミット> && git -C /opt/arh-tool checkout --detach FETCH_HEAD`（コミットの値は G が #23 に書く。`git -C /opt/arh-tool rev-parse HEAD` で一致を確かめる） | #23 の (3)。文書の根拠：完全な一致の規則が書ける、複合の命令は全ての部分が許可されていないと通らない、auto の方式でも規則に当たった操作は判定の器を通らずに決まる（[permissions](https://code.claude.com/docs/en/permissions)、[permission-modes](https://code.claude.com/docs/en/permission-modes)）。実機で効くかは**未確認** | 1 |

- B は V-6 のためだけで、すぐ行える（ほかの操作と独立）。C〜F は #20 の検証の前に、まとめて 1 回で。
- 置き場所のファイルの形は、この設計の案（最初の試験で確かめる）。トークンをチャット・Issue に貼らない。
- 片付けの操作（失効・ログアウト・ホストの破棄）は 3.3 節の 9。

## 4. 破棄と作り直し
1. 作った直後（OS の導入と、利用者の操作の前）の状態を保存する（スナップショットかテンプレート）。
2. 試験の後は、ホストごと破棄して 1 から作り直す。**試験用のリポジトリの中身（合成のデータ）は、試験の手順が片付ける。**
3. 破棄の前に、試験の記録（識別の情報を除いたもの）を G が取り出して `docs/verification/` に書く。**破棄の前に、Claude のアカウントのログアウトと認証の失効、GitHub のトークンの失効を行う**（利用者の操作。ホストの破棄では失効しない）。

## 5. このホストでしないこと
- 本番の研究の環境（今のホストの役割のセッション、研究のリポジトリ）に接続しない。同じアカウントのほかのセッションに届く道具が使えるかは未確認（3.2 節の W1 の危険の (2)）で、確かめるまでは手順の規約で守る。試験は試験用のリポジトリだけで行う（R-DEP-8）。
- 研究の計算・GPU の試験はしない（初期）。
