"""会話の門の試験（#394 の 3 番目。docs/engine-gate.md の ③ の 1〜3。番号は a-E1・a-E2・a-E6）。

同じ場面の表を、一覧のエンジン全部に掛ける。場面は、正しい入力から 1 つだけを替えて作る。
体制・置き場・書き手・観測は偽物だけで、門の道具は、場面ごとに読み直した写しを使う（ほかの試験と共有しない）。
④ の (ア)〜(オ) に当たる入力は、ここで扱わない。
"""
import contextlib
import copy
import dataclasses
import hashlib
import inspect
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

OPS = Path(__file__).resolve().parents[1] / "tools" / "ops"
sys.path.insert(0, str(OPS))
import engines  # noqa: E402
import roles  # noqa: E402,F401  写しを読む度に読み直さないよう、先に読む

PAIR = ("claude", "codex")
FILES = {"engine_profile": OPS / "engine_profile.py", "session_gate": OPS / "session_gate.py",
         "team_gate": OPS / "hooks" / "team_gate.py"}
CODES = {name: compile(path.read_text(encoding="utf-8"), str(path), "exec") for name, path in FILES.items()}


class Denied(RuntimeError):
    """偽の書き手の断り。"""


def load(codes, *names):
    """道具の写しを、新しい module として読む。sys.modules と sys.path は元に戻す。"""
    out = {}
    with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", list(sys.path)):
        for name in names:
            out[name] = sys.modules[name] = types.ModuleType(name)
            out[name].__file__ = str(FILES[name])
            exec(codes[name], out[name].__dict__)
    return out


def fail(error):
    def raiser(*args, **kw):
        raise error
    return raiser


# ---------------------------------------------------------------- 管理側の入口：偽の体制・書き手・場面

def fake_team():
    rows = {r: dict(title=f"{r} 役", card=f"# {r} 役\n使命：試し\n", category="standard", lab="試し", caps={},
                    starts={e: f"{r} 役の {e} の始めの文" for e in PAIR}, **{e: [f"{e}-m1", "medium"] for e in PAIR})
            for r in "PTNVK"}
    return dict(schema=1, roles=rows, agents={"standard": dict(alias="zeta", limit=1)},
                common="共通の決まり\n", rules="決まり\n", prompts={}, verdicts={})


class FakeWriter:
    """何も断らない書き手（門の側の照らしだけを見るため）。"""
    def __init__(self, engine):
        self.engine, self.env, self.generation, self.answer = engine, "e1", 1, lambda: 1

    def check(self):
        return self.answer()

    def apply(self, action, callback, *, actor=None):
        return callback()


class Stage:
    """正しい入力の一式。場面の関数が、この中の 1 つを替える。"""
    def __init__(self, stack, engine, codes=CODES):
        self.stack, self.engine = stack, engine
        self.tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = self.tmp / "deploy"
        mods = load(codes, "engine_profile", "session_gate")
        self.profile, self.gate = mods["engine_profile"], mods["session_gate"]
        self.team = fake_team()
        self.profile.compile_team = lambda: copy.deepcopy(self.team)
        self.session = self.gate.Session("K", engine, "t1", "e1", 1, "")
        self.seen = dict(thread="t1", role="K", engine=engine, model=f"{engine}-m1", effort="medium")
        self.observe = lambda: self.seen
        self.writer = FakeWriter(engine)
        self.action, self.done, self.gone = "send", [], False
        self.deploy()

    def deploy(self):
        """今の偽の体制から、置き場と、会話が持つ決まりの版を作る。"""
        if self.root.exists():
            shutil.rmtree(self.root)
        self.profile.build(self.root)
        self.session = dataclasses.replace(self.session, policy=self.gate.revision(self.profile.compile_team()))

    @property
    def file(self):
        return self.root / self.engine / "K" / "start.txt"

    def ask(self):
        """(答え, 操作の回数)。答えは refused・accepted・断りでない例外の名。"""
        self.done.clear()
        try:
            self.session.invoke(self.root, self.observe, self.writer, self.action, lambda: self.done.append(1))
        except Exception as e:                                       # noqa: BLE001
            return ("refused" if type(e) is self.gate.Refused else type(e).__name__), len(self.done)
        return "accepted", len(self.done)


