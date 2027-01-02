副：K 整備の副（Opus）
枝：k/394-ichiran
先に見た物：票（#394 段 0）、#394 と #352〜#357 の本文、下の「見た所」の木、製品の公式の文書

# 片側のエンジンの形に依る所の一覧と、接ぎ手の関数の並び（#394 共通化 0 の段 0）

読んだ版：`dad6303602eb77a75069b56fbe2532dd037b5159`（main）。公式の文書は 2027-01-02 に開いた。この紙は案で、コード・試験・設定は替えていない。

## 結論
- **片側の形に依る所を 128 行に分けた：接ぎ手へ 68、原本へ 37、消せる（候補）6、共通にできない 17。** 中身を読んで判じたのは 58 行、残り 70 行は、当たった行と関数の名だけで判じた。
- **形の中心は 4 つ**：処理の見分け（`role.py` の `procs`）、起動の命令（`role_start.py` の `command`）、会話の記録の読み（5 枚以上が、それぞれ自分で読む）、hook の入出力（`tools/ops/hooks/`）。`arh/` の字の当たりは Claude だけで、Codex の語は 0 行。
- **Codex にも hook は在る**（公式の文書）。ただし、失敗・時間切れの時に道具を止める設定の記載が無い、人が信頼するまで飛ばされる、深さの欄の記載が無い、の 3 つが Claude と違う。hook を写すだけでは、#354【共通化 3】の「同じ強さ」にならない。
- **移すと「前は止まり、後は通る」になり得る所に ★ を付けた**。★ の行は、移す票で、壊した入力が止まる試験を先に置く。
- **版の固定と上限の数が、複数の所に写されている**（Claude Code は `2.1.332`・`2.1.358`・`unpinned` の 3 通り）。どれが正かは、この紙では決めない。

## 1. 一覧

### 読み方
- 略：`T/`＝`tools/ops/`、`H/`＝`tools/ops/hooks/`、`L/`＝`experiments/codex-lab/`、`R/`＝`experiments/codex-lab/lab/`、`P/`＝`profiles/basilisk-cupy/`。数字は、読んだ版の行。
- 分け方：**接ぎ手へ**（`tools/ops/engines/claude.py`・`codex.py`）／**原本へ**（`engines.toml`・`project.toml`・役の札など 1 か所に置き、両側の形はそこから作る）／**消せる**（候補。消す前に、歴史に残る事と、指している所が無い事を確かめる）／**共通不可**（訳を書く）。
- 1 行＝1 つの判じ（同じ訳で同じ先へ行く関数は 1 行にまとめた）。1 つのファイルが、複数の行に出る事が在る。
- 読み：**本**＝その関数の中身を読んだ。**行**＝当たった行と、関数の名だけを見た（移す前に中身を読む事）。
- 段：#394 の段の番号。

