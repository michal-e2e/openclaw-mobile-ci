import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { once } from "node:events";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { applyMockOpenAiModelConfig } from "../../scripts/e2e/lib/fixtures/mock-openai-config.mjs";
import { readMockUserText } from "../../scripts/e2e/lib/mock-inference-facts.ts";
import { stripInboundMetadata } from "../../src/auto-reply/reply/strip-inbound-meta.ts";
import { callGateway } from "../../src/gateway/call.ts";
import { runtimeProcessEntrypoints } from "../../src/infra/runtime-process-entrypoints.ts";
import { resolveRuntimeWorkerUrl } from "../../src/infra/runtime-worker-url.ts";
import { bindInheritedNativeProcessOwner } from "../../src/process/supervisor/inherited-process-lineage.ts";
import { createOpenClawTestInstance } from "../helpers/openclaw-test-instance.ts";
import { runQaGatewayFixture } from "../helpers/qa-gateway-cleanup.ts";

assert.equal(process.argv.length, 5, "Expected platform, device and debug build path");
const [platform, device, build] = process.argv.slice(2);
assert(platform === "ios" || platform === "android");
assert((platform === "ios" ? /^[a-f0-9-]{36}$/i : /^emulator-\d+$/).test(device));
assert(build.endsWith(platform === "ios" ? ".app" : ".apk"));

// Linux requires the compiled process owner, without the launcher's TypeScript loader.
if (process.platform === "linux") {
  bindInheritedNativeProcessOwner(
    resolveRuntimeWorkerUrl({
      ...runtimeProcessEntrypoints.serviceChildGroupAnchor,
      root: process.cwd(),
    }).href,
  );
}
process.umask(0o077);
const root = await mkdtemp(path.join(tmpdir(), "mobile-gateway-"));
const output = path.join(import.meta.dirname, ".e2e", "results-" + randomUUID());
const log = path.join(root, "requests.jsonl");
const control = path.join(root, "control.json");
const sequence = randomUUID().slice(0, 6).toUpperCase();
const prompt = (label) =>
  "Reply exactly with OPENCLAW_E2E_" + label + "_" + sequence + " and no other text.";
const env = { PATH: process.env.PATH, LANG: "en_US.UTF-8", TMPDIR: root };
const adb = (...args) => execFileSync("adb", ["-s", device, "reverse", ...args]);
const abort = new AbortController();
process.once("SIGINT", () => abort.abort());
process.once("SIGTERM", () => abort.abort());

async function verifyRequests() {
  const requests = (await readFile(log, "utf8"))
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line))
    .filter((entry) => entry.path === "/v1/responses")
    .map((entry) => JSON.parse(entry.body))
    .filter((body) => body.model === "mobile-e2e");
  const labels = ["PREFLIGHT", "ONE", "TWO", "BACK"];
  assert.equal(requests.length, labels.length);
  for (const [index, body] of requests.entries()) {
    const text = body.input.map(readMockUserText).findLast((item) => item !== undefined);
    assert(
      text && stripInboundMetadata(text).trim() === prompt(labels[index]),
      "Unexpected chat request order",
    );
  }
}

