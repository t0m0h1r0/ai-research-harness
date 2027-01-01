"""Explicit resource policy. No claim of benchmark equivalence."""
import time

ASTRA='gpt-6.3-astra'
SOL='gpt-6.2-sol'
PRIMARY={'P':(ASTRA,'medium'),'T':(ASTRA,'medium'),
         'N':(SOL,'medium'),'V':(SOL,'high'),'K':(SOL,'medium')}
# Reserved mapping only. This does not enable subagents.
AUXILIARY={'opus':(ASTRA,'medium'),'sonnet':(SOL,'medium'),'fable':(ASTRA,'xhigh')}

def policy(role):
    model,effort=PRIMARY[role]
    return {'model':model,'effort':effort}

def matches(thread,r):
    return (thread['model'],thread['reasoningEffort'])==PRIMARY[r]

def sync(remote):
    models=remote.call('model/list',limit=100)['data']
    supported={(m['model'],e['reasoningEffort']) for m in models for e in m['supportedReasoningEfforts']}
    if not set(PRIMARY.values()).union(AUXILIARY.values())<=supported:
        raise RuntimeError('model policy unavailable')
    def read(r):
        t=remote.call('thread/read',threadId=remote.ids[r])['thread']
        if t['cwd']!='/roles/'+r or t['id']!=remote.ids[r] or t['status']['type']!='idle':
            raise RuntimeError('unexpected or busy thread')
        return t
    original={r:read(r) for r in PRIMARY}
    changes=0
    for r in PRIMARY:
        if not matches(original[r],r):
            if not matches(read(r),r):
                remote.call('thread/settings/update',threadId=remote.ids[r],**policy(r))
                changes+=1
        for _ in range(30):
            if matches(read(r),r):break
            time.sleep(.2)
        else: raise RuntimeError('settings not confirmed '+r)
    return changes

if __name__=='__main__':
    from dispatch import Remote
    remote=Remote()
    try: print('updated',sync(remote))
    finally:remote.ws.close()