### 1-1. 運用の道具（tools/ops）

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| A01 | `T/role.py` 86 `procs` | 処理の名（`claude`、版の場所、`codex`、`node`＋`codex.js`） | 接ぎ手へ | `procs` | 2 | 本 | ★ |
| A02 | `T/role.py` 114 `bridge` | 引数 `rc`・`remote-control` | 接ぎ手へ | `procs` の `kind` | 2 | 本 | ★ |
| A03 | `T/role.py` 138 `ASK`・149 `start_text` | `CLAUDE.md` の名を持つ始めの文 | 原本へ | `engines.toml` の `[prompts]` | 3 | 本 | |
| A04 | `T/role.py` 302 `screen_text`・332 `extract` | 端末に出る Claude の画面の形 | 接ぎ手へ | `read_screen` | 3 | 行 | |
| A05 | `T/role.py` 420 `busy`・447 `status` | Claude と Codex を別の枝で数え、文に製品の名を書く | 接ぎ手へ | `procs` の結果だけを読む形へ | 2 | 本 | ★ |
| A06 | `T/role.py` 737 `start`・829 `stop`・865 `main` | `[claude, 文]` の起動、実行ファイル探し、番号での停止 | 接ぎ手へ | `start_argv`・`binary`・`stop` | 3 | 本 | ★ |
| A07 | `T/role_start.py` 50 `listing`・74 `alive`・86 `table` | `claude agents --json` の欄 | 接ぎ手へ | `sessions` | 2 | 本 | ★ |
| A08 | `T/role_start.py` 154 `command` | 起動の引数と `CLAUDE.md` の名 | 接ぎ手へ | `start_argv` | 3 | 本 | |
| A09 | `T/role_start.py` 169 `answered` | 会話の記録から、答えたモデルを読む | 接ぎ手へ | `observed` | 2 | 本 | ★ |
| A10 | `T/role_start.py` 188 `check_start`・273 `confirm`・343 `guard` | `check_claude` を直に呼び、Claude の識別で確かめる | 接ぎ手へ | `start_argv`・`observed`（担当の照らしは共通の側に残す） | 3 | 本 | ★ |
| A11 | `T/team.py` 41 `AGENT` の本文 | 副への指示。`engines.toml` の `delegate` と重なる | 原本へ | `[prompts]` | 4 | 本 | |
| A12 | `T/team.py` 62 `files`・106 `build` | `.claude/settings.json`・`.claude/agents/*.md`・`CLAUDE.md` の形 | 接ぎ手へ | `build_config` | 4 | 本 | ★ |
| A13 | `T/team.py` 273 `seen_version` | 記録の中の hook の付け足しの行 | 接ぎ手へ | `hook_seen` | 4 | 本 | |
| A14 | `T/team.py` 287 `models` | 主と副の記録から、モデルと深さを読む | 接ぎ手へ | `observed`・`helpers` | 2 | 本 | ★ |
| A15 | `H/team_gate.py` 34 `last_model`・54 `model_of` | `transcript_path`・`agent_id` | 接ぎ手へ | `hook_read` | 4 | 本 | ★ |
| A16 | `H/team_gate.py` 31 `FAMILY`・68 `why_model` | モデルの名の形（系の名、`[1m]`） | 接ぎ手へ | `same_model` | 4 | 本 | ★ |
| A17 | `H/team_gate.py` 82 `why_effort` | 入力の `effort.level` | 接ぎ手へ | `hook_read` の `effort` | 4 | 本 | ★ |
| A18 | `H/team_gate.py` 99 `decide`・124 `deny` | 道具の名（`Agent`・`Task`）と、断りの出力 | 接ぎ手へ | `hook_read`・`hook_write`（判じの本体は共通） | 4 | 本 | ★ |
| A19 | `H/no_wait.py` 186 `MONITOR_KEYS`・190 `is_monitor`・198 `log_keys`・224 `decide` | `Bash`・`Monitor`・`run_in_background` | 接ぎ手へ | `hook_read` | 4 | 本 | ★ |
| A20 | `H/launch_guard.py` 24 `TOOL`・30 `_deny`・49 `decide` | 置き場と、断りの出力 | 接ぎ手へ | `hook_read`・`hook_write`・`config_home` | 4 | 本 | ★ |
| A21 | `H/nudge_check.py` 52 `PROBE`・113 `probe`・157 `quota_ok` | 利用枠を聞く命令 | 接ぎ手へ | `usage` | 2 | 本 | ★ |
| A22 | `H/nudge_check.py` 217 `decide` | `stop_hook_active`・`background_tasks`・`session_crons` | 接ぎ手へ | `hook_read`（Codex に無い欄は「無い」） | 4 | 本 | ★ |
| A23 | `H/session_start.py` 201 `output`・205 `main` | `session_title` と、付け足しの出力 | 接ぎ手へ | `hook_read`・`hook_write` | 4 | 本 | |
| A24 | `H/stop_check.py` 38 `decide` | `stop_hook_active`・`background_tasks` | 接ぎ手へ | `hook_read`・`hook_write` | 4 | 本 | ★ |
| A25 | `T/usage_now.py` 19 `CMD`・22 `windows` | 短い `claude -p` と `rate_limit_event` | 接ぎ手へ | `usage` | 2 | 本 | |
| A26 | `T/meter.py` 42 `transcript`・57 `read_transcript` | 記録の場所と、トークンの欄 | 接ぎ手へ | `spent` | 2 | 行 | |
| A27 | `T/meter_roles.py` 57 `wake`・82 `add_answers`・95 `read`・118 `read_side`・127 `collect`・172 `main` | 同じ。副の記録も読む | 接ぎ手へ | `spent`・`helpers` | 2 | 行 | |
| A28 | `T/waits.py` 364 `self_meter` | 今の会話の識別を渡す環境の変数 | 接ぎ手へ | `own_session` | 2 | 行 | |
| A29 | `T/plan.py` 353 `helpers` | `subagents/*.meta.json` | 接ぎ手へ | `helpers` | 2 | 本 | ★ |
| A30 | `T/plan.py` 43 `FAMILIES`・84 `ticket`・99 `usage_state`・138 `plan`・379 `collect`・479 `main` | 票の字と枠が `fable`・`opus`・`sonnet` | 原本へ | `[classes]` の standard・advanced・final | 2 | 行 | ★ |
| A31 | `T/labels.py` 28 `EXTRA` | ラベル `wait:fable` | 原本へ | 区分の名（今の票のラベルの付け替えを伴う） | 6 | 行 | |
| A32 | `T/limit_audit.py` 15 `audit` | 上限と系の名の固定値の写し | 原本へ | 検べる値は原本から読む。替える前の値との比べは残す | 2 | 行 | ★ |
| A33 | `T/memo.py` 154 `main` | 記憶の場所 `projects/<名>/memory` | 接ぎ手へ | `state_paths` | 5 | 行 | |
| A34 | `T/preserve.py` 100 `slug`・105 `sources` | 設定と記憶の場所 | 接ぎ手へ | `state_paths` | 5 | 行 | |
| A35 | `T/preserve.py` 77 `DENY_NAMES`・79 `SECRET_SHAPES` | 写さない名と鍵の形 | 共通不可 | 製品ごとに鍵の形が違う。**両側の和**を 1 か所に置き、どちらの保存でも全部を見る | 5 | 行 | ★ |
| A36 | `T/restore.py` 75 `NO_UPDATE`・170 `apply_update`・188 `plan`・222 `place`・240 `local_values` | `.claude` の下の場所と権限 | 接ぎ手へ | `state_paths` | 5 | 行 | ★ |
| A37 | `T/rebuild.py` 44 `AI_ENV`・845 `SESSION_ENV`・849 `only_env` | 会話の中で動いている事の見分け | 接ぎ手へ | `own_session` | 5 | 行 | ★ |
| A38 | `T/rebuild.py` 273 `watched`・359 `PIN_NAMES`・364 `check2_claude`・373 `check2_codex`・387 `CHECK2`・399 `install_claude`・439 `install_codex` | 入れ方と、入った物の照らし | 接ぎ手へ | `install`・`check_installed` | 5 | 行 | ★ |
| A39 | `T/rebuild.py` 467 `LOGINS`・471 `logins`・475 `program`・480 `logged` | `claude auth`・`codex login` の状態 | 共通不可 | 認証は製品ごと。接ぎ手の `login_state` が「在る・無い・読めない」だけを返す | 5 | 行 | ★ |
| A40 | `T/rebuild.py` 518 `HOOKS`・521 `user_settings`・534 `hooks_registered` | `settings.json` の hook の欄 | 接ぎ手へ | `build_config`・`hook_seen` | 4 | 行 | ★ |
| A41 | `T/rebuild.py` 764 `engine_dir`・770 `engine_build`・774 `agents`・780 `check_agents` | 片側ごとの設定の置き場 | 接ぎ手へ | `build_config` | 4 | 行 | |
| A42 | `T/rebuild.py` 861 `listed`・870 `seen`・875 `check9`・937 `start_p`・956 `do9` | 最初の役の起動と、その確かめ | 接ぎ手へ | `start_argv`・`sessions`・`observed` | 3 | 本 | ★ |
| A43 | `T/rebuild.py` 976 `table`・1010 `check10`・1029 `STEPS`・1053 `parse` | 段の表の製品の名と `--engine` | 原本へ | エンジンの一覧は `engines.toml` から | 5 | 行 | |
| A44 | `T/bootstrap.sh` 10・34〜44 | 版の固定と、Claude だけの入れ方 | 原本へ | `rebuild-pins.toml`。入れる所は `install` | 5 | 行 | ★ |
| A45 | `T/bootstrap.sh` 67〜78 | `claude "<始めの文>"` | 接ぎ手へ | `start_argv`・`[prompts]` | 3 | 行 | |
| A46 | `T/arh_env.py` 330 `doctor` | `claude --version` | 接ぎ手へ | `version` | 2 | 行 | |
| A47 | `T/arh_env.py` 528 `start_text`・574 `resume` | `CLAUDE.md` の名と、`claude.ai` の側を人が見る段 | 原本へ | `[prompts]`。人が見る所の文は接ぎ手の `human_checks` | 3 | 行 | |
| A48 | `T/envmark.py` 102 `release` | 手放す前に、処理を数える | 接ぎ手へ | `procs` | 2 | 本 | ★ |
| A49 | `T/switch.py` 115 `check` | 処理の数えと、`claude.ai` の側を人が見る段 | 接ぎ手へ | `procs`・`human_checks` | 2 | 行 | ★ |
| A50 | `T/writer_guard.py` 56 `binding` | 名の組 `("claude","codex")` | 原本へ | エンジンの一覧（空・未知の名は止まる） | 2 | 本 | ★ |
| A51 | `T/writer_guard.py` 158 `check_claude` | 相手の側が止まっている事を、Claude の側からだけ見る | 接ぎ手へ | `procs` を全部の接ぎ手で呼ぶ 1 つの関数（#352【共通化 1】） | 3 | 本 | ★ |
| A52 | `T/session_gate.py` 30 `check` | 名の組 | 原本へ | エンジンの一覧 | 2 | 本 | ★ |
| A53 | `T/approved_transition.py` 79 `execute` | 名の組（移る前と後） | 原本へ | エンジンの一覧 | 5 | 行 | ★ |
| A54 | `T/blind_eval.py` 57 `score` | 名の組と、「Claude を基準に Codex を測る」式 | 原本へ | 基準の側の名を設定に。合否の線は替えない | 6 | 行 | ★ |
| A55 | `T/verdict.py` 120 `outside`・127 `OUTSIDE` | 外の書き手の名 `codex` | 原本へ | `project.toml` の `[external_writer]`。欄が消えても拒む今の守りは残す | 4 | 行 | ★ |
| A56 | `T/engine_profile.py` 15 `settings`・24 `compile_team` | 2 つの側の列を手で並べる | 原本へ | エンジンの一覧で回す | 2 | 本 | |
| A57 | `T/engine_profile.py` 19 `start`・60 `codex_view`・70 `build` | 指示書の名と、語の置き換え | 接ぎ手へ | `instructions`・`build_config` | 4 | 本 | |
| A58 | `T/through.py` 全体（193 `busy`、197 `start_roles`、292 `backup`、371 `main` ほか） | Claude の画面と処理を前提にした、旧い通しの道具 | 消せる | 候補。`docs/v0.5-*`・`WRITER.md`・`crest-mode`・`writer_guard.py`・`rehearsal_v05/v061.sh` が指すので、そこを先に外す | 6 | 行 | |
| A59 | `T/rehearsal_v05.sh`・`rehearsal_v061.sh`・`rehearsal_v070b.sh`・`rehearsal_v5.sh` | 版ごとの稽古の台本 | 消せる | 候補。`docs/shared-tool-v060`・`v070` の文が指す | 6 | 行 | |
| A60 | `T/measure_hook_v062.sh`・`measure_hook_v063.sh` | その版の hook の時間の測り | 消せる | 候補。2 枚は互いを指すだけ（見た所の中では） | 6 | 行 | |

