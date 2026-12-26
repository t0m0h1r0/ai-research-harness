#!/bin/bash
# v0.1 の立ち上げ（ai-research-harness #1、B 7454506851 の順 2、F 7456233572）。新しい LXC（Debian 13）の root の端末で 1 回。
# 人の操作は 2 回（LXC を作る・この台本を流す文を 1 回貼る）、時刻の条件なし。待ち（取得・展開・ログイン）は台本が持つ。
#
#   REV=<基盤のコミット 40 桁> bash bootstrap.sh            本番：ログインし、最後に試しの役割（既定は基盤の道具の役）の会話を開く
#   REV=<…> ARH_REHEARSAL=1 bash bootstrap.sh               通し稽古（試験用の LXC）：場所を /var/tmp/arh-rehearsal の下に、
#                                                            ログイン・会話・venv をしない。写しは --from-archive の書庫のファイル
# 段：0 ホストの検査 → 1 apt → 2 Claude Code（版を固定） → 3 gh のログイン → 4 基盤の道具を REV で取る → 5 restore.py → 6 会話
set -eu
CLAUDE_VERSION=2.1.332
ROLE=${ROLE:-}                                                    # 省けば、段 4 で基盤の道具の役（project.toml）
REV=${REV:?REV（基盤のコミット 40 桁）が要る}
stop() { echo "=== BOOTSTRAP ABORT step=$1 ==="; exit 1; }
[[ "$REV" =~ ^[0-9a-f]{40}$ ]] || stop "rev（40 桁でない）"
[[ "$ROLE" =~ ^[a-z]?$ ]] || stop "role（1 文字）"
[ "$(id -u)" = 0 ] || stop "root（root で流す）"
if [ "${ARH_REHEARSAL:-0}" = 1 ]; then
  BASE=/var/tmp/arh-rehearsal; WORK=$BASE/work; RHOME=$BASE/home; OPT=$BASE/opt
  [ -e /etc/arh-test-host ] && [ ! -e /opt/arh-tool-local ] || stop "rehearsal-host（稽古は試験用のホストだけ）"
  [ -n "${ARCHIVE:-}" ] && [ -f "$ARCHIVE" ] || stop "rehearsal-archive（ARCHIVE に書庫のファイル）"
  [ ! -e "$BASE" ] || stop "rehearsal-leftover（$BASE が既に在る）"
else
  WORK="$HOME/work"; RHOME="$HOME"; OPT=/opt
  # 0：研究のホスト・既に立ち上げた所では止まる（上書きしない）
  [ ! -e /opt/arh-tool-local ] || stop "host（漏えいの検査の置き場が在る：研究のホストか、立ち上げ済み）"
  [ ! -e "$WORK/CLAUDE.md" ] || stop "host（共通の指示が既に在る）"
  [ ! -e /etc/arh-test-host ] || stop "host（試験用のホスト：本番は新しい LXC で。稽古は ARH_REHEARSAL=1）"
fi
echo "== 0 ホストの検査：通った（作業の場所 $WORK）"
# 1：包み（Debian の公式の包み）
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null && apt-get install -y -qq git gh python3 python3-venv curl ca-certificates >/dev/null || stop "apt"
echo "== 1 包み：$(git --version | cut -d' ' -f3)・gh $(gh --version | head -1 | cut -d' ' -f3)・$(python3 --version)"
# 2：Claude Code（公式の入れ方、版を固定。稽古では入れない：試験用のホストの既存の物を変えない）
if [ "${ARH_REHEARSAL:-0}" != 1 ]; then
  export PATH="$HOME/.local/bin:$PATH"
  if ! claude --version 2>/dev/null | grep -q "^$CLAUDE_VERSION "; then
    curl -fsSL https://claude.ai/install.sh | bash -s "$CLAUDE_VERSION" >/dev/null || stop "claude-install"
  fi
  claude --version 2>/dev/null | grep -q "^$CLAUDE_VERSION " || stop "claude-version（$CLAUDE_VERSION でない）"
  # 台本の外の端末でも claude が見つかるように、root の端末の設定に PATH の 1 行を足す（1 回だけ。#1 B 7457179783）
  grep -qsF "# arh-bootstrap: claude" "$HOME/.bashrc" \
    || printf '\n# arh-bootstrap: claude の場所（v0.1）\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$HOME/.bashrc" || stop "path"
  echo "== 2 Claude Code：$CLAUDE_VERSION（新しい端末から claude で起こせる。この端末では $HOME/.local/bin/claude）"
  # 3：gh のログイン（端末で。ブラウザで表示の符号を入れる）。保全の置き先（非公開）と git の取得に使う
  gh auth status >/dev/null 2>&1 || gh auth login --hostname github.com --git-protocol https --web </dev/tty || stop "gh-login"
  gh auth status >/dev/null 2>&1 || stop "gh-login（ログインできていない）"
  echo "== 3 gh：ログイン済み"
