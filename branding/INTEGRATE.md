# Wiring branding into the build

Do **not** write a parallel build workflow. Upstream's `flutter-build.yml` carries
machinery that is easy to miss and expensive to rediscover:

- a separate job that runs `flutter_rust_bridge` codegen and uploads a
  `bridge-artifact` the Windows job downloads,
- a replacement Flutter engine pulled from `rustdesk/engine`,
- a Flutter 3.24.5 source patch applied before the build.

Fork the workflow and add one step to it instead. You inherit all of the above,
and you keep inheriting it when upstream changes.

## The insertion

In your fork, open `.github/workflows/flutter-build.yml` and find the Windows
job's checkout step:

```yaml
      - name: Checkout source code
        uses: actions/checkout@34e114876b0b11c390a56381ad16ebd13914f8d5 # v4
        with:
          submodules: recursive
```

Insert **immediately after it**, before any build step:

```yaml
      - name: Apply branding
        shell: bash
        run: python3 branding/apply_branding.py
```

Position matters. It must run after `submodules: recursive` (the `APP_NAME`,
`RENDEZVOUS_SERVERS` and `RS_PUB_KEY` constants live in the `hbb_common`
submodule, which is empty before that) and before `cargo build` (the constants
are compiled in). If the step fails, the whole build stops — which is the
behaviour you want. A build that half-applied the branding ships an installer
still calling itself RustDesk somewhere you did not look.

## Toolchain versions

Upstream pins these in the workflow's `env:` block. They are not arbitrary —
Rust 1.75 in particular is pinned because later versions broke the Sciter ABI.
Do not bump them casually:

| Setting | Value |
| --- | --- |
| `RUST_VERSION` | 1.75 |
| `LLVM_VERSION` | 15.0.6 |
| `FLUTTER_VERSION` | 3.24.5 |
| `VCPKG_COMMIT_ID` | 9e593bb18ea69cc5095e012465dcd675a822ed0d |
| target | `x86_64-pc-windows-msvc` |
| vcpkg triplet | `x64-windows-static` |
| runner | `windows-2022` |

## The MSI installer

`res/msi/preprocess.py` already understands custom clients — you do not need to
patch it. Pass it your values:

```sh
python3 res/msi/preprocess.py \
    --custom \
    --app-name "BubbleConnect" \
    --manufacturer "<your registered company name>" \
    --conn-type incoming
```

`--conn-type incoming` is worth taking seriously for POS terminals: it builds a
client that can only *receive* sessions, not start them. A terminal in a shop
has no business being able to control other machines, and if one is ever
compromised that flag is the difference between a bad day and a very bad one.

## Signing

Upstream's `build.py` signs the Windows binary when a `P` environment variable
holds the certificate password and `cert.pfx` sits in the repository root. In CI,
put the `.pfx` in a secret, write it to disk in a step, and set `P` from a second
secret. Never commit the certificate.

## Pin a release, not master

Fork from a release tag rather than `master`. Note that version `1.5.3` carries a
known Android remote-input flaw (a revoked keyboard permission did not stop
input injection; fixed upstream as `rustdesk/rustdesk#17061`). Confirm the fix is
in whatever you pin before you ship to a device that handles payments.

## Re-branding an already-branded tree

`apply_branding.py` is idempotent for the *same* values, but it cannot rewrite a
tree that was branded with *different* values — the upstream anchors are gone by
then. This is fine in CI, which always starts from a fresh checkout. Locally,
`git checkout` the affected files first, or re-clone.
