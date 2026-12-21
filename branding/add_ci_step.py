#!/usr/bin/env python3
"""Insert the branding step into a forked RustDesk build workflow.

Upstream's flutter-build.yml carries a replacement Flutter engine, a
flutter_rust_bridge codegen job and a Flutter source patch. Forking it and
adding one step inherits all of that, and keeps inheriting it when upstream
moves. Writing a parallel workflow does not.

    python3 branding/add_ci_step.py --check    # says what it would do, writes nothing
    python3 branding/add_ci_step.py            # does it

All-or-nothing, like apply_branding.py: if a job or its checkout step cannot be
found, NOTHING is written and the job is named. Running it twice is a no-op.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github/workflows/flutter-build.yml"

# The jobs whose artifacts we actually ship. Others (iOS, Android, Linux, web)
# are left alone: branding them is possible but nothing asks for it yet.
JOBS = ["build-for-windows-flutter", "build-for-macOS"]

STEP_NAME = "Apply BubbleConnect branding"
BRAND_FILE = "brand.v1.json"

# python3 is not reliably on PATH on GitHub's Windows runners; python is.
STEP = f"""      - name: {STEP_NAME}
        shell: bash
        run: |
          PY=python3; command -v "$PY" >/dev/null 2>&1 || PY=python
          "$PY" branding/apply_branding.py --brand {BRAND_FILE} --check
          "$PY" branding/apply_branding.py --brand {BRAND_FILE}

"""


class Fail(Exception):
    pass


def plan(lines):
    """[(insert_at, job)] or raise. Does not touch anything."""
    inserts, problems, already = [], [], []
    for job in JOBS:
        header = f"  {job}:\n"
        if header not in lines:
            problems.append(f"{job}: job not found")
            continue
        start = lines.index(header)
        # the job ends where the next top-level job begins
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].startswith("  ") and not lines[i].startswith("   ")
                    and lines[i].rstrip().endswith(":")), len(lines))
        body = lines[start:end]

        if any(STEP_NAME in ln for ln in body):
            already.append(job)
            continue

        co = next((i for i, ln in enumerate(body)
                   if ln.strip() == "- name: Checkout source code"), None)
        if co is None:
            problems.append(f"{job}: no 'Checkout source code' step")
            continue
        # insert after that whole step: the next line at the same indent that starts a step
        nxt = next((i for i in range(co + 1, len(body))
                    if body[i].startswith("      - name:")), None)
        if nxt is None:
            problems.append(f"{job}: could not find the end of the checkout step")
            continue
        inserts.append((start + nxt, job))

    if problems:
        raise Fail(
            "Upstream has moved. NOTHING WAS WRITTEN.\n  " + "\n  ".join(problems)
        )
    return inserts, already


def main():
    dry = "--check" in sys.argv
    if not WORKFLOW.exists():
        print(f"\n\033[31mFAILED\033[0m\n{WORKFLOW} not found. Run this from a RustDesk checkout.\n",
              file=sys.stderr)
        return 1
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines(keepends=True)
    try:
        inserts, already = plan(lines)
    except Fail as exc:
        print(f"\n\033[31mFAILED\033[0m\n{exc}\n", file=sys.stderr)
        return 1

    for at, _ in sorted(inserts, reverse=True):   # back to front, so earlier offsets hold
        lines.insert(at, STEP)
    if inserts and not dry:
        WORKFLOW.write_text("".join(lines), encoding="utf-8")

    verb = "would add" if dry else "added"
    print()
    for _, job in inserts:
        print(f"  {verb} the branding step to {job}")
    for job in already:
        print(f"  = {job} already has it")
    if not inserts and not already:
        print("  nothing to do")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
