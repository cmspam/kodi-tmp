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
zlib_makefile = root / "tools/depends/native/zlib/Makefile"
if zlib_makefile.exists():
    text = zlib_makefile.read_text()
    if "VERSION=1.2." in text:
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

# libpng 1.6.37 reads TARGET_OS_MAC as classic Mac OS too, and reaches for
# <fp.h>, which no modern SDK ships. It skips that when math.h is already in,
# which it decides from three guard names. __MATH_H__ is the one Apple's own
# math.h uses, so claiming that name would suppress the real header and leave
# every math function undeclared; __cmath__ belongs to a compiler that is not
# in play here. Appending leaves the depends include paths in place, whether
# they arrive through this variable or through CFLAGS.
png_makefile = root / "tools/depends/native/libpng/Makefile"
if png_makefile.exists():
    text = png_makefile.read_text()
    if "VERSION=1.6." in text:
        anchor = "          ./configure --prefix=$(PREFIX)"
        if text.count(anchor) != 1:
            sys.exit(f"libpng configure anchor found {text.count(anchor)}x, expected 1")
        fixed = (
            '          CPPFLAGS="$$CPPFLAGS -include math.h -D__cmath__" '
            "./configure --prefix=$(PREFIX)"
        )
        png_makefile.write_text(text.replace(anchor, fixed, 1))
        version = next(l for l in text.splitlines() if l.startswith("VERSION="))
        print(f"  patched: native libpng ({version}) away from <fp.h>")
    else:
        print("  skip: native libpng is new enough")
else:
    print("  skip: no native libpng recipe on this branch")
