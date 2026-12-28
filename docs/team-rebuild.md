# 空のサーバーから、今の体制（5 役）と計算を立ち上げ直す

- 基本：GitHub に在る成果から再開する。push していない変更・走りの生の状態・会話の履歴・認証は戻らない。
- 使う道具は既に在る物だけ（`tools/ops/team.py` ほか）。`tools/ops/bootstrap.sh`・`tools/ops/restore.py` と保全の写しは旧い体制の物で、ここでは使わない。
- **空のサーバーで通して流した事は無い**（道具とファイルを読んで並べた手順）。止まったら、直した所をこの文書に足す。
- 場所の書き方：`<体制>`＝5 役の親の場所（例 `~/team`）、`<共通>`＝体制の外の、共通の物を置く場所（例 `~/work`）。

## 1. 人が作る物（GitHub に無い。置かない）
| 物 | 中身 |
| --- | --- |
| ホスト | Linux（Debian 13 で作った）。GPU を使う時は、ドライバと CUDA 13 が先に動く事 |
| ログイン | `gh` と Claude Code（端末で、人が） |
| `HOST.md` | このホストの注意。雛形は `docs/host-notes-template.md`。公開しない |
| `/opt/arh-tool-local/leak-local.toml` | 漏えいの検査の非公開の禁止の値の一覧。空にしない（無いと投稿も push も止まる） |
| `/opt/arh-tool-local/ledger.conf` | 台帳のこのホストの値（6 節）。公開しない |
| `~/.claude/settings.json` | 利用者の設定は人が作る。hook の登録（3 節）も人が入れる |

`leak-local.toml` の形は `forbidden = ["…", "…"]`。少なくとも、`<体制>`・`<共通>`・`/opt/arh-tool`・`~/.claude` の絶対パスを入れる。

## 2. 包みと Claude Code
```
apt-get update && apt-get install -y git gh python3 python3-venv curl ca-certificates
```
Claude Code は公式の入れ方で入れる（固定していた版は `tools/ops/bootstrap.sh` の `CLAUDE_VERSION`。会話の決まりが求める版がそれより新しければ、新しい方）。その後 `gh auth login`。

## 3. 共有の道具（`/opt`）
**空のサーバーでだけ流す。** 道具が既に在るホストの入れ替えは、リリースの手順（利用者向けの文）で行う。
次を 1 つのファイルに保存し、`<版>` に承認済みの最新のリリースのタグ（`gh release list -R t0m0h1r0/ai-research-harness`）を入れて `bash <ファイル>` で流す。どこかで失敗すれば、そこで止まる。
```
set -eu
V='<版>'
for p in /opt/arh-tool /opt/arh-hooks /opt/arh-tool-local/pin /opt/arh-tool-local/git-template; do
  [ ! -e "$p" ] || { echo "STOP: $p が既に在る（空のサーバーでない）"; exit 1; }
done
if git config --global --get init.templateDir >/dev/null; then echo "STOP: init.templateDir が既に在る"; exit 1; fi
git clone -q https://github.com/t0m0h1r0/ai-research-harness.git /opt/arh-tool
git -C /opt/arh-tool checkout -q --detach "refs/tags/$V"
head=$(git -C /opt/arh-tool rev-parse HEAD)
[ "$head" = "$(git -C /opt/arh-tool rev-parse "refs/tags/$V^{commit}")" ] || { echo "STOP: 版が違う"; exit 1; }
mkdir -p /opt/arh-hooks /opt/arh-tool-local/git-template/hooks
cp /opt/arh-tool/tools/ops/hooks/session_start.py /opt/arh-tool/tools/ops/hooks/no_wait.py /opt/arh-hooks/
cp /opt/arh-tool/arh/hooks/pre-push /opt/arh-tool-local/git-template/hooks/pre-push
chmod 755 /opt/arh-tool-local/git-template/hooks/pre-push
printf '%s\n' "$head" > /opt/arh-tool-local/pin
git config --global init.templateDir /opt/arh-tool-local/git-template
echo OK
```
`OK` が出たら、人が次の 2 つをする。
1. 1 節の `leak-local.toml` を置く。commit の作者（noreply のアドレス）を `git config` に入れる。
2. 利用者の Claude Code の設定に、hook を 2 つ登録する（書き方は Claude Code の hook の文書）。登録しないと、始めの正本の読み直しと、前面の待ちの守りが働かない。

