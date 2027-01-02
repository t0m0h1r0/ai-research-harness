"""Build both engine views from the existing five-role profile, without host state."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles


def settings(profile):
    return tomllib.loads((Path(profile) / "engines.toml").read_text(encoding="utf-8"))


def start(profile, title, engine):
    name = {"claude": "CLAUDE.md", "codex": "AGENTS.md"}[engine]
    return settings(profile)["prompts"]["start"].format(title=title, instructions=name)


def compile_team():
    team = roles.load(env=False)
    root = Path(team.place)
    cfg = settings(root)
    families = cfg["classes"]
    mapping = {alias: kind for kind, alias in families.items()}
    if set(mapping) != set(team.models) or set(team.current) != set("ptnvk"):
        raise ValueError("unmapped role or agent class")
    # Claude filenames remain stable. Never follow @HOST.md or copy host data.
    common = (root / "CLAUDE.md").read_text(encoding="utf-8")
    rules = (root / "rules.md").read_text(encoding="utf-8")
    codex = cfg["codex"]
    aux = {}
    for kind, alias in families.items():
        aux[kind] = dict(alias=alias, limit=team.caps[alias],
                         claude=[team.models[alias], team.efforts[alias]],
                         codex=[codex["models"][kind], codex["efforts"][kind]])
    rows = {}
    for r in team.current:
        row = team.rows[r]
        kind, = [k for k, v in aux.items() if v["claude"][0] == row["model"]]
        card = (root / "roles" / (r.upper()+".md")).read_text(encoding="utf-8")
        mission, = [s for s in card.splitlines() if s.startswith("使命：")]
        title = team.title(r)
        model, effort = aux[kind]["codex"]
        starts = {e: start(root, "【"+title.replace(" ", "")+"】", e) for e in ("claude","codex")}
        rows[r.upper()] = dict(title=title, card=card, starts=starts, category=kind,
            lab=cfg["prompts"]["lab"].format(title=title,mission=mission),
            claude=[row["model"],row["effort"]],
            codex=[model,codex["role_effort"].get(r,effort)],
            caps={mapping[k]:v for k,v in row["subagents"].items()},
            **{k:row[k] for k in ("duties","write","runtime","queue","wake","priority")})
    return dict(schema=1, roles=rows, agents=aux, common=common, rules=rules,
                prompts=cfg["prompts"], verdicts=team.verdicts)


def codex_view(profile, role):
    row = profile["roles"][role]
    text = "\n".join((profile["common"], profile["rules"], row["card"]))
    for name, data in profile["agents"].items():
        text = text.replace(data["alias"].capitalize(), name)
    text = text.replace("`CLAUDE.md`", "`CLAUDE.md`・`AGENTS.md`")
    # Explicit local prerequisite, not an implicit import of a host secret.
    return text.replace("@HOST.md", "HOST.md（現地で確認、未確認なら停止）")


def views(data):
    """生成の結果の全部（名 → 字）。配置と、決まりの版（session_gate.revision）は、どちらもここから作る。"""
    out = {"profile.json":json.dumps(data,sort_keys=True,ensure_ascii=False,indent=2)+"\n",
           "claude/CLAUDE.md":data["common"]}
    for r, row in data["roles"].items():
        out[f"codex/{r}/AGENTS.md"] = codex_view(data,r)
        for engine in ("claude","codex"):
            out[f"{engine}/{r}/start.txt"] = row["starts"][engine]+"\n"
    out["SHA256SUMS"] = "".join(hashlib.sha256(s.encode()).hexdigest()+"  "+n+"\n"
                               for n,s in sorted(out.items()))
    return out


def build(dest, create=True, out=None):
    """out は、呼ぶ側が既に作った views の結果（無ければ、ここで原本から作る）。"""
    if out is None:
        out = views(compile_team())
    if dest.exists():
        if dest.is_symlink() or any(p.is_symlink() for p in dest.rglob("*")):
            raise ValueError("symlink")
        actual = {str(p.relative_to(dest)):p.read_bytes() for p in dest.rglob("*") if p.is_file()}
        if actual != {n:s.encode() for n,s in out.items()}:
            raise ValueError("profile drift; refusing overwrite")
        # 生成の結果と、その親の場所のほかは置かせない（空の場所や、ファイルでない物も止める）
        wanted = {p.as_posix() for n in out for p in (Path(n), *list(Path(n).parents)[:-1])}
        if {p.relative_to(dest).as_posix() for p in dest.rglob("*")} != wanted:
            raise ValueError("unexpected entry; refusing overwrite")
        return "unchanged"
    if not create:
        raise ValueError("missing deployment")
    import tempfile
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"stage"
        for n,s in out.items():
            p = stage/n
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(s.encode())
        stage.rename(dest)
    return "built"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    print(build(parser.parse_args().dest))
