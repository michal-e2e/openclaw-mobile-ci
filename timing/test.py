"""Run a single stock XCTest. Keep execution logs and xcresults on the disposable Mac."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from measure import millis
from products import PRODUCTS, require

TEST = "OpenClawUITests/AdaptiveLayoutUITests/testChatToolbarFitsCurrentWindow"


def result(bundle, section):
    return json.loads(subprocess.check_output(
        ["xcrun", "xcresulttool", "get", "test-results", section, "--path", bundle],
        stderr=subprocess.DEVNULL))


def run(data):
    device = os.environ["TEST_DEVICE"]
    require(re.fullmatch("[a-fA-F0-9-]{36}", device), "device")
    root = Path.cwd() / ".openclaw/tmp"
    plan, = (root / "simulator-products" / PRODUCTS).glob("*.xctestrun")
    directory = Path(os.environ["RUNNER_TEMP"])
    bundle = directory / "toolbar.xcresult"
    args = ["xcodebuild", "-xctestrun", plan, "-destination", "platform=iOS Simulator,id=" + device,
            "-parallel-testing-enabled", "NO", "-resultBundlePath", bundle,
            "-collect-test-diagnostics", "never", "-only-testing:" + TEST, "-quiet",
            "test-without-building"]
    data["started"] = millis()
    with (directory / "toolbar.log").open("xb") as log:
        proc = subprocess.run(args, cwd=root / "stable-client", timeout=480, stdout=log, stderr=log)
    data.update(finished=millis(), exit=proc.returncode)
    summary = result(bundle, "summary")
    counts = {k: int(summary[k]) for k in ("passedTests", "failedTests", "skippedTests",
                                         "totalTestCount", "expectedFailures")}
    data.update(counts)
    require(proc.returncode == 0 and summary["result"] == "Passed", "xctest")
    require(list(counts.values()) == [1, 0, 0, 1, 0], "test-count")
    configuration, = summary["devicesAndConfigurations"]
    actual = configuration["device"]
    require(actual["deviceId"].upper() == device.upper(), "wrong-device")
    for field in ("modelName", "osVersion"):
        require(re.fullmatch(r"[a-zA-Z0-9., ()+-]{1,64}", actual[field]), "device-label")
        data[field] = actual[field]
    code = """import {readFileSync} from 'node:fs';
    import {requireExactTestResults} from './scripts/lib/ios-test-results.mjs';
    requireExactTestResults(JSON.parse(readFileSync(0)),[process.argv[1]])"""
    subprocess.run(["node", "--input-type=module", "-e", code, TEST], check=True,
                   input=json.dumps(result(bundle, "tests")).encode(),
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data.update(ok=True, test=TEST)


if __name__ == "__main__":
    stats = {"ok": False}
    try:
        run(stats)
    except Exception as error:
        stats["reason"] = type(error).__name__
    print("IOS_TEST " + json.dumps(stats, separators=(",", ":")), flush=True)
    sys.exit(0 if stats["ok"] else 1)
