"""Collect public step timings. The private CLI proof and logs stay on the runner."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

from products import RECEIPT, digest, inventory, pack, require, unpack

REPO = "michal-e2e/openclaw-mobile-ci"
BRANCH = "ios-reuse-9d61"
WORKFLOW = ".github/workflows/ios-reuse.yml"
PRODUCER = "72a7ecfa2ff978c060ee89b6fdfbe2a94ae59a85"
TARGET = "0be8f44883f411dc076abaebf1c9677dd462cb88"
CLIENT = "db01929db97d6f868691ec17d4c3dd99125ca9da"
TAG = "v2026.12.17"
PHASES = set(("source-head source-status xcode-version simulator-runtime native-generate native-build "
              "native-build-reuse gateway-install gateway-preflight simulator-create simulator-boot "
              "simulator-ready simulator-headroom gateway-start setup-status setup-code native-test "
              "test-results simulator-delete cleanup").split())
CODES = set(("failed exit timeout cancelled not-found permission-denied dirty-source "
             "identity-mismatch unsupported cleanup-unconfirmed").split())


def millis():
    return round(time.monotonic() * 1000)


def public_value(value):
    require(re.fullmatch(r"[a-zA-Z0-9_.+-]{1,96}", value), "invalid-tool-id")
    return value


def command(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True).strip()


def machine(client, build):
    xcode = command("xcodebuild", "-version").splitlines()
    return {
        "arch": public_value(platform.machine()),
        "cpu": int(command("sysctl", "-n", "hw.ncpu")),
        "memory": int(command("sysctl", "-n", "hw.memsize")),
        "os": public_value(command("sw_vers", "-buildVersion")),
        "image": public_value(os.getenv("ImageVersion") or "unknown"),
        "xcode": public_value(xcode[1].split()[-1]),
        "sdk": public_value(command("xcrun", "--sdk", "iphonesimulator", "--show-sdk-build-version")),
        "protocol": digest(client / "apps/shared/OpenClawKit/.build/protocol/GatewayModels.swift"),
        "node": public_value(command("node", "-v")),
        "pnpm": public_value(command("pnpm", "--version")),
        "paths": hashlib.sha256(json.dumps([str(client), str(build),
                 command("xcode-select", "--print-path")]).encode()).hexdigest()
    }


def begin(client, build):
    arm = os.environ["ARM"]
    require(arm in ("produce", "fresh", "reuse"), "bad-arm")
    target = PRODUCER if arm == "produce" else TARGET
    require(os.environ["GITHUB_REPOSITORY"] == REPO, "wrong-repo")
    require(os.environ["GITHUB_REF"] == "refs/heads/" + BRANCH, "wrong-branch")
    require(os.environ["GITHUB_RUN_ATTEMPT"] == "1", "rerun")
    require(os.environ["TARGET_SHA"] == target == command("git", "rev-parse", "HEAD"), "target")
    require(command("git", "-C", client, "rev-parse", "HEAD") == CLIENT, "client")
    require(command("git", "-C", client, "rev-parse", TAG + "^{commit}") == CLIENT, "tag")
    require(not build.exists() and not build.is_symlink(), "unclean-start")
    require(not (client / "apps/ios/OpenClaw.xcodeproj").exists(), "dirty-project")
    require(command("node", "-v") == "v24.24.0" and command("pnpm", "--version") == "12.15.0", "node-version")
    return {"arm": arm, "run": int(os.environ["GITHUB_RUN_ID"]), "round": int(os.environ["ROUND"]),
            "head": os.environ["GITHUB_SHA"], "target": target, "client": CLIENT,
            "machine": machine(client, build), "start": millis()}


def verify_origin(run, artifact, expected, current):
    require(run["id"] == expected["run"] != current, "wrong-producer-run")
    require(run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPO, "origin")
    require(run["event"] == "push" and run["run_attempt"] == 1, "producer-event")
    require(run["path"] == WORKFLOW and run["head_branch"] == BRANCH, "producer-workflow")
    require(run["head_sha"] == expected["head"], "producer-revision")
    require(run["status"] == "completed" and run["conclusion"] == "success", "producer-failed")
    require(artifact["id"] == expected["id"] and not artifact["expired"], "artifact-id")
    require(artifact["name"] == "simulator-products-" + str(run["id"]), "artifact-name")
    require(artifact["workflow_run"]["id"] == run["id"], "artifact-run")
    require(artifact["digest"] == expected["zip"], "outer-digest")


def authorize(stats, expected):
    require(stats["arm"] == "reuse", "wrong-arm")
    prefix = "repos/" + REPO + "/actions/"
    run = json.loads(command("gh", "api", prefix + "runs/" + str(expected["run"])))
    artifact = json.loads(command("gh", "api", prefix + "artifacts/" + str(expected["id"])))
    verify_origin(run, artifact, expected, stats["run"])
    stats.update(producer=run["id"], artifact=artifact["id"], verified=millis())


def download(stats, expected, temp):
    """Time the GitHub artifact response separately from ZIP extraction."""
    import shutil
    import zipfile
    destination = temp / "incoming"
    destination.mkdir(mode=0o700)
    outer = destination / "products.zip"
    endpoint = "repos/" + REPO + "/actions/artifacts/" + str(expected["id"]) + "/zip"
    args = ["gh", "api", endpoint]
    if "--allow-escape-sequences" in command("gh", "api", "--help"):
        args.append("--allow-escape-sequences")
    with outer.open("xb") as stream:
        stats["downloadStart"] = millis()
        subprocess.run(args, stdout=stream, stderr=subprocess.PIPE,
                       check=True, timeout=180)
    stats["downloadEnd"] = millis()
    stats["downloadBytes"] = outer.stat().st_size
    require(outer.stat().st_size == expected["size"], "download-size")
    require("sha256:" + digest(outer) == expected["zip"], "download-digest")
    with zipfile.ZipFile(outer) as z:
        item, = z.infolist()
        require(item.filename == "simulator.tar.zst" and item.file_size == expected["packedBytes"],
                "unexpected-archive")
        with z.open(item) as src, (destination / "simulator.tar.zst").open("xb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
    stats["extracted"] = millis()


def safe_phases(proof):
    """No user text, paths, setup codes, system logs or diagnostic context."""
    rows = []
    for phase in proof.get("phases", []):
        name = phase.get("operation")
        if name in PHASES:
            rows.append([name, phase.get("status") == "passed", round(phase.get("ms", 0))])
    return rows


def summary(proof, rc):
    trials = proof.get("trials", [])
    diagnostics = proof.get("diagnostics", []) + [d for t in trials for d in t.get("diagnostics", [])]
    errors = [[d["operation"], d["code"]] for d in diagnostics
              if d.get("operation") in PHASES and d.get("code") in CODES]
    return {"exit": rc, "phases": safe_phases(proof), "errors": errors,
            "compiled": sum(s["operation"] == "native-build" for s in proof.get("phases", [])),
            "reused": proof.get("nativeBuildReused"), "nativeMs": round(proof.get("nativeBuildMs", 0)),
            "testCount": sum(len(t.get("tests", [])) for t in trials),
            "trialCount": len(trials), "ok": False}


def identity(proof, stats):
    require(proof["mode"] == "stock", "wrong-mode")
    require(proof["client"]["kind"] == "stable-release-source-rebuild", "client-kind")
    require(proof["client"]["clientSha"] == CLIENT, "client-revision")
    require(proof["client"]["releaseTag"] == TAG, "client-tag")
    require(proof["targetSha"] == proof["harnessSha"] == stats["target"], "candidate")
    require(proof["xcodeBuild"] == stats["machine"]["xcode"], "xcode-build")
    runtime = public_value(proof["runtimeIdentifier"])
    require(stats.setdefault("runtime", runtime) == runtime, "runtime")


def verify_build(proof, row, reuse):
    require(row["exit"] == 0 and not proof["errors"], "native-command-failed")
    require(row["reused"] is reuse, "unexpected-reuse")
    require(row["compiled"] == int(not reuse), "unexpected-native-compile")
    require(row["nativeMs"] > 0, "missing-timing")
    require(proof["kind"] == "native-build" and proof["status"] == "built", "not-built")
    require(not proof["trials"], "not-build-only")
    require(all(p["status"] == "passed" for p in proof["phases"]), "failed-build-phase")


def invoke(stats, phase, client, build, temp):
    output = temp / (phase + "-private.json")
    require(not output.exists(), "stale-proof")
    args = ["node", "--import", "./scripts/tsx.mjs", "scripts/ios-release-e2e.ts",
            "--mode", "stock", "--target-sha", stats["target"], "--harness-sha", stats["target"],
            "--client-root", str(client), "--client-sha", CLIENT, "--client-release-tag", TAG,
            "--output", str(output), "--build-dir", str(build)]
    if phase == "prepare":
        args.append("--build-only")
    start = millis()
    with (temp / (phase + "-private.log")).open("xb") as log:
        rc = subprocess.run(args, stdout=log, stderr=log).returncode
    proof = json.loads(output.read_bytes()) if output.is_file() else {}
    stats[phase] = summary(proof, rc)
    stats[phase]["cliMs"] = millis() - start
    if rc != 0:
        log = (temp / (phase + "-private.log")).read_text(errors="replace")
        log += str(proof.get("diagnostics", []))
        patterns = ("No space left", "timed out", "error:", "not found", "failed to resolve",
                    "dirty-source", "native-build-receipt-mismatch", "isolation", "XcodeGen",
                    "permission denied", "lint", "failed to clone", "unavailable", "SwiftLint",
                    "not installed", "no such module", "Cannot find module", "error 65")
        stats["signals"] = [s for s in patterns if s.lower() in log.lower()]
    require(rc == 0, "command-failed")
    identity(proof, stats)
    return proof


def prepare(stats, client, build, temp, expected):
    reuse = stats["arm"] == "reuse"
    stats["beforeUnpack"] = millis()
    if reuse:
        require(stats["producer"] == expected["run"], "unverified-run")
        archive = temp / "incoming/simulator.tar.zst"
        unpack(archive, build, expected["archive"])
        require(digest(build / RECEIPT) == expected["receipt"], "receipt-mismatch")
        stats["archive"] = expected["archive"]
    else:
        require(not build.exists() and not build.is_symlink(), "dirty-fresh")
    stats["beforeCli"] = millis()
    result = invoke(stats, "prepare", client, build, temp)
    verify_build(result, stats["prepare"], reuse)
    stats["products"] = inventory(build)
    if reuse:
        require(stats["products"] == expected["products"], "restored-products-differ")
    if stats["arm"] != "produce":
        require(stats["products"]["signature"] == expected["products"]["signature"], "signature-drift")
        require(stats["runtime"] == expected["runtime"], "runtime-drift")
    stats["usable"] = millis()
    stats["prepare"]["ok"] = True


def process(stage, stats, client, build, temp):
    expected = json.loads(Path(__file__).with_name("source.json").read_bytes())
    if stage == "origin":
        authorize(stats, expected)
        download(stats, expected, temp)
        identity_fields = ("xcode", "sdk", "arch", "node", "pnpm", "protocol", "paths")
        require(all(stats["machine"][k] == expected["machine"][k] for k in identity_fields),
                "producer-toolchain")
        return
    if stage == "prepare":
        prepare(stats, client, build, temp, expected)
        return
    require(stats["prepare"]["ok"], "invalid-preparation")
    if stage == "publish":
        require(stats["arm"] == "produce", "not-a-producer")
        stats.update(pack(build, temp / "simulator.tar.zst"))
    elif stage == "upload":
        stats["published"] = millis()
        stats["artifact"] = int(os.environ["UPLOADED_ID"])
    else:
        raise ValueError("unknown-stage")


def main(stage):
    os.umask(0o077)
    require(__debug__, "python-optimization")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    base = Path.cwd().resolve() / ".openclaw/tmp"
    client, build = base / "stable-client", base / "simulator-products"
    output = temp / "timing.json"
    if stage == "begin":
        require(not output.exists(), "stale-timing")
        stats = begin(client, build)
    else:
        stats = json.loads(output.read_bytes())
        try:
            process(stage, stats, client, build, temp)
        except Exception as exc:
            stats["failed"] = stage
            stats["errorType"] = type(exc).__name__
            if isinstance(exc, ValueError) and re.fullmatch(r"[a-z-]{2,40}", str(exc)):
                stats["reason"] = str(exc)
            print("IOS_RESULT " + json.dumps(stats, separators=(",", ":")), flush=True)
            raise
        finally:
            output.write_text(json.dumps(stats, sort_keys=True) + "\n")
    output.write_text(json.dumps(stats, sort_keys=True) + "\n")
    print("IOS_RESULT " + json.dumps(stats, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as error:
        if isinstance(error, ValueError) and re.fullmatch(r"[a-z-]{2,40}", str(error)):
            print("IOS_FAILURE " + str(error))
        sys.exit("Benchmark stopped at " + sys.argv[1] + " (" + type(error).__name__ + ")")
