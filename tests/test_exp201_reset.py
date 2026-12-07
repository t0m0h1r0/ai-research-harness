"""tools/exp201/runner.py の reset-after-login（#201 の F の (a)：人のログインの後に 1 回、名を固定した物だけを消す）の試験。
偽の場所は test_exp201_runner の World と同じ（利用者・/proc・claude は偽）。"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_exp201_runner import RN, UID, World  # noqa: E402


class ResetAfterLoginTests(World):
    def login_left(self):
        """本物のログインの後に check が出した名（#201 の G 7499461178）の形を作る。"""
        for d in (".cache", ".local/share"):
            os.makedirs(os.path.join(self.home, d))
        with open(os.path.join(self.home, ".bash_history"), "w") as f:     # 殻の exit で書かれる（#201 7499854184）
            f.write("HISTORY-NOT-READ\n")
        c = os.path.join(self.home, ".claude")
        for n in (".last-update-result.json", "history.jsonl"):
            with open(os.path.join(c, n), "w") as f:
                f.write("{}\n")
        for n in ("backups", "cache", "plugins", "sessions"):
            os.makedirs(os.path.join(c, n))
        with open(os.path.join(self.home, ".claude.json"), "w") as f:
            json.dump({"projects": {"/x": {}}, "userID": "fake-user-for-tests"}, f)
        for n in (f"claude-{UID}", f"cc-socks-{UID}"):
            os.makedirs(os.path.join(self.tmp, n))
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            f.write("LOGIN-MARK-NOT-READ")

    def test_removes_only_fixed_names_and_keeps_the_login(self):
        self.login_left()
        self.assertEqual(self.main("check")[0], 1)
        code, out = self.main("reset-after-login")
        self.assertEqual(code, 0, out)
        self.assertIn("== 前の本の物：無い", out)
        self.assertNotIn("LOGIN-MARK", out)                                   # 印の中身を出さない
        self.assertNotIn("HISTORY-NOT-READ", out)                             # 履歴の中身を出さない
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".bash_history")))
        with open(os.path.join(self.home, ".claude", ".credentials.json")) as f:
            self.assertEqual(f.read(), "LOGIN-MARK-NOT-READ")                  # 印は消さない・替えない
        with open(os.path.join(self.home, ".claude.json")) as f:
            self.assertEqual(json.load(f), {"userID": "fake-user-for-tests"})
        self.assertEqual(self.main("check")[0], 0)

    def test_other_names_are_not_removed(self):
        self.login_left()
        os.makedirs(os.path.join(self.home, "unexpected"))
        code, out = self.main("reset-after-login")
        self.assertEqual(code, 1)
        self.assertIn("名を固定した物の外に残る（消していない）：ホームの unexpected", out)
        self.assertTrue(os.path.isdir(os.path.join(self.home, "unexpected")))

    def test_refuses_while_a_trial_process_lives(self):
        self.login_left()
        self.see_proc(19361, UID)
        code, out = self.main("reset-after-login")
        self.assertEqual(code, 1)
        self.assertIn("番号 19361", out)
        self.assertTrue(os.path.isdir(os.path.join(self.home, ".cache")))       # 何も消さない

    def test_tmp_names_of_another_owner_are_kept(self):
        """/tmp の同じ名でも、arh-trial の物でなければ消さない（番号で照らす）。"""
        p = os.path.join(self.tmp, f"claude-{UID}")
        os.makedirs(p)
        real = os.lstat

        def lstat(q, *a, **k):
            st = real(q, *a, **k)
            if q == p:
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, UID + 1, st.st_gid,
                                       st.st_size, st.st_atime, st.st_mtime, st.st_ctime))
            return st
        from unittest import mock
        with mock.patch.object(RN.os, "lstat", lstat):
            RN.reset_after_login(self.x)
        self.assertTrue(os.path.isdir(p))


if __name__ == "__main__":
    unittest.main()
