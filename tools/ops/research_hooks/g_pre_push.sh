#!/bin/sh
# G の研究のリポジトリのクローンの pre-push（#427 の条件：g/ の枝だけ、消さない・巻き戻さない、枝ごとに承認された場所だけ。
# g/ops/work は、ユーザーの判断その 40 の 3：tools/ops/・承認された CI の 2 つのファイル・対応する試験。
# g/formal/ は、ユーザーの指示（研究 #145 7953343889 の 2 の 6・10）：形式証明の formal/ だけ
# （.github/ は通さない。研究 #684 が閉じたら、g/formal/ の枝を外す）。
# 通った後に、漏えいの検査のフック（arh の pre-push）を流す。どれかに当たれば push しない。
set -f     # 変更の名の * ? [ を、作業の場所の物に展開しない（#288 E 7954097074）
z=0000000000000000000000000000000000000000
# 枝ごとに、変えてよい場所を分ける（#427：調査の文書。その 40 の 3：g/ops/work は運用の道具・承認された CI・対応する試験だけ）
ok_path() {
  case "$2" in
    refs/heads/g/ops/work)
      case "$1" in tools/ops/*|.github/workflows/verdict.yml|.github/workflows/tests.yml|tests/test_merge_check.py|tests/test_job_state.py|tests/test_verdict*.py|tests/test_ops_*.py) return 0;; *) return 1;; esac ;;
    refs/heads/g/formal/*)
      case "$1" in formal/*) return 0;; *) return 1;; esac ;;
    *)
      case "$1" in docs/notes/[0-9][0-9][0-9]_external_survey*.md|docs/notes/README.md) return 0;; *) return 1;; esac ;;
  esac
}
input=$(cat)
printf '%s\n' "$input" | while read -r lref lsha rref rsha; do
  [ -n "$lref" ] || continue
  case "$rref" in refs/heads/g/*) ;; *) echo "pre-push(G): g/ 以外の枝には push しない（$rref）" >&2; exit 1;; esac
  [ "$lsha" != "$z" ] || { echo "pre-push(G): 枝を消さない" >&2; exit 1; }
  if [ "$rsha" != "$z" ] && ! git merge-base --is-ancestor "$rsha" "$lsha" 2>/dev/null; then
    echo "pre-push(G): 巻き戻し（force）をしない" >&2; exit 1
  fi
  base=$(git merge-base refs/remotes/origin/main "$lsha" 2>/dev/null) || { echo "pre-push(G): origin/main との分岐点が分からない" >&2; exit 1; }
  # 改名は元の名と新しい名の両方で（--no-renames）。commit ごと（merge の中の手の変更も：--diff-merges=remerge）と、
  # 分岐点との差し引きの差分の両方を調べる。git の失敗は、調べずに通さない（E の #427 の 0.1・0.2 の判定）。
  # origin/main は push の前に fetch しておく（古いと、ほかの人の変更まで外の変更として止まる：安全の側）
  c=$(git log --format= --name-only --no-renames --diff-merges=remerge "$base..$lsha") || { echo "pre-push(G): 変更の一覧を読めない" >&2; exit 1; }
  n=$(git diff --no-renames --name-only "$base" "$lsha") || { echo "pre-push(G): 差分を読めない" >&2; exit 1; }
  files="$c
$n"
  IFS='
'                                             # 名は 1 行に 1 つ（空白で切らない）
  for f in $files; do
    ok_path "$f" "$rref" || { echo "pre-push(G): この枝で承認された場所の外の変更（$f、$rref）" >&2; exit 1; }
  done
  unset IFS
done || exit 1
# 漏えいの検査（門）は、共有の写しの決まった場所の物だけを呼ぶ。環境の変数で替えられる入口は持たない（#266 E 7739042945 の ③）
LEAK=/opt/arh-tool/arh/hooks/pre-push
[ -x "$LEAK" ] || { echo "pre-push(G): 漏えいの検査のフックが無い" >&2; exit 1; }
printf '%s\n' "$input" | "$LEAK" "$@"
