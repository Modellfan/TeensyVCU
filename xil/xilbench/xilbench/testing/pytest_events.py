"""pytest plugin: writes collection and result events as JSON lines.

Activated by the web test runner with ``-p xilbench.testing.pytest_events``;
the target file comes from the environment variable ``XIL_EVENTS_FILE``.
Statuses: passed, failed, error, skipped, xfailed, xpassed.
"""

from __future__ import annotations

import inspect
import json
import os
import time

_fh = None


def _emit(obj: dict) -> None:
    if _fh is None:
        return
    _fh.write(json.dumps(obj) + "\n")
    _fh.flush()


def pytest_configure(config):
    global _fh
    path = os.environ.get("XIL_EVENTS_FILE")
    if path:
        _fh = open(path, "a", encoding="utf-8")


def pytest_unconfigure(config):
    global _fh
    if _fh is not None:
        _fh.close()
        _fh = None


def _doc(item) -> str:
    fn = getattr(item, "function", None)
    doc = inspect.getdoc(fn) if fn else ""
    return (doc or "").strip()


def pytest_collection_finish(session):
    items = []
    for it in session.items:
        xf = it.get_closest_marker("xfail")
        fn = getattr(it, "function", None)
        params = list(inspect.signature(fn).parameters) if fn else []
        items.append({
            "nodeid": it.nodeid,
            "name": it.name,
            "func": fn.__name__ if fn else it.name,
            "file": it.nodeid.split("::")[0],
            "doc": _doc(it),
            "xfail_reason": (xf.kwargs.get("reason", "") if xf else ""),
            "parametrized": "[" in it.nodeid,
            "fixtures": params,
        })
    _emit({"ev": "collected", "items": items, "t": time.time()})


def pytest_runtest_logstart(nodeid, location):
    _emit({"ev": "start", "nodeid": nodeid, "t": time.time()})


def _message(report) -> tuple[str, str]:
    lr = report.longrepr
    if lr is None:
        return "", ""
    if isinstance(lr, tuple):  # skip: (file, line, reason)
        return str(lr[-1]), str(lr[-1])
    text = str(lr)
    short = getattr(getattr(lr, "reprcrash", None), "message", None) or text.strip().splitlines()[-1:]
    if isinstance(short, list):
        short = short[0] if short else ""
    return str(short)[:500], text[-6000:]


def pytest_runtest_logreport(report):
    status = None
    if report.when == "setup":
        if report.failed:
            status = "error"
        elif report.skipped:
            status = "xfailed" if hasattr(report, "wasxfail") else "skipped"
    elif report.when == "call":
        if hasattr(report, "wasxfail"):
            status = "xfailed" if report.skipped else "xpassed"
        elif report.failed:
            text = str(report.longrepr or "")
            status = "xpassed" if text.startswith("[XPASS(strict)]") else "failed"
        elif report.passed:
            status = "passed"
        else:
            status = "skipped"
    elif report.when == "teardown" and report.failed:
        status = "error"
    if status is None:
        return
    short, long = _message(report)
    if status in ("xfailed", "xpassed") and hasattr(report, "wasxfail"):
        short = short or report.wasxfail
    _emit({"ev": "result", "nodeid": report.nodeid, "status": status, "phase": report.when,
           "duration": round(report.duration, 3), "message": short, "longrepr": long, "t": time.time()})


def pytest_sessionfinish(session, exitstatus):
    _emit({"ev": "finish", "exitstatus": int(exitstatus), "t": time.time()})
