from contextlib import closing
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

    def signing(self):
        daily.do('ssh-keygen','-q','-t','ed25519','-N','','-C','fixture','-f',self.root/'signing')
        (self.root/'allowed_signers').write_text('lab-backup '+(self.root/'signing.pub').read_text())

    def test_attest(self):
        a=daily.attest
        self.signing()
        r=self.root
        (r/'snapshot.age').write_bytes(b'fixture')
        a.seal(r,r,'test',1000,['fixture'])
        for t in (699,1001+a.WINDOW):
            with self.assertRaises(ValueError):
                a.verify(r,r,'test',t)
        for file in ('manifest.sig','manifest.json','snapshot.age'):
            path=r/file
            old=path.read_bytes()
            path.write_bytes(b'bad')
            with self.assertRaises((ValueError,daily.sp.CalledProcessError)):
                a.verify(r,r,'test',1001)
            path.write_bytes(old)
        (r/'latest-verified').write_text('{"created":1002}')
        with self.assertRaises(ValueError):
            a.verify(r,r,'test',1003)
        with self.assertRaises(RuntimeError),patch('sys.stderr') as err:
            a.monitor(r,lambda:daily.require(False))
        self.assertTrue(err.write.called)
        with self.assertRaises(RuntimeError):
            a.health(r)
        def check_pending():
            self.assertFalse(json.loads((r/'backup-status').read_bytes())['ok'])
        a.monitor(r,lambda:None)
        a.monitor(r,check_pending)
        a.health(r)

    def test_signed_drill(self):
        self.fixture()
        self.signing()
        r=self.root
        if not (shutil.which('age') and shutil.which('age-keygen')):
            # Stand-in for transport only. OpenSSH still signs and verifies the real manifest.
            def fake_age(command,*args,data=None):
                if command=='age-keygen':
                    return data if args else os.urandom(16).hex().encode()
                self.assertEqual(command,'age')
                if args[0]=='-d':
                    return Path(args[-1]).read_bytes().removeprefix(b'fixture:')
                return b'fixture:'+data
            mock=patch.object(daily,'do',fake_age)
            mock.start()
            self.addCleanup(mock.stop)
        keys=[]
        recipients=[]
        for _ in range(2):
            key=daily.do('age-keygen')
            keys.append(key)
            recipients.extend(['-r',daily.do('age-keygen','-y',data=key).decode().strip()])
        data=daily.archive(self.home.parent,r/'snap')
        (r/'snapshot.age').write_bytes(daily.do('age',*recipients,data=data))
        daily.attest.seal(r,r,'test',1000,recipients[1::2])
        for i,key in enumerate(keys):
            fresh=r/str(i)
            fresh.mkdir()
            for f in ('allowed_signers','manifest.json','manifest.sig','snapshot.age'):
                shutil.copy(r/f,fresh/f)
            daily.attest.verify(fresh,fresh,'test',1001)
            dest,_,info=daily.unpack(daily.do('age','-d','-i','-',fresh/'snapshot.age',data=key),fresh)
            self.assertFalse((dest/'home/auth.json').exists())
            with closing(sqlite3.connect(dest/'home/state_5.sqlite')) as db:
                self.assertEqual(set(info),{row[0] for row in db.execute('select id from threads')})
                for item in info.values():
                    with (dest/'home/sessions'/(item['id']+'.jsonl')).open('a') as f:
                        f.write('\n{"mock":"continued"}')

    def test_local_vault(self):
        self.fixture()
        self.signing()
        r=self.root
        (r/'recipient').write_text('age1'+'a'*58)
        second=r/'recovery-recipient'
        bare=r/'remote.git'
        original=daily.do
        def local(*args,**kw):
            if args[0]==r/'usr/bin/age':
                return b'age-encryption.org/v1\nfixture'
            self.assertEqual(args[0],'git')
            return original(*(str(bare) if str(x).startswith('https://') else x for x in args),**kw)
        def git(*args):
            return original('git','-c','user.name=Fixture','-c','user.email=fixture@localhost',
                            '-c','core.hooksPath=/dev/null',*args)
        def backup():
            daily.main('backup','test',r,self.home.parent)
        def restore(**kw):
            daily.main('restore','test',r,**kw)
        def head():
            return git('-C',bare,'rev-parse',daily.branch).strip()
        mask=os.umask(0o077)
        self.addCleanup(os.umask,mask)
        with patch.object(daily,'private'),patch.object(daily,'do',local),patch.object(
                daily,'scratch',side_effect=lambda:tempfile.TemporaryDirectory(dir=r)),patch.dict(
                os.environ,{'GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1','GIT_ALLOW_PROTOCOL':'file'}), \
                patch.object(daily,'recover') as recover:
            git('init','--bare','-q',bare)
            backup()
            high=r/'latest-verified'
            first=git('-C',bare,'show',daily.branch+':manifest.json')
            self.assertEqual(high.read_bytes(),first)
            good=head()
            high.unlink()
            restore()
            recover.assert_called_once()
            recover.reset_mock()
            self.assertEqual(high.read_bytes(),first)
            # Hold time constant even across midnight. Advance for each changed manifest.
            start=json.loads(first)['created']
            with patch.object(daily.time,'time',return_value=start):
                backup()
            self.assertEqual(head(),good)
            with patch.object(daily.time,'time',return_value=start+1):
                (r/'recipient').write_text('age1'+'c'*58)
                second.write_text('age1'+'d'*58)
                with self.assertRaises(RuntimeError):
                    backup()
                self.assertEqual(head(),good)
                self.assertEqual(high.read_bytes(),first)
                (r/'recipient').write_text('age1'+'a'*58)
                second.write_text('age1'+'b'*58)
                backup()
                self.assertNotEqual(head(),good)
                good=head()
                backup()
            with patch.object(daily.time,'time',return_value=start+2):
                second.write_text('age1'+'c'*58)
                with self.assertRaises(RuntimeError):
                    backup()
                second.write_text('age1'+'b'*58)
            self.assertEqual(head(),good)
            restore()
            recover.assert_called_once()
            recover.reset_mock()
            tree=r/'edit'
            git('clone','-q','-b',daily.branch,bare,tree)
            manifest=(tree/'manifest.json').read_bytes()
            self.assertEqual((r/'latest-verified').read_bytes(),manifest)
            meta=json.loads(manifest)
            digest=daily.hashlib.sha256(manifest).hexdigest()
            self.assertEqual(meta['recipients']['count'],2)
            self.assertEqual(meta['recipients']['hashes'],sorted(
                daily.hashlib.sha256(('age1'+ch*58).encode()).hexdigest() for ch in 'ab'))
            second.unlink()
            with self.assertRaises(RuntimeError):
                backup()
            second.write_text('age1'+'b'*58)
            with patch.object(daily.time,'time',return_value=meta['created']+48*3600+60):
                with self.assertRaises(ValueError):
                    restore()
                with self.assertRaises(ValueError):
                    restore(accept_stale='0'*64)
                recover.assert_not_called()
                restore(accept_stale=digest)
                recover.assert_called_once()
                recover.reset_mock()
            for name,data in (('snapshot.age',b'age-encryption.org/v1\naltered'),
                              ('manifest.sig',b'bad'),('extra',b'bad')):
                with self.subTest(name=name):
                    path=tree/name
                    old=path.read_bytes() if path.exists() else None
                    path.write_bytes(data)
                    git('-C',tree,'add',name)
                    git('-C',tree,'commit','-qm','changed fixture')
                    git('-C',tree,'push','origin',daily.branch)
                    changed=head()
                    for operation in (backup,restore,lambda:restore(accept_stale=digest)):
                        with self.assertRaises((RuntimeError,ValueError,daily.sp.CalledProcessError)):
                            operation()
                        recover.assert_not_called()
                        self.assertEqual(head(),changed)
                    if old is None:
                        path.unlink()
                    else:
                        path.write_bytes(old)
                    git('-C',tree,'add','-A')
            git('-C',bare,'update-ref','-d','refs/heads/'+daily.branch)
            for operation in (backup,restore):
                with self.assertRaises(RuntimeError):
                    operation()
                recover.assert_not_called()
            self.assertFalse(git('-C',bare,'branch','--list',daily.branch))

    def test_extra_filters(self):
        self.fixture()
        item=self.home/'sessions/P.jsonl'
        for i,data in enumerate(('AGE-SECRET-'+'KEY-1'+'X'*58,'Bearer '+'a'*24,
                                  'password'+'=examplevalue','eyJ'+'a'*16+'.eyJ'+'b'*16+'.')):
            item.write_text(data)
            with self.assertRaises(RuntimeError):
                daily.archive(self.home.parent,self.root/str(i))
        item.write_text('{}')
        os.link(item,self.root/'alias')
        with self.assertRaises(RuntimeError):
            daily.archive(self.home.parent,self.root/'linked')
        (self.root/'alias').unlink()
        with closing(sqlite3.connect(self.home/'state_5.sqlite')) as db:
            db.execute('create view unexpected as select id from threads')
        with self.assertRaises(RuntimeError):
            daily.archive(self.home.parent,self.root/'view')