### 1-2. ほかの道具（tools の残り）

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| B01 | `tools/exp201/runner.py`・`tools/exp201/blind.py` | `claude -p` の出力と記録 | 共通不可 | Claude だけを測る、終わった比べの実験。再現の記録として、そのまま残す | - | 行 | |
| B02 | `tools/m3/fetch_paste.txt`・`rc_auto.sh`・`rc_setup.sh` | Remote Control の試験 | 共通不可 | 製品の機能そのものの試験の記録 | - | 行 | |
| B03 | `tools/m5/auto.sh`・`section_c.sh` | 同じ | 共通不可 | 同じ | - | 行 | |

### 1-3. 基盤の本体（arh）

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| C01 | `arh/dispatch.py` 43〜45 の禁止の道具・458 `_skill_names` | Claude の道具と skill の名 | 共通不可 | 許可の仕組みは製品ごと。接ぎ手の `deny_config` に閉じる | 4 | 行 | ★ |
| C02 | `arh/dispatch.py` 411 `role_prompt` | 始めの文 | 原本へ | `[prompts]` | 3 | 本 | |
| C03 | `arh/dispatch.py` 420 `claude_argv` | `claude -p` の引数 | 接ぎ手へ | `once_argv` | 3 | 本 | ★ |
| C04 | `arh/dispatch.py` 433 `_json_records`・467 `check_stream`・532 `end_reason_of`・804 `read_stream` | stream-json の型と、終わりの訳 | 接ぎ手へ | `read_stream` | 3 | 行 | ★ |
| C05 | `arh/dispatch.py` 813 `read_session`・826 `role_body`・855 `role_run` | 識別の読みと、実行 | 接ぎ手へ | `read_stream`・`once_argv` | 3 | 行 | |
| C06 | `arh/sessionstate.py` 169 `load_registry`・201〜228 | 動いている会話の登録のファイル | 接ぎ手へ | `sessions` | 2 | 本 | ★ |
| C07 | `arh/sessionstate.py` 232 `transcript_path`・246 `tail_turn_records`・283〜335 | 記録の場所・型・誤りの形 | 接ぎ手へ | `turns` | 2 | 本 | |
| C08 | `arh/sessionstate.py` 43 `_MODEL`・76〜78・347 `classify`・505 `detect` | モデルの名と、利用枠の誤りの名 | 接ぎ手へ | `turns`（状態の 5 つの名は共通） | 2 | 行 | |
| C09 | `arh/usage.py` 27 `MCP_ALLOWED`・54 `_records`・88 `summarize_file`・242 `summarize` | 記録の型と、道具の名 | 接ぎ手へ | `spent` | 2 | 行 | |
| C10 | `arh/doctor.py` 40 `_version`・75 `check_claude_version` | 版の読み | 接ぎ手へ | `version` | 2 | 行 | |
| C11 | `arh/doctor.py` 93 `check_claude_auth` | 認証の状態 | 共通不可 | A39 と同じ。`login_state` | 5 | 行 | ★ |
| C12 | `arh/doctor.py` 205 `check_triggers`・253 `is_rc_server`・266 `count_rc_servers`・275 `check_existing_env`・350 `run_all` | 定期の起動・橋・設定の場所 | 接ぎ手へ | `procs`・`state_paths`・`human_checks` | 2 | 行 | |
| C13 | `arh/deploy.py` 41 `DENY_BASH`・44 `DENY_LAUNCH_TOOLS`・46 `DENY_SKILLS`・152 `role_settings` | `permissions.deny` の形 | 共通不可 | 許可の仕組みは製品ごと。「何を禁じるか」は原本に 1 つ、形は `deny_config` | 4 | 本 | ★ |
| C14 | `arh/deploy.py` 76 `check_prefix`・112 `system_overlaps`・166 `plan`・368〜 の段・429 `separation_result` | `.claude` の置き場と、指示書の名 | 接ぎ手へ | `state_paths`・`build_config` | 5 | 行 | ★ |
| C15 | `arh/admin.py` 160 `_claude_dir`・193 `_fix_dir` ほか | 役の利用者ごとの `.claude` | 接ぎ手へ | `state_paths` | 5 | 行 | ★ |
| C16 | `arh/verify.py` 67 `Paths`・525 `check_auth` | 認証の候補の場所と、確かめ | 共通不可 | 認証は製品ごと。`login_state` | 5 | 行 | ★ |
| C17 | `arh/verify.py` 253 `check_models` | 短い起動で、答えたモデルを照らす | 接ぎ手へ | `once_argv`・`read_stream` | 2 | 行 | ★ |
| C18 | `arh/verify.py` 308 `PERM_PROMPT`・312 `judge_permissions`・345 `check_permissions` | 許可の拒みが効く事の試し | 共通不可 | 許可の仕組みは製品ごと。試す場面の並びは共通にできる | 4 | 行 | ★ |
| C19 | `arh/config.py` 20 `MODEL_ID`・21 `MODEL_ALIASES`・247〜253 | モデルの名の形と、系の鍵 | 原本へ | `engines.toml` の一覧。一覧に無い名は止める | 2 | 行 | ★ |
| C20 | `arh/config.py` 216 の `claude_code`・543 `unpinned` | 版の固定の欄の名 | 原本へ | `rebuild-pins.toml` | 5 | 行 | ★ |
| C21 | `arh/config.py` 224 の認証の種類・34 の鍵の形 | 認証の種類の名 | 共通不可 | 認証と鍵は製品ごと。鍵の形は A35 と同じく両側の和 | 5 | 行 | ★ |
| C22 | `arh/__main__.py` 54 `cmd_sessions`・112 `cmd_doctor`・155 `cmd_usage`・283 `cmd_dispatch`・319 `cmd_role_run`・391 `main` | `--claude-home` など | 接ぎ手へ | `--engine` と `state_paths`（前の引数は残す） | 2 | 行 | |
| C23 | `arh/units/arh-role@.service` 15・19 | 標準の誤りのファイルの名 | 原本へ | エンジンに依らない名（動いている役の版の入れ替えと一緒に） | 5 | 行 | |
| C24 | `arh/leak_rules.toml` 15・33〜35 | 鍵の形と、作者の noreply | 共通不可 | 鍵の形は製品ごと。A35 と同じく両側の和 | 5 | 行 | ★ |