def trouble(scene, engine, codes=CODES):
    """場面が、断りと操作 0 回になれば None。ならなければ、見た物。"""
    with contextlib.ExitStack() as stack:
        st = Stage(stack, engine, codes)
        scene(st)
        got = st.ask()
        if got != ("refused", 0):
            return f"答え {got[0]}、操作 {got[1]} 回"
        return "置き場が作り直された" if st.gone and st.root.exists() else None


def put(session=None, seen=None, writer=None, action="send"):
    def scene(st):
        st.session = dataclasses.replace(st.session, **(session or {}))
        st.seen.update(seen or {})
        for k, v in (writer or {}).items():
            setattr(st.writer, k, v)
        st.action = action
    return scene


def everywhere(**kw):
    """会話・観測・書き手の、同じ名の欄を全部そろえて替える。"""
    def scene(st):
        st.session = dataclasses.replace(st.session, **kw)
        st.seen.update({k: v for k, v in kw.items() if k in st.seen})
        for k, v in kw.items():
            if hasattr(st.writer, k):
                setattr(st.writer, k, v)
        if "generation" in kw:
            st.writer.answer = lambda: kw["generation"]
    return scene


def third_engine(st):
    for row in st.team["roles"].values():
        row["third"], row["starts"]["third"] = ["third-m1", "medium"], "始めの文"
    st.deploy()
    everywhere(engine="third")(st)
    st.seen["model"] = "third-m1"


def engine_list(text):
    """エンジンの一覧のファイルを替える。text が None なら、ファイルが無い。"""
    def scene(st):
        path = st.tmp / "engines.toml"
        if text is not None:
            path.write_text(text(st.engine), encoding="utf-8")
        st.stack.enter_context(mock.patch.object(engines, "PROFILE", str(path)))
        engines.names.cache_clear()
        st.stack.callback(engines.names.cache_clear)
    return scene


def view_changed(st):
    """a-E1：原本は同じで、生成の結果の指示書だけが替わる。置き場は新しい結果から作り、会話の版は前のまま。"""
    path = st.root / "codex" / "K" / "AGENTS.md"
    policy, before, view = st.session.policy, path.read_bytes(), st.profile.codex_view
    st.profile.codex_view = lambda *a, **kw: view(*a, **kw) + "\n足した決まり\n"
    st.deploy()
    if path.read_bytes() == before:
        raise AssertionError("場面が出来ていない：指示書が替わっていない")
    st.session = dataclasses.replace(st.session, policy=policy)


def common_changed(st):
    policy = st.session.policy
    st.team["common"] += "足した決まり\n"
    st.deploy()
    st.session = dataclasses.replace(st.session, policy=policy)


def source_fails(error):
    def scene(st):
        st.profile.compile_team = fail(error)
    return scene


class Loose(dict):
    """無い役を引いても例外にならない表（役の照らしそのものを見るため）。"""
    def __missing__(self, key):
        return self["K"]


def loose_roles(st):
    st.team["roles"] = Loose(st.team["roles"])
    st.deploy()
    everywhere(role="Z")(st)


def instruction(text):
    def scene(st):
        st.team["roles"]["K"]["starts"][st.engine] = text
        st.deploy()
    return scene


def column(value):
    def scene(st):
        st.team["roles"]["K"][st.engine] = value
        st.deploy()
    return scene


def removed(st):
    shutil.rmtree(st.root)
    st.gone = True


def removed_quietly(st):
    removed(st)
    st.profile.build = lambda *a, **kw: "unchanged"


def removed_midway(st):
    real = st.profile.build

    def build(*args, **kw):
        removed(st)
        return real(*args, **kw)
    st.profile.build = build


def file_as_root(st):
    shutil.rmtree(st.root)
    st.root.write_text("x", encoding="utf-8")


def changed_with_sums(st):
    st.file.write_text("別の文\n", encoding="utf-8")
    sums = st.root / "SHA256SUMS"
    names = [p for p in sorted(st.root.rglob("*")) if p.is_file() and p != sums]
    sums.write_text("".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(st.root)}\n" for p in names), encoding="utf-8")


