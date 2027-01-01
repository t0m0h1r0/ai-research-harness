"""Private branch only. No plaintext files in the Git working directory."""
from pathlib import Path
import os, subprocess as sp, tempfile, hashlib, sys, json, io, gzip, tarfile
from safety import scratch
import sqlite3, signal, fcntl, re
from recovery import save, require, inventory, exercise, compare, restore, base, roles

branch='codex-lab-vault'
def do(*cmd,data=None,cwd=None):
    return sp.run(cmd,cwd=cwd,input=data,capture_output=True,check=True,timeout=150).stdout

def private(repo):
    require(re.fullmatch(r'[\w-]+/ai-research-preserve',repo))
    meta=json.loads(do('gh','api','repos/'+repo,'--jq','{private,visibility,full_name,default_branch}'))
    require(meta['private'] and meta['visibility']=='private' and meta['full_name']==repo and meta['default_branch']!=branch)

# Pinned CLI schema. A change needs review before its data may leave the host.
TABLES = {
    'state_5.sqlite': {
        'threads', 'thread_dynamic_tools', 'backfill_state', 'thread_spawn_edges',
        'remote_control_enrollments', 'external_agent_config_imports', 'thread_sections',
        'rollout_migration_state', 'rollout_migration_skipped_rollouts', 'projects',
        'project_roots', 'project_idempotency_keys', 'thread_attachments',
        'guardian_review_feedback', 'thread_read_receipts', 'session_model_ids',
    },
    'goals_1.sqlite': {'thread_goals', 'thread_goal_continuation_deferrals'},
    'memories_1.sqlite': {'stage1_outputs', 'jobs', 'consolidation_progress'},
    'thread_history_1.sqlite': {'thread_turns', 'thread_items', 'thread_history_projection_state',
                                'thread_realtime_items'},
    'turn_metadata_1.sqlite': {'turns', 'facts'},
}

def archive(source,snap,*,compress=True):
    save(source,snap)
    for db in (snap/'home').glob('*.sqlite'):
        require(db.name in TABLES)
        c=sqlite3.connect(db)
        try:
            tables={row[0] for row in c.execute("select name from sqlite_schema where type='table'")}
            require(tables <= TABLES[db.name] | {'_sqlx_migrations', 'sqlite_sequence'})
            if db.name=='state_5.sqlite':
                c.execute('delete from remote_control_enrollments')
                c.commit()
            c.execute('vacuum')
        finally:
            c.close()
    b=io.BytesIO()
    with tarfile.open(fileobj=b,mode='w') as t:
        for name in sorted(inventory(snap)):
            require((name.startswith('home/sessions/') and name.endswith('.jsonl')) or
                    name in ('remote-lab/state/threads','remote-lab/state/training','remote-lab/state/exercise','remote-lab/state/verify') or
                    name=='home/session_index.jsonl' or name in {'home/'+db for db in TABLES})
            data=(snap/name).read_bytes()
            require(not re.search(rb'-----BEGIN .*PRIVATE KEY-----|sk-(?:proj-)?[a-zA-Z0-9_-]{40,}|gh[pousr]_[A-Za-z0-9]{35,}',data))
            m=tarfile.TarInfo(name)
            m.mode=0o600
            m.size=len(data)
            t.addfile(m,io.BytesIO(data))
    return gzip.compress(b.getvalue(),mtime=0) if compress else b.getvalue()

def recover(age,cipher,tmp):
    require(not sys.stdin.isatty())
    data=do(age,'-d','-i','-',cipher,data=sys.stdin.buffer.read())
    snap=tmp/'copy'
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as t:
        require(all(m.isfile() and m.name.startswith(('home/','remote-lab/state/')) for m in t))
        t.extractall(snap,filter='data')
    info=json.loads((snap/'remote-lab/state/threads').read_text())
    require(set(info)==set(roles) and not (snap/'home/auth.json').exists())
    table=inventory(snap)
    dest=tmp/'clean'
    for _ in range(2):restore(snap,dest,table)
    results=exercise(dest,None,info)
    compare(snap,info,results)
    print('no source or login mounted; recovered',len(results),'threads',sum(map(len,results.values())),'turns')

def main(mode,repo,tools,source=None):
    os.umask(0o077)
    tools=Path(tools).resolve()
    age=tools/'usr/bin/age'
    private(repo)
    url='https://github.com/'+repo+'.git'
    with (tools/'daily.lock').open('a') as lock,scratch() as tmp:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        tmp=Path(tmp)
        root=tmp/'git'
        root.mkdir()
        def git(*args):
            return do('git','-c','credential.helper=!gh auth git-credential','-c','core.hooksPath=/dev/null',*args,cwd=root)
        git('init','-q','-b',branch)
        ref='refs/heads/'+branch
        exists=git('ls-remote','--heads',url,ref).strip()
        cipher=root/'snapshot.age'
        if exists:
            git('fetch','--depth=1',url,ref)
            git('checkout','-q','-B',branch,'FETCH_HEAD')
            require(git('ls-files').strip()==b'snapshot.age' and not cipher.is_symlink())
            require(cipher.read_bytes().startswith(b'age-encryption.org/v1\n'))
        if mode=='restore':
            require(exists and not source)
            return recover(age,cipher,tmp)
        require(mode=='backup' and source)
        pub=(tools/'recipient').read_text().strip()
        require(re.fullmatch('age1[a-z0-9]{58}',pub))
        data=archive(Path(source).resolve(),tmp/'snap')
        fingerprint=hashlib.sha256(pub.encode()+data).hexdigest()
        prev=tools/'last'
        if exists and prev.exists() and prev.read_text()==fingerprint+git('rev-parse','HEAD').decode():
            print('unchanged')
            return
        encrypted=do(age,'-r',pub,data=data)
        require(encrypted.startswith(b'age-encryption.org/v1\n') and len(encrypted)<95000000)
        cipher.write_bytes(encrypted)
        git('add','--','snapshot.age')
        git('-c','user.name=Lab Backup','-c','user.email=lab-backup@localhost','commit','-qm','Encrypted lab snapshot')
        private(repo)
        git('push',url,'HEAD:'+ref)
        temp=tools/'last.new'
        temp.write_text(fingerprint+git('rev-parse','HEAD').decode())
        temp.replace(prev)
        print('encrypted snapshot saved')

if __name__=='__main__':
    signal.signal(signal.SIGALRM,lambda *_:sys.exit('timeout'))
    signal.alarm(480)
    main(*sys.argv[1:])
