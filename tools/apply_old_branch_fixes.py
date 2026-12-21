#!/usr/bin/env python3
"""Build fixes that older Kodi branches need under a modern Xcode.

Release branches pin dependency versions from their own era. Some of those
predate the SDK and compiler this is built with, so they need small, targeted
fixes. Each one checks the version it applies to and is skipped otherwise, so
the same script is safe to run on every branch.

Usage: apply_old_branch_fixes.py <path to kodi checkout>
"""
import pathlib
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")

# zlib 1.2.x takes the classic Mac OS branch of zutil.h because the modern SDK
# defines TARGET_OS_MAC, and that branch defines fdopen to NULL, which breaks
# the SDK's own declaration of fdopen. Defining the name first leaves zlib's
# "#ifndef fdopen" guard false, so it never installs the broken macro.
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
        version = next(l for l in text.splitlines() if l.startswith("VERSION="))
        print(f"  patched: native zlib ({version}) against the SDK's fdopen")
    else:
        print("  skip: native zlib is new enough")
else:
    print("  skip: no native zlib recipe on this branch")

# libpng 1.6.37 reads TARGET_OS_MAC as classic Mac OS and reaches for <fp.h>,
# which no modern SDK ships. Upstream dropped that branch by 1.6.59, so use the
# version current Kodi pins, with its hash, from the same mirror. Two recipes
# carry the pin: the host tool that packs textures, and the library that ships
# in the app. The bump stays inside the 1.6 series.
OLD_PNG_SHA = (
    "SHA512=2ce2b855af307ca92a6e053f521f5d262c36eb836b4810cb53c809aa3ea2dcc0"
    "8f834aee0ffd66137768a54397e28e92804534a74abb6fc9f6f3127f14c9c338"
)
NEW_PNG_SHA = (
    "SHA512=e7d9d1b5f7648213ff5daf20789eda9400da7a23af9c9b0a6668e72dae69bd89"
    "44fc71c76a5ff2ed70dcb2cb74bb680020763a0a5914120ee5a3910df575fbf6"
)
png_bumped = []
for rel in (
    "tools/depends/native/libpng/Makefile",
    "tools/depends/native/libpng/LIBPNG-VERSION",
    "tools/depends/target/libpng/Makefile",
    "tools/depends/target/libpng/LIBPNG-VERSION",
):
    path = root / rel
    if not path.exists():
        continue
    text = path.read_text()
    if "VERSION=1.6.37" not in text:
        continue
    for old, new in (
        ("VERSION=1.6.37", "VERSION=1.6.59"),
        (".tar.gz", ".tar.xz"),
        (OLD_PNG_SHA, NEW_PNG_SHA),
    ):
        if text.count(old) != 1:
            sys.exit(f"{rel}: anchor found {text.count(old)}x, expected 1: {old[:30]}")
        text = text.replace(old, new, 1)
    path.write_text(text)
    png_bumped.append(rel.split("/")[2])
if png_bumped:
    print(f"  patched: libpng 1.6.37 -> 1.6.59 ({', '.join(png_bumped)})")
else:
    print("  skip: libpng is new enough")

# Clang 16 turned four long-standing C sloppinesses from warnings into errors.
# Dependency sets pinned before that change trip them in code that has worked
# for years, and there are enough of them that fixing one package per build is
# not practical. Downgrade exactly those four back to warnings. Nothing a
# modern dependency does is affected, because modern code does not do these
# things. The honest alternative, bumping every pinned dependency, would mean
# shipping a release branch built against versions it was never tested with.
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
