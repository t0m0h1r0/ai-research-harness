"""One rehearsal queue, one writer at a time. Call under the installation's drill.lock."""
import json
from pathlib import PurePosixPath
from shared import ROWS, TEAM, VERSION, prompt
from dispatch import recipe
from recovery import require


def permitted(role, action, *, path="", category="", usage=None, approved=False):
    """Role-level preflight only; never grants filesystem access or production rights."""
    if role not in ROWS:
        return False
    row = ROWS[role]
    if action == "write":
        if not path or path.startswith("/") or ".." in PurePosixPath(path).parts or str(PurePosixPath(path)) != path:
            return False
        return any((path.startswith(p) if p.endswith("/") else path == p) for p in row["write"])
    if action == "delegate":
        if category not in TEAM["agents"] or usage is None:
            return False
        used, total = usage
        limit = row["caps"].get(category, 0)
        if category == "final":
            limit = int(role == "V" and approved is True)
        return 0 <= used < limit and used <= total < TEAM["agents"][category]["limit"]
    return action in row["duties"]


class Cycle:
    def __init__(self, path, identity, save, gate):
        self.path, self.save, self.gate = path, save, gate
        self.plan = recipe(12)
        self.tasks = self.plan[:5] * 2 + [self.plan[-1]]
        self.state = (json.loads(path.read_text()) if path.exists() else
                      dict(key=identity, profile=VERSION, epoch=1, done=[], pending=None))
        d = self.state
        require(d.get("key") == identity and d.get("profile") == VERSION and d.get("pending", True) is None)
        require(isinstance(d["done"],list))
        n = len(d["done"])
        require(d["epoch"] in (1,2,3) and (0,5,10)[d["epoch"]-1] <= n <= (5,10,11)[d["epoch"]-1])
        for i, (r, _, want) in enumerate(self.tasks[:n]):
            require(d["done"][i] == [1+i//5, r, want])

    def change(self, epoch):
        d = self.state
        require(epoch in (1,2) and d["pending"] is None)
        if d["epoch"] == epoch+1:
            return
        require(d["epoch"] == epoch and len(d["done"]) == epoch*5)
        old, new = ("claude","codex") if epoch == 1 else ("codex","claude")
        if self.gate:
            self.gate.transfer(old,new,epoch)
            require(self.gate.allowed(new,epoch+1) and not self.gate.allowed(old,epoch))
        d["epoch"] += 1
        self.save(self.path,d)

    def step(self, i, engine, send):
        d = self.state
        require(0 <= i < len(self.tasks))
        epoch = 1+i//5
        require(engine == ("codex" if epoch == 2 else "claude"))
        if i < len(d["done"]):
            return
        require(i == len(d["done"]) and d["epoch"] == epoch and d["pending"] is None)
        role, question, want = self.tasks[i]
        duty = ("direct","theory","compute","review_math","tools")[i%5]
        require(permitted(role,duty))
        if self.gate:
            require(self.gate.allowed(engine,epoch))
        if i == 10:
            question = "両担当の平方和（n=12）の分担・計算・検証・記録を照合し、正しければPASS、違えばFAIL。" + json.dumps(d["done"])
        if role == "K":
            totals = [item[2] for item in d["done"][-3:]]
            question = ("n=12。T・N・Vの各合計は順に " + ", ".join(totals) +
                        "。全て同じなら nの数値と合計の数値を半角スラッシュで連結。"
                        "例として n=3, 合計=14 なら 3/14 とだけ返す。不一致ならFAIL")
        if role == "V":
            # A fresh synthetic question; never include other participants' reports.
            question = TEAM["prompts"]["review"] + question
        msg = prompt(role,question+"。途中式や説明は不要。最終結果だけ半角で回答。")
        d["pending"] = [epoch, role, i]
        self.save(self.path,d)
        result = send(role,msg)
        if self.gate:
            require(self.gate.allowed(engine,epoch))
        if result != want:
            raise RuntimeError(f"{role} answer rejected (length {len(result)}); hold without resending")
        d["done"].append([epoch,role,result])
        d["pending"] = None
        self.save(self.path,d)
        print(engine,role,"verified",flush=True)

    def execute(self, claude, codex_group):
        d = self.state
        if len(d["done"]) == len(self.tasks):
            print("already complete; no sends")
            return
        # The envmark API is a fresh isolated test fixture on each process start.
        if self.gate:
            for epoch in range(1,d["epoch"]):
                self.gate.transfer(*(("claude","codex") if epoch==1 else ("codex","claude")),epoch)
        if d["epoch"] == 1:
            for i in range(5):
                self.step(i,"claude",claude)
            self.change(1)
        if d["epoch"] == 2:
            def run(send):
                for i in range(5,10):
                    self.step(i,"codex",send)
            codex_group(run)
            self.change(2)
        self.step(10,"claude",claude)
        require(len(d["done"]) == 11 and d["epoch"] == 3)
