import gzip
import io
import json
import os
import shutil
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import daily
import drill
import recovery
import safety


class Safety(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root/'source/home'
        self.home.mkdir(parents=True)
        self.live = self.home/'auth.json'
        self.live.write_text('not a credential')
        self.live.chmod(0o600)
        self.auth = self.root/'drill-auth'
        self.auth.mkdir(mode=0o700)
        override = patch.object(safety,'ROOT',self.root)
        override.start()
        self.addCleanup(override.stop)

    def test_no_fallback(self):
        with patch('subprocess.Popen') as popen:
            with self.assertRaises(RuntimeError):
                drill.run(self.home.parent,'test')
            with self.assertRaises(RuntimeError):
                recovery.exercise(self.root,self.live,{})
            for name in ('claude.json','codex.json'):
                p = self.auth/name
                p.write_text('synthetic')
                p.chmod(0o600)
            self.assertEqual(safety.credentials()[1],self.auth/'codex.json')
            with self.assertRaises(RuntimeError):
                recovery.exercise(self.root,self.live,{},lambda *_:None)
            popen.assert_not_called()

    def test_links_and_permissions(self):
        a,b = self.auth/'claude.json',self.auth/'codex.json'
        a.write_text('synthetic')
        a.chmod(0o600)
        b.symlink_to(self.live)
        with self.assertRaises(RuntimeError): safety.credentials()
        b.unlink()
        os.link(self.live,b)
        with self.assertRaises(RuntimeError): safety.credentials()
        b.unlink()
        b.write_text('synthetic')
        b.chmod(0o644)
        with self.assertRaises(RuntimeError): safety.credentials()

    def fixture(self):
        (self.home/'sessions').mkdir()
        (self.home/'session_index.jsonl').write_text('{}')
        state = self.home.parent/'remote-lab/state'
        state.mkdir(parents=True)
        (state/'threads').write_text(json.dumps({r:{'id':r} for r in recovery.roles}))
        c=sqlite3.connect(self.home/'state_5.sqlite')
        c.execute('create table threads(id,cwd)')
        for r in recovery.roles:
            c.execute('insert into threads values (?,?)',(r,'/roles/'+r))
            (self.home/'sessions'/(r+'.jsonl')).write_text('{}')
        c.execute('create table remote_control_enrollments(token)')
        c.execute("insert into remote_control_enrollments values ('synthetic-pairing-value')")
        c.commit()
        c.close()

    def mac(self):
        output = io.BytesIO()
        with patch.object(drill,'scratch',side_effect=lambda:tempfile.TemporaryDirectory(dir=self.root)), patch.object(drill.sys,'stdout') as stdout:
            stdout.buffer = output
            drill.export(self.home.parent)
        return output.getvalue()

    def test_same_filters(self):
        self.fixture()
        data = self.mac()
        self.assertEqual(data,gzip.decompress(daily.archive(self.home.parent,self.root/'daily')))
        self.assertNotIn(b'synthetic-pairing-value',data)
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            self.assertNotIn('home/auth.json',t.getnames())
            db=self.root/'restored'
            db.write_bytes(t.extractfile('home/state_5.sqlite').read())
        for path,count in [(db,0),(self.home/'state_5.sqlite',1)]:
            c=sqlite3.connect(path)
            self.assertEqual(c.execute('select count(*) from remote_control_enrollments').fetchone()[0],count)
            c.close()

    def test_export_rejects_secret_or_unlisted_db(self):
        self.fixture()
        index=self.home/'session_index.jsonl'
        index.write_text('sk-'+'z'*44)
        with self.assertRaises(RuntimeError): self.mac()
        index.write_text('{}')
        sqlite3.connect(self.home/'unknown.sqlite').close()
        with self.assertRaises(RuntimeError): self.mac()

    def test_other_state_version_stops_export(self):
        self.fixture()
        shutil.copyfile(self.home/'state_5.sqlite',self.home/'state_6.sqlite')
        with self.assertRaises(RuntimeError):
            self.mac()

    def test_unknown_table_stops_export_in_each_database(self):
        self.fixture()
        for name in daily.TABLES:
            with self.subTest(db=name):
                db=self.home/name
                c=sqlite3.connect(db)
                try:
                    c.execute('create table unreviewed(value)')
                    c.commit()
                    with self.assertRaises(RuntimeError):
                        self.mac()
                    c.execute('drop table unreviewed')
                    c.commit()
                finally:
                    c.close()
