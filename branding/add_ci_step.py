#!/usr/bin/env python3
"""Apply the fork's changes to a RustDesk build workflow.

Upstream's flutter-build.yml carries a replacement Flutter engine, a
flutter_rust_bridge codegen job and a Flutter source patch. Forking it and
editing it inherits all of that, and keeps inheriting it when upstream moves.
Writing a parallel workflow does not.

Three changes, each tracked on its own so a workflow that already has some of
them still gets the rest:

  1. the branding step, in the two jobs whose artifacts we ship
  2. an unzip install on Windows runners
  3. removal of the Intel macOS target

    python3 branding/add_ci_step.py --check    # says what it would do, writes nothing
    python3 branding/add_ci_step.py            # does it

All-or-nothing, like apply_branding.py: if a job, its checkout step or the
matrix entry cannot be found, NOTHING is written and the reason is named.
Running it twice is a no-op.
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

# Homebrew now classes Intel macOS as a Tier 3 configuration and ships no
# bottles for it, so `brew install llvm` in upstream's "Install build runtime"
# step compiles LLVM from source on every run. Measured on run #2 of this fork:
# 5h 18m in that one step, then exit 1. Keeping the target does not get an
# Intel build, it gets a job that cannot finish. Every Mac sold since late 2020
# is Apple Silicon, and an arm64 binary is what the remaining operators need.
# To put it back, delete DROP_TARGET below and restore the matrix entry by hand.
DROP_JOB = "build-for-macOS"
DROP_TARGET = "x86_64-apple-darwin"
KEEP_TARGET = "aarch64-apple-darwin"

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


def job_body(lines, job):
    """(start, end) of a job's lines, or None."""
    header = f"  {job}:\n"
    if header not in lines:
        return None
    start = lines.index(header)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("  ") and not lines[i].startswith("   ")
                and lines[i].rstrip().endswith(":")), len(lines))
    return start, end


def plan_steps(lines, problems, already):
    """Edits that add the branding and unzip steps."""
    edits = []
    for job in JOBS:
        span = job_body(lines, job)
        if span is None:
            problems.append(f"{job}: job not found")
            continue
        start, end = span
        body = lines[start:end]

        has_unzip = any(UNZIP_NAME in ln for ln in body)
        has_brand = any(STEP_NAME in ln for ln in body)
        if has_unzip:
            already.append(f"{job}: unzip")
        if has_brand:
            already.append(f"{job}: branding")
        if has_unzip and has_brand:
            continue

        # Where a step may be inserted: after the checkout step, or, when the
        # branding step is already there, immediately before it.
        if has_brand:
            at = next(i for i, ln in enumerate(body) if STEP_NAME in ln)
            while not body[at].startswith("      - name:"):  # back up over "- name:"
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
            edits.append((start + at, start + at, BRAND_STEP, f"{job}: branding"))
        if not has_unzip:
            edits.append((start + at, start + at, UNZIP_STEP, f"{job}: unzip"))
    return edits


def plan_drop(lines, problems, already):
    """The edit that removes the Intel macOS matrix entry."""
    span = job_body(lines, DROP_JOB)
    if span is None:
        problems.append(f"{DROP_JOB}: job not found")
        return []
    start, end = span
    body = lines[start:end]

    want = f"target: {DROP_TARGET},"
    hits = [i for i, ln in enumerate(body) if ln.strip() == want]
    if not hits:
        if not any(f"target: {KEEP_TARGET}," == ln.strip() for ln in body):
            problems.append(f"{DROP_JOB}: neither {DROP_TARGET} nor {KEEP_TARGET} in the matrix")
            return []
        already.append(f"{DROP_JOB}: Intel target")
        return []
    if len(hits) > 1:
        problems.append(f"{DROP_JOB}: {DROP_TARGET} appears {len(hits)} times, expected once")
        return []
    i = hits[0]

    # The entry is a flow mapping: "- {" ... "}". Walk out to both braces.
    opens = [j for j in range(i, -1, -1) if body[j].strip() == "- {"]
    closes = [j for j in range(i, len(body)) if body[j].strip() == "}"]
    if not opens or not closes:
        problems.append(f"{DROP_JOB}: {DROP_TARGET} is not inside a '- {{' ... '}}' entry")
        return []
    o, c = opens[0], closes[0]

    # Anything between the braces that opens another entry means we have walked
    # across a boundary and would delete the wrong lines.
    if any(body[j].strip() == "- {" for j in range(o + 1, c + 1)):
        problems.append(f"{DROP_JOB}: matrix entry around {DROP_TARGET} is not what was expected")
        return []
    if not any(f"target: {KEEP_TARGET}," == ln.strip() for ln in body[:o] + body[c + 1:]):
        problems.append(f"{DROP_JOB}: removing {DROP_TARGET} would leave no macOS target")
        return []

    return [(start + o, start + c + 1, "", f"{DROP_JOB}: Intel matrix target")]


def plan(lines):
    """([(start, end, text, label)], [already]) or raise. Touches nothing."""
    problems, already = [], []
    edits = plan_steps(lines, problems, already) + plan_drop(lines, problems, already)
    if problems:
        raise Fail("Upstream has moved. NOTHING WAS WRITTEN.\n  " + "\n  ".join(problems))
    return edits, already


def main():
    dry = "--check" in sys.argv
    if not WORKFLOW.exists():
        print(f"\n\033[31mFAILED\033[0m\n{WORKFLOW} not found. Run this from a RustDesk checkout.\n",
              file=sys.stderr)
        return 1
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines(keepends=True)
    try:
        edits, already = plan(lines)
    except Fail as exc:
        print(f"\n\033[31mFAILED\033[0m\n{exc}\n", file=sys.stderr)
        return 1

    # Back to front so earlier offsets hold. Within one spot the queue order is
    # preserved, which is what keeps unzip above branding (see plan_steps).
    for s, e, text, _ in sorted(edits, key=lambda t: t[0], reverse=True):
        lines[s:e] = [text] if text else []
    if edits and not dry:
        WORKFLOW.write_text("".join(lines), encoding="utf-8")

    print()
    for _, e, text, label in edits:
        verb = ("would add" if dry else "added") if text else ("would remove" if dry else "removed")
        print(f"  {verb}: {label}")
    for label in already:
        print(f"  = {label} already there")
    if not edits and not already:
        print("  nothing to do")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
