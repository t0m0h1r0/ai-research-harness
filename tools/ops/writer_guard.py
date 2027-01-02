"""Opt-in engine binding for managed workspaces. The GitHub mark is authoritative."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import re
import tomllib

import role


ACTIONS = ("start","send","answer","push","post","ledger")     # 操作の名の一覧はここだけ（session_gate も使う）


class Denied(RuntimeError):
    pass


@contextmanager
def exclusive(work):
    fd = os.open(Path(work)/".arh-writer.lock", os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise Denied("writer operation in progress") from e
        yield
    finally:
        os.close(fd)


def managed(work):
    return os.path.lexists(Path(work)/".arh-engine")


class Writer:
    """Never adopt a newer generation while a process is running."""
    def __init__(self, work, engine, run=subprocess.run, *, expect=None):
        self.work = Path(work).resolve()
        self.run = run
        self.engine = engine
        self.env, self.generation = self.binding()
        if expect is not None and tuple(expect)!=(self.env,self.generation):
            raise Denied("pending operation belongs to another generation")
        self.check()

    @property
    def identity(self):
        return [self.env,self.generation]

    def resume(self, identity):
        if identity != self.identity:
            raise Denied("unknown or stale pending operation")
        self.check()

    def binding(self):
        p = self.work/".arh-engine"
        if p.is_symlink() or not p.is_file():
            raise Denied("missing engine binding")
        data = json.loads(p.read_text())
        generation = data["generation"]
        env = role.env_name(str(self.work))
        if (not env or self.engine not in ("claude","codex") or data["engine"] != self.engine
                or data["env"] != env or type(generation) is not int or generation < 1):
            raise Denied("wrong engine, environment or generation")
        return env, generation

    def check(self):
        return self.checked_mark()["gen"]

    def checked_mark(self):
        if self.binding() != (self.env,self.generation):
            raise Denied("binding changed")
        mark, _ = role.read_mark(self.run)
        if (not mark or mark.get("env") != self.env or type(mark.get("gen")) is not int
                or mark["gen"] != self.generation or role.released(mark)):
            raise Denied("not the active writer")
        return mark

    def apply(self, action, callback, *, actor=None):
        if action not in ACTIONS:
            raise Denied("unknown operation")
        if action=="ledger" and actor!="N":
            raise Denied("only N may reserve compute")
        with exclusive(self.work):
            mark = self.checked_mark()
            if action == "ledger" and "compute_hold" in mark:
                raise Denied("lost host: confirm running jobs against the ledger first")
            return callback()


def original_objects():
    return dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)


class Operations:
    """Adapters for trusted callers. Keep the same Writer throughout one job."""
    def __init__(self, writer, actor, ledger, run=subprocess.run, *, local=None, base=None):
        self.local, self.base = local, base
        self.writer, self.actor, self.ledger, self.run = writer, actor, ledger, run

    def scan(self, mode, data="", cwd=None, *args):
        if not self.local:
            raise Denied("missing local leak policy")
        path = Path(self.local)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise Denied("invalid leak policy")
        try:
            values = tomllib.loads(path.read_text()).get("forbidden")
        except (ValueError,OSError) as exc:
            raise Denied("invalid policy") from exc
        if not isinstance(values,list) or not any(isinstance(v,str) and len(v)>=3 for v in values):
            raise Denied("empty local leak policy")
        tool = Path(__file__).resolve().parents[2]/"arh/leakcheck.py"
        cmd = [sys.executable,"-IB",str(tool),"--local",str(path)]
        if cwd:
            cmd.extend(["--repo",str(cwd)])
        try:
            proc = subprocess.run([*cmd,mode,*args],env=original_objects(),input=data,text=True,capture_output=True,
                                  check=True,timeout=120)
            result = json.loads(proc.stdout)
            if result["mode"]!=mode or result["findings"]!=[]:
                raise Denied("unverified output")
        except (subprocess.SubprocessError,TypeError,KeyError,ValueError,OSError) as e:
            raise Denied("leak check failed") from e

    def push(self, cwd, branch):
        if branch in ("main","refs/heads/main"):
            raise Denied("main is protected")
        self.run(["git","check-ref-format","--branch",branch],env=original_objects(),cwd=cwd,check=True,capture_output=True)
        def publish():
            if not re.fullmatch("[0-9a-f]{40}",self.base or ""):
                raise Denied("trusted published ancestor required")
            sha = subprocess.check_output(["git","rev-parse","--verify","HEAD^{commit}"],
                                          env=original_objects(),text=True,cwd=cwd,timeout=20).strip()
            subprocess.run(["git","merge-base","--is-ancestor",self.base,sha],
                           env=original_objects(),cwd=cwd,check=True,timeout=20)
            self.scan("text",branch)
            self.scan("push","",cwd,"--range",self.base+".."+sha)
            self.writer.check()
            return self.run(["git","push","--no-follow-tags","origin",sha+":refs/heads/"+branch],
                            env=original_objects(),cwd=cwd,check=True,timeout=120)
        return self.writer.apply("push",publish)

    def post(self, repo, issue, body):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+",repo) or type(issue) is not int or issue<1:
            raise Denied("bad issue")
        def publish():
            self.scan("text",body)
            self.writer.check()
            return self.run(["gh","issue","comment",str(issue),"--repo",repo,"--body-file","-"],
                            input=body,text=True,check=True,timeout=60)
        return self.writer.apply("post",publish)

    def reserve(self, job):
        return self.writer.apply("ledger",lambda:self.ledger.reserve(job),actor=self.actor)

def check_claude(work, run=subprocess.run, proc="/proc"):
    if managed(work):
        Writer(work,"claude",run)
        if any(p.get("engine")=="codex" for p in role.procs(proc,include_codex=True)):
            raise Denied("Codex が動作中")
    else:
        state, message = role.writer_state(str(work),run)
        if state not in ("none","this"):
            raise Denied(message)
