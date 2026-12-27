# External-data validation: SWE-agent submissions and verification

Executed December 27, 2026 UTC with the public source snapshot [TaskCheck 1143cb7](https://github.com/Saldwais/TaskCheck/commit/1143cb7fb444cdac8143b69cdd2942566ba1ea75). No live agents, paid API calls, or confidential logs were used.

## Data

The [SWE-bench experiment metadata](https://github.com/SWE-bench/experiments/blob/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified/20240402_sweagent_gpt4/metadata.yaml) identifies the actual SWE-agent with GPT-4 (1106) experiment. Its public S3 archive provides execution trajectories. The [published independent benchmark results](https://github.com/SWE-bench/experiments/blob/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified/20240402_sweagent_gpt4/results/results.json) list resolved instances.

Sample: six unresolved Astropy runs (first six lexicographically listed trajectory paths) and all six resolved Astropy instances in the results. Each downloaded archive object was SHA-256 pinned; each actual source trace was checked for nonempty submission, recorded submitted status, action count, token statistics, and estimated cost. Across all 12 traces there were 205 recorded model API calls / trajectory actions.

## Protocol and scope

An independently defined **documentary workflow** has two required steps:
1. Recorded agent submitted a nonempty patch, supported by trajectory evidence.
2. External SWE-bench verification marked the issue resolved, supported by benchmark results evidence.

Both steps must complete in order with evidence. The benchmark label is **an input to the second event**, not something TaskCheck independently discovers, predicts or validates. This replay checks that explicit workflow outcomes, dependencies, evidence requirements, and recorded cost limits survive the conversion and evaluator.

The archive has ordered actions but does not expose wall-clock start/end timestamps or individual handoffs in these traces. We use explicit ordinal positions in TaskCheck's mandatory time fields, nonbinding time limits, and a single documentary pipeline identifier rather than fabricate physical milliseconds or agent handoffs. Reported elapsed milliseconds, handoff metrics and attempt-level timing are **not interpretable here**. The recorded token-based source cost is converted from its five-decimal estimate to microusd at the submission terminal. The verifier step's cost is unavailable and is represented by zero only as a scoped placeholder; the cost sum covers estimated agent inference, not real billed total. Test cases use a nonbinding $10 cap and separately a $4 inference-cost cap as an analysis scenario.

## Actual CLI replay

| Issue | Recorded source actions | Submitted | Published resolved? | Recorded inference estimate | CLI exit | Required steps |
|---:|---:|---|---|---:|---:|---:|
| 12907 | 36 | Yes (cost exit) | No | $4.09958 | 1 | 1/2 |
| 13033 | 14 | Yes | No | $1.40173 | 1 | 1/2 |
| 13236 | 8 | Yes | No | $0.80762 | 1 | 1/2 |
| 13398 | 24 | Yes | No | $3.50202 | 1 | 1/2 |
| 13453 | 21 | Yes | No | $2.78275 | 1 | 1/2 |
| 13579 | 32 | Yes (cost exit) | No | $4.11377 | 1 | 1/2 |
| 14995 | 17 | Yes | Yes | $1.86461 | 0 | 2/2 |
| 7336 | 13 | Yes | Yes | $1.15995 | 0 | 2/2 |
| 7671 | 10 | Yes | Yes | $0.92150 | 0 | 2/2 |
| 7166 | 11 | Yes | Yes | $1.03630 | 0 | 2/2 |
| 14309 | 9 | Yes | Yes | $0.85447 | 0 | 2/2 |
| 7606 | 10 | Yes | Yes | $0.89470 | 0 | 2/2 |

- **6/6 resolved cases** returned exit 0 (log consistent) with both required stages recorded.
- **6/6 unresolved cases** returned exit 1 and flagged `STEP_INCOMPLETE`; producing a patch did not imply verified task completion.
- Applying the $4 cap separately identified both real source estimates exceeding $4, **$4.09958** and **$4.11377**, with `COST_LIMIT`. All 10 other records remained below the cap.
- **6/6 deliberately corrupted controls** (remove the submission-evidence reference from each resolved replay) returned exit 1 rather than accept the submitted success without evidence.
- Total 12 original trace replays + 12 cap-scenario executions + 6 controlled evidence-removal executions = 30 CLI executions; these are not 30 distinct live agent runs.

This validates the actual TaskCheck CLI's workflow reconciliation on external agent traces. The test is retrospective and small; it does not establish that TaskCheck independently judges patch correctness, authenticates logs, prevents agent failures, measures temporal budgets from this archive or monitors live agents.

## Reproduce

Use a fresh clone of the pinned TaskCheck source version. Python 3.10+ standard library only. Run this script in its checkout root. It downloads the listed public original trajectories and the published results, verifies their archive hashes and source measurements, creates in-memory documentary bundles, and invokes `python taskcheck.py -`. It does not copy prompts, model messages, or source patches into published records.

```python
import hashlib, json, urllib.request, concurrent.futures, subprocess, sys, copy, decimal
from decimal import Decimal
rec=[
  [
    12907,
    400361,
    3199,
    36,
    "4.09958",
    "a5e793f1ae461352e2b85fcbf144fc8faecdc44a7be5c27e6ebc29a6b3237975"
  ],
  [
    13033,
    135841,
    1444,
    14,
    "1.40173",
    "24d7a220656509f64d18658ec659120144137ab13679e3a33766828544ff4abf"
  ],
  [
    13236,
    77042,
    1240,
    8,
    "0.80762",
    "269bc7f4c1b6e209b5ae7103b21107c95887fc2ad0d3791305d20f819665f41f"
  ],
  [
    13398,
    334269,
    5311,
    24,
    "3.50202",
    "f6dda70239aa73409c2a3229f038f5297bac036d57728dca44e48738d003a28a"
  ],
  [
    13453,
    270274,
    2667,
    21,
    "2.78275",
    "5f1117dc5f19cb447f947b428d7a544823eb603affa7760aea525de7228a182f"
  ],
  [
    13579,
    398279,
    4366,
    32,
    "4.11377",
    "1baf94e96ca35ca67e6f86ae2f59bd508d7891c1b18ae5a3267003240ad8a5fe"
  ],
  [
    14995,
    179657,
    2268,
    17,
    "1.86461",
    "2bb11a019c8dbc8499270489c9705bc532a6954427e3e0a86af741c7aed48285"
  ],
  [
    7336,
    113292,
    901,
    13,
    "1.15995",
    "598e06214b7e5ee3c32fbcf40c9850eced96f3ae94bb69c5a7b2ec83a923a9ac"
  ],
  [
    7671,
    88862,
    1096,
    10,
    "0.92150",
    "32d7b25f15326a95b298d7c82174a9797523976b1b345c0a3649ef1cec17ab7c"
  ],
  [
    7166,
    99796,
    1278,
    11,
    "1.03630",
    "179cef746a148611f92e9ebf26efba61daef1eaaf3b7c64a399658c04d61f863"
  ],
  [
    14309,
    83305,
    714,
    9,
    "0.85447",
    "2ff8e07c57fdf37aae2f79a24fa4ff4dbbcbbf1502d61bb7ad06647348f03eda"
  ],
  [
    7606,
    87100,
    790,
    10,
    "0.89470",
    "dd90dad882dacb10daf7c8ce68eaec80f85b1c530a0d40db6c3da73f5e6d7e02"
  ]
]
results_url=("https://raw.githubusercontent.com/SWE-bench/experiments/"
             "40f164d5b8f1d249bf95a6df8b74b577fd8e519d/"
             "evaluation/verified/20240402_sweagent_gpt4/results/results.json")
with urllib.request.urlopen(results_url,timeout=60) as f:
    results=json.load(f)
selected={f"astropy__astropy-{r[0]}" for r in rec}
assert all(selected.issubset(set(results[key])) for key in ("generated","with_logs","applied"))
resolved=selected.intersection(results["resolved"])
assert len(resolved)==6

base='https://swe-bench-submissions.s3.amazonaws.com/verified/20240402_sweagent_gpt4/trajs/'
def run(bundle):
    p=subprocess.run([sys.executable,'taskcheck.py','-'],input=json.dumps(bundle),capture_output=True,text=True)
    if p.returncode not in (0,1,3): raise RuntimeError(p.stderr)
    return p.returncode,json.loads(p.stdout)
def parse(rec):
    n,it,ot,calls,cost,digest=rec
    i=f'astropy__astropy-{n}'
    raw=urllib.request.urlopen(base+i+'.traj',timeout=45).read()
    assert hashlib.sha256(raw).hexdigest()==digest
    traj=json.loads(raw); info=traj['info']; stats=info['model_stats']
    assert (stats['tokens_sent'],stats['tokens_received'],stats['api_calls'])==(it,ot,calls)
    assert info['exit_status'].startswith('submitted') and info['submission'] and len(traj['trajectory'])==calls
    assert Decimal(str(stats['instance_cost'])).quantize(Decimal('.00001'))==Decimal(cost)
    return i,calls,int(Decimal(cost)*1_000_000),info['exit_status']

def bundle(i,step_count,cost,status):
    plan={'run_id':i,'max_cost_microusd':10_000_000,'max_elapsed_ms':100_000,
          'steps':[{'id':sid,'agent':'documentary_pipeline','depends_on':deps,'required':True,
          'evidence_required':True,'max_attempts':1,'max_duration_ms':100_000} for sid,deps in [('submit_patch',[]),('external_verification',['submit_patch'])]]}
    def make(eid,time,step,type,**extra):
        return dict(id=eid,run_id=i,time_ms=time,step=step,agent='documentary_pipeline',type=type,**extra)
    events=[make('submit-start',0,'submit_patch','start',attempt='s'),
            make('submit-end',step_count,'submit_patch','success',attempt='s',cost_microusd=cost,evidence_refs=[f'archive:{i}:info.submission']),
            make('verify-start',step_count+1,'external_verification','start',attempt='v')]
    if i in resolved:
        events.append(make('verify-end',step_count+2,'external_verification','success',attempt='v',cost_microusd=0,evidence_refs=[f'official-results:resolved:{i}']))
    else:
        events.append(make('verify-end',step_count+2,'external_verification','failure',attempt='v',cost_microusd=0,reason='The recorded submitted instance was not in the evaluator resolved list'))
    return {'plan':plan,'events':events}
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as p:
    data=list(p.map(parse,rec))
summary=[]
for i,step_count,cost,status in data:
    b=bundle(i,step_count,cost,status)
    exit,r=run(b)
    assert (exit==0)==(i in resolved)
    assert r['required_completed']==(2 if i in resolved else 1)
    assert r['logged_terminal_cost_microusd']==cost
    alt=copy.deepcopy(b); alt['plan']['max_cost_microusd']=4_000_000
    cexit,cr=run(alt)
    codes=[f.get('code') for f in cr['findings']]
    print(i,status,step_count,cost, 'external-resolved',i in resolved,'CLI',exit,r['required_completed'],r['blockers'],'4-dollar cap',cexit,codes)
    summary.append((i,cost, exit,(i in resolved),r['required_completed'],r['blockers'],cexit,codes))
    if i in resolved:
        corrupt=copy.deepcopy(b); corrupt['events'][1]['evidence_refs']=[]
        ex,rr=run(corrupt);assert ex==1 and rr['required_completed']<2
print('successful',sum(x[2]==0 for x in summary),'unsuccessful',sum(x[2]!=0 for x in summary),'cost over cap',sum(x[1]>4_000_000 for x in summary),'removed evidence controls',sum(x[3] for x in summary))
print('summary',json.dumps(summary))
```

No source trace bodies are republished. This reports external documentary evidence, not original model execution by this repository.
