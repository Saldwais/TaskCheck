"""TaskCheck: offline evaluation of long-horizon agent workflow logs."""
import argparse
import json
import sys


class InputError(ValueError):
    """Ambiguous or malformed workflow or event log."""


def obj(value, at):
    if type(value) is not dict:
        raise InputError(at + " must be an object")
    return value


def arr(value, at):
    if type(value) is not list:
        raise InputError(at + " must be an array")
    return value


def strval(value, at):
    if type(value) is not str or not value.strip() or value != value.strip():
        raise InputError(at + " must be a non-empty string without surrounding whitespace")
    return value


def nonnegative(value, at):
    if type(value) is not int or value < 0 or value > 10**18:
        raise InputError(at + " must be an integer from 0 to 10^18")
    return value


def flag(value, at):
    if type(value) is not bool:
        raise InputError(at + " must be boolean")
    return value


def plan_check(raw):
    plan = obj(raw, "plan")
    run = strval(plan.get("run_id"), "plan.run_id")
    steps = {}
    for i, raw_s in enumerate(arr(plan.get("steps"), "plan.steps")):
        at = f"steps[{i}]"
        s = obj(raw_s, at)
        sid = strval(s.get("id"), at + ".id")
        if sid in steps:
            raise InputError("Duplicate step " + sid)
        deps = [strval(d, at + ".depends_on") for d in arr(s.get("depends_on"), at + ".depends_on")]
        if len(deps) != len(set(deps)):
            raise InputError("Duplicate dependency in " + sid)
        steps[sid] = {
            "agent": strval(s.get("agent"), at + ".agent"),
            "depends": deps,
            "required": flag(s.get("required"), at + ".required"),
            "evidence": flag(s.get("evidence_required"), at + ".evidence_required"),
            "max_attempts": nonnegative(s.get("max_attempts"), at + ".max_attempts"),
            "max_duration_ms": nonnegative(s.get("max_duration_ms"), at + ".max_duration_ms")
        }
        if not steps[sid]["max_attempts"] or not steps[sid]["max_duration_ms"]:
            raise InputError(at + " attempt/duration limit must exceed zero")
    if not steps or not any(s["required"] for s in steps.values()):
        raise InputError("Plan needs at least one required step")
    for sid, s in steps.items():
        for dep in s["depends"]:
            if dep not in steps:
                raise InputError(f"Unknown dependency {dep} for {sid}")
    # Kahn's algorithm avoids recursion depth limits on long paths.
    waiting = {sid: len(s["depends"]) for sid, s in steps.items()}
    followers = {sid: [] for sid in steps}
    for sid, s in steps.items():
        for dep in s["depends"]:
            followers[dep].append(sid)
    work = [sid for sid in steps if waiting[sid] == 0]
    visited = 0
    while work:
        sid = work.pop()
        visited += 1
        for follow in followers[sid]:
            waiting[follow] -= 1
            if waiting[follow] == 0:
                work.append(follow)
    if visited != len(steps):
        raise InputError("Dependency graph has a cycle")
    return run, steps, nonnegative(plan.get("max_cost_microusd"), "plan.max_cost_microusd"), nonnegative(plan.get("max_elapsed_ms"), "plan.max_elapsed_ms")


