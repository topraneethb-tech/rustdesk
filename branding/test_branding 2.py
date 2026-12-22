"""Tests for apply_branding.py.

No RustDesk checkout needed: each test builds a synthetic tree holding the exact
anchor strings the patcher looks for, runs the patcher over it, and reads the
result. Run from anywhere:

    python3 -I branding/test_branding.py

What it holds the patcher to: a v1 public-relay build leaves upstream's server
constants alone and says so loudly; a build with a relay of our own pins it; an
empty server without the explicit flag is refused; the basic profile locks file
transfer, terminal, tunnelling and remote config change but not the clipboard; a
bad profile is refused; --check writes nothing; a second run is a no-op; and a
public-relay build still demands a real company name.
"""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path
KIT = Path(__file__).resolve().parent
sys.path.insert(0, str(KIT))
import apply_branding as ab

def fake_tree(dst, brand):
    """A tree holding the full upstream text: every anchor, server constants included,
    regardless of which subset this particular build will edit."""
    full = {**brand, "_public_relay": False, "profile": "hub",
            "server_host": "x.example.com", "server_key": "A" * 44}
    for rel, edits in ab.edits_for(full):
        f = dst / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("// synthetic upstream\n" + "\n".join(a for a, _ in edits) + "\n", encoding="utf-8")

def run(tree, *args):
    kit = tree / "branding"
    shutil.copytree(KIT, kit, dirs_exist_ok=True)
    return subprocess.run([sys.executable, "-I", str(kit / "apply_branding.py"), *args],
                          capture_output=True, text=True, cwd=str(tree))

fails = []
def check(name, cond, extra=""):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else "  " + extra))
    if not cond: fails.append(name)

# --- 1. v1 public-relay build ---
tree = Path(tempfile.mkdtemp())
b = json.loads((KIT / "brand.v1.json").read_text())
b.update(company="BriteBridge Solutions Pvt Ltd", copyright="Copyright 2026 BriteBridge Solutions Pvt Ltd.")
b["_public_relay"] = True
fake_tree(tree, b)
(tree / "branding").mkdir(parents=True, exist_ok=True)
shutil.copytree(KIT, tree / "branding", dirs_exist_ok=True)
(tree / "branding" / "brand.filled.json").write_text(json.dumps(b))
r = run(tree, "--brand", "brand.filled.json")
check("v1 build succeeds", r.returncode == 0, r.stderr[-300:])
check("warns loudly about the public relay", "PUBLIC RELAY BUILD" in r.stderr)
check("says which profile", "profile: basic" in r.stdout, r.stdout[-200:])

cfg = (tree / "libs/hbb_common/src/config.rs").read_text()
check("app name branded", 'RwLock::new("BubbleConnect"' in cfg)
check("upstream's public relay left in place", 'rs-ny.rustdesk.com' in cfg)
check("upstream's public key left in place", 'OeVuKk5nlHiXp' in cfg)

common = (tree / "src/common.rs").read_text()
check("permission locks compiled in", "apply_build_profile_locks" in common)
for perm in ("enable-file-transfer", "enable-terminal", "enable-tunnel", "allow-remote-config-modification"):
    check(f"  locks {perm}", perm in common)
check("clipboard NOT locked (basic profile)", "enable-clipboard" not in common)

# --- 2. the same kit with a real relay still pins it ---
tree2 = Path(tempfile.mkdtemp())
b2 = dict(b); b2.update(server_host="relay.bubblepos.com", server_key="A"*44,
                        public_relay_ack=False, company="X", copyright="C")
b2.pop("_public_relay", None)
fake_tree(tree2, {**b2, "_public_relay": False})
kit2 = tree2 / "branding"; shutil.copytree(KIT, kit2, dirs_exist_ok=True)
(kit2 / "brand.real.json").write_text(json.dumps(b2))
r2 = subprocess.run([sys.executable, "-I", str(kit2 / "apply_branding.py"), "--brand", "brand.real.json"],
                    capture_output=True, text=True, cwd=str(tree2))
check("real-relay build succeeds", r2.returncode == 0, r2.stderr[-300:])
cfg2 = (tree2 / "libs/hbb_common/src/config.rs").read_text()
check("relay pinned when one is given", 'relay.bubblepos.com' in cfg2)
check("rustdesk's relay gone", 'rs-ny.rustdesk.com' not in cfg2)
check("no public-relay warning", "PUBLIC RELAY BUILD" not in r2.stderr)

# --- 3. an empty server WITHOUT the flag is still refused ---
tree3 = Path(tempfile.mkdtemp())
b3 = dict(b2); b3.update(server_host="", server_key="", public_relay_ack=False)
fake_tree(tree3, {**b3, "_public_relay": False})
kit3 = tree3 / "branding"; shutil.copytree(KIT, kit3, dirs_exist_ok=True)
(kit3 / "brand.bad.json").write_text(json.dumps(b3))
r3 = subprocess.run([sys.executable, "-I", str(kit3 / "apply_branding.py"), "--brand", "brand.bad.json"],
                    capture_output=True, text=True, cwd=str(tree3))
check("empty server without the flag is refused", r3.returncode != 0)
check("  and says why", "ed25519" in r3.stderr or "server_key" in r3.stderr, r3.stderr[-200:])

# --- 4. a bad profile is refused, flag or not ---
tree4 = Path(tempfile.mkdtemp())
b4 = dict(b); b4["profile"] = "nonsense"
fake_tree(tree4, b)
kit4 = tree4 / "branding"; shutil.copytree(KIT, kit4, dirs_exist_ok=True)
(kit4 / "brand.bad.json").write_text(json.dumps(b4))
r4 = subprocess.run([sys.executable, "-I", str(kit4 / "apply_branding.py"), "--brand", "brand.bad.json"],
                    capture_output=True, text=True, cwd=str(tree4))
check("a bad profile is refused even on a public build", r4.returncode != 0 and "profile must be one of" in r4.stderr)

# --- 5. --check writes nothing ---
tree5 = Path(tempfile.mkdtemp()); fake_tree(tree5, b)
before = (tree5 / "src/common.rs").read_text()
shutil.copytree(KIT, tree5 / "branding", dirs_exist_ok=True)
(tree5 / "branding" / "brand.filled.json").write_text(json.dumps(b))
r5 = run(tree5, "--brand", "brand.filled.json", "--check")
check("--check writes nothing", r5.returncode == 0 and (tree5 / "src/common.rs").read_text() == before)

# --- 6. running twice is a no-op ---
r6 = run(tree, "--brand", "brand.filled.json")
check("second run is idempotent", r6.returncode == 0 and "already branded" in r6.stdout)


# --- 7. a public build still demands a real company name ---
tree7 = Path(tempfile.mkdtemp()); fake_tree(tree7, b)
b7 = json.loads((KIT / "brand.v1.json").read_text())
kit7 = tree7 / "branding"; shutil.copytree(KIT, kit7, dirs_exist_ok=True)
(kit7 / "brand.fill.json").write_text(json.dumps(b7))
r7 = subprocess.run([sys.executable, "-I", str(kit7 / "apply_branding.py"), "--brand", "brand.fill.json"],
                    capture_output=True, text=True, cwd=str(tree7))
check("public build still refuses a FILL_ME company", r7.returncode != 0 and "company" in r7.stderr, r7.stderr[-200:])
listed = r7.stderr.split("placeholder values for:")[-1].splitlines()[0]
check("  and does not list the server as missing", "server_host" not in listed and "server_key" not in listed, listed)

print("\n" + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
