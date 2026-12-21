#!/usr/bin/env python3
"""Apply the iOS window-size changes to a Kodi source tree.

Written as anchored edits rather than a diff: Kodi's master moves daily and a
unified diff's context goes stale within days, while these anchors are either
whole function bodies or single include lines. Every anchor is asserted, so a
miss fails the build loudly instead of silently producing a half-patched tree.

Usage: apply_ios_window_patches.py <path to kodi checkout>
"""
import pathlib
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
applied: list[str] = []


def edit(rel: str, old: str, new: str, *, optional: bool = False) -> None:
    path = root / rel
    if not path.exists():
        sys.exit(f"missing file: {rel}")
    text = path.read_text()
    if old not in text:
        if optional:
            print(f"  skip (already absent): {rel}")
            return
        sys.exit(f"ANCHOR NOT FOUND in {rel}\n--- looked for ---\n{old}")
    if text.count(old) != 1:
        sys.exit(f"ANCHOR NOT UNIQUE in {rel}: {text.count(old)} matches")
    path.write_text(text.replace(old, new, 1))
    applied.append(rel)
    print(f"  patched: {rel}")


IOS = "xbmc/platform/darwin/ios/"
WIN = "xbmc/windowing/ios/"

print("0. deployment target for the embedded platforms")
# The UIScene code wants iOS 15 APIs without availability guards. Upstream
# does this in the PR's last commit, which is skipped on release branches,
# so do it here for every branch. Already-bumped trees skip it.
edit(
    "tools/depends/configure.ac",
    '            target_minver="12.0"',
    '            target_minver="15.0"',
    optional=True,
)

print("1. recreate the drawable on any size change, not only on a screen change")
edit(
    IOS + "IOSEAGLView.mm",
    """- (void)layoutSubviews
{
  if(framebufferResizeRequested)
  {""",
    """- (void)layoutSubviews
{
  // The window is resized with no screen change at all when the device is
  // folded or unfolded, and when the app is given a share of the screen beside
  // another app. The drawable then no longer matches the layer, so compare the
  // two and rebuild it once they have drifted apart.
  const CGFloat contentsScale = self.layer.contentsScale;
  const GLint wantedWidth = self.bounds.size.width * contentsScale + 0.5;
  const GLint wantedHeight = self.bounds.size.height * contentsScale + 0.5;
  const BOOL sizeChanged = wantedWidth > 0 && wantedHeight > 0 &&
                           (wantedWidth != framebufferWidth || wantedHeight != framebufferHeight);

  if (framebufferResizeRequested || sizeChanged)
  {""",
)

print("2. the viewport covers the drawable whatever shape it is")
edit(
    IOS + "IOSEAGLView.mm",
    """    if(framebufferHeight > framebufferWidth) {
      glViewport(0, 0, framebufferHeight, framebufferWidth);
      glScissor(0, 0, framebufferHeight, framebufferWidth);
    }
    else
    {
      glViewport(0, 0, framebufferWidth, framebufferHeight);
      glScissor(0, 0, framebufferWidth, framebufferHeight);
    }""",
    """    // The drawable is not always wider than it is tall. A share of a screen, or
    // a folded device, hands us a portrait shaped one, so cover it as it is.
    glViewport(0, 0, framebufferWidth, framebufferHeight);
    glScissor(0, 0, framebufferWidth, framebufferHeight);""",
)

print("3. let the GL view follow its parent when the window is resized")
edit(
    IOS + "XBMCController.mm",
    """  [[IOSScreenManager sharedInstance] setView:m_glView];""",
    """  m_glView.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
  [[IOSScreenManager sharedInstance] setView:m_glView];""",
)

