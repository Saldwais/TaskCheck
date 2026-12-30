"""TaskCheck: offline evaluation of long-horizon agent workflow logs."""
import argparse
import json
import sys
import hashlib
import os
import re
import stat
from pathlib import Path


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


class EvidenceVerifier:
    """Verify explicitly addressed local blobs. No URLs, arbitrary paths or execution."""
    def __init__(self, root):
        self.root = Path(root)
        if not self.root.is_dir():
            raise InputError("Evidence directory does not exist")
        self.checked = 0
        self.valid = 0

    def check(self, reference):
        self.checked += 1
        match = re.fullmatch(r"sha256:([0-9a-f]{64})", reference)
        if not match:
            return "Reference must be sha256:<64 lowercase hex digits>"
        digest = match.group(1)
        path = self.root / digest
        # Reject symlinks, directories and special files; limit each blob to 64 MiB.
        try:
            before = path.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_size > 64 * 1024**2:
                return "Evidence is not a regular file of at most 64 MiB"
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            fd = os.open(path, flags)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino):
                    return "Evidence changed during open"
                h = hashlib.sha256()
                count = 0
                while True:
                    block = stream.read(65536)
                    if not block:
                        break
                    count += len(block)
                    if count > 64 * 1024**2:
                        return "Evidence exceeds 64 MiB"
                    h.update(block)
                after = os.fstat(stream.fileno())
                if count != info.st_size or after.st_size != info.st_size or after.st_mtime_ns != info.st_mtime_ns:
                    return "Evidence changed during read"
        except OSError:
            return "Evidence blob inaccessible or missing"
        if h.hexdigest() != digest:
            return "Evidence SHA-256 mismatch"
        self.valid += 1
        return None


def evaluate(raw, evidence_dir=None, *, include_progress=False):
    """Evaluate a declared DAG and a same-run ordered event log; not a runtime monitor."""
    bundle = obj(raw, "bundle")
    run_id, steps, max_cost, max_elapsed = plan_check(bundle.get("plan"))
    events = arr(bundle.get("events"), "events")
    verifier = EvidenceVerifier(evidence_dir) if evidence_dir is not None else None
    accepted_refs = {}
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
            reference = strval(e.get("reference"), at + ".reference")
            if (sid not in successes or successes[sid]["agent"] != actor
                    or target not in steps or sid not in steps[target]["depends"]
                    or steps[target]["agent"] != receiver or actor == receiver
                    or target in open_by_step or target in successes):
                add("INVALID_HANDOFF", eid, sid, "Requires completed predecessor, matching receiver, cross-agent edge and not-yet-started target")
                invalid_events += 1
            elif verifier is not None and (reference not in accepted_refs.get(sid, ()) or verifier.check(reference) is not None):
                add("HANDOFF_EVIDENCE_INVALID", eid, sid, "Handoff must reference a verified artifact from the predecessor success")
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
            if verifier is not None:
                for ref in refs:
                    reason = verifier.check(ref)
                    if reason:
                        add("EVIDENCE_INVALID", eid, sid, reason)
                        evidenced = False
            if a["valid"] and within_duration and evidenced and sid not in successes:
                successes[sid] = dict(agent=actor, event=eid, completed_ms=timestamp, attempts=starts[sid])
                accepted_refs[sid] = refs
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
    result = dict(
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
    if include_progress:
        result["progress"] = progress_report(
            steps, successes, starts, open_by_step, attempts, handoffs,
            cost, max_cost, elapsed, max_elapsed, events, invalid_events)
    if verifier is not None:
        result["evidence_verification"] = {
            "mode": "local_sha256_content_addressed",
            "checks": verifier.checked, "valid": verifier.valid,
            "limitation": "Verifies local byte integrity and handoff binding, not authenticity, semantics, completeness or concurrent adversarial filesystem changes."
        }
    return result


def progress_report(steps, successes, starts, open_by_step, attempts, handoffs,
                    cost, max_cost, elapsed, max_elapsed, events, invalid_events):
    followers = {sid: [] for sid in steps}
    for sid, s in steps.items():
        for dep in s["depends"]:
            followers[dep].append(sid)
    entries = []
    for sid, s in steps.items():
        missing = [d for d in s["depends"] if d not in successes]
        missing_handoffs = [
            {"from_step": d, "from_agent": steps[d]["agent"], "to_agent": s["agent"]}
            for d in s["depends"]
            if d in successes and steps[d]["agent"] != s["agent"]
            and (d, sid, s["agent"]) not in handoffs
        ]
        remaining = max(0, s["max_attempts"] - starts[sid])
        if sid in successes:
            state = "completed"
        elif sid in open_by_step:
            state = "open_attempt"
        elif remaining == 0:
            state = "attempts_exhausted"
        elif missing:
            state = "waiting_for_dependencies"
        elif missing_handoffs:
            state = "waiting_for_handoff"
        else:
            state = "ready"
        descendants = set()
        stack = list(followers[sid])
        while stack:
            child = stack.pop()
            if child not in descendants:
                descendants.add(child)
                stack.extend(followers[child])
        item = dict(step=sid, agent=s["agent"], required=s["required"], state=state,
                    attempts_remaining=remaining)
        if sid not in successes:
            item.update(
                missing_dependencies=missing,
                missing_handoffs=missing_handoffs,
                unfinished_descendants=sum(d not in successes for d in descendants))
        if sid in open_by_step:
            aid = open_by_step[sid]
            item["open_attempt"] = dict(attempt=aid, agent=attempts[aid]["agent"],
                                        start_ms=attempts[aid]["start"])
        entries.append(item)
    holds = []
    if cost >= max_cost:
        holds.append("recorded_cost_reached_limit" if cost == max_cost else "recorded_cost_exceeds_limit")
    if elapsed >= max_elapsed and events:
        holds.append("recorded_time_reached_limit" if elapsed == max_elapsed else "recorded_time_exceeds_limit")
    return dict(
        steps=entries,
        ready_steps=[e["step"] for e in sorted(
            (e for e in entries if e["state"] == "ready"),
            key=lambda e: (not e["required"], -e["unfinished_descendants"], e["step"]))],
        budget_holds=holds,
        invalid_events=invalid_events,
        remaining_recorded_cost_microusd=max(0, max_cost - cost),
        limitation="Suggestions only; executes nothing. Reconcile open attempts before retrying to avoid duplicate actions. Invalid events require review. Budget and time holds are based on recorded data."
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
    p.add_argument("--evidence-dir", type=Path, help="Require referenced sha256 blobs and bind cross-agent handoffs to accepted predecessor evidence")
    p.add_argument("--progress", action="store_true", help="Show ready, blocked, open, and exhausted steps without executing anything")
    args = p.parse_args(argv)
    try:
        if args.bundle == "-":
            bundle = json.load(sys.stdin, object_pairs_hook=_no_duplicate_keys)
        else:
            with open(args.bundle, encoding="utf-8") as f:
                bundle = json.load(f, object_pairs_hook=_no_duplicate_keys)
        r = evaluate(bundle, args.evidence_dir, include_progress=args.progress)
    except (InputError, OSError, json.JSONDecodeError, UnicodeError) as exc:
        print("Input error: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(r, indent=2, allow_nan=False))
    return 1 if r["blockers"] else 3 if r["warnings"] else 0


if __name__ == "__main__":
    sys.exit(main())
