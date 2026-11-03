"""Run model-written controller code safely-ish and score it.

Model-written code is (1) statically checked -- only a small allow-list of imports, no
file/network/process access, no dunder tricks -- then (2) run in a separate isolated Python
process with CPU-time and memory limits. This is defence in depth for a hackathon tool,
not a security boundary for hostile code; run it in a container for anything serious.

Controller contract (what the model must write)::

    DESIGN = {"battery_kwh": ..., "battery_kw": ..., "cap_kwh": ..., "cap_kw": ...}

    class Controller:
        def __init__(self): ...
        def step(self, obs: dict) -> dict:   # {"burner_w", "battery_w", "cap_w"}
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ALLOWED_IMPORTS = {"math", "numpy", "collections", "statistics", "dataclasses", "itertools", "bisect", "heapq"}
BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars",
                "input", "breakpoint", "help", "exit", "quit", "memoryview", "setattr", "delattr"}
ALLOWED_DUNDERS = {"__init__", "__name__", "__slots__", "__repr__", "__post_init__"}
REPO_ROOT = Path(__file__).resolve().parent.parent
RUNNER = Path(__file__).resolve().parent / "sandbox_runner.py"


class CodeRejected(Exception):
    pass


def check_code(code: str) -> None:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise CodeRejected(f"SyntaxError: {exc.msg} (line {exc.lineno})") from None
    has_ctrl = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    raise CodeRejected(f"import of {a.name!r} not allowed; allowed: {sorted(ALLOWED_IMPORTS)}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                raise CodeRejected(f"import from {node.module!r} not allowed; allowed: {sorted(ALLOWED_IMPORTS)}")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            raise CodeRejected(f"use of {node.id!r} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr not in ALLOWED_DUNDERS:
            raise CodeRejected(f"attribute {node.attr!r} is not allowed")
        elif isinstance(node, ast.ClassDef) and node.name == "Controller":
            has_ctrl = True
    if not has_ctrl:
        raise CodeRejected("code must define `class Controller` with a `step(self, obs)` method")


def run_controller(code: str, scenario: str, spec: dict, *, timeout_s: float = 180.0,
                   keep_arrays: bool = True) -> dict:
    """Check, execute and verify a controller. Always returns a report dict."""
    try:
        check_code(code)
    except CodeRejected as exc:
        return {"passed": False, "rejected": True, "problems": [f"code rejected: {exc}"]}
    with tempfile.TemporaryDirectory(prefix="flatline_") as tmp:
        tmp = Path(tmp)
        (tmp / "controller.py").write_text(code)
        (tmp / "spec.json").write_text(json.dumps(spec))
        cmd = [sys.executable, "-I", str(RUNNER), str(tmp), scenario, str(REPO_ROOT)]
        env = {"PATH": os.environ.get("PATH", ""), "OMP_NUM_THREADS": "1"}
        try:
            proc = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return {"passed": False, "problems": [f"simulation timed out after {timeout_s:.0f}s "
                                                  "(controller too slow; keep step() O(1))"]}
        out = tmp / "report.json"
        if proc.returncode != 0 or not out.exists():
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-12:]
            return {"passed": False, "problems": ["controller crashed:\n" + "\n".join(tail)]}
        rep = json.loads(out.read_text())
        if keep_arrays and (tmp / "arrays.npz").exists():
            with np.load(tmp / "arrays.npz") as z:
                rep["_arrays"] = {k: z[k] for k in z.files}
        return rep