def linked_root(st):
    st.root.rename(st.tmp / "real")
    st.root.symlink_to(st.tmp / "real", target_is_directory=True)


def linked_file(st):
    st.file.rename(st.tmp / "real.txt")
    st.file.symlink_to(st.tmp / "real.txt")


def build_fails(error):
    def scene(st):
        st.profile.build = fail(error)
    return scene


def observe(function):
    def scene(st):
        st.observe = function
    return scene


def no_generation(st):
    del st.writer.generation


SCENES = {
    "engine": {
        "一覧に無い名（役の行に列は在る）": third_engine,
        "型違い": everywhere(engine=None),
        "一覧が読めない": engine_list(None),
        "一覧から消えた名": engine_list(lambda engine: 'engines = ["%s"]\n' % next(n for n in PAIR if n != engine)),
    },
    "shape": {
        "主でない": put(session=dict(principal="helper")),
        "主の欄が空": put(session=dict(principal="")),
        "会話の識別が空": everywhere(thread=""),
        "環境の識別が空": everywhere(env=""),
        "世代が 0": everywhere(generation=0),
        "世代が負": everywhere(generation=-1),
        "世代が真偽（a-E6）": everywhere(generation=True),
        "世代が真偽で、書き手は整数（a-E6）": put(session=dict(generation=True)),
        "世代が小数（a-E6）": everywhere(generation=1.0),
        "世代が小数で、書き手は整数（a-E6）": put(session=dict(generation=1.0)),
        "世代が字": everywhere(generation="1"),
        "世代が無い": everywhere(generation=None),
    },
    "policy": {
        "版が違う": put(session=dict(policy="old")),
        "版が空": put(session=dict(policy="")),
        "版が無い": put(session=dict(policy=None)),
        "原本が替わった": common_changed,
        "生成の指示書が替わった（a-E1）": view_changed,
        "原本の形が違う": source_fails(ValueError("x")),
        "原本が開けない": source_fails(OSError("x")),
        "原本の欄が欠ける": source_fails(KeyError("x")),
        "原本が「読めない」": source_fails(engines.Unknown("x")),
    },
    "role": {
        "知らない役": everywhere(role="Z"),
        "知らない役（表は例外を出さない）": loose_roles,
        "役が無い": everywhere(role=None),
        "役の型違い": everywhere(role=["K"]),
        "始めの文が空": instruction(""),
        "始めの文が空白だけ": instruction(" \n"),
        "モデルと深さの列が欠ける": column(["m1"]),
        "モデルと深さの列が無い": column(None),
    },
    "deployment": {
        "無い": removed,
        "無い（比べる部品は偽）": removed_quietly,
        "途中で消える": removed_midway,
        "道が無い": lambda st: setattr(st, "root", None),
        "ファイルが在る": file_as_root,
        "余分": lambda st: (st.root / "extra.txt").write_text("x", encoding="utf-8"),
        "1 つ欠ける": lambda st: st.file.unlink(),
        "中身違い": lambda st: st.file.write_text("別の文\n", encoding="utf-8"),
        "中身違い（控えの値も替わる）": changed_with_sums,
        "置き場がリンク": linked_root,
        "中のファイルがリンク": linked_file,
        "余分なリンク": lambda st: (st.root / "extra").symlink_to(st.tmp / "nowhere"),
        "読めない": build_fails(OSError("x")),
        "思わぬ例外": build_fails(RuntimeError("x")),
    },
    "observed": {
        **{f"{k} が違う": put(seen={k: "x"}) for k in ("thread", "role", "engine", "model", "effort")},
        **{f"{k} が欠ける": lambda st, k=k: st.seen.pop(k) for k in ("thread", "role", "engine", "model", "effort")},
        **{f"{k} の型違い": put(seen={k: ["x"]}) for k in ("thread", "role", "engine", "model", "effort")},
        "観測が無い": observe(lambda: None),
        "観測の型違い": observe(lambda: ["x"]),
        "「無い」": observe(fail(engines.Missing("x", "observed", "試し"))),
        "「読めない」": observe(fail(engines.Unknown("x"))),
        "開けない": observe(fail(OSError("x"))),
        "思わぬ例外": observe(fail(KeyError("x"))),
    },
    "writer": {
        "名が違う": put(writer=dict(engine="x")),
        "環境が違う": put(writer=dict(env="e2")),
        "世代が違う": put(writer=dict(generation=2)),
        "世代が真偽（a-E6）": put(writer=dict(generation=True)),
        "世代が小数（a-E6）": put(writer=dict(generation=1.0)),
        "世代が字": put(writer=dict(generation="1")),
        "世代が無い": put(writer=dict(generation=None)),
        "世代の欄が欠ける": no_generation,
        "印の世代が違う": put(writer=dict(answer=lambda: 2)),
        "印の世代が真偽（a-E6）": put(writer=dict(answer=lambda: True)),
        "印の世代が小数（a-E6）": put(writer=dict(answer=lambda: 1.0)),
        "印の世代が無い": put(writer=dict(answer=lambda: None)),
        "印が断る": put(writer=dict(answer=fail(Denied("x")))),
        "印が読めない": put(writer=dict(answer=fail(OSError("x")))),
        "錠が断る": put(writer=dict(apply=fail(Denied("x")))),
    },
    "action": {
        "知らない操作": put(action="merge"),
        "空": put(action=""),
        "無い": put(action=None),
        "大文字": put(action="Send"),
        "型違い": put(action=["send"]),
        "台帳を N でない役が使う": put(action="ledger"),
    },
}


