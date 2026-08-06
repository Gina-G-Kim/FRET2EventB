# Provenance of the vendored scripts in this directory

Every file in this directory except `PROVENANCE.md` itself is vendored,
unmodified, from [`eventb-rossi/rodin-headless`](https://github.com/eventb-rossi/rodin-headless),
under the MIT license (`LICENSE.rodin-headless` is that project's unmodified
license text, kept alongside the code it covers per the license's own terms).

| | |
|---|---|
| Source repository | https://github.com/eventb-rossi/rodin-headless |
| Commit | `e09d27b7fccee6d7180d6f11b6027af19be437d5` |
| Commit date | 2026-07-01 |
| Fetched | 2026-08-06 |
| License | MIT (Copyright (c) 2025 Denis Efremov) |

## Why these files are vendored rather than pulled at build or run time

Installing Rodin from its official release tarball and ProB from its release
archive, then wiring the ProB/SMT/Atelier B plugins into Rodin through
Eclipse's p2 director, is nontrivial: platform detection, Eclipse-release
matching for plugin dependencies, and a headless OSGi application that drives
Rodin's own build/prove/ProB APIs. `rodin-headless` already implements and
tests this. Reimplementing it inside FRET2EventB would add a second, unproven
copy of that logic; vendoring the tested one and pinning it is the safer
choice for a formal-verification pipeline, where the verification image
itself has to be something this project builds and can audit, not a rolling
third-party tag fetched fresh on every run (`docker/rodin/Dockerfile`
explains this reasoning at the top).

## Checksums (SHA-256), for auditing a future re-vendor against this one

```
b63a3c9c8e6d1abff431d0be0949c7f9a917abbd805738deb0c2b399cf1654fa  LICENSE.rodin-headless
5ca797740e932dd836206d2b4bea825c83bc47e25e45006d0a2b62fe71be40b6  VERSION
97973a1cb91eeb27255ebe06630f18caeb1f4cbf3689b4c2a3e6428e5e55ca94  entrypoint.sh
b2c139a8adbe775afe503e7ea08edc5d8c649532fcc14c7b93c084750b2c7d85  prob-version.sh
d7755b18d2b16465ea9fd1699b378d19cc29f372c3623988b7d2c826b3191879  rodin-headless-install
c8343679657d459388728672504c0b84c08ce5d4b8c7c05513ac947f6eb88fba  rodin-headless-lib.sh
84cf1031fee11bb514c1e50bc177f663749c1c7b8a664699ca972f397c01a2cb  rodin-headless.sh
d9718d20f896b7ee0178b7ed1075944d0867f35a7b540db86f878f52e15ef662  rodin-version.sh
```

## What FRET2EventB adds on top

- `../Dockerfile` pins `RODIN_VERSION`, `RODIN_TARBALL` and `PROB_VERSION` to
  the exact combination this project's test suite and bundled 73-requirement
  model were verified against, instead of these scripts' own default of
  resolving "latest" at build time.
- Nothing in these vendored files is modified. If you need to change install
  behaviour, prefer patching a copy of the affected script and documenting the
  diff here, so a future re-vendor from upstream stays a clean file
  replacement.

## Upgrading

To move to a newer Rodin/ProB release: re-fetch the six scripts and
`VERSION`/`LICENSE` from the upstream repository at a chosen commit, update
the checksums and commit reference above, and update the pinned `ARG` values
in `../Dockerfile`. Re-run `./run.sh all` afterwards and check
`out/reports/verification_report.md` before trusting the new pin - a Rodin or
ProB upgrade can change proof or model-checking behaviour.
