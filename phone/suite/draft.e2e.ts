import { test } from "@e2e-dev/mobile";
import { expect } from "e2e";
import { iosBundle, iosLaunchArguments } from "./ios.ts";

test(
  "Return inserts a newline without sending the draft",
  { platforms: ["ios"] },
  async ({ app, context, screen }) => {
    await app.open({
      restart: true,
      launchArguments: iosLaunchArguments("chat"),
    });
    try {
      await expect.poll(async () => (await context.foregroundApp()).bundleId).toBe(iosBundle);
      await expect(screen.getByTestId("RootTabs.Ready")).toHaveValue("ready:chat", {
        timeout: 8_000,
      });

      const input = screen.getByTestId("chat-message-input");
      await expect(input).toBeVisible();
      await screen.getByText("Message Molty").tap();
      await expect(input).toBeFocused();
      await input.pressSequentially("first line\nsecond line");
      await expect(input).toHaveValue("first line\nsecond line");
      await expect(screen.getByTestId("chat-send-message")).toBeVisible({ timeout: 3_000 });
      await expect(
        screen.locator("role=text").filter({ hasText: /^first line\s+second line$/ }),
      ).toHaveCount(0);
      await screen.screenshot("chat-composer-return");
    } finally {
      await app.close();
    }
  },
);
