"""E (QA): sessions/ refused for BOTH os.listdir and os.scandir (what a real permission error does). cwd = the PR's tree."""
import json, os, sys
from unittest import mock
sys.path.insert(0, ".")
from arh import doctor as dr
from tests.test_doctor import Env
with Env() as env:
    s = os.path.join(env.home, "sessions"); json.dump({"pid": os.getpid()}, open(os.path.join(s, "1.json"), "w"))
    def deny(real):
        def f(p=".", *a):
            if os.path.abspath(os.fspath(p)) == s: raise PermissionError(13, "denied")
            return real(p, *a)
        return f
    with mock.patch("os.listdir", deny(os.listdir)), mock.patch("os.scandir", deny(os.scandir)):
        print("existing-environment:", dr.check_existing_env([], env.home).result)
