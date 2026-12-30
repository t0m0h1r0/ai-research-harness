# 今の研究のホストでの、漏えいの検査の使い方（#28）

- 対象：今の研究のホストの各セッション（A〜G）の、**push の前**と、**Issue・PR・コメントの投稿の前**。
- 道具：漏えいの検査（`arh/leakcheck.py`、PR #18 でマージ済み。説明は `docs/verification/leakcheck.md`）。
- 要求：R-SEC-7・7a・8、ユーザーの指示その 7（公開の前に検査する仕組み）。
- **動いている研究を止めない**：導入は各セッションの作業の区切りで行う。導入の手順は、共有の git の設定（`git config --global`・`--system`）、ほかのセッションのクローン・ファイルを変えない。G・F は、ほかのセッションのクローンを書き換えない。

## 1. 道具の固定の版を 1 か所に置く（F が 1 回だけ行う）
`<PIN>` は main のマージのコミット（F が決めて、手順の正本 `docs/operations.md` に書く）。
```sh
install -d -m 755 /opt/arh-tool /opt/arh-tool-local
git -C /opt/arh-tool init -q && git -C /opt/arh-tool remote add origin https://github.com/t0m0h1r0/ai-research-harness.git
git -C /opt/arh-tool fetch -q --depth 1 origin <PIN> && git -C /opt/arh-tool checkout -q --detach FETCH_HEAD
git -C /opt/arh-tool rev-parse HEAD > /opt/arh-tool-local/pin          # 固定の版を記録
```
- 版を上げるときも、同じ `fetch` と `checkout --detach` の後に `pin` を書き直す（レビューされた main のコミットだけ）。
- **今のホストでは全てのセッションが同じ管理者の利用者で動くので、権限で「書き換えられない場所」にはできない。** 代わりに、フック（3 節）が毎回、道具が `pin` のコミットのままで、変更（未追跡のファイルを含む）が無いことを確かめ、違えば止める（終了 2）。**`pin` が無い・道具の版や状態を読めない場合も止める**（照合できないものを通さない）。照合は、git がフックに渡す環境の変数を外して行うので、linked worktree からの push でも正しく動く（E の判定 PR #29）。役割ごとの OS の利用者に分けた後（M4）は、管理者の所有で利用者が読むだけの場所になる。

## 2. 禁止の値の一覧（F が 1 回だけ行う。値は GitHub に書かない）
`/opt/arh-tool-local/leak-local.toml`（リポジトリの外。0644）：
```toml
forbidden = [
  "<作業の根のディレクトリのパス>",
  "<この計算機に固有の、公開してはならない語>",
]
```
- ホスト名は道具が自動で検査する（アドレスの形だけ）ので、書かなくてよい。
- この一覧が無いと、push の前の検査は「検査できない」で止まる（設計どおり）。
- **`/opt/arh-tool-local` は研究のホストにだけ置き、試験用のホストには置かない**。ホストの検査（`tools/m3/host_guard.sh`、要求仕様 R-SAFE-2 の (1)）は、これがあれば研究のホストと読んで止まる（ユーザーの指示その 35、PR #138。C の #138 の軽微 1）。試験用のホストで検査が `host-research-tooling` で止まったら、まずこれが置かれていないかを見る。

## 3. push の前のフック（各セッションが、自分のクローンに 1 回）
自分のクローン（の中の任意の場所）で、次の 1 行を実行する。worktree は元のクローンと同じフックを使うので、元のクローンで 1 回でよい。
```sh
H="$(git rev-parse --git-common-dir)/hooks/pre-push"; if [ -n "$(git config --get core.hooksPath)" ]; then echo "core.hooksPath が設定されている（入れてもフックが使われない。F に相談）"; elif [ -e "$H" ]; then echo "既に pre-push のフックがある（上書きしない。F に相談）"; else install -m 755 /opt/arh-tool/arh/hooks/pre-push "$H" && echo "入れた"; fi
```
- **`core.hooksPath` が設定されたクローン**（どの階層の設定でも）では、git は `.git/hooks` のフックを使わず、検査なしで push が通る。1 行はその場合に入れずに止める（E の判定 PR #29 の Minor 1）。F に相談する（設定を外すか、その場所にフックを置くかを決める）。
- 既にフックがあるクローンは上書きしない（中身を確かめて F に相談）。
- 以後の `git push` は、検出（終了 1）か検査できない（終了 2）で止まる。**`--no-verify` で通さない。** 誤検出なら、F に知らせて規則か許可の一覧を直す（目で確かめた二進のファイルは `binary_allow` に足す：`docs/verification/leakcheck.md`）。
- 確かめ方：`git push --dry-run` でフックが動き、`{"mode": "pre-push", … "findings": []}` が出る（何も出なければフックが使われていない。`core.hooksPath` を確かめる）。
- worktree：元のクローンの `.git/hooks` に入れれば、全ての linked worktree からの push にも効く（試験で、worktree からの清潔な push が通り、汚れた push が止まることを確かめた）。

## 4. 投稿の前（Issue・PR・コメント）
本文をファイルに書いてから、検査に通ったときだけ投稿する（`&&` でつなぐ。**パイプで結果を読まない**：パイプは終了の状態を消すので、検出があっても投稿してしまう）。
```sh
python3 -I /opt/arh-tool/arh/leakcheck.py --local /opt/arh-tool-local/leak-local.toml text 本文.md >/dev/null && gh issue comment <番号> -R <owner>/<repo> --body-file 本文.md
```
- **行き先のリポジトリは、毎回 `-R <owner>/<repo>` で書く**（番号はリポジトリの間で重なる。指定が漏れると、別のリポジトリの同じ番号に出る：ccd-two-phase#905）。研究のリポジトリでは、包み `tools/ops/post_checked.sh` を使う。
- **題名も公開される**ので、Issue・PR の作成と題名の編集では、題名も検査する（標準入力で `text -` に渡す。E の判定 PR #29 の Minor 2）：
```sh
LK="python3 -I /opt/arh-tool/arh/leakcheck.py --local /opt/arh-tool-local/leak-local.toml"; T="題名"; printf '%s\n' "$T" | $LK text - >/dev/null && $LK text 本文.md >/dev/null && gh pr create -R <owner>/<repo> --title "$T" --body-file 本文.md
```
  （`printf … | $LK text -` のパイプは入力を渡すだけで、終了の状態は `$LK` のもの。`&&` は `$LK` の終了の状態で止まる）。Issue の作成は `gh issue create -R <owner>/<repo> --title "$T" --body-file 本文.md`。PR の本文の編集も本文の検査の後に。
- 検出のときは、出力（場所と規則の名前だけ。値は出ない）を見て本文を直す：`python3 -I /opt/arh-tool/arh/leakcheck.py --local /opt/arh-tool-local/leak-local.toml text 本文.md`。

## 5. 終了の状態
| 状態 | 意味 | すること |
| --- | --- | --- |
| 0 | 検出なし | push・投稿してよい |
| 1 | 検出あり | 直す（push・投稿しない） |
| 2 | 検査できない（道具・一覧が無い、版が違う、変更がある、時間の上限、git の誤りなど） | push・投稿しない。F に知らせる |

## 6. 限界
- 規則の形に合わない漏えい（自由な文の中の個人の名前など）は見つけない。目での確認は続ける。
- 既に公開されたものは対象でない（履歴は書き換えない方針）。公開済みのものの読み取りの検査は `history` のモード（F が見る）。
- 今のホストでは、道具の書き換えを権限で防げない（1 節）。版の照合で検出する。
