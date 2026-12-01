"""Supervise CLI / web Analyze outside the process doing the arithmetic."""

import functools
import multiprocessing as mp
import os
import signal
import threading
import time
from contextlib import ExitStack, contextmanager

from .analysis import AnalysisEvent
from .combination_search import merge_combination_families
from .models import AnalysisResult, Match


def _work(writer, args, query, compute):
    # A window search may spawn ripgrep. Stop the whole search, not just Python.
    if os.name == "posix":
        os.setpgid(0, 0)
    signal.signal(signal.SIGINT, signal.SIG_IGN)

    def emit(event):
        if event.stage == "candidates" and event.kind == "stage_end":
            # The renderer needs counts, not the catalog records used internally.
            event = AnalysisEvent(event.kind, event.stage, None, event.details)
        writer.send(event)

    try:
        writer.send(compute(args, query, emit))
    except Exception as exc:  # noqa: BLE001 - propagate worker exceptions to the CLI
        writer.send(exc)
    finally:
        writer.close()


# Stage-end events contain the engine's final selection. While a stage is
# running retain up to the requested number of hits, including newly found ones.
_FIELDS = {
    "exact": "exact_matches", "transform": "transform_matches", "transform_refine": "transform_matches",
    "affine": "affine_matches", "combination": "combinations", "triple": "triple_combinations",
    "pointwise": "pointwise_combinations", "convolution": "convolution_combinations",
    "modclass": "modclass_combinations", "ranking": "ranked_explanations",
    **{s: s for s in ("quasipolynomial", "formulas", "similarity", "bfile_windows", "bfile_extensions", "next_term")},
}


@contextmanager
def stop_requests():
    # Keep the handler installed through printing: a late Cancel must not
    # truncate a completed JSON document while it is being delivered.
    cancelled = False

    def cancel(_signum, _frame):
        nonlocal cancelled
        cancelled = True

    with ExitStack() as cleanup:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous = signal.signal(sig, cancel)
                cleanup.callback(signal.signal, sig, previous)
        yield lambda: cancelled


def supervise_analysis(args, query, compute, on_event, cancelled):
    # On Linux the hour includes time the machine spent asleep.
    clock = functools.partial(time.clock_gettime, time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic
    started = clock()
    cap = args.total_max_time
    deadline = None if cap is None else started + max(0.0, cap)
    partial = AnalysisResult(query.terms, [], [], [], [], diagnostics={})
    stage = "startup"
    limits = {
        "exact": args.limit, "transform": args.tlimit, "combination": args.combos, "expanded_pair": args.combos,
        "triple": args.triples, "pointwise": args.pointwise_limit,
        "convolution": args.convolution_limit, "modclass": args.modclass,
    }
    expanded = []

    def key(match):
        return (match.id, match.match_type) if isinstance(match, Match) else match.expression

    def record(event):
        nonlocal stage, expanded
        if event.kind == "stage_start":
            stage = event.stage
        field = _FIELDS.get(event.stage)
        if event.kind == "stage_end":
            if event.stage == "candidates":
                partial.diagnostics["candidate_bucket"] = event.details["diagnostics"]
            elif event.stage == "expanded_pair":
                expanded = event.value
            elif field:
                setattr(partial, field, event.value)
                if skipped := event.details.get("factorization_skipped_chains"):
                    partial.diagnostics["scheduling"] = {"factorization_skipped_chains": skipped}
        elif event.kind == "preview" and field:
            setattr(partial, field, event.value)
        elif event.kind == "match" and event.stage in limits:
            rows = expanded if event.stage == "expanded_pair" else (getattr(partial, field) or [])
            hit = event.value
            hit_key = key(hit)
            rows = [r for r in rows if key(r) != hit_key]
            rows.append(hit)
            rows.sort(key=lambda m: m.score or 0.0, reverse=True)
            rows = rows[:limits[event.stage]]
            if event.stage == "expanded_pair":
                expanded = rows
            else:
                setattr(partial, field, rows)
        on_event(event)

    reader, writer = mp.Pipe(duplex=False)
    worker = mp.Process(target=_work, args=(writer, args, query, compute))

    def reap():
        if worker.exitcode is None:
            if os.name == "posix":
                try:
                    os.killpg(worker.pid, signal.SIGKILL)
                except ProcessLookupError:
                    # Cancel before the child established its group.
                    worker.kill()
            else:
                worker.kill()
        worker.join()

    with reader, writer:
        worker.start()
        writer.close()
        try:
            while not cancelled():
                remaining = None if deadline is None else deadline - clock()
                if remaining is not None and remaining <= 0:
                    break
                if not reader.poll(0.1 if remaining is None else min(0.1, remaining)):
                    continue
                try:
                    message = reader.recv()
                except EOFError:
                    raise RuntimeError("Analyze worker exited without returning a result") from None
                if isinstance(message, AnalysisEvent):
                    record(message)
                elif isinstance(message, AnalysisResult):
                    return message
                else:
                    raise message
        finally:
            reap()

        # A match may already be in the pipe when Cancel arrives. Drain only
        # after reaping: an interrupted final write may end mid-frame.
        while reader.poll():
            try:
                message = reader.recv()
            except (EOFError, OSError):
                break
            if isinstance(message, AnalysisEvent):
                record(message)
            elif isinstance(message, AnalysisResult):
                return message

    if expanded:
        partial.combinations = [m for _, m in merge_combination_families(
            {"linear_pair": partial.combinations + expanded}, limit=args.combos,
        )]
    partial.diagnostics.update(stop_reason="cancelled" if cancelled() else "time_limit", stopped_stage=stage)
    if not cancelled():
        partial.diagnostics["time_budget_exhausted"] = True
    if args.timings:
        partial.diagnostics["timings_ms"] = {"total_ms": (clock() - started) * 1000}
    return partial
