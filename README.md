# kodi-tmp

Temporary build repository. It holds one GitHub Actions workflow that builds **Kodi for iOS**
against the **iOS 27.1 SDK** so the app runs full screen on iPhone Duo instead of letterboxed.

Two things are needed together, and neither works alone:

- iPhone Duo only hands an app the full display if it is linked against the iOS 27.1 SDK or later.
- UIKit refuses to launch an app linked against the iOS 27 SDK unless it has adopted the UIScene
  lifecycle. Kodi had not, so simply building against the new SDK traps at startup. Upstream
  [xbmc/xbmc#30958](https://github.com/xbmc/xbmc/pull/30958) adds that adoption.

The workflow clones `xbmc/xbmc`, merges that PR, builds, and publishes the **unsigned** IPA to
Releases. Sign it yourself before installing.

Kodi is GPL-2.0-or-later. This repository contains no Kodi source; each release names the exact
upstream commit and PR head it was built from.