fi
# 4：基盤の道具を REV で取る（restore.py をそこから流す。/opt の共有の道具も、restore.py が同じ REV に固定して取る：#1 B 7527953548 の R0）
T=$(mktemp -d /var/tmp/arh-bootstrap-XXXXXX)
trap 'rm -rf "$T"' EXIT
git clone -q https://github.com/t0m0h1r0/ai-research-harness.git "$T/h" && git -C "$T/h" checkout -q "$REV" \
  && [ "$(git -C "$T/h" rev-parse HEAD)" = "$REV" ] || stop "harness-rev"
ROLE=${ROLE:-$(PYTHONPATH="$T/h/tools/ops" python3 -c "import roles; print(roles.load(env=False).lead('tools'))")} || stop "role（project.toml から読めない）"
[[ "$ROLE" =~ ^[a-z]$ ]] || stop "role（project.toml から読めない）"
echo "== 4 基盤の道具：$(git -C "$T/h" rev-parse --short HEAD)"
# 5：復元（写しを戻し、道具・hook・作業の場所・venv を作る。既に在る物は上書きしない）
if [ "${ARH_REHEARSAL:-0}" = 1 ]; then
  mkdir -p "$WORK" "$RHOME" "$OPT"
  python3 -I "$T/h/tools/ops/restore.py" --from-archive "$ARCHIVE" --work "$WORK" --home "$RHOME" --opt "$OPT" --tool-rev "$REV" --roles "$ROLE" --no-venv \
    || stop "restore"
  echo "=== BOOTSTRAP REHEARSAL END（$BASE。消す時：rm -rf $BASE） ==="
  exit 0
fi
python3 -I "$T/h/tools/ops/restore.py" --work "$WORK" --home "$RHOME" --opt "$OPT" --tool-rev "$REV" || stop "restore"
# 6：試しの役割の会話を、その作業の場所で開く（初めての起動で Claude のログインを求められる：端末で済ませる）
echo "== 6 役割 $ROLE の会話を開く。ログインを済ませ、役割が GitHub から自分のキューを読み、未完了の仕事を 1 つ再開するのを見る"
echo "== 最初に「このフォルダを信頼するか」を問われたら、矢印で「Yes, I trust this folder」を選んで Enter（既定は No：Enter だけだと閉じる）"
echo "== 止め方：会話の中で /exit。この会話だけをやり直す時・全ての役割の起こし方は v0.1 の文書（この台本は貼り直さない）"
cd "$WORK/session-$ROLE"
trap - EXIT
rm -rf "$T"                                                     # exec の後は trap が走らないので先に消す（E 7456326040 の軽微 1）
# 復元の確かめの会話は読むだけ（F 7456233572：読むだけの範囲。今の環境の同じ役割と並んで書かないため）。ARH_TRIAL=0 で外す
READ=$(PYTHONPATH="$OPT/arh-tool/tools/ops" python3 -c "import roles, sys; print(roles.load(env=False).reading(sys.argv[1]))" "$ROLE") || stop "role（読む物）"
NOTE=""
[ "${ARH_TRIAL:-1}" = 1 ] && NOTE="これは新しい環境への復元の後の確かめです。GitHub に書かないでください（コメント・ラベル・Issue・PR・push をしない）。自分のキューを読み、未完了の仕事を 1 つ選び、何から再開するかを答えるだけにしてください。"
exec claude "あなたは役割 $(echo "$ROLE" | tr a-z A-Z)。$WORK/CLAUDE.md と、${READ}読み、自分のキュー（GitHub の owner:$ROLE・needs:$ROLE、PR を含む）から始めてください。$NOTE"