### 1-4. 設定と役の札（profiles）

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| D01 | `P/engines.toml` 全体 | 区分と、両側の名・深さ・文 | 原本へ | ここが原本。Claude の側の名は `project.toml` に在り、片側だけがここに在る | 1 | 本 | |
| D02 | `P/project.toml` 44 | 版の固定 `unpinned` | 原本へ | `rebuild-pins.toml` と 1 つにする | 5 | 行 | |
| D03 | `P/project.toml` 67〜69、`profiles/resume-test/project.toml` 58〜60 | 認証の種類と置き場の名 | 共通不可 | 認証は製品ごと | 5 | 行 | |
| D04 | `P/project.toml` 86・107・128・150・171（主のモデル） | Claude のモデルの名 | 原本へ | 役には区分を書き、名は `engines.toml`（**字を替える時はユーザーの承認**） | 2 | 行 | |
| D05 | `P/project.toml` 95・116・137・159・180・191〜198（副の数・モデル・深さ） | 系の名を鍵にした上限 | 原本へ | 区分を鍵に（#353【共通化 2】。**上限の行はユーザーの承認**） | 2 | 行 | ★ |
| D06 | `P/project.toml` 207・209・217 | `reset_opus`・`fable_low`・最終の確かめ | 原本へ | 区分の名（同じく承認） | 2 | 行 | |
| D07 | `P/project.toml` 222〜225 `[external_writer]` | 外の書き手の名 | 原本へ | そのまま。両側が書き手になる時の意味は #354 で決める | 4 | 行 | ★ |
| D08 | `P/rebuild-pins.toml`、`P/k4-1.toml` 15 | 版と、入れる物の在りか | 原本へ | 1 枚に | 5 | 行 | |
| D09 | `P/roles/K.md` 10・`N.md` 7・`P.md` 8・14〜21・`T.md` 7・25・`V.md` 5・16〜27 | 系の名と上限の字 | 原本へ | 区分の語で書き、片側の名は作り出す（今は `codex_view` が語を置き換える。**権限・上限の行は承認**） | 2 | 行 | |
| D10 | `P/rules.md` 23・46、`P/problem.md` 5 | 系の名と、`CLAUDE.md` の名 | 原本へ | 同じ | 6 | 行 | |
| D11 | `P/CLAUDE.md` の `@HOST.md` | 取り込みの書き方 | 接ぎ手へ | `instructions`（Codex の側は `codex_view` が文に替える） | 4 | 本 | |
| D12 | `profiles/resume-test/project.toml` 48・73・94・109 | 版とモデルの名 | 原本へ | 同じ（試験用の設定） | 6 | 行 | |

### 1-5. Codex の実験の置き場（experiments/codex-lab）

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| E01 | `R/rpc.py` 4 `Server`、`R/bridge.py` 6 `connect`・14 `relay` | app-server との通信 | 接ぎ手へ | 接ぎ手の中の通信（外に出さない） | 3 | 本 | |
| E02 | `R/control.py` 21 `status`・38 `thread`・40 `answer` | 会話の識別と答えの読み | 接ぎ手へ | `sessions`・`turns` | 2 | 本 | |
| E03 | `R/control.py` 42 `run`・89 `worker`・133 `supervise` | 送信と、見張り | 接ぎ手へ | `send`・`start_argv`（見張りの決まりは共通へ） | 3 | 本 | ★ |
| E04 | `R/dispatch.py` 110 `Remote` | 始める・送る・読む | 接ぎ手へ | `send`・`turns`（`Job` の「不明なら再送しない」は共通へ） | 3 | 本 | ★ |
| E05 | `R/local.py` | 手元の端末をつなぐ（pairing） | 接ぎ手へ | `attach` | 3 | 本 | |
| E06 | `R/isolated-us`、`R/codex` | 砂場・承認・切った機能の引数 | 共通不可 | 砂場は製品の仕組み。`deny_config` に閉じる | 4 | 本 | ★ |
| E07 | `R/start`、`R/wait-lab.sh` | 起動の包み | 接ぎ手へ | `start_argv`（演習の計算の待ちは移さない） | 3 | 本 | |
| E08 | `R/model_policy.py` 10 `policy`・14 `matches`・17 `sync` | モデルの一覧・深さ・替え方 | 接ぎ手へ | `observed`・`same_model`。6・7 の決めの値は原本へ | 2 | 本 | ★ |
| E09 | `R/recovery.py` 15 `inventory`・19 `save`・50 `restore` | 会話の保存の形 | 接ぎ手へ | `state_paths` | 5 | 本 | |
| E10 | `R/daily.py` 19 `TABLES`・52 `archive`・83 `recover` | 保存する表と、記録 | 接ぎ手へ | `state_paths` | 5 | 本 | |
| E11 | `R/daily.py` 35 `SECRET_SHAPES`、`R/safety.py` 13 `credentials` | 鍵の形と、認証の場所 | 共通不可 | A35 と同じ。**両側の和**にする | 5 | 本 | ★ |
| E12 | `L/install` 24〜47 | 版と、入れ方 | 接ぎ手へ | `install`。版は `rebuild-pins.toml` | 5 | 本 | ★ |
| E13 | `L/schedule` | 保存の定期の名 | 原本へ | 名は 1 つの表に。登録は #357【共通化 6】の答えの後 | 5 | 本 | |
| E14 | `R/fence.py` 9 `current`、`R/shared.py` 10 `profile` | `Writer(ROOT,'codex')`、Codex の側だけの読み | 接ぎ手へ | 担当の照らしを、エンジンの名を渡す 1 つの形に | 3 | 本 | ★ |
| E15 | `L/compat.py` | Claude の側が替わらない事の確かめ | 接ぎ手へ | 接ぎ手の試験（両側の出来上がりを照らす形へ） | 1 | 本 | |
| E16 | `R/test_*.py` 6 枚 | Codex の側の試験 | 接ぎ手へ | 接ぎ手の試験（同じ場面を両側に） | 3 | 行 | |
| E17 | `R/crest-mode`・`cycle.py`・`drill.py`・`exercise.py` | 切り替えの演習（両側の名を直に書く） | 消せる | 候補。切り替えが共通の命令に移った後。今は互いと `control.py`・`daily.py`・`recovery.py` が使う | 6 | 本 | |
| E18 | `L/authority.py`・`independent.py`・`live.py`・`transfer.py`・`vault.swift` | その時の移しと判じの台本 | 消せる | 候補。`transfer.py`・`vault.swift` は保存に使うので、#357 の答えの後 | 6 | 本 | |
| E19 | `L/README.md`・`LIMITS.md`・`SESSION.md`・`WRITER.md`・`HANDOVER.md`・`OUTGOING.md` の手引き 6 枚 | Codex の側だけの手引き | 原本へ | 1 枚の手引きへ（#394 の段 6） | 6 | 本 | |

