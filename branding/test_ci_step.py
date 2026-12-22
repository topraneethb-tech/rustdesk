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


ANCHOR_STEPS = """      - name: Verify Windows Flutter version
        run: |
          $reportedVersion = (& ".\\rustdesk\\rustdesk.exe" --version | Out-String).Trim()
      - name: Build template packer
        run: |
          python3 ./generate.py -f ../../rustdesk/ -e rustdesk.exe -l 11 -t x --exclude-exe
      - name: Build self-extracted executable
        run: |
          python3 ./generate.py -f ../../rustdesk/ -o . -e ../../rustdesk/rustdesk.exe
      - name: Build msi
        run: |
          python preprocess.py --arp -d ../../rustdesk
          nuget restore msi.sln
      - name: Build pre-built MSI template
        run: |
          mv ./rustdesk-msi-template/rustdesk.exe ./rustdesk-msi-template/RDAPPNAM.exe
          python preprocess.py --arp --template --revision-version 0 -d ../../rustdesk-msi-template --app-name RDAPPNAM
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

# The macOS anchors, with the multiplicities the real workflow has: the dmg is
# built twice (unsigned, then signed), so the icon pair appears 2x and the
# bundle path 4x. Getting these counts wrong is the failure the counts guard.
MAC_STEPS = """      - name: create unsigned dmg
        run: |
          create-dmg --icon "RustDesk.app" 200 190 --hide-extension "RustDesk.app" --window-size 800 400 x.dmg ./flutter/build/macos/Build/Products/Release/RustDesk.app
      - name: Codesign app and create signed dmg
        run: |
          codesign ./flutter/build/macos/Build/Products/Release/RustDesk.app \\
          reported_version="$(./flutter/build/macos/Build/Products/Release/RustDesk.app/Contents/MacOS/RustDesk --version)"
          create-dmg --icon "RustDesk.app" 200 190 --hide-extension "RustDesk.app" --window-size 800 400 y.dmg ./flutter/build/macos/Build/Products/Release/RustDesk.app
"""

FULL = ("on: workflow_call\njobs:\n"
        + job("build-for-windows-flutter", WIN) + ANCHOR_STEPS
        + job("build-for-macOS", INTEL + ARM) + MAC_STEPS)

import json
BRAND = json.loads((KIT / "brand.v1.json").read_text())
APP, EXE = BRAND["app_name"], BRAND["exe_name"]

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
ok("8a self-extract startup exe rewritten",
   f"-o . -e ../../rustdesk/{EXE}.exe" in text)
ok("8b msi gets the app name", f"-d ../../rustdesk --app-name {APP}\n" in text)
ok("8c msi template mv rewritten", f"mv ./rustdesk-msi-template/{EXE}.exe" in text)
ok("8d template packer exe rewritten", f"-e {EXE}.exe -l 11" in text)
ok("8e version check exe rewritten", f'.\\rustdesk\\{EXE}.exe" --version' in text)
ok("8f RDAPPNAM template app-name left alone", "--app-name RDAPPNAM" in text)
ok("8g no bare rustdesk.exe left", "rustdesk.exe" not in text)
ok("8h macOS bundle paths rewritten, all four",
   text.count(f"Release/{APP}.app") == 4 and "RustDesk.app" not in text)
ok("8i dmg icon and hidden extension rewritten, both times",
   text.count(f'--icon "{APP}.app" 200 190 --hide-extension "{APP}.app"') == 2)
ok("8j macOS version-check binary rewritten",
   f"/Contents/MacOS/{APP} --version" in text)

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

# --- refusals on the replacement anchors ---------------------------------
mod, wf = load(FULL.replace("python preprocess.py --arp -d ../../rustdesk\n", "python preprocess.py --arp -d ../../dist\n"))
before = wf.read_text()
code, out = run(mod)
ok("20 refuses a moved msi anchor",
   code == 1 and "msi app name: expected the anchor once, found 0" in out
   and wf.read_text() == before)

dup = FULL.replace("          python preprocess.py --arp -d ../../rustdesk\n",
                   "          python preprocess.py --arp -d ../../rustdesk\n"
                   "          python preprocess.py --arp -d ../../rustdesk\n")
mod, wf = load(dup)
before = wf.read_text()
code, out = run(mod)
ok("21 refuses a duplicated msi anchor",
   code == 1 and "found 2" in out and wf.read_text() == before)

mod, wf = load(FULL.replace("-o . -e ../../rustdesk/rustdesk.exe", "-o . -e ../../rustdesk/app.exe"))
code, out = run(mod)
ok("22 one moved anchor blocks every other edit too",
   code == 1 and mod.STEP_NAME not in wf.read_text() and "x86_64-apple-darwin" in wf.read_text())

mod, wf = load(FULL.replace(
    '          create-dmg --icon "RustDesk.app" 200 190 --hide-extension "RustDesk.app" --window-size 800 400 y.dmg ./flutter/build/macos/Build/Products/Release/RustDesk.app\n', "", 1))
before = wf.read_text()
code, out = run(mod)
ok("23 refuses when a repeated anchor's count changes",
   code == 1 and "expected the anchor 2 times, found 1" in out
   and wf.read_text() == before)

# --- a refusal must not half-apply ---------------------------------------
mod, wf = load("on: workflow_call\njobs:\n" + job("build-for-windows-flutter", WIN)
               + job("build-for-macOS", INTEL))
code, out = run(mod)
ok("18 a refusal leaves the Windows job alone too", mod.STEP_NAME not in wf.read_text())

# --- the Intel entry's own lines, and only those -------------------------
# Pure deletions only. The five replacements show up as 'replace' blocks, which
# are a different thing: this asserts nothing is silently dropped on the way.
import difflib
mod, wf = load(FULL)
before = wf.read_text().splitlines(keepends=True)
run(mod)
after = wf.read_text().splitlines(keepends=True)
deleted = []
for tag, i1, i2, _, _ in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
    if tag == "delete":
        deleted.append(before[i1:i2])
ok("19 the only deletion is the Intel entry",
   len(deleted) == 1
   and deleted[0][0].strip() == "- {" and deleted[0][-1].strip() == "}"
   and any("x86_64-apple-darwin" in ln for ln in deleted[0])
   and not any("aarch64" in ln for ln in deleted[0]))

width = max(len(n) for n, _ in results)
print()
for name, passed in results:
    print(f"  {name.ljust(width)}  {'pass' if passed else 'FAIL'}")
bad = [n for n, p in results if not p]
print(f"\n  {'ALL PASS' if not bad else 'FAILED: ' + ', '.join(bad)}\n")
raise SystemExit(1 if bad else 0)