print("4. follow the window through every size the system gives it")
edit(
    IOS + "XBMCController.mm",
    """- (void)onXbmcAlive
{""",
    """- (void)viewWillTransitionToSize:(CGSize)size
       withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator
{
  [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];

  [coordinator
      animateAlongsideTransition:nil
                      completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
                        [self windowSizeDidChange];
                      }];
}
//--------------------------------------------------------------
- (void)viewDidLayoutSubviews
{
  [super viewDidLayoutSubviews];

  // Whichever callback the system used to change the window, it ends in a
  // layout pass, so this is the one place that catches every path: folding,
  // moving between the displays, and dragging the divider of a shared screen.
  // It costs a size comparison when nothing has moved.
  [self windowSizeDidChange];
}
//--------------------------------------------------------------
- (void)windowSizeDidChange
{
  // The window keeps its scene, but that scene's screen changes when the window
  // moves between the device's displays, and the scale can change with it, on
  // the same screen object. Follow the scale itself rather than the identity of
  // the screen, and ask for a drawable at the new scale when it moves.
  UIScreen* screen = self.view.window.windowScene.screen;
  if (!screen)
    screen = m_glView.currentScreen;
  const CGFloat wantedScale = [m_glView getScreenScale:screen];
  if (screen != m_glView.currentScreen || m_glView.layer.contentsScale != wantedScale)
  {
    [m_glView setScreen:screen withFrameBufferResize:NO];
    m_glView.framebufferResizeRequested = YES;
    [m_glView setNeedsLayout];
  }
  screenScale = wantedScale;

  const CGSize newSize = [self getScreenSize];
  if (newSize.width <= 0 || newSize.height <= 0)
    return;
  if (CGSizeEqualToSize(newSize, m_lastWindowSize))
    return;

  // Before Kodi is up there is nothing to tell, and startup reads the size for
  // itself. Leave the remembered size alone so the first real change still
  // counts as one.
  CWinSystemIOS* winSystem = dynamic_cast<CWinSystemIOS*>(CServiceBroker::GetWinSystem());
  if (!winSystem)
    return;

  m_lastWindowSize = newSize;
  [self setGUIInsetsFromMainThread:YES];

  // The insets are logged because they decide how much of the window the GUI
  // is allowed to paint, and a device can reserve more of it than a notch.
  const UIEdgeInsets insets = m_window.safeAreaInsets;
  CLog::Log(LOGDEBUG,
            "XBMCController: window size is now {:.0f} x {:.0f} at scale {:.1f}, safe area insets "
            "left {:.0f} right {:.0f} top {:.0f} bottom {:.0f}",
            newSize.width, newSize.height, screenScale, insets.left, insets.right, insets.top,
            insets.bottom);

  winSystem->OnWindowSizeChanged(newSize.width, newSize.height);
}
//--------------------------------------------------------------
- (void)onXbmcAlive
{""",
)

print("4b. keep running while visible but unfocused")
# A scene that is merely inactive is what a share of the screen looks like while
# the other app has focus. Pausing there froze the picture and paused playback
# the moment the other app was touched. The system only forbids drawing once the
# scene is in the background, so do the pausing there instead. This block is
# identical in upstream's scene delegate and in the port for older branches.
edit(
    IOS + "XBMCApplication.mm",
    """- (void)sceneWillResignActive:(UIScene*)scene
{
  PRINT_SIGNATURE();

  [g_xbmcController pauseAnimation];
  [g_xbmcController becomeInactive];
}

- (void)sceneDidBecomeActive:(UIScene*)scene
{
  PRINT_SIGNATURE();

  [g_xbmcController resumeAnimation];
  [g_xbmcController enterForeground];
}

- (void)sceneDidEnterBackground:(UIScene*)scene
{
  PRINT_SIGNATURE();

  if (UIApplication.sharedApplication.applicationState == UIApplicationStateBackground)
  {
    // the app is turn into background, not in by screen lock which has app state inactive.
    [g_xbmcController enterBackground];
  }
}""",
    """- (void)sceneWillEnterForeground:(UIScene*)scene
{
  PRINT_SIGNATURE();

  [g_xbmcController resumeAnimation];
}

- (void)sceneDidBecomeActive:(UIScene*)scene
{
  PRINT_SIGNATURE();

  [g_xbmcController resumeAnimation];
  [g_xbmcController enterForeground];
}

- (void)sceneDidEnterBackground:(UIScene*)scene
{
  PRINT_SIGNATURE();

  // Stop drawing before this returns: the system does not allow it once the
  // scene is in the background. Resigning active is not enough of a reason,
  // that is also what sharing the screen looks like while the other app has
  // focus, and Kodi should keep playing through that.
  [g_xbmcController pauseAnimation];

  if (UIApplication.sharedApplication.applicationState == UIApplicationStateBackground)
  {
    // the app is turn into background, not in by screen lock which has app state inactive.
    [g_xbmcController becomeInactive];
    [g_xbmcController enterBackground];
  }
}""",
)

print("4c. the size the controller last reported, and a way in from the scene")
edit(
    IOS + "XBMCController.h",
    """  bool nativeKeyboardActive;
}""",
    """  bool nativeKeyboardActive;

  CGSize m_lastWindowSize;
}""",
)
edit(
    IOS + "XBMCController.h",
    "- (void) enterForeground;",
    """- (void) enterForeground;
- (void) windowSizeDidChange;""",
)