def evaluate(raw):
    """Evaluate a declared DAG and a same-run ordered event log; not a runtime monitor."""
    bundle = obj(raw, "bundle")
    run_id, steps, max_cost, max_elapsed = plan_check(bundle.get("plan"))
    events = arr(bundle.get("events"), "events")
    findings = []
    attempts = {}
    open_by_step = {}
    starts = {s: 0 for s in steps}
    successes = {}
    failed = {s: 0 for s in steps}
    handoffs = set()
    seen_ids = set()
    first = last = None
    cost = 0
    invalid_events = 0

    def add(code, event, step, detail, level="blocker"):
        findings.append(dict(code=code, event=event, step=step, detail=detail, level=level))

    for n, raw_event in enumerate(events):
        at = f"events[{n}]"
        e = obj(raw_event, at)
        eid = strval(e.get("id"), at + ".id")
        if eid in seen_ids:
            raise InputError("Duplicate event id " + eid)
        seen_ids.add(eid)
        if strval(e.get("run_id"), at + ".run_id") != run_id:
            raise InputError("Mixed run id at " + eid)
        timestamp = nonnegative(e.get("time_ms"), at + ".time_ms")
        if last is not None and timestamp < last:
            raise InputError("Events must be in nondecreasing timestamp order")
        if first is None:
            first = timestamp
        last = timestamp
        kind = strval(e.get("type"), at + ".type")
        if kind not in ("start", "success", "failure", "handoff"):
            raise InputError("Unknown event type " + kind)
        sid = strval(e.get("step"), at + ".step")
        actor = strval(e.get("agent"), at + ".agent")
        if kind in ("success", "failure"):
            # All terminal events contribute cost, even malformed state transitions.
            cost += nonnegative(e.get("cost_microusd"), at + ".cost_microusd")
        if sid not in steps:
            add("UNKNOWN_STEP", eid, sid, "Event references undeclared step")
            invalid_events += 1
            continue
        s = steps[sid]
        if kind == "handoff":
            target = strval(e.get("target_step"), at + ".target_step")
            receiver = strval(e.get("target_agent"), at + ".target_agent")
            strval(e.get("reference"), at + ".reference")
            if (sid not in successes or successes[sid]["agent"] != actor
                    or target not in steps or sid not in steps[target]["depends"]
                    or steps[target]["agent"] != receiver or actor == receiver
                    or target in open_by_step or target in successes):
                add("INVALID_HANDOFF", eid, sid, "Requires completed predecessor, matching receiver, cross-agent edge and not-yet-started target")
                invalid_events += 1
            else:
                key = (sid, target, receiver)
                if key in handoffs:
                    add("DUPLICATE_HANDOFF", eid, sid, "Repeated recorded handoff", "warning")
                handoffs.add(key)
            continue

        aid = strval(e.get("attempt"), at + ".attempt")
        if kind == "start":
            if aid in attempts:
                add("ATTEMPT_REUSED", eid, sid, "Attempt ID already declared")
                invalid_events += 1
                continue
            starts[sid] += 1
            problems = []
            if actor != s["agent"]:
                problems.append(("WRONG_AGENT", "Step is assigned to " + s["agent"]))
            if sid in open_by_step:
                problems.append(("OVERLAPPING_ATTEMPT", "Prior step attempt still open"))
            if sid in successes:
                problems.append(("REPEATED_SUCCESSFUL_STEP", "Step already completed"))
            if starts[sid] > s["max_attempts"]:
                problems.append(("ATTEMPT_LIMIT", "Step attempt limit exceeded"))
            for dep in s["depends"]:
                if dep not in successes:
                    problems.append(("DEPENDENCY_NOT_MET", "Missing successful predecessor " + dep))
                elif steps[dep]["agent"] != actor and (dep, sid, actor) not in handoffs:
                    problems.append(("HANDOFF_MISSING", "No prior handoff from " + dep + " to " + actor))
            for code, detail in problems:
                add(code, eid, sid, detail)
            valid = not problems
            if not valid:
                invalid_events += 1
            attempts[aid] = dict(step=sid, agent=actor, start=timestamp, closed=False, valid=valid)
            if sid not in open_by_step and sid not in successes:
                open_by_step[sid] = aid
            continue

        # Terminal event: only one can close its exact matching attempt.
        a = attempts.get(aid)
        if a is None:
            add("ORPHAN_TERMINAL", eid, sid, "No matching start")
            invalid_events += 1
            continue
        if a["closed"]:
            add("DUPLICATE_TERMINAL", eid, sid, "Attempt already closed")
            invalid_events += 1
            continue
        if a["step"] != sid or a["agent"] != actor:
            add("ATTEMPT_MISMATCH", eid, sid, "Terminal step or actor differs from start")
            invalid_events += 1
            continue
        a["closed"] = True
        if open_by_step.get(sid) == aid:
            del open_by_step[sid]
        duration = timestamp - a["start"]
        within_duration = duration <= s["max_duration_ms"]
        if not within_duration:
            add("STEP_TIME_LIMIT", eid, sid, "Attempt elapsed time exceeds step budget")
        if kind == "failure":
            strval(e.get("reason"), at + ".reason")
            failed[sid] += 1
            # A properly recorded retryable failure is not itself a blocker;
            # unresolved failures and limits are evaluated after the log.
            if not a["valid"]:
                add("INVALID_FAILURE", eid, sid, "Failure originated from invalid start")
        else:
            refs = arr(e.get("evidence_refs"), at + ".evidence_refs")
            refs = [strval(r, at + ".evidence_refs") for r in refs]
            if len(refs) != len(set(refs)):
                raise InputError("Duplicate evidence reference within " + eid)
            evidenced = bool(refs) or not s["evidence"]
            if not evidenced:
                add("EVIDENCE_MISSING", eid, sid, "Success requires evidence references")
            if a["valid"] and within_duration and evidenced and sid not in successes:
                successes[sid] = dict(agent=actor, event=eid, completed_ms=timestamp, attempts=starts[sid])
            else:
                add("UNVERIFIED_SUCCESS", eid, sid, "Completion could not satisfy the declared step contract")
                invalid_events += 1

    for aid, a in attempts.items():
        if not a["closed"]:
            add("OPEN_ATTEMPT", None, a["step"], "No terminal event for " + aid)
    for sid, s in steps.items():
        if sid not in successes:
            add("STEP_INCOMPLETE", None, sid, "No valid logged successful completion", "blocker" if s["required"] else "warning")
    if cost > max_cost:
        add("COST_LIMIT", None, None, f"Logged terminal cost {cost} exceeds {max_cost} microusd")
    elapsed = (last - first) if first is not None else 0
    if elapsed > max_elapsed:
        add("RUN_TIME_LIMIT", None, None, f"Recorded span {elapsed} exceeds {max_elapsed} ms")
    required = sum(s["required"] for s in steps.values())
    done = sum(s["required"] for sid, s in steps.items() if sid in successes)
    blockers = sum(f["level"] == "blocker" for f in findings)
    warnings = len(findings) - blockers
    return dict(
        run_id=run_id,
        status="INCOMPLETE_OR_INVALID" if blockers else "REVIEW_WARNINGS" if warnings else "LOG_CONSISTENT",
        required_steps=required, required_completed=done, completion_fraction=done / required,
        recorded_attempts=len(attempts), failure_events=sum(failed.values()),
        recovered_steps=sorted(sid for sid in successes if failed[sid]),
        handoffs=len(handoffs), logged_terminal_cost_microusd=cost,
        recorded_elapsed_ms=elapsed, invalid_events=invalid_events, blockers=blockers, warnings=warnings,
        completed=successes, findings=findings,
        limitation="Evaluates supplied log claims against supplied plan. Does not authenticate records, verify task correctness or monitor live agents. Costs exclude unrecorded and unfinished work."
    )


def _no_duplicate_keys(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise InputError("Duplicate JSON key: " + k)
        result[k] = v
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", help="JSON bundle file (plan and events), or - for stdin")
    args = p.parse_args(argv)
    try:
        if args.bundle == "-":
            bundle = json.load(sys.stdin, object_pairs_hook=_no_duplicate_keys)
        else:
            with open(args.bundle, encoding="utf-8") as f:
                bundle = json.load(f, object_pairs_hook=_no_duplicate_keys)
        r = evaluate(bundle)
    except (InputError, OSError, json.JSONDecodeError, UnicodeError) as exc:
        print("Input error: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2, allow_nan=False))
    return 1 if r["blockers"] else 3 if r["warnings"] else 0


if __name__ == "__main__":
    sys.exit(main())
