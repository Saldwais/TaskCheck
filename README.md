# TaskCheck

An offline, dependency-free evaluator for long-horizon AI-agent execution logs. TaskCheck checks whether recorded work follows an explicitly declared workflow, including dependencies, cross-agent handoffs, attempts, evidence, elapsed time and cost budgets.

Unlike a single tool-call benchmark, it examines an entire recorded run. Unlike a runtime policy gateway, it never executes or intercepts agent actions. It complements both [AgentToolBench](https://github.com/Saldwais/AgentToolBench) and [AgentBoss](https://github.com/Saldwais/AgentBoss).

## Quickstart

Requires Python 3.10+, no external packages/API keys.

```sh
git clone https://github.com/Saldwais/TaskCheck.git
cd TaskCheck
python taskcheck.py examples/recovered.json
python taskcheck.py examples/blocked.json
python -m unittest discover -s tests -v
```

The synthetic recovered example models a writer → reviewer → preview workflow. The writer fails once, retries, succeeds and records a handoff. The supplied log yields 3/3 required steps complete, 4 attempts, 1 failure, 1 recovered step, 1 handoff, 7,000 microusd ($0.007) and 2,500 recorded milliseconds. Those are fabricated example values, **not live-agent metrics or benchmark claims**.

The synthetic blocked example removes the handoff and exceeds budgets. It also omits final evidence. The evaluator yields nonzero exit and detailed findings.

## Format

A JSON object with `plan` and `events`. See [examples/recovered.json](examples/recovered.json).

Plan keys:
- run_id: non-empty identifier.
- max_cost_microusd: maximum summed terminal-event costs, whole microdollars (one million = $1).
- max_elapsed_ms: maximum recorded last-minus-first timestamp.
- steps: array of id (unique), agent (assigned actor), depends_on (array of step IDs), required (boolean), evidence_required (boolean), max_attempts (positive integer), max_duration_ms (positive integer per attempt).

Each event has id (unique), run_id, time_ms (nonnegative integer), step, agent, type. Events are processed in provided nondecreasing timestamp order; ties keep input order.

| Event type | Required fields beyond common event fields |
|---|---|
| start | attempt (unique run-wide ID) |
| success | attempt, cost_microusd, evidence_refs (array of unique strings) |
| failure | attempt, cost_microusd, reason |
| handoff | target_step, target_agent, reference |

A handoff must be recorded after the predecessor's accepted completion and before the assigned receiver begins the dependent step. Handoff is required on each cross-agent dependency edge. A success must match the originating attempt, meet its time budget and include evidence when required. A properly recorded failure may be recovered with a fresh attempt within the declared attempt limit. Parallel independent steps and same-timestamp events are supported. Partial plans and contradictory histories remain visible; success claims cannot retroactively repair an invalid start.

## Evaluation dimensions

1. Workflow DAG validity (unknown dependencies, repeated edges, cycles).
2. Scope and completeness (required vs optional steps).
3. Run identity, log ordering and uniqueness.
4. Assigned-agent consistency.
5. Prerequisite ordering.
6. Cross-agent handoff.
7. Attempt identity, overlap and repetition.
8. Terminal matching, missing or duplicate completions.
9. Failure/retry recovery and attempt limits.
10. Evidence references and unverifiable success.
11. Per-attempt and whole-run recorded elapsed budgets.
12. Recorded terminal-event user-supplied cost budgets.

Result contains completion_fraction, required_completed, required_steps, completed steps, recorded_attempts, failure_events, recovered_steps, handoffs, total recorded terminal cost, elapsed time, invalid_events, blockers, warnings and findings with event/step identifiers. invalid_events counts rejected transitions, not all individual findings; one transition may generate multiple findings.

| Exit code | Result |
|---|---|
| 0 | LOG_CONSISTENT: no reported issues |
| 1 | INCOMPLETE_OR_INVALID: blockers |
| 2 | Malformed input or command arguments |
| 3 | REVIEW_WARNINGS: warnings only |

Use `python taskcheck.py -` to read JSON from stdin. No network access, proprietary SDK or agent accounts are required.

## Scope and limitations

TaskCheck evaluates only supplied log and plan claims. It does not prove that an AI agent generated the log, that evidence references resolve, that a task result is correct, or that no unrecorded action occurred. It does not enforce permissions or perform live monitoring. Pair with verified log capture, evidence validation and human approval where appropriate.

Costs count all provided terminal-event claims, including duplicate or rejected transitions; unfinished or unlogged work is not counted and completeness of actual spend cannot be guaranteed. Whole-run duration is a span of logged timestamps, not an external measurement. Time limit is per attempt, with a separate whole-run budget.

Do not use a zero exit code to grant authority or bypass review. No confidential records are included; both demonstration fixtures are synthetic.

## License

MIT. Independent project by Saleh Aldwais.