class ControllerTest(unittest.TestCase):
    """③ の 1：管理側の入口（Session.invoke）。どの場面も、同じ断りと、操作 0 回。"""

    def refused(self, part):
        for engine in PAIR:
            for name, scene in SCENES[part].items():
                with self.subTest(engine=engine, scene=name):
                    self.assertIsNone(trouble(scene, engine))

    def test_stage_is_sound(self):
        """替える前の一式は通る（通らなければ、下の試験は何も見ていない）。"""
        for engine in PAIR:
            with self.subTest(engine=engine), contextlib.ExitStack() as stack:
                self.assertEqual(Stage(stack, engine).ask(), ("accepted", 1))

    def test_engine(self):
        self.refused("engine")

    def test_shape(self):
        self.refused("shape")

    def test_policy(self):
        self.refused("policy")

    def test_role(self):
        self.refused("role")

    def test_deployment(self):
        self.refused("deployment")

    def test_observed(self):
        self.refused("observed")

    def test_writer(self):
        self.refused("writer")

    def test_action(self):
        self.refused("action")


# ---------------------------------------------------------------- 道具の前の入口：偽の体制と場面

HOME, PLACE = "/fake/seihon", "/fake/oya"
MODELS = {k: f"claude-{k}-0-1" for k in ("opus", "sonnet", "fable")}


class Front:
    """正しい入力の一式（K の主が、ふつうの道具を使う所）。"""
    def __init__(self, codes=CODES):
        self.mod = load(codes, "team_gate")["team_gate"]
        self.team = types.SimpleNamespace(
            place=HOME, current="ptnvk", models=dict(MODELS), efforts=dict(opus="high", sonnet="medium", fable="high"),
            rows={r: dict(model=MODELS["sonnet"], effort="medium") for r in "ptnvk"}, title=lambda r: f"{r.upper()} 役")
        self.texts = {f"{HOME}/CLAUDE.md": "決まり", f"{PLACE}/CLAUDE.md": "決まり"}
        self.mod._roles = types.SimpleNamespace(load=lambda env=True: self.team, read=lambda path: self.texts.get(path),
                                                role_in=lambda cwd, place: "k")
        self.p = dict(cwd=f"{PLACE}/session-k", model=MODELS["sonnet"], effort=dict(level="medium"), tool_name="Bash", tool_input={})

    def ask(self):
        try:
            out = self.mod.decide(self.p, PLACE)
        except Exception as e:                                       # noqa: BLE001
            return type(e).__name__
        if out is None:
            return "accepted"
        return "refused" if out["hookSpecificOutput"]["permissionDecision"] == "deny" else "その他"


def front_trouble(scene, codes=CODES):
    front = Front(codes)
    scene(front)
    got = front.ask()
    return None if got == "refused" else f"答え {got}"


