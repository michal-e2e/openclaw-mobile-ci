import { test } from "@e2e-dev/mobile";
import { expect } from "e2e";
import { iosBundle } from "./ios.ts";

test("closing Settings returns to the conversation list", async ({ app, context, screen }) => {
  const ios = context.platform === "ios";
  const showSidebar = ios
    ? screen.getByTestId("RootTabs.Sidebar.Show")
    : screen.getByLabel("Show Sidebar");
  const drawer = ios
    ? screen.getByTestId("RootTabs.Sidebar.Destination.sessions")
    : screen.getByLabel("Hide Sidebar");
  const conversations = ios
    ? screen.locator('role=text label="Sessions"')
    : screen.getByLabel("Focus thread search");
  const dismiss = screen.locator("id=RootTabs.Sidebar.Hide hittable=true");
  const settings = ios
    ? screen.getByTestId("SettingsHub.Native")
    : screen.getByLabel("Search settings");

  if (ios) {
    expect(await app.isInstalled()).toBe(true);
    await context.storage.clear();
  }
  await app.open();
  try {
    if (ios) {
      await expect.poll(async () => (await context.foregroundApp()).bundleId).toBe(iosBundle);
      await expect(screen.getByTestId("RootTabs.Ready")).toHaveValue("ready:sessions", {
        timeout: 8_000,
      });
    } else {
      await expect(screen.getByText("Overview")).toBeVisible();
      await showSidebar.tap();
      await expect(drawer).toBeVisible();
      await screen.getByText("Threads").tap();
      await expect(drawer).toHaveCount(0);
    }
    await expect(conversations).toBeVisible();
    const filter = screen.getByTestId("Sessions.StatusScope");
    if (ios) {
      await expect(filter).toBeVisible();
      await expect(screen.locator("id=RootTabs.Sidebar.Show hittable=true")).toBeVisible();
      await screen.swipe({
        from: { x: "1%", y: "50%" },
        to: { x: "78%", y: "50%" },
        duration: 550,
      });
    } else {
      await showSidebar.tap();
    }
    await expect(drawer).toBeVisible();
    if (ios) {
      await expect(dismiss).toBeVisible();
      const button = screen.locator("id=RootTabs.Sidebar.Destination.settings hittable=true");
      await expect(button).toBeEnabled();
      const box = await button.boundingBox();
      if (!box) {
        throw new Error("Missing Settings bounds");
      }
      await button.tap({ position: { x: box.width / 2, y: box.height / 2 } });
    } else {
      await screen.getByLabel("Settings").tap();
    }
    await expect(settings).toBeVisible();

    if (ios) {
      await screen.getByTestId("SettingsHub.Close").tap();
    } else {
      await expect(drawer).toHaveCount(0);
      await screen.back();
    }
    await expect(settings).toHaveCount(0);
    if (ios) {
      await expect(dismiss).toBeVisible();
      await dismiss.tap();
      await expect(drawer).toHaveCount(0);
      await expect(filter).toBeVisible();
    }
    await expect(conversations).toBeVisible();
    if (ios) {
      await expect(screen.locator('role=text label="Sessions" hittable=true')).toBeVisible();
    } else {
      await showSidebar.tap();
      await expect(
        screen.locator("selected=true").filter({ has: screen.getByText("Threads") }),
      ).toBeVisible();
    }
  } finally {
    await app.close();
  }
});
