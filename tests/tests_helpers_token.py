"""試験の補助：GitHub のトークンのファイル（#128）の正しい形を一時の場所に作る（root で流す試験の時は root の所有になる）。
値は実行の時に組む目印（本物のトークンの形にしない）。"""
import os

MARK = "arh-test-" + "token-" + "mark"


def fake_token_file(tmp: str) -> str:
    conf = os.path.join(tmp, "tokconf")
    sec = os.path.join(conf, "secrets")
    os.makedirs(sec, exist_ok=True)
    os.chmod(conf, 0o755)
    os.chmod(sec, 0o750)
    p = os.path.join(sec, "github-arh-a.env")
    with open(p, "w") as f:
        f.write(f"GH_TOKEN={MARK}\n")
    os.chmod(p, 0o600)
    return p
