"""Observe only the two pinned chat files. Never print Node or driver output."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

PINS = {
    "run.mjs": "20cc7987d6a4e506cdd9744e1439df8b4c34ce8bf7c336d147e5de3afaa24501",
    "gateway.e2e.mts": "2d745cf739d21236abf0fee1e7de90be7b4a2ae9ff8cd337d366246eee2bc5c6",
}
# Probes are inserted *before* original line numbers. Labels contain no runtime values.
GATEWAY = {
    18: "launcher", 73: "mock", 107: "create", 130: "start", 131: "listening",
    145: "preflight-send", 150: "preflight-wait", 152: "preflight-history",
    163: "issue-setup", 168: "driver-start", 198: "driver-wait",
    200: "verify-requests", 201: "verified", 207: "cleanup",
}
UI = {
    6: "suite", 10: "test", 29: "ready", 30: "focus", 31: "fill", 35: "check-text",
    36: "check-send", 38: "check-no-replay", 49: "send", 50: "check-clear",
    51: "check-prompt", 52: "check-reply", 53: "check-idle",
    56: "install", 58: "launch", 73: "continue", 75: "network-query", 76: "network-allow",
    78: "manual", 86: "setup-fill", 90: "setup-apply", 92: "connect", 93: "chat",
    117: "one", 118: "two", 120: "close", 121: "reopen", 126: "check-previous",
    127: "check-onboarding", 128: "check-manual", 131: "check-enabled",
    132: "check-empty", 134: "follow-up", 136: "close-final",
}
CODES = (
    "ERR_ASSERTION", "TEST_TIMEOUT", "ACTION_TIMEOUT", "ASSERTION_TIMEOUT",
    "ASSERTION_FAILED", "ENGINE_FAILURE", "LOCATOR_NOT_FOUND", "CONFIG_ERROR",
    "ACTION_FAILED", "OPERATION_TIMEOUT", "LOCATOR_AMBIGUOUS", "WORKER_CRASHED", "ECONNREFUSED", "ETIMEDOUT", "EPIPE", "ENOMEM",
)
PHASES = ("queue", "preflight", "provider", "tool_execution", "post_turn", "gateway_draining")
LABELS = {"phase-" + phase for phase in PHASES} | set(GATEWAY.values()) | set(UI.values()) | set(CODES) | {
    "first-not-observed", "first-once", "first-repeated", "request-log-unreadable",
    "request-order-mismatch", "preflight-only", "through-first", "through-second", "through-follow-up",
    "gateway-no-exit", "gateway-exited", "gateway-killed", "gateway-no-child",
    "provider-no-exit", "provider-exited", "provider-no-child",
    "ci-boot", "ci-booted", "wait-ok", "wait-pending", "wait-timeout", "wait-error", "wait-other", "setup-over-128",
    "setup-within-128", "driver-pass", "driver-fail", "no-report", "has-report",
    "timeout-text", "length-text", "device-text", "test-return", "provider-reached", "no-request-observed",
    "provider-started", "provider-not-started", "reply-snapshot", "transport-error", "missing-scope",
}
SUCCESS = b"Verified all three chat requests in order, each exactly once."


def instrument(name, raw):
    if hashlib.sha256(raw).hexdigest() != PINS[name]:
        raise ValueError("The test changed. Recheck each probe against the new revision.")
    launcher = name == "run.mjs"
    labels = GATEWAY if launcher else UI
    probe = {i: 'mark("' + label + '");' for i, label in labels.items()}
    if launcher:
        header = r'''import { appendFileSync } from "node:fs";
const eventFile = process.env.OC_CI_EVENTS;
const mark = (stage) => appendFileSync(eventFile, Date.now() + " " + stage + "\n");
'''
        probe[73] = """
mark("ci-boot");
const startDevice = spawn("/usr/bin/xcrun", ["simctl", "bootstatus", device, "-b"], {
  signal: abort.signal,
  stdio: "ignore",
});
const [bootExit] = await once(startDevice, "close");
assert.equal(bootExit, 0);
mark("ci-booted");
""" + probe[73]
        probe[151] = 'mark(["ok","timeout","error","pending"].includes(completion.status) ? "wait-" + completion.status : "wait-other");'
        probe[151] += """
if (completion.status !== "ok") {
  if (""" + str(list(PHASES)) + """.includes(completion.timeoutPhase)) mark("phase-" + completion.timeoutPhase);
  if (typeof completion.providerStarted === "boolean") mark(completion.providerStarted ? "provider-started" : "provider-not-started");
  if (completion.retryableTransportError) mark("transport-error");
  if (completion.missingScope) mark("missing-scope");
  if (completion.terminalReply) mark("reply-snapshot");
  const body = await readFile(log, "utf8").catch(() => "");
  mark(body.includes("OPENCLAW_E2E_PREFLIGHT_" + sequence) ? "provider-reached" : "no-request-observed");
}"""
        probe[168] = 'mark(setupCode.length > 128 ? "setup-over-128" : "setup-within-128"); ' + probe[168]
        probe[193] = "OC_CI_EVENTS: eventFile,"
        probe[199] = '''mark(exit === 0 ? "driver-pass" : "driver-fail");
if (exit !== 0) {
  try {
    const inputs = (await readFile(log, "utf8")).trim().split("\\n")
      .map(line => JSON.parse(line))
      .filter(entry => entry.path === "/v1/responses")
      .map(entry => JSON.parse(entry.body))
      .filter(body => body.model === "mobile-e2e")
      .map(body => body.input.map(readMockUserText).findLast(item => item !== undefined))
      .map(text => text && stripInboundMetadata(text).trim());
    const first = inputs.filter(input => input === prompt("ONE")).length;
    mark(first === 1 ? "first-once" : first === 0 ? "first-not-observed" : "first-repeated");
    const expected = ["PREFLIGHT", "ONE", "TWO", "BACK"].map(prompt);
    const last = ["preflight-only", "through-first", "through-second", "through-follow-up"];
    mark(inputs.length && inputs.every((text, i) => i < expected.length && text === expected[i])
      ? last[inputs.length - 1] : "request-order-mismatch");
  } catch {
    mark("request-log-unreadable");
  }
  const report = await readFile(path.join(output, "report.json"), "utf8").catch(() => "");
  mark(report ? "has-report" : "no-report");
  for (const code of ''' + str(list(CODES)) + ''') if (report.includes(code)) mark(code);
  if (/timed out|timeout exceeded/i.test(report)) mark("timeout-text");
  if (/128 (?:character|char)|text too long/i.test(report)) mark("length-text");
  if (/device unavailable|failed to (?:launch|boot)|device disconnected/i.test(report)) mark("device-text");
}'''
        probe[207] = """
