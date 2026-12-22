"""Time OpenClaw's build step and Android setup, run in order or overlapped."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

from android import boot, fingerprint, now, require

CLIENT = Path(".openclaw/tmp/stable-client")


def tree(root):
    """Count files and hash their paths and contents."""
    digest, count, size = hashlib.sha256(), 0, 0
    for path in sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink()):
        blob = path.read_bytes()
        digest.update(f"{path.relative_to(root)}\0{hashlib.sha256(blob).hexdigest()}\n".encode())
        count, size = count + 1, size + len(blob)
    return {"files": count, "bytes": size, "sha256": digest.hexdigest()}


def contract(sdk):
    """Check everything OpenClaw's next step takes from the two measured steps."""
    java = Path(os.environ["GRADLE_JAVA_HOME"])
    require(java.is_absolute() and os.access(java / "bin/java", os.X_OK), "wrong-gradle-java")
    require(Path(os.environ["ANDROID_SDK_ROOT"]) == sdk == Path(os.environ["ANDROID_HOME"]), "wrong-sdk")
    require(os.access(Path(os.environ["JAVA_HOME"]) / "bin/java", os.X_OK), "wrong-java")
    for tool in ("sdkmanager", "adb", "emulator"):
        require(str(shutil.which(tool)).startswith(str(sdk)), "missing-" + tool)
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "no-kvm")
    require(Path("dist").is_dir() and any(Path("dist").iterdir()), "no-build")
    require((CLIENT / "node_modules/.pnpm").is_dir(), "no-client-dependencies")


def run(stage, data):
    tmp = Path(os.environ["RUNNER_TEMP"])
    sdk = Path.home() / ".android-sdk"
    path = tmp / "overlap.json"
    if stage == "start":
        require(not sdk.exists() and not path.exists(), "dirty-runner")
        data.update(arm=os.environ["ARM"], pair=int(os.environ["PAIR"]), commit=os.environ["GITHUB_SHA"],
                    run=int(os.environ["GITHUB_RUN_ID"]), image=os.environ.get("ImageVersion", "unknown"),
                    cpus=os.cpu_count(), distBefore=Path("dist").exists(), stage="measuring", start=now())
        path.write_text(json.dumps(data))
        return
    moment = now()
    data.update(json.loads(path.read_text()))
    if stage in ("built", "both"):
        data[stage] = moment
        path.write_text(json.dumps(data))
        return
    require(stage == "finish", "bad-stage")
    data["stage"] = "contract"
    contract(sdk)
    data["packages"] = fingerprint(sdk)
    data["bootStart"] = now()
    boot(sdk, tmp, data)
    data["stage"] = "outputs"
    data["dist"] = tree(Path("dist"))
    names = sorted(p.name for p in (CLIENT / "node_modules/.pnpm").iterdir())
    data["client"] = {"packages": len(names), "sha256": hashlib.sha256("\n".join(names).encode()).hexdigest()}
    data["stage"] = "complete"
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
        print(f"### {data['arm']} · pair {data['pair']}\n", file=stream)
        for label, begin, end in (("Build step", "start", "built"), ("Build and Android setup both done", "start", "both"),
                                  ("Clean phone and Wear boots", "bootStart", "ready")):
            print(f"- {label} **{(data[end] - data[begin]) / 1000:.1f}s**", file=stream)
        print("\nOpenClaw's own build commands and Android action, caches off. "
              "No app build or application tests.", file=stream)


if __name__ == "__main__":
    result = {}
    try:
        run(sys.argv[1], result)
    except Exception as error:
        known = type(error) is ValueError and str(error).replace("-", "").isalpha()
        result["error"] = str(error) if known else type(error).__name__
        sys.exit(1)
    finally:
        print("OVERLAP_RESULT " + json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
