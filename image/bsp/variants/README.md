# Inactive BSP variant inputs

No variant is currently selected, built or qualified. The normal Zero profile,
pins, output names, native compatibility lock and old receipts remain the baseline.

`image/bsp/variant.py` validates an exact descriptor and can capture/replay a
proposed complete output tree **without** applying patches, building, installing,
loading modules or activating an image. A profile copy can explicitly reference
one descriptor with `bsp_variant: {"path": "image/bsp/variants/ID.json", "sha256": "…"}`.
That profile remains unconditionally build-blocked, including `--prepare-only`.
The existing baseline replay and independent verifier reject that selection.

Descriptors have exact fields: `schema: 1`, `kind: "tyrell-zero-bsp-variant"`,
`id`, `base`, `kernel`, `patches`, `materials`, `replacements`, `ownership`,
`outputs`, `headers`, and `qualification`. See the validator for the strict
schema. In particular:

- `base` binds the original BSP commit/archive and the exact retained baseline
  compatibility lock. Kernel image and headers stay at `1:6.18.39-1+rpt1`, release
  `6.18.39+rpt-rpi-v8`; controller firmware stays unchanged.
- Each ordered patch binds regular repository bytes, its full reviewed upstream
  commit, and a bound license material. License, source-offer and driver-review
  materials are all required and confined to `image/bsp/variants/ID/`, which
  baseline image capture excludes. This records inputs; it does not certify review
  quality, patch applicability, license compliance or build reproducibility.
- `outputs` references a complete manifest of every entry in all three protected
  hardware trees and the kernel/firmware boot files. Only declared power-fail or
  backlight module replacements may differ from the retained baseline. Overlay,
  firmware, module indexes and all other hardware bytes remain exact. A later
  candidate requiring coherent overlay/index/policy changes needs a deliberately
  extended schema and implementation; this foundation cannot activate it.
- `ownership` declares the complete baseline module-loading list with only those
  replacements, one power-fail GPIO owner and one backlight owner. Activation is
  always `blocked`. Hyphen/underscore aliases count as the same module owner.
  Renaming a module requires removing its predecessor.
- `headers` references a complete `/headers` manifest, including `Makefile`,
  `.config`, `Module.symvers` and `include/generated/utsrelease.h`. Capture reads
  that tree under `--headers-root`; it checks the declared file identities,
  header release, selected module ELF class/machine/type and kernel-release
  field. These are capture checks. Full vermagic flags, symbol CRC compatibility
  and actual runtime driver binding remain unproved until their separate
  rebuild, runtime and activation gates pass.
- `qualification` is exactly unqualified, with `build_enabled: false` and the six
  remaining gates defined in the validator. No self-authored passed receipt can
  enable a variant.

Both manifests contain `schema: 1`, exact `roots`, and `files` mapping absolute
logical paths to type/mode/uid/gid plus SHA-256 for files or target for symlinks.
All directory ancestry and protected roots must be represented. Capture compares
these declarations with full filesystem inventories; selected-file manifests do
not pass. Files must be root-owned, with safe permissions. Links are inventoried
without following them out of the tree.

The offline interface requires an explicit descriptor hash:

```sh
python3 image/bsp/variant.py inspect --descriptor image/bsp/variants/ID.json --descriptor-sha256 SHA256
python3 image/bsp/variant.py capture --descriptor image/bsp/variants/ID.json --descriptor-sha256 SHA256 --archive /path/to/pinned-bsp.tar.gz --candidate-root /path/to/root --headers-root /path/to/header-container --output /path/to/new-receipt.json
python3 image/bsp/variant.py replay --descriptor image/bsp/variants/ID.json --descriptor-sha256 SHA256 --archive /path/to/pinned-bsp.tar.gz --candidate-root /path/to/root --headers-root /path/to/header-container --receipt /path/to/new-receipt.json
```

Capture writes a new receipt exclusively and retains source/patch order, complete
output/header identities, helper identity and a separate variant work identity.
Replay recalculates all inputs and rejects changed bytes, reordered patches,
stale receipts or edited qualification fields. Neither result is BSP build proof.

Still required before image enablement: reviewed driver sources and coherent
load/binding changes, source preparation, two clean disposable BSP rebuilds with
complete outputs, new isolated runtime locks and exports, offline activation,
independent image verification, and physical acceptance/recovery on the exact
candidate. No PWR1 or DARK1 driver is supplied by this foundation.