def inputs(**kw):
    return lambda front: front.p.update(kw)


def helper(**kw):
    """副の入力（opus の副。深さも固定のとおり）。"""
    return inputs(**{**dict(agent_id="a1", model=MODELS["opus"], effort=dict(level="high")), **kw})


def texts(**kw):
    def scene(front):
        for k, v in kw.items():
            front.texts[f"{dict(home=HOME, place=PLACE)[k]}/CLAUDE.md"] = v
    return scene


def team_fails(error):
    def scene(front):
        front.mod._roles.load = fail(error)
    return scene


def model_fails(error):
    def scene(front):
        front.mod.model_of = fail(error)
    return scene


FRONT = {
    "写しが違う": texts(place="別の決まり"),
    "写しが無い": texts(place=None),
    "正本の文が無い": texts(home=None),
    "どちらの文も無い": texts(home=None, place=None),
    "正本の形が違う": team_fails(ValueError("x")),
    "正本が開けない": team_fails(OSError("x")),
    "正本の欄が欠ける": team_fails(KeyError("x")),
    "モデルが「無い」": model_fails(engines.Missing("x", "observed", "試し")),
    "モデルが「読めない」": model_fails(engines.Unknown("x")),
    "主のモデルの版が違う": inputs(model="claude-sonnet-9-9"),
    "主のモデルが役の行と違う": inputs(model=MODELS["opus"]),
    "副のモデルの版が違う": helper(model="claude-opus-9-9"),
    "主の深さが違う": inputs(effort=dict(level="high")),
    "副の深さが違う": helper(effort=dict(level="medium")),
    "副が副を起こす": helper(tool_name="Agent"),
    "副が副を起こす（前の名）": helper(tool_name="Task"),
    "副のモデルを引数で替える": inputs(tool_name="Agent", tool_input=dict(model="opus")),
    "副の深さを引数で替える": inputs(tool_name="Agent", tool_input=dict(effort="high")),
}
FRONT_TYPES = {
    "副を起こす引数が字": inputs(tool_name="Agent", tool_input="x"),
    "副を起こす引数が並び": inputs(tool_name="Agent", tool_input=["x"]),
}


class FrontTest(unittest.TestCase):
    """③ の 1：道具の前の入口（team_gate.decide）。どの場面も、断りの答えが返る。"""

    def refused(self, scenes):
        for name, scene in scenes.items():
            with self.subTest(scene=name):
                self.assertIsNone(front_trouble(scene))

    def test_stage_is_sound(self):
        front = Front()
        self.assertEqual(front.ask(), "accepted")
        helper()(front)
        self.assertEqual(front.ask(), "accepted")

    def test_judged(self):
        self.refused(FRONT)

    def test_input_types(self):
        self.refused(FRONT_TYPES)


# ---------------------------------------------------------------- 片側に無い物

class MissingTest(unittest.TestCase):
    """③ の 2：まだ口の無い関数は「無い」を出し、両方の入口が断りに替える。口が出来た時は、この試験を替える。"""
    ENGINE = "codex"

    def missing(self, name):
        """接ぎ手の関数を呼び、出た「無い」を返す。要る引数は、数だけ合わせる（中身は見ない決まり）。"""
        function = getattr(engines.get(self.ENGINE), name, None)
        self.assertIsNotNone(function, f"接ぎ手に {name} が置かれていない")
        need = [p for p in inspect.signature(function).parameters.values()
                if p.default is p.empty and p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        with self.assertRaises(engines.Missing) as caught:
            function(*[""] * len(need))
        return caught.exception

    def test_adapter(self):
        for name in ("observed", "hook_read", "hook_write"):
            with self.subTest(function=name):
                self.assertIn(name, str(self.missing(name)))

    def test_controller_refuses(self):
        self.assertIsNone(trouble(observe(fail(self.missing("observed"))), self.ENGINE))

    def test_front_refuses(self):
        for name in ("hook_read", "hook_write"):
            with self.subTest(function=name):
                self.assertIsNone(front_trouble(model_fails(self.missing(name))))


if __name__ == "__main__":
    unittest.main()
