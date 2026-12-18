import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "@e2e-dev/mobile";
import { expect, secrets } from "e2e";

test(
  "pair with a local Gateway and resume chat after restart",
  { timeout: 300_000 },
  async ({ app, device, screen, platform }) => {
    const ios = platform === "ios";
    const sequence = process.env.OC_SEQUENCE;
    if (!sequence || !/^[A-F0-9]{6}$/.test(sequence)) {
      throw new Error("Missing run identity");
    }
    const bundle = ios ? "ai.openclawfoundation.app.debug" : "ai.openclaw.app.debug";
    const chat = ["--openclaw-initial-tab", "chat", "--openclaw-initial-destination", "chat"];
    const next = screen.getByText(/^Continue$/);
    const menu = screen.getByLabel("Show Sidebar");
    const composer = ios ? screen.getByTestId("chat-message-input") : screen.getByRole("textbox");
    const send = ios ? screen.getByTestId("chat-send-message") : screen.getByLabel("Send");
    const working = ios ? screen.getByTestId("chat-working-status") : screen.getByLabel("Stop");
    const marker = (name: string) => "OPENCLAW_E2E_" + name + "_" + sequence;
    const answer = (text: string) =>
      screen.getByText(new RegExp("^" + text + "$"), { visible: true });

    const prompt = (label: string) => "Reply exactly with " + marker(label) + " and no other text.";

    async function sendMessage(label: "ONE" | "TWO" | "BACK") {
      await expect(composer).toBeEnabled({ timeout: 30_000 });
      await composer.tap();
      await composer.fill(prompt(label));
      if (!ios && (await device.isKeyboardShown())) {
        await device.dismissKeyboard();
      }
      await expect(composer).toHaveValue(prompt(label));
      await expect(send).toBeEnabled();
      if (label === "BACK") {
        const log = process.env.OC_REQUEST_LOG;
        assert(log);
        const requests = readFileSync(log, "utf8")
          .trim()
          .split("\n")
          .map((line) => JSON.parse(line));
        const main = requests.filter(
          (r) => r.path === "/v1/responses" && JSON.parse(r.body).model === "mobile-e2e",
        );
        assert.equal(main.length, 3, "Expected only preflight and two messages before Send");
      }
      await send.tap();
      await expect(composer).toHaveValue("");
      await expect(screen.getByText(prompt(label))).toBeVisible();
      await expect(answer(marker(label))).toHaveCount(1, { timeout: 60_000 });
      await expect(working).toHaveCount(0, { timeout: 15_000 });
    }

    await device.installApp(undefined, { reinstall: await device.isAppInstalled(bundle) });
    if (ios) {
      await device.openApp(bundle, {
        relaunch: true,
        launchArguments: [
          "--openclaw-reset-onboarding",
          ...chat,
          "-AppleLanguages",
          "(en)",
          "-AppleLocale",
          "en_US",
        ],
      });
    } else {
      await app.open();
    }
    try {
      await next.tap();
      if (ios) {
        if (await screen.getByText(/local network/i).isVisible()) {
          await screen.getByText(/^Allow$/).tap();
        }
        await screen.getByText("Connect Manually").tap();
      } else {
        await screen.getByText("Scan QR or setup code").tap();
        await screen.getByText("Enter setup code").tap();
      }
      const field = ios
        ? screen.getByRole("textbox", "Enter setup code")
        : screen.getByRole("textbox");
      await field.fill(secrets.get("setup"));
      if (!ios && (await device.isKeyboardShown())) {
        await device.dismissKeyboard();
      }
      await screen.getByText(ios ? "Apply" : "Use setup code").tap();
      if (ios) {
        await screen.getByTestId("Onboarding.SetupLink.Connect").tap();
        await expect(screen.getByTestId("chat-composer-surface")).toBeVisible({ timeout: 45_000 });
      } else {
        await expect(screen.getByText("Connect to this Gateway?")).toBeVisible();
        await screen.getByText(/^Connect$/).tap();
        await expect(screen.getByText("Gateway paired", { visible: true }).first()).toBeVisible({
          timeout: 60_000,
        });
        await next.tap();
        const approve = screen.getByText("Approve access and continue");
        for (let i = 0; i < 4; i++) {
          await expect(menu.or(approve).or(next).first()).toBeVisible({ timeout: 30_000 });
          if (await menu.isVisible()) {
            break;
          }
          await ((await approve.isVisible()) ? approve : next).tap();
        }
        await menu.tap();
        await screen.getByText(/^Overview$/).tap();
        await expect(screen.getByText(/^Online$/, { visible: true }).first()).toBeVisible({
          timeout: 30_000,
        });
        await menu.tap();
        await screen.getByText(/^Home$/).tap();
      }
      await sendMessage("ONE");
      await sendMessage("TWO");

      await device.closeApp();
      await device.openApp(bundle, ios ? { launchArguments: chat } : {});
      if (!ios) {
        await menu.tap();
        await screen.getByText(/^Home$/).tap();
      }
      await expect(answer(marker("TWO"))).toHaveCount(1, { timeout: 30_000 });
      await expect(next).toHaveCount(0);
      await expect(
        screen.getByText(ios ? "Connect Manually" : "Scan QR or setup code"),
      ).toHaveCount(0);
      await expect(composer).toBeEnabled();
      await expect(composer).toHaveValue("");

      await sendMessage("BACK");
    } finally {
      await device.closeApp();
    }
  },
);
