副：V-337-fuku（1 人）
枝：v/337-hantei-fuku
先に見た物：PR #337 の差・題・本文、承認の行（decisions.md）、project.toml と roles/、write を読む所。PR のコメントと判定、V_337.md、枝 v/337-hantei は見ていない

# 基盤 #337（T 理論の write に公開の説明 3 枚）の確かめ

## 読んだ版
- 対象 head：fd5fdbaf3dea23833d0abe99e7e59ed97c3cfd5c（PR の headRefOid と同じ）
- 起点 main：06297c6a4c266cb9508be5f9b544bd890132aee0
- 承認の字：手元の origin/main = deb03cf2571b53fab8d78d1d2a9c27fe05990a29 の docs/decisions.md、2026-12-29「継続的な編集権限」の行（番号 8199400211）

## 判定：成る
ユーザーの承認の 3 枚と字が同じで、ファイルは広がっていない。道具の当て方でも効く。直しは要らない。
方式の同一性：該当なし（役の書く場所の設定の 1 行）。

## 根拠
- 差は `profiles/basilisk-cupy/project.toml` の `[roles.t]` の `write` の 1 行だけ。既にある 4 つは残り、`docs/crest_theorems.md`・`docs/crest_overview.md`・`docs/handover_overview.md` の 3 つを足した。承認の行の 3 つと一字ずつ同じ（目で照らした）。
- ディレクトリ（`docs/`）でなくファイルを名指している。`problems.covers` は「同じ道」か「その下」だけを当てるので、ほかの `docs/` のファイルは当たらない。
- 3 つのファイルの行は `covers(w, v)`（同じ道）と `covers(v, w)`（票の範囲が `docs/` など）の両方で当たる。`plan.py` の `rstrip("/")` はファイル名を変えない。
- `arh/config.py` の型は文字列の並びで、足した 3 つは合う。

## 指摘
重大・中：なし。

参考（直さなくてよい）
1. 承認の条件（確かめ済みの表に従う、通常の文書修正まで、T が直し V が独立に確かめ K がマージ、要件の実質の変更と未成立の定理を成立とする字は除く）は `write` に書けない。効くのは decisions.md の行と運用。PR の本文もそう書いている。残すなら `write` の行の上に注を 1 行足せる。元の字（無し） → 新しい字 `# 公開の説明の 3 枚は条件つき（研究の docs/decisions.md 2026-12-29、8199400211）`。
2. `write` は機械で書き込みを止める門ではない。arh と tools の .py で探した範囲では、読むのは型の確かめ（`arh/config.py`）と会話の始めの表示（`tools/ops/plan.py`）だけだった。守りは CLAUDE.md の「write の場所だけに書く」と、K 整備の確認（roles/K.md の「変えたファイルが、書いた役の write の内か」）。
3. PR の本文のとおり、共有の写しの入れ替えは含まない。写しから project.toml を読む道具には、入れ替えまで前の字が出る見込み（写しは開いていない）。

## 照らした所
- 自分で確かめた（目で）：差、承認の行との字の一致、`covers` と `plan.py` の使う所、`config.py` の型、roles/T.md の全文（`write` と食い違う字は見当たらない）。
- 読んだ（語で当たった行だけ）：roles の K・V・N・P。

## 照らしていない所
- 試験と TOML の読み込みは流していない。PR の本文の「1854 件、OK（skipped=2）」は読んだだけ。
- 3 つのファイルが研究の main に在るか、確かめ済みの表（design/checks/1092_fuda.md）の中身。
- 研究の #145 の元の字、#1114、「9 通目」という数え。decisions の後の行で取り消しや変更が在るか。origin は取り直していない。
- .py でない読み手（shell の hook など）、共有の写し、rules.md。

## 台本と命令
台本なし。
- `git diff 06297c6a fd5fdbaf`
- `gh pr view 337 -R t0m0h1r0/ai-research-harness --json title,body,headRefOid`
- `git -C <924d の作業の場所> show origin/main:docs/decisions.md` を「継続的な編集権限」で絞る
- `grep -rnE "\bwrite\b|covers\(" arh tools --include=*.py`