### 1-6. 文書（docs・README）と .github

| 番号 | 所 | 依る形 | 分け方 | 移る先・訳 | 段 | 読み | 印 |
|---|---|---|---|---|---|---|---|
| F01 | `README.md` 3・5・7〜 | 「Claude Code を…」の前提と入口 | 原本へ | 両側の入口を 1 つの表で | 6 | 本 | |
| F02 | `docs/architecture.md`（17 行）、`docs/requirements.md`（字の当たり 37 行） | Claude だけを前提の要件と設計 | 原本へ | 要件の字はユーザーの承認が要るかを P 統括が見る | 6 | 行 | |
| F03 | `docs/config.md` 24〜55 | 設定の欄の説明 | 原本へ | D02〜D06 と一緒に | 2 | 行 | |
| F04 | `docs/role-start.md`、`docs/v0.5-renew-one-role.md`、`docs/v0.7-deploy-resume.md`、`docs/ac09-resume-ssh.md` | 起動・やり直しの手順 | 原本へ | 1 枚の手引きへ | 6 | 行 | |
| F05 | `docs/team-rebuild.md`、`docs/shared-tool-swap.md`、`docs/test-host.md` | 作り直し・入れ替え・試験の手順 | 原本へ | 1 枚の手引きへ | 6 | 行 | |
| F06 | `docs/rules-detail.md` 21〜26、`docs/blind-eval.md` 47・53 | モデルの使い分けと、比べの名 | 原本へ | 区分の語 | 6 | 行 | |
| F07 | `docs/shared-tool-v040〜v084-user-text.md`、`shared-tool-redo-user-text.md`、`claude-md-rename-user-text.md`、`v0.2〜v0.5-*-user-text.md`、`v0.5-through-plan.md` | 終わった版の、貼る文 | 消せる | 候補。終わった版だけ。今の版の文は残す | 6 | 行 | |
| F08 | `docs/v0.1-user-text.md`、`docs/v0.1.md` | 環境を失った時の入口 | 原本へ | 両側の入口に替わるまで消さない（README が指す） | 6 | 行 | |
| F09 | `docs/verification/*`、`docs/usage/*` | その時の確かめと測りの記録 | 共通不可 | 記録は後で書き換えない | - | 行 | |
| F10 | `docs/m3-ssh-route.md`、`docs/m5-test-plan.md`、`docs/exp201-runbook.md`、`docs/exp201-stage3-runbook.md` | Claude の機能の試験の計画 | 共通不可 | B01〜B03 の記録の対 | - | 行 | |

`.github/` の 2 枚（`tests.yml`・`verdict.yml`）には、片側の形に依る所は無かった（2 枚とも全文を見た）。

### 1-7. 件数

**字の当たり**（`git grep -IiE` の行数／ファイルの数。1 行に何度出ても 1）

| 場所 | ファイル | Claude の語 | Codex の語 | 形の語 |
|---|---|---|---|---|
| `tools` | 78 | 352／40 | 88／11 | 177／29 |
| `arh` | 24 | 154／11 | 0／0 | 69／9 |
| `profiles` | 14 | 57／12 | 12／4 | 1／1 |
| `experiments/codex-lab` | 42 | 76／19 | 113／27 | 61／17 |
| `.github` | 2 | 0／0 | 0／0 | 0／0 |
| `docs` | 65 | 371／53 | 8／3 | 106／28 |
| `README.md` | 1 | 3／1 | 0／0 | 0／0 |

#394 の本文の数（例：`arh` の Claude 153 行 9 枚）とは、語の並びと場所の取り方が違うので、合わない。

**判じた数**（上の表の行の数。字の当たりとは別の物）

| 場所 | 接ぎ手へ | 原本へ | 消せる | 共通不可 | 計 |
|---|---|---|---|---|---|
| `tools/ops` | 41 | 14 | 3 | 2 | 60 |
| `tools` の残り | 0 | 0 | 0 | 3 | 3 |
| `arh` | 13 | 4 | 0 | 7 | 24 |
| `profiles` | 1 | 10 | 0 | 1 | 12 |
| `experiments/codex-lab` | 13 | 2 | 2 | 2 | 19 |
| `docs`・`README.md` | 0 | 7 | 1 | 2 | 10 |
| **計** | **68** | **37** | **6** | **17** | **128** |

中身を読んで判じた行は 58、当たった行と関数の名だけで判じた行は 70。★ は 61 行。

