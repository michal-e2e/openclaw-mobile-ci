export const iosBundle = "ai.openclawfoundation.app.debug";

export function iosLaunchArguments(destination: "sessions" | "chat") {
  return [
    "-FASTLANE_SNAPSHOT",
    "YES",
    "-ui_testing",
    "--openclaw-initial-tab",
    destination === "sessions" ? "control" : "chat",
    "--openclaw-initial-destination",
    destination,
    "--openclaw-sidebar-visibility",
    "hidden",
    "--openclaw-ui-test-readiness",
    "--openclaw-screenshot-mode",
    "--openclaw-appearance",
    "dark",
  ];
}
