#!/usr/bin/env python3
"""Build fixes that older Kodi branches need under a modern Xcode.

Release branches pin dependency versions from their own era. Some of those
predate this SDK and compiler and do not build at all: the sources reach for
headers that no longer exist, or assemble with directives the assembler now
rejects. Where upstream Kodi has already moved a pin forward, take that version
and its hash, from the same mirror, rather than patching the sources here.

Every fix checks the version it applies to, so running this on a branch that
does not need it changes nothing.

Usage: apply_old_branch_fixes.py <path to kodi checkout>
"""
import pathlib
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")

# Where a pin can live: some branches keep it in the recipe, some in a file
# beside it.
RECIPES = ("Makefile", "{upper}-VERSION")


def pin_files(kind: str, name: str):
    for pattern in RECIPES:
        path = root / "tools/depends" / kind / name / pattern.format(upper=name.upper())
        if path.exists():
            yield path


def bump(name: str, old: str, new: str, old_sha: str, new_sha: str, retar: bool = False):
    """Move a pinned dependency to the version current Kodi uses."""
    touched = []
    for kind in ("native", "target"):
        for path in pin_files(kind, name):
            text = path.read_text()
            if f"VERSION={old}" not in text:
                continue
            edits = [(f"VERSION={old}", f"VERSION={new}"), (old_sha, new_sha)]
            if retar:
                edits.append((".tar.gz", ".tar.xz"))
            for a, b in edits:
                if text.count(a) != 1:
                    sys.exit(f"{path}: found {text.count(a)}x, expected 1: {a[:40]}")
                text = text.replace(a, b, 1)
            path.write_text(text)
            touched.append(kind)
    if touched:
        print(f"  patched: {name} {old} -> {new} ({', '.join(sorted(set(touched)))})")
    else:
        print(f"  skip: {name} is new enough")


# libpng 1.6.37 reads TARGET_OS_MAC as classic Mac OS and includes <fp.h>,
# which no SDK has shipped in twenty years. Upstream dropped that branch.
bump(
    "libpng",
    "1.6.37",
    "1.6.59",
    "SHA512=2ce2b855af307ca92a6e053f521f5d262c36eb836b4810cb53c809aa3ea2dcc0"
    "8f834aee0ffd66137768a54397e28e92804534a74abb6fc9f6f3127f14c9c338",
    "SHA512=e7d9d1b5f7648213ff5daf20789eda9400da7a23af9c9b0a6668e72dae69bd89"
    "44fc71c76a5ff2ed70dcb2cb74bb680020763a0a5914120ee5a3910df575fbf6",
    retar=True,
)

# libffi 3.4.2's arm64 assembly carries CFI directives that this assembler
# rejects outright: "invalid CFI advance_loc expression".
bump(
    "libffi",
    "3.4.2",
    "3.8.3",
    "SHA512=31bad35251bf5c0adb998c88ff065085ca6105cf22071b9bd4b5d5d69db4fadf"
    "16cadeec9baca944c4bb97b619b035bb8279de8794b922531fddeb0779eb7fb1",
    "SHA512=893b89cb647e2b7384fd75261513124b594637e7c9e228e9797cb9dda70f3551"
    "6b8797e7240ab4d4c27c9dc64243b76bcf2287f34174572a8a9d738f1f4f0cc4",
)

# harfbuzz 8.3.0 calls sincosf, a GNU extension that Apple spells __sincosf.
bump(
    "harfbuzz",
    "8.3.0",
    "15.2.0",
    "SHA512=6b8753c0b55d34a1a46a64466b9b0de8bc4748c42b29fa9463616a5f48db08ce"
    "b4a80cce416e10861778b98dc96d0638d9dd8d7204e404662154f419f3f61f21",
    "SHA512=8fc95eef4bd90768532f481f0ec9a0a90a7f1fefecb28965ec4f9f1018df0c17"
    "5403cc7e9fa2ae0626123c8b0193414b4d31f7ce5628cb073b3ee00c780074ff",
)

# zlib 1.2.x takes the classic Mac OS branch of zutil.h, because the modern SDK
# defines TARGET_OS_MAC, and that branch defines fdopen to NULL, which breaks
# the SDK's own declaration of it. Defining the name first leaves zlib's
# "#ifndef fdopen" guard false, so it never installs the broken macro. A flag
# does here what a version bump does elsewhere, because zlib 1.2.13 is
# otherwise fine and its recipe carries a patch that a newer tarball refuses.
legacy_deps = False
zlib_makefile = root / "tools/depends/native/zlib/Makefile"
if zlib_makefile.exists():
    text = zlib_makefile.read_text()
    if "VERSION=1.2." in text:
        legacy_deps = True
        anchor = 'CONFIGURE= CC="$(CC_FOR_BUILD)" CFLAGS="$(NATIVE_CFLAGS)" ./configure --prefix=$(PREFIX)'
        if text.count(anchor) != 1:
            sys.exit(f"zlib CONFIGURE anchor found {text.count(anchor)}x, expected 1")
        fixed = 'CONFIGURE= CC="$(CC_FOR_BUILD)" CFLAGS="$(NATIVE_CFLAGS) -Dfdopen=fdopen" ./configure --prefix=$(PREFIX)'
        zlib_makefile.write_text(text.replace(anchor, fixed, 1))
        print("  patched: native zlib against the SDK's fdopen")
    else:
        print("  skip: native zlib is new enough")
else:
    print("  skip: no native zlib recipe on this branch")

# Clang 16 turned four long-standing C sloppinesses from warnings into errors.
# Dependency sets pinned before that change trip them in code that has worked
# for years, in enough packages that fixing one per build is not practical.
# Downgrade exactly those four. Modern dependencies are unaffected, because
# modern code does not do these things.
LEGACY_C = (
    " -Wno-error=implicit-function-declaration"
    " -Wno-error=implicit-int"
    " -Wno-error=int-conversion"
    " -Wno-error=incompatible-function-pointer-types"
)
include = root / "tools/depends/Makefile.include.in"
if not legacy_deps:
    print("  skip: this branch's dependencies are new enough to build as errors")
elif include.exists():
    text = include.read_text()
    for name, anchor in (
        ("target", "\nCFLAGS=@platform_cflags@ @platform_includes@ -isystem @prefix@/@deps_dir@/include"),
        ("native", "\nNATIVE_CFLAGS=@host_includes@ -I@prefix@/@tool_dir@/include"),
    ):
        if text.count(anchor) != 1:
            sys.exit(f"{name} CFLAGS anchor found {text.count(anchor)}x, expected 1")
        text = text.replace(anchor, anchor + LEGACY_C, 1)
    include.write_text(text)
    print("  patched: C flags for both the native and target dependency builds")
else:
    sys.exit("missing tools/depends/Makefile.include.in")