**探し方**（読んだ版の木で）
```
C='claude|anthropic|opus|sonnet|haiku|fable'
X='codex|AGENTS\.md|openai|gpt-[0-9]'
git grep -IicE "$C" HEAD -- tools arh profiles experiments/codex-lab .github docs README.md
git grep -IicE "$X" HEAD -- （同じ場所）
```
形の語の並び（3 つめの数え）：`hookSpecificOutput|permissionDecision|tool_name|tool_input|tool_response|transcript_path|stop_hook_active|hook_event_name|SessionStart|PreToolUse|PostToolUse|SubagentStop|SubagentStart|UserPromptSubmit|PreCompact|rate_limits|five_hour|seven_day|used_percentage|isSidechain|sessionId|session_id|cache_read_input_tokens|cache_creation|bypassPermissions|permission-mode|permission_mode|settings\.json|settings\.local|\.credentials|stream-json|output-format|--resume|--continue|--agents|--effort|--model|additionalContext|systemMessage|subagent_type|run_in_background|app-server|thread/|turn/|config\.toml|approval_policy|sandbox_mode|model_reasoning_effort|CODEX_HOME|rollout|\.jsonl|tmux`（`tmux`・`.jsonl`・`session_id` は、片側に依らない行も拾う）。

関数の行は、`grep -nE '^\s*(def|class) |^[A-Z_0-9]+ *='` で引いた。

**名の語が当たった 146 枚は、どれも上の表のどこかの行に入っている**（名で、または `docs/verification/*` のようなまとめの形で。台本で照らした）。

**見ていない所**
- `bin/` と `tests/`。この票の置き場に無い。**`tests/` は、段 1 で増えない仕掛けを置く先なので、先に同じ数えが要る**。
- 当たりの無いファイルの中身（字が無くても形に依る所は、見つけられない）。例：`tools/ops/compute_gate.py`・`handover.py`・`release_check.py`・`launch_approved.py`・`deploy_entry.sh`・`tools/ops/research_hooks/`。
- リポジトリの外（動いているホストの設定、共有の道具の写し、研究のリポジトリの側の写し）。

## 2. 接ぎ手の関数の並び（案）

### 共通の決まり
- 2 枚は、**同じ名・同じ引数・同じ返す形**を持つ。呼ぶ側は製品の名を書かず、`engines.toml` の一覧と `--engine` から接ぎ手を選ぶ。一覧に無い名は止める。
- **片側に無い時**：関数は省かず置き、`Missing("無い", 訳)` を投げる。命令は「無い：〈エンジン〉の〈関数〉。訳：…」と出して、0 でない終わりで止まる（手本は `rebuild.py` 39 `MISSING`・40 `NO_LAUNCH`）。空の一覧・0・偽を、「無い」の代わりに返さない。
- **読めなかった時**は「無い」と分けて `Unknown` を投げる。門と停止の確かめは、`Missing` も `Unknown` も「止める」と数える。
- 値は、利用枠・番号・名だけを返す。認証の中身は、どの関数も読まず、返さない。

### 並び

| 名 | 引数 | 返す物 | Claude の今の所 | Codex の今の所 | 片側に無い時 |
|---|---|---|---|---|---|
| `binary` | 環境 | 実行ファイルの道 | A06・A38 | A38・E12 | 止まる |
| `version` | 実行ファイル | 版の字 | A46・C10 | A38 | 止まる |
| `instructions` | 役・原本 | 指示書の名と字 | A57・D11 | A57 | 止まる |
| `start_argv` | 役・題・モデル・深さ・文・識別 | 引数の並び | A06・A08・A42・A45 | E03・E07 | Codex：識別を先に決めて渡す口は確かめていない → `Missing`。識別は、始めた後に `sessions` で読む |
| `resume_argv` | 識別 | 引数の並び | 今の道具に無い（手順の文だけ：F04） | E03 | 止まる |
| `once_argv` | 文・モデル・深さ・上限 | 短い 1 回の引数 | A21・A25・C03・C17 | 今の道具に無い（公式には `codex exec` が在る） | 止まる |
| `read_stream` | 行の並び | 答えたモデル・終わりの訳・誤り | C04・C05・C17 | 今の道具に無い（公式には `codex exec --json`） | 止まる |
| `attach` | 識別 | 人が開く手順 | A08 の `--remote-control` | E05 | 「無い」と出す |
| `send` | 識別・文・送信の番号 | 受け取り／不明 | **無い**（会話の中の製品の道具だけ。今の `tools/ops` に送る関数は無い） | E03・E04 | Claude：`Missing`。不明の時は、どちらも再送しない |
| `stop` | 処理の番号・識別 | 止まった／残った | A06 | 今の道具に無い（公式には `turn/interrupt`） | 止まる。名の一致で止めない |
| `procs` | `/proc` の場所 | 番号・引数・場所・種類（会話・橋・サーバ） | A01・A02・A05・A48・A49・A51・C12 | A01（引数 `include_codex` の時だけ） | 止まる |
| `sessions` | 場所 | 識別・名・番号・場所・状態 | A07・A42・C06 | E02 | 止まる |
| `own_session` | 環境の変数 | 今の会話の識別 | A28・A37 | 確かめていない | 「無い」と出す |
| `turns` | 識別 | 順番・最後の状態・誤りの種類 | C07・C08 | E02・E04 | 止まる |
| `observed` | 識別 | 実際に答えたモデル・深さ・時刻 | A09・A10・A14・A42 | E08 | 止まる（設定の値で代えない） |
| `same_model` | 決めた名・見た名 | 同じ／違う | A16 | E08 | 止まる |
| `helpers` | 識別 | 副の一覧・モデル・深さ | A14・A27・A29 | 今の道具に無い（Lab は副を切っている） | 止まる。0 と数えない |
| `usage` | なし | 窓ごとの使用率・戻る時刻 | A21・A25 | 今の道具に無い | 「無い」と出し、**枠が余っている事にしない** |
| `spent` | 識別・期間 | トークンの合計 | A26・A27・C09 | 今の道具に無い | 「無い」と出す |
| `read_screen` | 端末の字 | 人の答えを待つ形か | A04 | 今の道具に無い | 「無い」と出す |
| `hook_read` | 標準入力の字 | 共通の出来事（種類・道具・引数・モデル・深さ・裏の仕事） | A15・A17〜A20・A22〜A24 | 今の道具に無い | 欄ごとに「無い」。門は止める |
| `hook_write` | 通す・断る・付け足す | 標準出力の字と終わりの番号 | A18・A20・A23・A24 | 今の道具に無い | 止まる |
| `hook_seen` | 識別 | hook が実際に走った跡 | A13・A40 | 今の道具に無い | 止まる（「置いた」を「走った」にしない） |
| `build_config` | 原本・置き先 | 道とバイトの組 | A12・A40・A41・A57・C14 | A41・A57 | 止まる |
| `deny_config` | 禁じる事の原本 | 片側の許可・砂場の設定 | C01・C13 | E06 | 表せない禁止が 1 つでも在れば止まる |
| `config_home`・`state_paths` | ホーム・作業 | 設定・記憶・記録の場所 | A20・A33・A34・A36・C12・C14・C15・C22 | E09・E10 | 止まる |
| `login_state` | なし | 在る・無い・読めない | A39・C11・C16 | A39 | 「読めない」 |
| `install`・`check_installed` | 固定の表 | 入れた／合わない | A38・A44 | A38・E12 | 止まる |
| `human_checks` | なし | 人が見る所の文 | A47・A49・C12 | 今の道具に無い | 「無い」と出す |

