import { mobile } from "@e2e-dev/mobile";
import type { E2EConfig } from "e2e";
import { iosBundle, iosLaunchArguments } from "./ios.ts";

const ios = process.env.OC_IOS_DEVICE;
const android = process.env.OC_ANDROID_DEVICE;
if (process.env.E2E_DEVICE || Boolean(ios) === Boolean(android)) {
  throw new Error("Use one dedicated simulator or emulator without an E2E_DEVICE override.");
}
if (ios && !/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(ios)) {
  throw new Error("OC_IOS_DEVICE must name the disposable simulator.");
}
if (android && !/^emulator-\d+$/.test(android)) {
  throw new Error("OC_ANDROID_DEVICE must name the disposable emulator.");
}

export default {
  projectId: "openclaw.mobile",
  tests: "*.e2e.ts",
  workers: 1,
  retries: 0,
  actionTimeout: 8_000,
  targets: [
    ios
      ? {
          name: "ios",
          engine: mobile({ platform: "ios", device: ios }),
          app: { bundleId: iosBundle, launchArguments: iosLaunchArguments("sessions") },
        }
      : {
          name: "android",
          engine: mobile({ platform: "android", device: android }),
          app: {
            bundleId: "ai.openclaw.app.debug",
            launchArguments: {
              "openclaw.screenshotMode": true,
              "openclaw.screenshotScene": "home",
            },
          },
        },
  ],
} satisfies E2EConfig;
