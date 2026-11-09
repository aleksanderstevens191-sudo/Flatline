"""Add Flatline step markers to nanoGPT's train.py, in place. Safe to run twice.

    python scripts/patch_nanogpt.py ../nanoGPT/train.py
    cd ../nanoGPT && python train.py config/train_shakespeare_char.py --flatline_steps=../Flatline/traces/ng/steps.parquet

Four insertions, each next to a line of train.py that the patch looks for (it stops with an error
if nanoGPT has changed and a line is missing):
  1. a `flatline_steps` setting, before the configurator, so it can be set from the command line
  2. a StepMarker created just before the training loop (anchored once, before step 0)
  3. marker.mark(iter_num) right after the optimizer step and zero_grad
  4. marker.close() after the loop, which writes steps.parquet (one file per rank under DDP)
"""

from __future__ import annotations

import sys
from pathlib import Path

TAG = "# flatline"

INSERTS = [
    # (line to find, text to put before it, or after it)
    ("exec(open('configurator.py').read())", "before",
     f"flatline_steps = '' {TAG}: path for step markers, empty = off\n"),
    ("while True:", "before",
     (f"marker = None {TAG}\n"
     f"if flatline_steps: {TAG}\n"
     f"    from flatline.steps import StepMarker {TAG}\n"
     f"    _path = flatline_steps if not ddp else flatline_steps.replace('.parquet', f'_rank{{ddp_rank}}.parquet') {TAG}\n"
     f"    marker = StepMarker(_path) {TAG}\n")),
    ("    optimizer.zero_grad(set_to_none=True)", "after",
     (f"    if marker: {TAG}\n"
     f"        marker.mark(iter_num) {TAG}\n")),
    ("if ddp:\n    destroy_process_group()", "before",
     (f"if marker: {TAG}\n"
     f"    marker.close() {TAG}\n")),
]


def patch(text: str) -> str:
    if TAG in text:
        return text  # already patched
    for anchor, where, insert in INSERTS:
        if text.count(anchor) != 1:
            raise ValueError(f"expected exactly one {anchor!r} in train.py, found {text.count(anchor)}")
        i = text.index(anchor)
        if where == "before":
            line_start = text.rfind("\n", 0, i) + 1
            text = text[:line_start] + insert + text[line_start:]
        else:
            line_end = text.index("\n", i + len(anchor)) + 1
            text = text[:line_end] + insert + text[line_end:]
    return text


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[0])
    before = path.read_text()
    after = patch(before)
    if after == before:
        print(f"{path} already has Flatline step markers")
    else:
        path.write_text(after)
        print(f"patched {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