`Writer` と担当の印（A50〜A52・E14）、`Job` の再送しない決まり（E04）、票・承認・番号の記録（`role_start.py`）は、接ぎ手に入れず、共通の側に 1 つ置く。

### ★ の所で、移す時に崩れやすい形
1. **処理の数え**（A01・A05・A48・A49・A51）：今の `procs` は、Codex を `include_codex` の時だけ数える。接ぎ手に分けると、片方の接ぎ手を呼び忘れた時に、動いている物を「居ない」と読む。共通の側は、一覧の全部の接ぎ手を呼び、1 つでも読めなければ止める。
2. **名の組**（A50・A52・A53・A54）：`("claude","codex")` を一覧から作る形にすると、一覧に足しただけの名が門を通る。一覧の試験で、2 つの名に固定する。
3. **hook の失敗**（A12・A15〜A20・A40）：Claude の側の結線は、失敗した時に止める設定にできる。Codex の側は、公式の文書に同じ設定の記載を見なかった（3 節）。
4. **深さ**（A17）：Codex の hook の入力に、深さの欄の記載を見なかった。欄が無い時に通すと、今の照らしが抜ける。
5. **無い欄**（A19・A22・A24）：`background_tasks` が無い事を「裏の仕事が無い」と読まない。
6. **一覧の幅**（A30・A32・C19・D05）：系の名を区分に替える時、知らない名が `advanced` などの既定に落ちない事。
7. **鍵の形**（A35・C21・C24・E11）：`preserve.py` と `daily.py` に写しが在る。1 つにする時は和にし、片方にだけ在る形を落とさない。
8. **起動の前の照らし**（A10・E14）：`check_claude` を `check(engine)` に替える時、`.arh-engine` の無い場所の今の動きを替えない。
9. **外の書き手**（A55・D07）：`OUTSIDE` は、設定の欄が消えても拒むための二重の守り。原本へ移しても、欄が無い時は止める。

## 3. 製品の側で決まる事（公式の文書）

どれも 2027-01-02 に開いた。頁には日付の記載を見なかった。「見なかった」は、開いた字の範囲での事で、「無い」とは言わない。

| 事 | Claude Code | Codex | 差と、注意 |
|---|---|---|---|
| 指示書 | `CLAUDE.md`。作業の場所と上の階から読む。`@道` で取り込む。v2.1.277 以上は、`CLAUDE.md` が無い時に `AGENTS.md` を読む（両方在れば `CLAUDE.md` だけ）[C1] | `AGENTS.md`。`CODEX_HOME` の物と、根から今の場所まで各階 1 枚。**合計の既定の上限は 32 KiB** で、超えた分は入らない [X1]。`@` の取り込みは見なかった | 両側の指示書を同じ場所に置く形は、Claude の読みが版で変わる。今の役の字は、`CLAUDE.md`＋`rules.md`＋札の単純な和で最大 21,780 バイト（V 検証）。上限の中だが、作り出した後の大きさは測っていない |
| hook の種類 | `PreToolUse`・`SessionStart`・`Stop`・`SubagentStop` ほか [C2] | `PreToolUse`・`PermissionRequest`・`SessionStart`・`Stop`・`SubagentStart`・`SubagentStop` ほか [X2] | 今使っている 3 種（道具の前・始まり・終わり）は、両側に在る |
| hook の入力 | `session_id`・`transcript_path`・`cwd`・`model`・`effort`・`tool_name`・`tool_input`。`Stop` に `stop_hook_active`・`background_tasks`・`session_crons` [C2] | `session_id`・`transcript_path`（空の事が在る。形は安定でない）・`cwd`・`model`・`tool_name`・`tool_input`。`Stop` に `stop_hook_active` [X2] | `effort`・`background_tasks`・`session_crons` は、Codex の頁に見なかった |
| hook の出力 | `permissionDecision` は allow・deny・ask・defer。`Stop` は `decision: block` [C2] | deny と `decision: block` は同じ形。ask は使えない [X2] | 断る形は、ほぼ同じに作れる |
| hook の失敗 | 既定では通る。`onFailure: "block"`（v2.1.295 以上）で、`PreToolUse` は止まる。`Stop` は 8 回続けて止めると、9 回目は終わる [C2] | 誤り・時間切れ・壊れた答えで、道具が通り得る。止める設定は見なかった [X2] | **強さの差**。Codex の側の禁止は、hook だけに頼らず、砂場と、サーバの側の門に置く |
| hook が効く条件 | 設定に在れば動く | 人が信頼するまで飛ばす（中身に結び付く）。hosted の道具には掛からない [X2] | `hook_seen` が要る。信頼を飛ばす引数は使わない |
| 設定 | JSON。managed・CLI・local・project・user の順に強い [C3] | TOML。`~/.codex/config.toml` と、信頼した project の `.codex/config.toml`。`model`・`model_reasoning_effort`・`approval_policy`・`sandbox_mode` [X3] | 形は `build_config`・`deny_config` に閉じる |
| 副の定義 | `.claude/agents/*.md`。呼ぶ時の引数が、定義のモデルより強い。**既定で 3 段まで副が副を起こせる** [C4] | `.codex/agents/*.toml`。`name`・`description`・`developer_instructions` が必須 [X4] | 「再委任は禁止」は、文だけでなく設定でも止められるかを、段 4 で見る |
| 起動 | `--session-id`・`--name`・`--model`・`--effort`・`--remote-control`・`--resume` [C5] | `codex`・`codex exec`（Stable）・`codex resume`・`codex app-server`（Experimental）・`codex remote-control`（Experimental）[X5] | app-server は予告なく変わり得るとあるので、版を固定して使う |
| 会話の一覧 | `claude agents --json`：`pid`・`cwd`・`sessionId`・`name`・`status`（busy・waiting・idle）[C6] | app-server の `thread/list`・`thread/loaded/list` [X6] | `~/.claude` を複数の入れ物で共有すると、動いている会話が一覧に出ない事が在る、とある。**一覧に無い事だけで「居ない」としない** |
| 会話の記録 | `projects/<名>/<識別>.jsonl`。**形は内部の物で、版で変わる**とある [C7] | 形は安定でないとある [X2] | A09・A14・A26・A27・A29・C07・C09 は、この形に依る。読めない時は「無い」でなく止まる |
| 利用枠 | 状態の行の入力に `rate_limits.five_hour`・`seven_day` の `used_percentage`・`resets_at` [C8]。SDK の型の一覧に `SDKRateLimitEvent` の名が在る [C9] | app-server に `account/rateLimits/read` と `account/rateLimits/updated` [X6] | 今の道具が読む `rate_limit_event` の中の欄は **未確認**。Codex の返す欄の名も **未確認** |
| 版 | 今の固定は A44・D08 | 変更の記録の一番新しい版は 0.180.0（2026-12-23）[X7]。`rebuild-pins.toml` と同じ | 開いた文書は「今の版」の物で、固定した版の動きとは別 |

