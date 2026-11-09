"""patch_nanogpt.py against a cut-down train.py with the same anchor lines as nanoGPT's."""

import importlib.util
from pathlib import Path

import pytest

_path = Path(__file__).resolve().parents[1] / "scripts" / "patch_nanogpt.py"
_spec = importlib.util.spec_from_file_location("patch_nanogpt", _path)
patch_nanogpt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(patch_nanogpt)

MINI_TRAIN = """\
ddp = False
exec(open('configurator.py').read()) # overrides from command line or config file
X = 0
while True:
    X += 1
    optimizer.zero_grad(set_to_none=True)
    iter_num += 1
    if iter_num > max_iters:
        break

if ddp:
    destroy_process_group()
"""


def test_patch_inserts_in_order_and_compiles():
    out = patch_nanogpt.patch(MINI_TRAIN)
    compile(out, "train.py", "exec")
    lines = out.splitlines()
    i_setting = next(i for i, x in enumerate(lines) if x.startswith("flatline_steps = ''"))
    i_exec = next(i for i, x in enumerate(lines) if x.startswith("exec("))
    i_marker = next(i for i, x in enumerate(lines) if x.startswith("marker = None"))
    i_loop = lines.index("while True:")
    i_zero = lines.index("    optimizer.zero_grad(set_to_none=True)")
    i_close = lines.index("    marker.close() # flatline")
    assert i_setting < i_exec < i_marker < i_loop < i_zero < i_close
    assert lines[i_zero + 2] == "        marker.mark(iter_num) # flatline"


def test_patch_is_idempotent():
    once = patch_nanogpt.patch(MINI_TRAIN)
    assert patch_nanogpt.patch(once) == once


def test_patch_refuses_unknown_train_py():
    with pytest.raises(ValueError):
        patch_nanogpt.patch("print('not nanoGPT')\n")
