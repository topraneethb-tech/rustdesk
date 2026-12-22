#!/usr/bin/env python3
"""Checks for add_ci_step.py, run with: python3 -I branding/test_ci_step.py

Synthetic workflows, so no RustDesk checkout is needed. These prove the script
REFUSES the shapes it should refuse and is idempotent. They cannot prove it
finds everything in the real file -- for that, run it against a real checkout
and read the diff. That distinction already cost us two bugs.
"""

import importlib.util, io, sys, tempfile, contextlib
from pathlib import Path

KIT = Path(__file__).resolve().parent


def load(workflow_text):
    """A fresh copy of the module pointed at a throwaway workflow."""
    root = Path(tempfile.mkdtemp())
    wf = root / ".github/workflows/flutter-build.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text(workflow_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("ci_under_test", KIT / "add_ci_step.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.WORKFLOW = wf
    return mod, wf


def job(name, extra_matrix=""):
    return f"""  {name}:
    name: ${{{{ matrix.job.target }}}}
    runs-on: ${{{{ matrix.job.os }}}}
    strategy:
      matrix:
        job:
{extra_matrix}    steps:
      - name: Checkout source code
        uses: actions/checkout@v4
        with:
          submodules: recursive
      - name: Install flutter
        uses: subosito/flutter-action@v2
"""


INTEL = """          - {
              target: x86_64-apple-darwin,
              os: macos-15-intel,
              arch: x86_64,
            }
"""
ARM = """          - {
              target: aarch64-apple-darwin,
              os: macos-15,
              arch: aarch64,
            }
"""
WIN = """          - {
              target: x86_64-pc-windows-msvc,
              os: windows-2022,
            }
"""

FULL = ("on: workflow_call\njobs:\n"
        + job("build-for-windows-flutter", WIN)
        + job("build-for-macOS", INTEL + ARM))

results = []


def ok(name, cond):
    results.append((name, bool(cond)))


def run(mod, *argv):
    out = io.StringIO()
    old = sys.argv
    sys.argv = ["add_ci_step.py", *argv]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = mod.main()
    finally:
        sys.argv = old
    return code, out.getvalue()


# --- the happy path -------------------------------------------------------
mod, wf = load(FULL)
code, out = run(mod)
text = wf.read_text()
ok("1 applies cleanly", code == 0)
ok("2 branding step added to both jobs", text.count(mod.STEP_NAME) == 2)
ok("3 unzip step added to both jobs", text.count(mod.UNZIP_NAME) == 2)
ok("4 Intel target removed", "x86_64-apple-darwin" not in text)
ok("5 arm target kept", "aarch64-apple-darwin" in text)
ok("6 windows matrix untouched", "x86_64-pc-windows-msvc" in text)
mac = text[text.index("  build-for-macOS:"):]
ok("7 unzip sits above branding", mac.index(mod.UNZIP_NAME) < mac.index(mod.STEP_NAME))
ok("8 branding sits above Install flutter", mac.index(mod.STEP_NAME) < mac.index("Install flutter"))

# --- idempotency ----------------------------------------------------------
before = wf.read_text()
code, out = run(mod)
ok("9 second run writes nothing", code == 0 and wf.read_text() == before)
ok("10 second run says so", "already there" in out and "added" not in out)

# --- --check writes nothing ----------------------------------------------
mod, wf = load(FULL)
before = wf.read_text()
code, out = run(mod, "--check")
ok("11 --check writes nothing", code == 0 and wf.read_text() == before)
ok("12 --check still reports", "would add" in out and "would remove" in out)

# --- refusals -------------------------------------------------------------
cases = [
    ("13 refuses a missing job",
     "on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN), "job not found"),
    ("14 refuses a missing checkout step",
     ("on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
      + job("build-for-macOS", INTEL + ARM)).replace("- name: Checkout source code",
                                                     "- name: Get the code"),
     "Checkout source code"),
    ("15 refuses a duplicated Intel target",
     "on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
     + job("build-for-macOS", INTEL + INTEL + ARM), "appears 2 times"),
    ("16 refuses when no macOS target would be left",
     "on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
     + job("build-for-macOS", INTEL), "would leave no macOS target"),
    ("17 refuses when neither target is in the matrix",
     "on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
     + job("build-for-macOS", WIN), "neither"),
]
for name, src, expect in cases:
    mod, wf = load(src)
    before = wf.read_text()
    code, out = run(mod)
    ok(name, code == 1 and expect in out and wf.read_text() == before)

# --- a refusal must not half-apply ---------------------------------------
mod, wf = load("on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
               + job("build-for-macOS", INTEL))
code, out = run(mod)
ok("18 a refusal leaves the Windows job alone too", mod.STEP_NAME not in wf.read_text())

# --- the Intel entry's own lines, and only those -------------------------
mod, wf = load(FULL)
before = wf.read_text().splitlines()
run(mod)
after = wf.read_text().splitlines()
gone = [ln for ln in before if ln not in after]
ok("19 removes only the Intel entry's lines",
   all(("x86_64-apple-darwin" in ln or "macos-15-intel" in ln or "x86_64," in ln
        or ln.strip() in ("- {", "}")) for ln in gone))

width = max(len(n) for n, _ in results)
print()
for name, passed in results:
    print(f"  {name.ljust(width)}  {'pass' if passed else 'FAIL'}")
bad = [n for n, p in results if not p]
print(f"\n  {'ALL PASS' if not bad else 'FAILED: ' + ', '.join(bad)}\n")
raise SystemExit(1 if bad else 0)