let gateway, provider, port;
await runQaGatewayFixture(
  async () => {
    await writeFile(
      control,
      JSON.stringify({ models: { "mobile-utility": { text: "Synthetic utility result" } } }),
    );
    provider = spawn(process.execPath, ["scripts/e2e/mock-openai-server.mjs"], {
      env: {
        ...env,
        MOCK_BIND_HOST: "127.0.0.1",
        MOCK_PORT: "0",
        MOCK_REQUEST_LOG: log,
        MOCK_RESPONSE_CONTROL: control,
      },
      stdio: ["ignore", "pipe", "ignore"],
    });
    const mockPort = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Provider startup timeout")), 30_000);
      timer.unref();
      let startup = "";
      provider.stdout.on("data", (chunk) => {
        startup += chunk;
        const match = /mock-openai listening on (\d+)\r?\n/.exec(startup);
        if (match) {
          clearTimeout(timer);
          resolve(Number(match[1]));
        }
      });
      provider.once("error", reject);
      provider.once("exit", () => reject(new Error("Provider exited")));
    });
    const config = {
      cron: { enabled: false },
      plugins: { allow: ["openai"], slots: { memory: "none" } },
    };
    applyMockOpenAiModelConfig(config, {
      mockPort,
      modelRef: "openai/mobile-e2e",
      utilityModelRef: "openai/mobile-utility",
    });
    gateway = await createOpenClawTestInstance({
      name: "mobile-gateway",
      cwd: process.cwd(),
      config,
      signal: abort.signal,
      startTimeoutMs: 180_000,
      env: {
        ...Object.fromEntries(
          Object.keys(process.env)
            .filter(
              (key) =>
                !/^(HOME|PATH|TMPDIR|LANG|USER|LOGNAME|SHELL|USERPROFILE|OPENCLAW_(HOME|STATE_DIR|CONFIG_PATH|AGENT_DIR))$/.test(
                  key,
                ),
            )
            .map((key) => [key, undefined]),
        ),
        OPENCLAW_TEST_MINIMAL_GATEWAY: "0",
        OPENCLAW_SKIP_CHANNELS: "0",
        OPENCLAW_SKIP_PROVIDERS: "0",
        OPENAI_API_KEY: "local-synthetic-key",
      },
    });
    await gateway.startGateway();
    const rpc = (method, params) =>
      callGateway({
        method,
        params,
        url: gateway.url,
        config: {},
        configPath: gateway.configPath,
        token: gateway.gatewayToken,
        ignoreEnvUrlOverride: true,
        deviceIdentity: null,
        sharedStateMode: "read-only",
        timeoutMs: 110_000,
      });
    const sessionKey = "agent:main:preflight-" + sequence;
    const { runId } = await rpc("chat.send", {
      sessionKey,
      message: prompt("PREFLIGHT"),
      idempotencyKey: randomUUID(),
    });
    const completion = await rpc("agent.wait", { runId, timeoutMs: 90_000 });
    assert.equal(completion.status, "ok");
    const { messages } = await rpc("chat.history", { sessionKey, limit: 5 });
    const reply = messages.findLast((message) => message.role === "assistant");
    assert(
      reply?.content.some((part) => part.text?.trim() === "OPENCLAW_E2E_PREFLIGHT_" + sequence),
      "Expected the scripted Gateway reply before pairing",
    );
    if (platform === "android") {
      const target = "tcp:" + gateway.port;
      adb("--no-rebind", target, target);
      port = target;
    }
    const { setupCode } = await rpc("device.pair.setupCode", {
      publicUrl: gateway.url,
      includeQr: false,
    });
    assert(setupCode);
    const child = spawn(
      process.execPath,
      [
        "node_modules/e2e/dist/cli/bin.js",
        "run",
        "--target",
        platform,
        "--device",
        device,
        "--output",
        output,
      ],
      {
        cwd: import.meta.dirname,
        signal: abort.signal,
        env: {
          ...env,
          HOME: process.env.HOME,
          ANDROID_HOME: process.env.ANDROID_HOME,
          E2E_TELEMETRY_DISABLED: "1",
          OC_PLATFORM: platform,
          OC_DEVICE: device,
          OC_BUILD: path.resolve(build),
          OC_REQUEST_LOG: log,
          OC_SEQUENCE: sequence,
          E2E_SECRET_SETUP: setupCode,
        },
        stdio: ["ignore", "inherit", "inherit"],
      },
    );
    const [exit] = await once(child, "close");
    if (exit === 0) {
      await verifyRequests();
      console.log("Verified all three chat requests in order, each exactly once.");
    } else {
      process.exitCode = exit ?? 1;
    }
  },
  () => {
    if (port) {
      adb("--remove", port);
    }
  },
  () => gateway?.cleanup(),
  async () => {
    if (provider?.exitCode === null && !provider.signalCode) {
      const exited = once(provider, "exit");
      provider.kill();
      await exited;
    }
  },
  () => rm(output, { recursive: true, force: true }),
  () => rm(root, { recursive: true, force: true }),
);
