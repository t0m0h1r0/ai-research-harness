"""Fixed, synthetic checkpointed pipeline for the five persistent Remote threads."""
from model_policy import policy
from pathlib import Path
import time,json
def advance(s,info,get,put,thread,answer,log):
    jobs=get('exercise',[])
    i=len([a for a in jobs if a.get('ok')])
    if i==6:return
    a=jobs[2].get('result') if i>=3 else None
    items=[
      ('P','本チームの役は P=統括、K=整備、V=独立検証、T=理論、N=計算。理論・計算・独立検証・整備に対応する役の英字を順に連結。','TNVK'),
      ('T','0からnまでの奇数列 1,3,...,2n+1 の総和をnの降べき多項式に展開し、係数をカンマ区切りで。','1,2,1'),
      ('N','1から35までの正の奇数をすべて足し、整数で回答。','324'),
      ('V',f'1から35までの正の奇数の総和の候補はA={a}、B=325。独立に計算し、正しい方を英字1文字で。','A'),
      ('K','経路の順序チェック。TとNの別の回答を受けてVが検査した。検査を担当した役の英字のみ。','V'),
      ('P','模擬課題の採否。n=17での多項式の係数、数値の総和、正しい候補(AがNの値)、検証役は順に'+str([j.get('result') for j in jobs[1:5]])+'。式と数値が一致し、VがAを認めた場合OK、不一致はNG。','OK')]
    r,task,target=items[i]
    sid=info[r]['id']
    if i==len(jobs):
        msg='独立の訓練問題。前の合図は回答しない。指定した値だけを半角、空白なしで返す。'+task
        params=dict(threadId=sid,input=[dict(type='text',text=msg)],**policy(r))
        def submit():
            jobs.append(dict(role=r,ok=False,writer=s.writer.identity))
            put('exercise',jobs)
            turn=s._call('turn/start',params)['turn']
            jobs[i]['turn']=turn['id']
            put('exercise',jobs)
        return s.writer.apply('send',submit)
    job=jobs[i]
    if job.get('failed'):return
    s.writer.resume(job.get('writer'))
    if 'turn' not in job:raise RuntimeError('ambiguous exercise; hold')
    turn=next((v for v in thread(s,sid)['turns'] if v['id']==job.get('turn')),None)
    if turn and turn['status']=='inProgress':return
    def finish():
        if turn and turn['status']=='completed' and answer(turn).strip('` 。\n')==target:
            job.update(ok=True,result=target);log('exercise',i+1,r,'OK')
        else:
            job.update(failed=True);log('exercise',i+1,r,'needs review')
        put('exercise',jobs)
    s.writer.apply('answer',finish)
    if i==2 and job['ok'] and Path('state/test-cycle').exists():
        Path('state/test-cycle').unlink();Path('state/cycle').touch()