print("4d. the scene reports geometry changes too")
# The scene delegate hears about geometry directly, without depending on the
# window reaching a view controller transition. The header documents this one
# as always called when a scene moves between screens, which is what folding
# the device does. The older didUpdateCoordinateSpace: callback says the same
# thing but was deprecated in iOS 26 in favour of this.
edit(
    IOS + "XBMCApplication.mm",
    """- (void)sceneDidBecomeActive:(UIScene*)scene""",
    """- (void)windowScene:(UIWindowScene*)windowScene
    didUpdateEffectiveGeometry:(UIWindowSceneGeometry*)previousEffectiveGeometry
    API_AVAILABLE(ios(26.0))
{
  PRINT_SIGNATURE();

  [g_xbmcController windowSizeDidChange];
}

- (void)sceneDidBecomeActive:(UIScene*)scene""",
)

print("5. the windowing system entry point")
edit(
    WIN + "WinSystemIOS.h",
    """  void OnAppFocusChange(bool focus);""",
    """  void OnAppFocusChange(bool focus);
  void OnWindowSizeChanged(int width, int height);""",
)
edit(
    WIN + "WinSystemIOS.mm",
    """#include "ServiceBroker.h\"""",
    """#include "ServiceBroker.h"

#include "messaging/ApplicationMessenger.h\"""",
)
edit(
    WIN + "WinSystemIOS.mm",
    """void CWinSystemIOS::UpdateResolutions()""",
    """void CWinSystemIOS::OnWindowSizeChanged(int width, int height)
{
  if (width <= 0 || height <= 0)
    return;

  // While the output sits on an external screen, that screen's mode drives the
  // resolution and the window on the device does not.
  if (GetDisplayIndexFromSettings() != 0)
    return;

  if (m_internalTouchscreenResolutionWidth == width &&
      m_internalTouchscreenResolutionHeight == height)
    return;

  CLog::Log(LOGDEBUG, "CWinSystemIOS::OnWindowSizeChanged: {} x {} -> {} x {}",
            m_internalTouchscreenResolutionWidth, m_internalTouchscreenResolutionHeight, width,
            height);

  // This is the cached device screen size that GetScreenResolution hands out,
  // and it was only ever filled in once, at startup.
  m_internalTouchscreenResolutionWidth = width;
  m_internalTouchscreenResolutionHeight = height;

  // The device screen carries no mode list of its own. RES_DESKTOP is what the
  // GUI follows, so refresh it before asking the application to apply it.
  int w = 0;
  int h = 0;
  double fps = 0.0;
  if (GetScreenResolution(&w, &h, &fps, 0))
    UpdateDesktopResolution(CDisplaySettings::GetInstance().GetResolutionInfo(RES_DESKTOP),
                            CONST_TOUCHSCREEN, w, h, fps, 0);

  // Nothing applies the new desktop resolution on its own. A resize event
  // would reach ForceFullScreen, which no windowing backend implements, so it
  // would be dropped. This message is what a resolution change in the settings
  // goes through. Post it rather than send it: the switch can call back into
  // this thread and waits for it, and this runs on it.
  CServiceBroker::GetAppMessenger()->PostMsg(TMSG_SETVIDEORESOLUTION, RES_DESKTOP, 1);
}

void CWinSystemIOS::UpdateResolutions()""",
)

print("6. ask the system to keep its windowing controls out of the way")
# Kodi draws every pixel of its interface itself and has no system bars, so the
# controls the system puts in a resizable scene take space it would otherwise
# paint. Minimal is the smallest the system offers.
edit(
    IOS + "XBMCApplication.mm",
    """- (void)sceneWillEnterForeground:(UIScene*)scene""",
    """- (UISceneWindowingControlStyle*)preferredWindowingControlStyleForScene:
    (UIWindowScene*)windowScene API_AVAILABLE(ios(26.0))
{
  return UISceneWindowingControlStyle.minimalStyle;
}

- (void)sceneWillEnterForeground:(UIScene*)scene""",
)

# UIRequiresFullScreen is deliberately left in place. On iOS 27 it no longer
# opts an app out of resizing: it asks for discrete resizing, where the system
# moves the scene to a screen configuration matching each new size, so a
# renderer like this one keeps drawing at full quality instead of being scaled
# into whatever rectangle it is handed. That is what Apple tells games to do,
# and Kodi is a renderer of the same shape.

print(f"\napplied {len(applied)} edits across {len(set(applied))} files")
