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
# GitHub's windows-2022 image stopped shipping unzip. subosito/flutter-action
# extracts the Flutter SDK with it and, worse, still reports success when it is
# missing -- so "Install flutter" goes green and `flutter` is simply absent a
# couple of steps later, where upstream's engine-replacement step dies with
# "The term 'flutter' is not recognized". Installing it here costs seconds and
# fixes a failure whose message points nowhere near the cause.
UNZIP_NAME = "Install unzip (Windows runners no longer ship it)"

# Each step is tracked on its own. A workflow that already has one but not the
# other -- which is exactly what a fork looks like after the branding step
# shipped and the unzip fix did not -- must still get the missing one.
UNZIP_STEP = f"""      - name: {UNZIP_NAME}
        if: runner.os == 'Windows'
        shell: bash
        run: choco install unzip -y --no-progress

"""

BRAND_STEP = f"""      - name: {STEP_NAME}
        shell: bash
        run: |
          PY=python3; command -v "$PY" >/dev/null 2>&1 || PY=python
          "$PY" branding/apply_branding.py --brand {BRAND_FILE} --check
          "$PY" branding/apply_branding.py --brand {BRAND_FILE}

"""


class Fail(Exception):
    pass


def plan(lines):
    """[(insert_at, text, label)] or raise. Does not touch anything."""
    inserts, problems, already = [], [], []
    for job in JOBS:
        header = f"  {job}:\n"
        if header not in lines:
            problems.append(f"{job}: job not found")
            continue
        start = lines.index(header)
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].startswith("  ") and not lines[i].startswith("   ")
                    and lines[i].rstrip().endswith(":")), len(lines))
        body = lines[start:end]

        has_unzip = any(UNZIP_NAME in ln for ln in body)
        has_brand = any(STEP_NAME in ln for ln in body)
        if has_unzip and has_brand:
            already.append(job)
            continue

        # Where a step may be inserted: after the checkout step, or, when the
        # branding step is already there, immediately before it.
        if has_brand:
            at = next(i for i, ln in enumerate(body) if STEP_NAME in ln)
            # back up over the "- name:" line itself
            while not body[at].startswith("      - name:"):
                at -= 1
        else:
            co = next((i for i, ln in enumerate(body)
                       if ln.strip() == "- name: Checkout source code"), None)
            if co is None:
                problems.append(f"{job}: no 'Checkout source code' step")
                continue
            at = next((i for i in range(co + 1, len(body))
                       if body[i].startswith("      - name:")), None)
            if at is None:
                problems.append(f"{job}: could not find the end of the checkout step")
                continue

        # Order matters: both go in at the same offset, and each insert pushes
        # the previous one down. Branding is queued first so that unzip, going
        # in after it, ends up ABOVE it -- and so above "Install flutter",
        # which is the only placement that works.
        if not has_brand:
            inserts.append((start + at, BRAND_STEP, f"{job}: branding"))
        if not has_unzip:
            inserts.append((start + at, UNZIP_STEP, f"{job}: unzip"))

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

    # back to front so earlier offsets hold; within one spot, branding first so
    # that unzip ends up above it
    for at, text, _ in sorted(inserts, key=lambda t: t[0], reverse=True):
        lines.insert(at, text)
    if inserts and not dry:
        WORKFLOW.write_text("".join(lines), encoding="utf-8")

    verb = "would add" if dry else "added"
    print()
    for _, _, label in inserts:
        print(f"  {verb}: {label}")
    for job in already:
        print(f"  = {job} already has both steps")
    if not inserts and not already:
        print("  nothing to do")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