**開いた URL**
- [C1] https://code.claude.com/docs/en/memory
- [C2] https://code.claude.com/docs/en/hooks （終わりの約 9 千字は未読）
- [C3] https://code.claude.com/docs/en/settings
- [C4] https://code.claude.com/docs/en/sub-agents （始めの 10 万字）
- [C5] https://code.claude.com/docs/en/cli-reference 、 https://code.claude.com/docs/en/headless
- [C6] https://code.claude.com/docs/en/agent-view （始めの 10 万字）
- [C7] https://code.claude.com/docs/en/sessions
- [C8] https://code.claude.com/docs/en/statusline
- [C9] https://code.claude.com/docs/en/agent-sdk/typescript （10 万〜20 万字の所だけ。型の中身は出なかった）
- [X1] https://learn.chatgpt.com/docs/agent-configuration/agents-md
- [X2] https://learn.chatgpt.com/docs/hooks
- [X3] https://learn.chatgpt.com/docs/config-file/config-reference
- [X4] https://learn.chatgpt.com/docs/agent-configuration/subagents
- [X5] https://learn.chatgpt.com/docs/developer-commands?surface=cli （始めの 10 万字）
- [X6] https://learn.chatgpt.com/docs/app-server
- [X7] https://learn.chatgpt.com/docs/changelog （始めの 10 万字）

`developers.openai.com/codex/` の頁は、`learn.chatgpt.com/docs/` へ転送された。

**未確認**（開いた範囲に出なかった物）：`rate_limit_event` の中の欄／`account/rateLimits/read` の返す欄／Lab が使う `thread/settings/update` と `remoteControl/*`／Codex の hook の深さの欄と、失敗で止める設定／Codex の会話の中で、自分の識別を渡す環境の変数。

## 4. 段 1（増えない仕掛け）の数え方の案

**何を数えるか**：ファイルごとの、当たった行の数。語は 2 組に分ける。
- **名の組**：1-7 の `C` と `X` の並び。注記の中の字も数える（外すと、注記とコードの見分けが要り、抜け道になる）。
- **形の組**：hook の入出力の鍵、記録の場所、起動の引数。1-7 の並びから、両側で使う `tmux`・`.jsonl`・`session_id` を外す。

**どこを数えるか**：`tools/`・`arh/`・`bin/`・`profiles/`・`experiments/`・`.github/`・`tests/`。`docs/` は別の表にし、段 6 まで見るだけにする。

**許す場所**（数えない）：
1. `tools/ops/engines/claude.py`・`codex.py`
2. `profiles/*/engines.toml`
3. 接ぎ手の試験（名を 1 つに決める。例 `tests/test_engines_*.py`）

増えない試験そのものは語の並びを持つので、並びを `engines.toml` に置いて読むか、4 つめの許す場所としてそのファイル 1 枚だけを名指す。

**落ちる条件**
1. 表に在るファイルの数が、表の数より多い。
2. 表に無いファイルに、当たりが在る（新しいファイルは 0 から）。
3. 表の数が、実物より多い（減ったら、同じ PR で表も減らす。戻す余地を残さない）。
4. main の表と比べて、どれかの数が増えた、または許す場所が増えた。この比べは、PR の中の表だけでは見えないので、比べる元の版を取る必要が在る。今の `tests.yml` の取り出しで足りるかは、段 1 で見る。
5. 木が読めない、表が無い、語の並びが空の時（数えられなければ通さない）。

**仕掛けの試験**：許す場所の外に 1 行足すと落ちる／許す場所に足しても通る／名を大文字にしても落ちる／ファイルを移した時に落ちる（表を移す）／表だけ増やすと落ちる。

**この数え方の限り**：同じファイルの中で 1 行減らして 1 行足す形は、数が同じなので見えない。字に出ない依り方（例：片側だけに在る順番や時間）も見えない。数は目安で、終わりの条件は「同じ試験が両側で通る」の方に置く。

**段ごとの確かめ**：`compat.py` は、Claude の側の出来上がりと、5 役の起動の命令を、前の版と比べる。段 2 から毎回流す。見ているのは `team.files` と `role_start.command` だけで、hook の動き・`arh/`・利用枠・記録の読みは入っていない。そこは、段ごとに前後の比べを足す。

## 5. 限り
- **自分で確かめた所**：字の当たりの数（1-7）、関数の行、ファイルの指し合い（A58〜A60・E17・E18 は、見た置き場の中だけ）、札と指示書のバイト数。
- **読んだだけの所**：表の「読み」が「本」の行は中身を読んだが、動かしていない。「行」の行は、当たった行と関数の名からの見立てで、移す前に中身を読む必要が在る。
- **流していない事**：試験、`compat.py`、`engine_profile.py`、どの道具の本体も流していない。`claude`・`codex` の命令も呼んでいないので、公式の文書と、固定した版の実物の動きが同じかは確かめていない。
- **Codex の hook の強さ**は、文書の字からの見立てで、壊れた hook を置いた試しをしていない。段 4 の前に、切り離した場所での試しが要る。
- **件数は、行のまとめ方で変わる**。大きさの比べには使わず、残りを数える目安にだけ使う。
- 「消せる」は候補。見た置き場の外（研究のリポジトリ、動いているホスト）から指されていないかは見ていない。

### 判じに迷った所（主に決めてほしい事）
1. **上限と役の札の系の名**（D04・D05・D09）：区分の語に替えると、札の字が替わる。移すだけでもユーザーの承認に当たるか。
2. **`arh/` の移し方**：接ぎ手の案の置き場は `tools/ops/engines/`。`arh/` から `tools/ops/` を読む向きになる。接ぎ手を `arh/` の側に置くか、`arh/` を後の段に回すか。
3. **鍵の形の一覧**（A35・C21・C24・E11）：「共通不可」としたが、検べる所は両側の和を 1 つ持つのがよい。許す場所をもう 1 つ作る事になる。
4. **`send` の Claude の側**：今の `tools/ops` に無い。「無い」のまま止めるか、製品の機能で新しく作るか（作るなら、送る権限の決めが先）。
5. **Lab の演習の一式**（E17・E18）：「消せる」としたが、切り替えの確かめに今も使う。段 6 の前に、どの票で役目を引き取るか。
