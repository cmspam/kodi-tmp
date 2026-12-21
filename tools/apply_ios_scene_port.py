#!/usr/bin/env python3
"""Port the iOS UIScene lifecycle onto a Kodi branch that predates it.

Upstream PR 30958 adopts the scene lifecycle on master, and cherry-picks onto
the 22.x branch unchanged, but 21.x (Omega) is too far back: its app delegate
owns the controller and builds the window from a frame and a screen. This
reproduces the same change against that older shape.

UIKit refuses to launch anything linked against the iOS 27 SDK that has not
adopted scenes, so without this an Omega build traps at startup.

Usage: apply_ios_scene_port.py <path to kodi checkout>
"""
import pathlib
import sys

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
IOS = "xbmc/platform/darwin/ios/"


def edit(rel: str, old: str, new: str) -> None:
    path = root / rel
    if not path.exists():
        sys.exit(f"missing file: {rel}")
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"ANCHOR {text.count(old)}x in {rel}, expected 1\n--- looked for ---\n{old}")
    path.write_text(text.replace(old, new, 1))
    print(f"  patched: {rel}")


SCENE_DELEGATE = """@implementation XBMCSceneDelegate

- (void)scene:(UIScene*)scene
    willConnectToSession:(UISceneSession*)session
                 options:(UISceneConnectionOptions*)connectionOptions
{
  PRINT_SIGNATURE();

  if (![scene isKindOfClass:UIWindowScene.class])
    return;

  auto windowScene = static_cast<UIWindowScene*>(scene);
  // UIKit can disconnect the scene in the background and reconnect it later.
  // Kodi keeps running meanwhile, so reuse its controller.
  if (g_xbmcController)
    g_xbmcController.view.window.windowScene = windowScene;
  else
    g_xbmcController = [[XBMCController alloc] initWithWindowScene:windowScene];
  [g_xbmcController startAnimation];
}

- (void)sceneWillResignActive:(UIScene*)scene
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
}

@end

@implementation XBMCApplicationDelegate"""

SCENE_MANIFEST = """\t<key>UIApplicationSceneManifest</key>
\t<dict>
\t\t<key>UIApplicationSupportsMultipleScenes</key>
\t\t<false/>
\t\t<key>UISceneConfigurations</key>
\t\t<dict>
\t\t\t<key>UIWindowSceneSessionRoleApplication</key>
\t\t\t<array>
\t\t\t\t<dict>
\t\t\t\t\t<key>UISceneConfigurationName</key>
\t\t\t\t\t<string>Default Configuration</string>
\t\t\t\t\t<key>UISceneDelegateClassName</key>
\t\t\t\t\t<string>XBMCSceneDelegate</string>
\t\t\t\t</dict>
\t\t\t</array>
\t\t</dict>
\t</dict>
\t<key>UILaunchStoryboardName</key>"""

print("1. declare the scene delegate")
edit(
    IOS + "XBMCApplication.h",
    """@interface XBMCApplicationDelegate : UIResponder <UIApplicationDelegate>
@end""",
    """@interface XBMCApplicationDelegate : UIResponder <UIApplicationDelegate>
@end

@interface XBMCSceneDelegate : UIResponder <UIWindowSceneDelegate>
@end""",
)

print("2. the controller is owned by the scene now, not by the app delegate")
edit(
    IOS + "XBMCApplication.mm",
    """@implementation XBMCApplicationDelegate
{
  XBMCController* m_xbmcController;
}""",
    """@implementation XBMCApplicationDelegate""",
)

print("3. UIKit asks the scene about orientation, not the application")
edit(
    IOS + "XBMCApplication.mm",
    """// - iOS6 rotation API - will be called on iOS7 runtime!--------
// - on iOS7 first application is asked for supported orientation
// - then the controller of the current view is asked for supported orientation
// - if both say OK - rotation is allowed
- (NSUInteger)application:(UIApplication *)application supportedInterfaceOrientationsForWindow:(UIWindow *)window
{
  return [[window rootViewController] supportedInterfaceOrientations];
}

""",
    "",
)

print("4. move the activity callbacks to the scene")
edit(
    IOS + "XBMCApplication.mm",
    """- (void)applicationWillResignActive:(UIApplication *)application
{
  PRINT_SIGNATURE();

  [m_xbmcController pauseAnimation];
  [m_xbmcController becomeInactive];
}

- (void)applicationDidBecomeActive:(UIApplication *)application
{
  PRINT_SIGNATURE();

  [m_xbmcController resumeAnimation];
  [m_xbmcController enterForeground];
}

- (void)applicationDidEnterBackground:(UIApplication *)application
{
  PRINT_SIGNATURE();

  if (application.applicationState == UIApplicationStateBackground)
  {
    // the app is turn into background, not in by screen lock which has app state inactive.
    [m_xbmcController enterBackground];
  }
}

""",
    "",
)

edit(
    IOS + "XBMCApplication.mm",
    """- (void)applicationWillEnterForeground:(UIApplication *)application
{
  PRINT_SIGNATURE();
}

""",
    "",
)

edit(IOS + "XBMCApplication.mm", "  [m_xbmcController stopAnimation];", "  [g_xbmcController stopAnimation];")

print("5. the scene creates the controller, so launching no longer does")
edit(
    IOS + "XBMCApplication.mm",
    """  [[UIDevice currentDevice] setBatteryMonitoringEnabled:YES];
  UIScreen *currentScreen = [UIScreen mainScreen];

  m_xbmcController = [[XBMCController alloc] initWithFrame: [currentScreen bounds] withScreen:currentScreen];
  [m_xbmcController startAnimation];
  [self registerScreenNotifications:YES];""",
    """  [[UIDevice currentDevice] setBatteryMonitoringEnabled:YES];
  [self registerScreenNotifications:YES];""",
)

print("6. add the scene delegate itself")
edit(IOS + "XBMCApplication.mm", "@implementation XBMCApplicationDelegate", SCENE_DELEGATE)

print("7. build the window from the scene")
edit(
    IOS + "XBMCController.h",
    "- (id)   initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen;",
    "- (id)initWithWindowScene:(UIWindowScene*)windowScene;",
)
edit(
    IOS + "XBMCController.mm",
    "- (id)initWithFrame:(CGRect)frame withScreen:(UIScreen *)screen",
    "- (id)initWithWindowScene:(UIWindowScene*)windowScene",
)
edit(
    IOS + "XBMCController.mm",
    """  m_window = [[UIWindow alloc] initWithFrame:frame];
  [m_window setRootViewController:self];
  m_window.screen = screen;""",
    """  m_window = [[UIWindow alloc] initWithWindowScene:windowScene];
  [m_window setRootViewController:self];""",
)

print("8. declare the scene in the bundle")
edit(IOS + "Info.plist.in", "\t<key>UILaunchStoryboardName</key>", SCENE_MANIFEST)

print("\nscene port applied")