| 時点 | matcher | 上限の秒 | 命令 |
| --- | --- | --- | --- |
| SessionStart | `startup\|clear\|compact` | 10 | `python3 -I /opt/arh-hooks/session_start.py` |
| PreToolUse | `Bash\|Monitor` | 10 | `python3 -I /opt/arh-hooks/no_wait.py` |

## 4. 体制（5 役の場所）
`<体制>` は、上の階に `CLAUDE.md`・`.git` が無い場所にする。
```
python3 -I /opt/arh-tool/tools/ops/team.py build <体制> --host-file <HOST.md を書いたファイル> --clones
python3 -I /opt/arh-tool/tools/ops/team.py check <体制>
```
`CLAUDE.md`・`.claude/settings.json`・副の定義・`session-<役>/handover/`・役ごとのクローンと push の前の門が出来る。

- 雛形の空欄は、残っていても `build` が通る。`grep -n '<…>' <体制>/HOST.md` が何も出さない事を人が見る。
- 5・6 節で決まる場所（venv・台帳の入口）は、後から `<体制>/HOST.md` に書き足す。
- 会話ごとのモデルと考える深さは、人が起こす時に `profiles/basilisk-cupy/project.toml` の役の節の `model`・`effort` に合わせて選ぶ。起こした後に `team.py models <体制>` で照らす。

会話は、`<体制>` を作業の場所にして、役の数だけ人が起こす（題の頭の字が役の ID。役の一覧は `profiles/basilisk-cupy/project.toml`、札は `profiles/basilisk-cupy/roles/`）。最初の文：「あなたは【<役の名>】です。CLAUDE.md の「始めに読む」のとおりに始めてください。」会話の宛先の一覧は、起こした後に作り直す（公開しない）。

## 5. Python の環境
研究のリポジトリ（ccd-two-phase）の `requirements/README.md` が正本。Python 3.13。
先に、venv・台帳・Lean で使う研究のクローンを 1 つ取る（main のまま置き、枝を替えない。下の `<研究>` はこれ）。
```
git clone https://github.com/t0m0h1r0/ccd-two-phase.git <共通>/ccd-two-phase
python3 -m venv <共通>/venv
<共通>/venv/bin/pip install --require-hashes -r <研究>/requirements/gpu.lock   # GPU が無ければ cpu.lock
```
パッケージはリポジトリの根で `PYTHONPATH=.` を付けて流す。venv と台帳の入口の場所は、`HOST.md` に書く。

## 6. 計算の台帳
研究のリポジトリの `tools/ops/ledger.md` が正本。
- 台帳は `<研究>`（5 節の専用のクローン）から流す。作業のクローンは枝を替えるので使わない。
- このホストの値（台帳の置き場・数える場所・止めてよい場所・venv の python）は、人が `/opt/arh-tool-local/ledger.conf` に書く（形は `ledger.md`）。置き場は git の外。
- `<研究>/tools/ops/ledger.sh` の道を `HOST.md` に書く。
- 計器（`ledger.sh meter`）を 1 本だけ後ろで流す。`ledger.sh show` が出れば良い。

## 7. Lean（形式証明を使う時）
版は研究のリポジトリの `formal/lean-toolchain` と `formal/lake-manifest.json`。共有の実体の場所は `/opt/crest-lean`（`formal/check.py` の既定）。root で流す。
```
mkdir -p /opt/crest-lean
d=$(mktemp -d)
curl -sSfL -o "$d/elan.tar.gz" https://github.com/leanprover/elan/releases/download/v4.5.0/elan-x86_64-unknown-linux-gnu.tar.gz
tar -xzf "$d/elan.tar.gz" -C "$d"
ELAN_HOME=/opt/crest-lean/elan "$d/elan-init" -y --no-modify-path --default-toolchain none
python3 -I <研究>/formal/check.py setup     # Mathlib を取る。使えるメモリ 10 GB 以上
python3 -I <研究>/formal/check.py selftest
```

## 8. 参考の実装（比べる時だけ）
取り直し先（公開）：`https://github.com/t0m0h1r0/TwoPhaseFlow`（控えた版 `be5419e8f6cf`）、`https://github.com/comphy-lab/basilisk-C`（`f1c35cda2f54`）。

## 9. 確かめ
- `team.py check <体制>` が 0。
- 各役のクローンの根で `.git/hooks/pre-push origin x </dev/null` が 0（門が pin・道具の版・禁止の値の一覧を読める）。
- 各役の会話が、`docs/now.md` と自分の列を読み、次の 1 手を答える。
- 台帳の `ask` が `yes` を返し、研究の試験（`pytest`）が通る。
