import { mobile } from "@e2e-dev/mobile";
import type { E2EConfig } from "e2e";

const { OC_PLATFORM: platform, OC_DEVICE: device, OC_BUILD: appPath } = process.env;
if ((platform !== "android" && platform !== "ios") || !device || !appPath) {
  throw new Error("Use the mobile Gateway launcher with a dedicated debug device.");
}

export default {
  projectId: "openclaw.mobile.gateway",
  tests: "gateway.e2e.mts",
  workers: 1,
  retries: 0,
  video: "off",
  trace: "off",
  secrets: { setup: undefined, buildPath: appPath },
  actionTimeout: 45_000,
  assertionTimeout: 30_000,
  targets: [
    {
      name: platform,
      engine: mobile({ platform, device }),
      app: {
        appPath,
        bundleId: platform === "ios" ? "ai.openclawfoundation.app.debug" : "ai.openclaw.app.debug",
      },
    },
  ],
} satisfies E2EConfig;
