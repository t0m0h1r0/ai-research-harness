"""Opt-in engine binding for managed workspaces. The GitHub mark is authoritative."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess

import role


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
        if action not in ("start","send","answer","push","post","ledger"):
            raise Denied("unknown operation")
        if action=="ledger" and actor!="N":
            raise Denied("only N may reserve compute")
        with exclusive(self.work):
            mark = self.checked_mark()
            if action == "ledger" and "compute_hold" in mark:
                raise Denied("lost host: confirm running jobs against the ledger first")
            return callback()


class Operations:
    """Adapters for trusted callers. Keep the same Writer throughout one job."""
    def __init__(self, writer, actor, ledger, run=subprocess.run):
        self.writer, self.actor, self.ledger, self.run = writer, actor, ledger, run

    def push(self, cwd, branch):
        if branch in ("main","refs/heads/main"):
            raise Denied("main is protected")
        self.run(["git","check-ref-format","--branch",branch],check=True,capture_output=True)
        return self.writer.apply("push",lambda:self.run(
            ["git","push","origin","HEAD:refs/heads/"+branch],cwd=cwd,check=True,timeout=120))

    def post(self, repo, issue, body):
        import re
        if not re.fullmatch(r"[\w.-]+/[\w.-]+",repo) or type(issue) is not int or issue < 1:
            raise Denied("bad issue")
        return self.writer.apply("post",lambda:self.run(
            ["gh","issue","comment",str(issue),"--repo",repo,"--body-file","-"],
            input=body,text=True,check=True,timeout=60))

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