const gw = gateway?.child;
mark(!gw ? "gateway-no-child" : gw.signalCode === "SIGKILL" ? "gateway-killed"
  : gw.exitCode !== null || gw.signalCode !== null ? "gateway-exited" : "gateway-no-exit");
mark(!provider ? "provider-no-child" : provider.exitCode !== null || provider.signalCode !== null
  ? "provider-exited" : "provider-no-exit");
""" + probe[207]
    else:
        header = r'''import { appendFileSync } from "node:fs";
const mark = (stage: string) => appendFileSync(process.env.OC_CI_EVENTS!, Date.now() + " " + stage + "\n");
'''
        probe[135] = 'mark("test-return");'
    out = [header]
    for i, line in enumerate(raw.decode("utf8").splitlines(keepends=True), 1):
        if i in probe:
            out.append(probe[i] + "\n")
        out.append(line)
    return "".join(out).encode("utf8")


def signals(raw):
    for code in CODES:
        if re.search(rb"(?<!\w)" + code.encode() + rb"(?!\w)", raw):
            yield code
    if re.search(rb"timed out|timeout exceeded", raw, re.I):
        yield "timeout-text"
    if re.search(rb"128 (?:character|char)|text too long", raw, re.I):
        yield "length-text"


def events(path, start):
    # Ignore partial writes. No raw input, message, file name or stack can reach stdout.
    for row in path.read_bytes().split(b"\n")[:-1]:
        match = re.fullmatch(rb"([0-9]{13}) ([a-zA-Z0-9_-]{1,30})", row)
        if match:
            label = match[2].decode("ascii")
            ms = int(match[1]) - start
            if label in LABELS and 0 <= ms <= 3_600_000:
                yield ms, label


def report_host():
    load = os.getloadavg()[0]
    print(f"HOST cores={os.cpu_count()} load1={load:.2f}", flush=True)
    if sys.platform == "darwin":
        result = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, check=False)
        found = re.search(rb"used = ([0-9]{1,8})[.][0-9]+M", result.stdout)
        if found:
            print("HOST swapMB=" + str(int(found[1])), flush=True)
        # Use only the second sample, representing the last second.
        sample = subprocess.run(["iostat", "-C", "-c", "2", "-w", "1"], capture_output=True, check=False)
        rows = sample.stdout.splitlines()
        if len(rows) >= 4:
            fields = rows[-1].split()
            if len(fields) >= 6 and fields[-4].isdigit() and int(fields[-4]) <= 100:
                print("HOST idlePercent1s=" + str(int(fields[-4])), flush=True)


def follow(child, event_file, start):
    seen = []
    next_sample = 0
    while True:
        finished = child.poll() is not None
        stages = list(events(event_file, start))
        for ms, label in stages[len(seen):]:
            print(f"STAGE {ms} {label}", flush=True)
        seen = stages
        if finished:
            return seen
        if time.monotonic() >= next_sample:
            report_host()
            next_sample = time.monotonic() + 30
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass


def verdict(returncode, raw, stages):
    verified = any(label == "verified" for _, label in stages)
    if returncode == 0 and SUCCESS in raw.splitlines() and verified:
        print("RESULT verified")
        return 0
    for code in signals(raw):
        print("SIGNAL " + code)
    print("RESULT failed")
    return returncode if 0 < returncode < 256 else 1


def observe(command, directory):
    originals = {name: (directory / name).read_bytes() for name in PINS}
    patched = {name: instrument(name, data) for name, data in originals.items()}
    with tempfile.TemporaryDirectory() as temp:
        event_file = Path(temp) / "events"
        event_file.touch(mode=0o600)
        log = Path(temp) / "private"
        start = time.time_ns() // 1_000_000
        try:
            for name, data in patched.items():
                (directory / name).write_bytes(data)
            with log.open("wb") as out:
                with subprocess.Popen(command, env=dict(os.environ, OC_CI_EVENTS=str(event_file)),
                                      stdout=out, stderr=subprocess.STDOUT) as child:
                    stages = follow(child, event_file, start)
            return verdict(child.returncode, log.read_bytes(), stages)
        finally:
            for name, data in originals.items():
                (directory / name).write_bytes(data)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(2)
    test = Path("test/mobile-gateway")
    sys.exit(observe(["node", "--import", "./scripts/tsx.mjs", str(test / "run.mjs"),
                      "ios", sys.argv[1], sys.argv[2]], test))
