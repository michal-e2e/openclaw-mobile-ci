"""Compare individual phone commands. Only derived, non-sensitive records leave this runner."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parent
IOS = "ai.openclawfoundation.app.debug"
ANDROID = "ai.openclaw.app.debug"
TEST = "ai.openclaw.app.ui.SettingsJourneyTest"
IOS_CASES = {
    "testChatComposerReturnInsertsNewlineWithoutSending": "draft",
    "testSessionsNavigateToSettingsThroughSidebar": "sessions",
}
STEPS = ["launch", "overview", "threads", "settings", "back", "selected"]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(file):
    h = hashlib.sha256()
    with file.open("rb") as f:
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def call(*args, timeout=90, data=None, cwd=None):
    result = subprocess.run(args, input=data, cwd=cwd, capture_output=True, text=True,
                            timeout=timeout, errors="replace")
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} {args[1]} exited {result.returncode}")
    return result.stdout.strip()


def measured(args, cwd, log, arm):
    arm["start"] = now()
    with log.open("xb") as out:
        start = time.perf_counter_ns()
        p = subprocess.Popen(args, cwd=cwd, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=out, stderr=subprocess.STDOUT)
        try:
            p.wait(timeout=360)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            arm["timeout"] = True
        arm["ms"] = round((time.perf_counter_ns() - start) / 1e6, 3)
    arm["end"] = now()
    arm["exit"] = p.returncode
    arm["logSHA"] = digest(log)


def xctest_rows(tree):
    def cases(nodes):
        for item in nodes:
            if item["nodeType"] == "Test Case":
                yield item
            yield from cases(item.get("children", []))
    rows = []
    for test in cases(tree["testNodes"]):
        name = test["name"].split("/")[-1].removesuffix("()")
        check("OpenClawSnapshotUITests/" in test["nodeIdentifier"], "unexpected XCTest suite")
        rows.append({"case": IOS_CASES[name], "passed": test["result"] == "Passed",
                     "ms": round(test["durationInSeconds"] * 1000, 3)})
    return rows


def report_rows(report):
    rows = []
    for item in report["run"]["results"]:
        if not item["selected"]:
            continue
        row = {"case": item["file"].split(".")[0], "attempts": len(item["attempts"]),
               "passed": item["status"] == "passed"}
        if item["attempts"]:
            a = item["attempts"][0]
            row["ms"] = a["durationMs"]
            row["steps"] = [[s["api"], s["status"], (s.get("source") or {}).get("line")]
                            for s in a["steps"]]
            if a.get("error"):
                row["error"] = a["error"].get("code")
        rows.append(row)
    return rows


def android_rows(output, proof):
    marks = [line.split() for line in proof.splitlines()]
    names = [name for name, _ in marks]
    times = [int(t) for _, t in marks]
    ok = (names == STEPS and times == sorted(times) and times[-1] > 0
          and TEST in output and "settingsReturnsToThreads" in output
          and re.search(r"OK \(1 test\)", output) is not None
          and "INSTRUMENTATION_CODE: -1" in output and "FAILURES!!!" not in output
          and "INSTRUMENTATION_FAILED" not in output
          and re.search(r"INSTRUMENTATION_STATUS_CODE: -[1234]", output) is None)
    return [{"case": "sessions", "passed": ok, "ms": times[-1] if times else None,
             "steps": names, "elapsedMs": times}]


def require_cases(platform, arm):
    expected = ["draft", "sessions"] if platform == "ios" else ["sessions"]
    check(arm["exit"] == 0 and not arm.get("timeout"), "test command failed")
    check(sorted(row["case"] for row in arm["rows"]) == expected, "case selection changed")
    for row in arm["rows"]:
        check(row["passed"] and row.get("attempts", 1) == 1 and row["ms"] > 0, "failed case")


class IPhone:
    def __init__(self, tmp):
        products = tmp / "phone-build/Build/Products"
        self.app = products / "Debug-iphonesimulator/OpenClaw.app"
        self.binary = self.app / "OpenClaw.debug.dylib"
        self.spec, = products.glob("*.xctestrun")
        self.id = None

    def boot(self, record):
        check(call("/usr/libexec/PlistBuddy", "-c", "Print :CFBundleIdentifier",
                   self.app / "Info.plist") == IOS, "iOS bundle mismatch")
        record["nativeSHA"] = digest(self.spec)
        record["xcode"] = call("xcodebuild", "-version")
        self.id = call("xcrun", "simctl", "create", "OpenClawPairs",
                       "com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro")
        os.environ["OC_IOS_DEVICE"] = self.id
        call("xcrun", "simctl", "bootstatus", self.id, "-b", timeout=360)
        device = json.loads(call("xcrun", "simctl", "list", "devices", "booted", "-j"))
        record["device"], = [runtime + "/" + d["deviceTypeIdentifier"]
                             for runtime, devices in device["devices"].items()
                             for d in devices if d["udid"] == self.id]
        record["deviceSHA"] = hashlib.sha256(self.id.encode()).hexdigest()

    def reset(self, first):
        if not first:
            call("xcrun", "simctl", "uninstall", self.id, IOS)
        call("xcrun", "simctl", "install", self.id, self.app)

    def installed(self):
        app = Path(call("xcrun", "simctl", "get_app_container", self.id, IOS, "app"))
        return digest(app / self.binary.name)

    def native(self, folder, arm):
        bundle = folder / "tests.xcresult"
        args = ["xcodebuild", "-xctestrun", self.spec, "-parallel-testing-enabled", "NO",
                "-destination", "platform=iOS Simulator,id=" + self.id,
                "-resultBundlePath", bundle, "-collect-test-diagnostics", "never"]
        args += ["-only-testing:OpenClawUITests/OpenClawSnapshotUITests/" + t for t in IOS_CASES]
        measured(args + ["test-without-building"], folder, folder / "native.log", arm)
        tree = json.loads(call("xcrun", "xcresulttool", "get", "test-results", "tests",
                               "--path", bundle))
        check([d["deviceId"] for d in tree["devices"]] == [self.id], "wrong iOS device")
        arm["rows"] = xctest_rows(tree)
        arm["receiptSHA"] = hashlib.sha256(json.dumps(tree, sort_keys=True).encode()).hexdigest()

    def close(self):
        if self.id:
            call("xcrun", "simctl", "delete", self.id)
            check(self.id not in call("xcrun", "simctl", "list", "devices", "-j"), "stale device")


class Android:
    def __init__(self, tmp):
        apks = Path("apps/android/app/build/outputs/apk")
        self.binary, = (apks / "play/debug").glob("*.apk")
        self.tests, = (apks / "androidTest/play/debug").glob("*.apk")
        self.device = "emulator-5580"
        self.adb = ["adb", "-s", self.device]
        self.tmp = tmp
        self.process = None

    def boot(self, record):
        record["nativeSHA"] = digest(self.tests)
        os.environ["OC_ANDROID_DEVICE"] = self.device
        image = "system-images;android-36;google_apis;x86_64"
        call("avdmanager", "create", "avd", "--name", "phone-e2e", "--device", "pixel_6",
             "--package", image, data="no\n")
        with (self.tmp / "emulator.log").open("wb") as log:
            self.process = subprocess.Popen([
                "emulator", "-avd", "phone-e2e", "-port", "5580", "-no-window", "-no-audio",
                "-no-boot-anim", "-no-snapshot", "-gpu", "swiftshader", "-cores", "2",
                "-memory", "2048", "-qemu", "-append",
                "vmw_vsock_virtio_transport_common.virtio_transport_max_vsock_pkt_buf_size=16384"
            ], stdout=log, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 300
        call(*self.adb, "wait-for-device", timeout=300)
        while call(*self.adb, "shell", "getprop", "sys.boot_completed") != "1":
            check(self.process.poll() is None and time.monotonic() < deadline, "boot timeout")
            time.sleep(1)
        check("phone-e2e" in call(*self.adb, "emu", "avd", "name").splitlines(), "wrong emulator")
        record["device"] = image + "/pixel_6"
        self.serial = call(*self.adb, "get-serialno")
        check(self.serial == self.device, "wrong adb serial")
        record["deviceSHA"] = hashlib.sha256(self.serial.encode()).hexdigest()
        record["osImage"] = call(*self.adb, "shell", "getprop", "ro.build.fingerprint")
        for package in [self.binary, self.tests]:
            check("Success" in call(*self.adb, "install", "-t", "-r", package), "install failed")

    def reset(self, first):
        call(*self.adb, "shell", "input", "keyevent", "224")
        call(*self.adb, "shell", "wm", "dismiss-keyguard")
        check(call(*self.adb, "shell", "pm", "clear", ANDROID) == "Success", "reset failed")

    def installed(self):
        check(self.process.poll() is None and call(*self.adb, "get-serialno") == self.serial,
              "emulator changed")
        path = call(*self.adb, "shell", "pm", "path", ANDROID)
        check(path.startswith("package:") and path.endswith("/base.apk") and "\n" not in path,
              "wrong APK")
        return call(*self.adb, "shell", "sha256sum", path[8:]).split()[0]

    def native(self, folder, arm):
        log = folder / "native.log"
        measured(self.adb + ["shell", "am", "instrument", "-w", "-r", "-e", "class",
                  TEST + "#settingsReturnsToThreads",
                  ANDROID + ".test/androidx.test.runner.AndroidJUnitRunner"], folder, log, arm)
        proof = call(*self.adb, "shell", "run-as", ANDROID, "cat", "cache/settings-proof.txt")
        output = log.read_text(errors="replace")
        arm["rows"] = android_rows(output, proof)
        arm["receiptSHA"] = hashlib.sha256(proof.encode()).hexdigest()
        arm["instrumentationStatus"] = re.findall(r"INSTRUMENTATION_STATUS_CODE: (-?\d+)", output)
        arm["nativeFailureLines"] = re.findall(r"SettingsJourneyTest\.kt:(\d+)\)", output)
        event = call(*self.adb, "shell", "run-as", ANDROID, "cat", "cache/back-event.txt")
        check(event in ("true", "false"), "missing Back event observation")
        arm["backEvent"] = event == "true"

    def close(self):
        if self.process:
            if self.process.poll() is None:
                call(*self.adb, "emu", "kill")
                self.process.wait(timeout=60)
            call(*self.adb, "wait-for-disconnect", timeout=30)
            deadline = time.monotonic() + 30
            while self.device in call("adb", "devices"):
                check(time.monotonic() < deadline, "emulator still listed")
                time.sleep(1)


def e2e(platform, runner, suite, folder, arm):
    out = suite / ".e2e" / folder.name
    measured(["node", runner, "run", "--target", platform, "--workers", "1", "--retries", "0",
              "--output", str(out.relative_to(suite))], suite, folder / "e2e.log", arm)
    report = out / "report.json"
    if not report.is_file():
        log = (folder / "e2e.log").read_text(errors="replace")
        arm["diagnostics"] = sorted(set(re.findall(r"\b[A-Z][A-Z_]{4,50}\b", log)) & {
            "ENGINE_FAILURE", "TIMEOUT", "INVALID_CONFIG", "CONFIG_ERROR", "DEVICE_BUSY",
            "PREPARE_FAILED", "EACCES", "ENOENT", "MODULE_NOT_FOUND", "ERR_MODULE_NOT_FOUND"
        })
        raise ValueError("no e2e report")
    arm["receiptSHA"] = digest(report)
    data = json.loads(report.read_bytes())
    arm["rows"] = report_rows(data)
    arm["runId"] = data["run"]["id"]
    arm["summary"] = data["run"]["summary"]
    arm["cpuSaturationPercent"] = (data["run"].get("systemLoad") or {}).get("saturatedPercent")
    arm["runMs"] = data["run"]["durationMs"]
    arm["errorCodes"] = [e.get("code") for e in data["run"].get("errors", []) if isinstance(e, dict)]
    call("node", "verify.mjs", platform, cwd=suite, data=report.read_text())


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    result = tmp / "phone-timings.json"
    platform = os.environ["PHONE_PLATFORM"]
    check(platform in ("ios", "android"), "wrong platform")
    framework = Path(".openclaw/tmp/e2e").resolve()
    suite = tmp / "phone-checks"
    cli = framework / "packages/e2e/dist/cli/bin.js"
    mobile = framework / "packages/mobile"
    device_package = mobile / "node_modules/agent-device/package.json"
    record = dict(platform=platform, run=os.environ["GITHUB_RUN_ID"], commit=os.environ["GITHUB_SHA"],
                  openclaw=call("git", "rev-parse", "HEAD"),
                  e2e=call("git", "rev-parse", "HEAD", cwd=framework),
                  node=call("node", "-v"), driver=json.loads(device_package.read_bytes())["version"],
                  cpu=os.cpu_count(), cliSHA=digest(cli), engineSHA=digest(mobile / "dist/surface.js"),
                  started=now(), trials=[], cleanup=False)
    record["suite"] = {p.name: digest(p) for p in (ROOT / "suite").iterdir() if p.is_file()}
    for name, expected in record["suite"].items():
        check(digest(suite / name) == expected, "suite mismatch")
    check(record["driver"] == "0.22.6" and record["node"] == "v24.24.0", "version mismatch")

    def save():
        stage = tmp / "phone-timings.tmp"
        stage.write_text(json.dumps(record, indent=2))
        stage.replace(result)

    device = IPhone(tmp) if platform == "ios" else Android(tmp)
    record["appSHA"] = digest(device.binary)
    save()
    try:
        device.boot(record)
        record["ready"] = now()
        save()
        for number in range(1, 6):
            order = ["native", "e2e"] if number % 2 else ["e2e", "native"]
            for kind in order:
                folder = tmp / f"pair-{number}-{kind}"
                folder.mkdir()
                arm = dict(pair=number, kind=kind, reset=now(), ok=False, load=os.getloadavg())
                record["trials"].append(arm)
                save()
                device.reset(len(record["trials"]) == 1)
                arm["before"] = device.installed()
                check(arm["before"] == record["appSHA"], "installed identity mismatch")
                print("Starting", number, kind, now(), flush=True)
                try:
                    if kind == "native":
                        device.native(folder, arm)
                    else:
                        e2e(platform, cli, suite, folder, arm)
                    require_cases(platform, arm)
                    arm["ok"] = True
                except Exception as error:
                    arm["error"] = type(error).__name__
                    if type(error) in (ValueError, RuntimeError):
                        print("Verification failed:", str(error)[:120], flush=True)
                finally:
                    save()
                arm["after"] = device.installed()
                check(arm["after"] == record["appSHA"], "app changed during test")
                save()
                print("Trial", json.dumps(arm, sort_keys=True), flush=True)
    finally:
        try:
            device.close()
            record["cleanup"] = True
        finally:
            record["finished"] = now()
            save()
    check(len(record["trials"]) == 10 and all(t["ok"] for t in record["trials"]),
          "At least one comparison arm did not pass on its first attempt")


if __name__ == "__main__":
    main()
