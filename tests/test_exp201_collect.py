"""tools/exp201/collect.py（回収の物を研究のホストで開く）の試験。tar は試験の中で作る（信頼しない入力の形を含む）。"""
import base64
import hashlib
import importlib.util
import io
import os
import shutil
import tarfile
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("exp201_collect", os.path.join(HERE, "..", "tools", "exp201", "collect.py"))
CO = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CO)


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="arh-exp201-collect-")
        self.addCleanup(shutil.rmtree, self.d, True)

    def make(self, add):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            add(t)
        raw = buf.getvalue()
        p = os.path.join(self.d, "x.b64")
        with open(p, "wb") as f:
            f.write(base64.b64encode(raw))
        return p, hashlib.sha256(raw).hexdigest()

    @staticmethod
    def file(t, name, body=b"x"):
        i = tarfile.TarInfo(name)
        i.size = len(body)
        t.addfile(i, io.BytesIO(body))

    def main(self, *args):
        out = io.StringIO()
        return CO.main(list(args), out=out), out.getvalue()

    def test_good_archive_opens_into_new_private_place(self):
        p, sha = self.make(lambda t: (self.file(t, "r1/out/result.json", b"{}"), self.file(t, "r1/work/a.py")))
        into = os.path.join(self.d, "r1")
        code, out = self.main(p, "--sha", sha, "--into", into)
        self.assertEqual(code, 0, out)
        self.assertEqual(os.stat(into).st_mode & 0o777, 0o700)
        self.assertTrue(os.path.isfile(os.path.join(into, "r1", "work", "a.py")))
        code, out = self.main(p, "--sha", sha, "--into", into)                  # 在る場所には開かない
        self.assertIn("既に在る", out)

    def test_refusals_open_nothing(self):
        def sym(t):
            i = tarfile.TarInfo("r1/work/leak")
            i.type, i.linkname = tarfile.SYMTYPE, "/etc/hostname"
            t.addfile(i)
        def hard(t):
            self.file(t, "r1/a")
            i = tarfile.TarInfo("r1/b")
            i.type, i.linkname = tarfile.LNKTYPE, "r1/a"
            t.addfile(i)
        cases = {"記号リンク": sym, "硬い連結": hard,
                 "..": lambda t: self.file(t, "r1/../../escape"),
                 "絶対パス": lambda t: self.file(t, "/tmp/abs")}
        for word, add in cases.items():
            p, sha = self.make(add)
            into = os.path.join(self.d, "o-" + str(abs(hash(word))))
            code, out = self.main(p, "--sha", sha, "--into", into)
            self.assertEqual(code, 1, word)
            self.assertIn("開かない物が在る", out, word)
            self.assertFalse(os.path.exists(into), word)
        p, sha = self.make(lambda t: self.file(t, "r1/a"))
        code, out = self.main(p, "--sha", "0" * 64, "--into", os.path.join(self.d, "z"))
        self.assertIn("SHA-256 が合わない", out)
        self.assertIn("clean は流さない", out)
        with mock.patch.object(CO, "MAX_MEMBERS", 1):
            p, sha = self.make(lambda t: (self.file(t, "r1/a"), self.file(t, "r1/b")))
            self.assertIn("メンバーが多すぎる", self.main(p, "--sha", sha, "--into", os.path.join(self.d, "m"))[1])
        with mock.patch.object(CO, "MAX_TOTAL", 3):
            p, sha = self.make(lambda t: self.file(t, "r1/a", b"12345"))
            self.assertIn("総量が上限", self.main(p, "--sha", sha, "--into", os.path.join(self.d, "n"))[1])
        with mock.patch.object(CO, "MAX_B64", 1):
            self.assertIn("base64 が大きすぎる", self.main(p, "--sha", sha, "--into", os.path.join(self.d, "q"))[1])


if __name__ == "__main__":
    unittest.main()
