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

import json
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

# Upstream's workflow names the executable in five places that apply_branding.py
# never sees, because they live in the workflow rather than in the source it
# patches. Three of them break a branded build, and the first of those breaks it
# SILENTLY:
#
#   generate.py -e ...      the self-extracting installer records a startup path
#                           and never checks it exists, so the step goes green
#                           and produces an installer that extracts, launches
#                           nothing, and leaves no clue why
#   preprocess.py --arp     defaults --app-name to RustDesk, looks for
#                           RustDesk.exe in the dist, exits when it is not
#                           there -- and PowerShell carries on, so the failure
#                           surfaces as msbuild reporting dozens of undefined
#                           '$(var.Product)' instead
#   rustdesk-msi-template   mv of a file that no longer has that name
#
# The last two are only reached when signing secrets are set, but a wrong line
# left in place for later is a trap, so they are fixed too.
def replacements(app, exe):
    """(label, anchor, replacement, how many times the anchor must appear).

    The count is part of the contract. Two of the macOS anchors legitimately
    occur more than once -- the dmg is built in both the unsigned and the
    signed step -- and "replace them all" without saying how many is how you
    miss one when upstream adds a third.
    """
    return [
        ("self-extracting installer's startup exe",
         "python3 ./generate.py -f ../../rustdesk/ -o . -e ../../rustdesk/rustdesk.exe",
         f"python3 ./generate.py -f ../../rustdesk/ -o . -e ../../rustdesk/{exe}.exe", 1),
        ("msi app name",
         "python preprocess.py --arp -d ../../rustdesk\n",
         f"python preprocess.py --arp -d ../../rustdesk --app-name {app}\n", 1),
        ("msi template exe",
         "mv ./rustdesk-msi-template/rustdesk.exe ./rustdesk-msi-template/RDAPPNAM.exe",
         f"mv ./rustdesk-msi-template/{exe}.exe ./rustdesk-msi-template/RDAPPNAM.exe", 1),
        ("template packer exe",
         "python3 ./generate.py -f ../../rustdesk/ -e rustdesk.exe -l 11",
         f"python3 ./generate.py -f ../../rustdesk/ -e {exe}.exe -l 11", 1),
        ("version-check exe",
         '& ".\\rustdesk\\rustdesk.exe" --version',
         f'& ".\\rustdesk\\{exe}.exe" --version', 1),

        # --- macOS: the bundle is named by PRODUCT_NAME, so app_name, not exe ---
        # The build already produces <app_name>.app; these are the places that
        # then go looking for RustDesk.app. The dmg is built twice, unsigned
        # and signed, which is why the first two counts are not 1.
        ("macOS dmg icon and hidden extension",
         '--icon "RustDesk.app" 200 190 --hide-extension "RustDesk.app"',
         f'--icon "{app}.app" 200 190 --hide-extension "{app}.app"', 2),
        ("macOS bundle paths",
         "Release/RustDesk.app",
         f"Release/{app}.app", 4),
        ("macOS version-check binary",
         "/Contents/MacOS/RustDesk --version",
         f"/Contents/MacOS/{app} --version", 1),
    ]


def plan_text(text, app, exe, problems, already):
    """Whole-file replacements. Each anchor must appear exactly once."""
    reps = []
    for label, old, new, want in replacements(app, exe):
        n = text.count(old)
        if n == 0 and text.count(new) >= want:
            already.append(f"workflow: {label} already fixed")
            continue
        if n != want:
            times = "once" if want == 1 else f"{want} times"
            problems.append(f"workflow: {label}: expected the anchor {times}, found {n}")
            continue
        reps.append((old, new, f"workflow: {label}"))
    return reps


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
            already.append(f"{job}: unzip already there")
        if has_brand:
            already.append(f"{job}: branding already there")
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
        already.append(f"{DROP_JOB}: Intel target already gone")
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


def read_brand():
    """app_name and exe_name, so the workflow is patched with the same names
    apply_branding.py puts in the source. Two places naming the exe separately
    is how it drifts."""
    path = Path(__file__).resolve().parent / BRAND_FILE
    try:
        b = json.loads(path.read_text(encoding="utf-8"))
        return b["app_name"], b["exe_name"]
    except Exception as exc:
        raise Fail(f"could not read {path}: {exc}")


def plan(lines):
    """(new text, [(verb, label)], [already]) or raise. Touches nothing."""
    problems, already = [], []
    app, exe = read_brand()
    edits = plan_steps(lines, problems, already) + plan_drop(lines, problems, already)

    # Line edits first, in memory, so the replacements below see the same text
    # that would be written. Back to front so earlier offsets hold; within one
    # spot the queue order is preserved, which keeps unzip above branding.
    out = list(lines)
    for s, e, text, _ in sorted(edits, key=lambda t: t[0], reverse=True):
        out[s:e] = [text] if text else []
    merged = "".join(out)

    reps = plan_text(merged, app, exe, problems, already)
    if problems:
        raise Fail("Upstream has moved. NOTHING WAS WRITTEN.\n  " + "\n  ".join(problems))
    for old, new, _ in reps:
        merged = merged.replace(old, new)

    labels = [("remove" if not t else "add", lab) for _, _, t, lab in edits]
    labels += [("fix", lab) for _, _, lab in reps]
    return merged, labels, already


def main():
    dry = "--check" in sys.argv
    if not WORKFLOW.exists():
        print(f"\n\033[31mFAILED\033[0m\n{WORKFLOW} not found. Run this from a RustDesk checkout.\n",
              file=sys.stderr)
        return 1
    original = WORKFLOW.read_text(encoding="utf-8")
    try:
        merged, labels, already = plan(original.splitlines(keepends=True))
    except Fail as exc:
        print(f"\n\033[31mFAILED\033[0m\n{exc}\n", file=sys.stderr)
        return 1

    changed = merged != original
    if changed and not dry:
        WORKFLOW.write_text(merged, encoding="utf-8")

    words = {"add": ("would add", "added"), "remove": ("would remove", "removed"),
             "fix": ("would fix", "fixed")}
    print()
    for verb, label in labels:
        print(f"  {words[verb][0 if dry else 1]}: {label}")
    for label in already:
        print(f"  = {label}")
    if not labels and not already:
        print("  nothing to do")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
