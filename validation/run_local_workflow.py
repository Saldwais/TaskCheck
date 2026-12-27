"""Run two real local subprocess workers through a fresh artifact workflow.

Intentional first attempt fails due to unavailable input; retry after creating
input, then hand off verified data to a distinct reviewer subprocess. No LLM,
network or actual cost. Output artifacts and timestamps reflect real execution.
"""
from pathlib import Path
import argparse,json,hashlib,subprocess,sys,time,copy

HERE=Path(__file__).resolve().parents[1]

def run(root):
    root.mkdir(parents=True,exist_ok=False)
    blobs=root/'blobs'; blobs.mkdir()
    plan={"run_id":"employee-report-demo","max_cost_microusd":0,"max_elapsed_ms":30000,"steps":[
        {"id":"prepare","agent":"writer-process","depends_on":[],"required":True,"evidence_required":True,"max_attempts":2,"max_duration_ms":15000},
        {"id":"review","agent":"reviewer-process","depends_on":["prepare"],"required":True,"evidence_required":True,"max_attempts":1,"max_duration_ms":15000}]}
    events=[]; started=time.monotonic_ns(); workers=[]
    def event(step,actor,kind,**fields):
        events.append(dict(id=f'e{len(events)+1}',run_id=plan['run_id'],time_ms=(time.monotonic_ns()-started)//10**6,step=step,agent=actor,type=kind,**fields))
    writer="import sys,json; from pathlib import Path; p=Path(sys.argv[1]); nums=json.loads(p.read_text()); print(json.dumps({'count':len(nums),'sum':sum(nums),'values':nums},sort_keys=True))"
    reviewer="import sys,json,hashlib; from pathlib import Path; p=Path(sys.argv[1]); b=p.read_bytes(); assert hashlib.sha256(b).hexdigest()==sys.argv[2]; x=json.loads(b); assert x['count']==len(x['values'])==4; assert x['sum']==sum(x['values'])==81; print(json.dumps({'review':'pass','verified_sum':81,'predecessor_sha256':sys.argv[2]},sort_keys=True))"
    def work(step,actor,attempt,script,args):
        event(step,actor,'start',attempt=attempt)
        proc=subprocess.Popen([sys.executable,'-c',script,*map(str,args)], stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        workers.append(dict(step=step,attempt=attempt,pid=proc.pid))
        out,err=proc.communicate(timeout=15)
        if proc.returncode:
            event(step,actor,'failure',attempt=attempt,cost_microusd=0,reason=f'exit {proc.returncode}')
            return None
        digest=hashlib.sha256(out).hexdigest(); (blobs/digest).write_bytes(out)
        ref='sha256:'+digest
        event(step,actor,'success',attempt=attempt,cost_microusd=0,evidence_refs=[ref]);return ref
    inp=root/'source.json'
    assert not inp.exists()
    assert work('prepare','writer-process','attempt1',writer,[inp]) is None
    inp.write_text(json.dumps([12,19,23,27]))
    prep=work('prepare','writer-process','attempt2',writer,[inp]); assert prep
    event('prepare','writer-process','handoff',target_step='review',target_agent='reviewer-process',reference=prep)
    rev=work('review','reviewer-process','attempt3',reviewer,[blobs/prep[7:],prep[7:]]); assert rev
    assert json.loads((blobs/rev[7:]).read_bytes())['verified_sum']==81
    bundle={'plan':plan,'events':events}
    path=root/'bundle.json'; path.write_text(json.dumps(bundle,indent=2))
    def audit(name,b):
        fn=root/(name+'.json'); fn.write_text(json.dumps(b,indent=2))
        p=subprocess.run([sys.executable,str(HERE/'taskcheck.py'),str(fn),'--evidence-dir',str(blobs)],capture_output=True,text=True)
        assert p.returncode in (0,1); data=json.loads(p.stdout)
        print(name,p.returncode,data['required_completed'],data['recorded_attempts'],data['recorded_elapsed_ms'],data['evidence_verification'],[f['code'] for f in data['findings']])
        return p.returncode,data
    rc,report=audit('verified',bundle); assert rc==0 and report['required_completed']==2 and report['recorded_attempts']==3 and report['failure_events']==1 and report['handoffs']==1
    altered=copy.deepcopy(bundle); altered['events']=[e for e in altered['events'] if e['type']!='handoff']; assert audit('missing_handoff',altered)[0]==1
    altered=copy.deepcopy(bundle); altered['plan']['max_elapsed_ms']=0; assert audit('elapsed_overrun',altered)[0]==1
    path=blobs/rev[7:]; original=path.read_bytes();path.write_bytes(b'altered after execution');
    rc,bad=audit('tampered_blob',bundle);assert rc==1 and 'EVIDENCE_INVALID' in [x['code'] for x in bad['findings']];path.write_bytes(original)
    print('WORKERS',workers,'PIDs are observed, not authenticated. Actual timeline:',events)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('fresh_output_dir',type=Path);run(p.parse_args().fresh_output_dir)
