"""Measure OpenClaw's Android toolchain and first clean phone and Wear boots."""
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import textwrap
import time

PACKAGES = ("cmdline-tools/latest", "platform-tools", "platforms/*",
            "build-tools/37.0.0", "emulator", "system-images/android-36/google_apis/x86_64",
            "system-images/android-34/android-wear/x86_64")
VSOCK = "vmw_vsock_virtio_transport_common.virtio_transport_max_vsock_pkt_buf_size"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def now():
    return time.monotonic_ns() // 1_000_000


def fingerprint(sdk):
    revisions = {}
    for name in PACKAGES:
        props, = sdk.glob(name + "/source.properties")
        if name == "platforms/*":
            require('path="platforms;android-37.0"' in (props.parent / "package.xml").read_text(),
                    "wrong-platform")
        revisions[str(props.parent.relative_to(sdk))] = hashlib.sha256(props.read_bytes()).hexdigest()
    return revisions


def package_script(action, title):
    """Extract an unmodified shell block from the fixed upstream composite."""
    section = action.split("    - name: " + title + "\n")
    require(len(section) == 2, "unexpected-action")
    body = section[1].split("    - name: ", 1)[0].split("      run: |\n")[1]
    return textwrap.dedent(body)


def provision(sdk, tmp):
    action_dir = Path("upstream/.github/actions/setup-android-toolchain").resolve()
    action = (action_dir / "action.yml").read_text()
    env = dict(os.environ, GITHUB_ACTION_PATH=str(action_dir), GITHUB_ENV=str(tmp / "seed-env"),
               GITHUB_PATH=str(tmp / "seed-path"), INSTALL_SCREENSHOT_EMULATORS="true",
               ANDROID_USER_HOME=str(tmp / "seed-user"), ANDROID_SDK_ROOT=str(sdk),
               ANDROID_HOME=str(sdk), JAVA_HOME=os.environ["JAVA_HOME_17_X64"])
    env["PATH"] = f"{sdk}/cmdline-tools/latest/bin:{env['JAVA_HOME']}/bin:{env['PATH']}"
    for title in ("Setup Android SDK command-line tools", "Install Android SDK packages"):
        sp.run(["bash", "-e", "-o", "pipefail", "-c", package_script(action, title)],
               env=env, check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def command(args, timeout=60, **kwargs):
    return sp.run(args, text=True, stdout=sp.PIPE, stderr=sp.DEVNULL, check=True,
                  timeout=timeout, **kwargs).stdout.strip()


def boot(sdk, tmp, data):
    env = dict(os.environ, JAVA_HOME=os.environ["GRADLE_JAVA_HOME"],
               ANDROID_AVD_HOME=str(tmp / "avds"), ANDROID_USER_HOME=str(tmp / "android-user"))
    for key in ("ANDROID_AVD_HOME", "ANDROID_USER_HOME"):
        Path(env[key]).mkdir()
    adb = sdk / "platform-tools/adb"
    processes = []

    def device(serial, *args, timeout=60):
        return command([adb, "-s", serial, *args], timeout, env=env)

    def start(role, port, image, model, ram, api):
        serial = f"emulator-{port}"
        name = "release-" + role
        data["stage"] = role + "-create"
        data[role + "Start"] = now()
        command([sdk / "cmdline-tools/latest/bin/avdmanager", "create", "avd", "--name",
                 name, "--package", image, "--device", model], input="no\n", env=env)
        data[role + "Created"] = now()
        data["stage"] = role + "-boot"
        proc = sp.Popen([sdk / "emulator/emulator", "-avd", name, "-port", str(port),
                         "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot",
                         "-gpu", "swiftshader", "-cores", "2", "-memory", str(ram),
                         "-qemu", "-append", VSOCK + "=16384"], env=env, stdin=sp.DEVNULL,
                        stdout=sp.DEVNULL, stderr=sp.DEVNULL)
        processes.append((serial, proc))
        deadline = now() + 300000
        while now() < deadline:
            require(proc.poll() is None, "emulator-exited")
            try:
                if device(serial, "shell", "getprop", "sys.boot_completed", timeout=10) == "1":
                    break
            except (sp.CalledProcessError, sp.TimeoutExpired):
                pass
            time.sleep(0.5)
        else:
            raise ValueError("boot-timeout")
        data[role + "Booted"] = now()
        data["stage"] = role + "-verify"
        require(name in device(serial, "emu", "avd", "name").splitlines(), "wrong-avd")
        limit = "/sys/module/" + VSOCK.replace(".", "/parameters/")
        require(device(serial, "shell", "su", "0", "cat", limit) == "16384", "wrong-vsock")
        require(device(serial, "shell", "getprop", "ro.build.version.sdk") == api, "wrong-api")
        require(device(serial, "shell", "getprop", "ro.product.cpu.abi") == "x86_64", "wrong-abi")
        for setting in ("window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
            device(serial, "shell", "settings", "put", "global", setting, "0")
        device(serial, "shell", "svc", "power", "stayon", "true")
        data[role + "Ready"] = now()
        data[role + "Api"] = api

    try:
        start("phone", 5580, "system-images;android-36;google_apis;x86_64", "pixel_6", 2048, "36")
        start("wear", 5582, "system-images;android-34;android-wear;x86_64", "wearos_small_round", 1024, "34")
        for serial, proc in processes:
            require(proc.poll() is None and device(serial, "shell", "getprop", "sys.boot_completed") == "1",
                    "lost-device")
        data["ready"] = now()
        data["stage"] = "cleanup"
    finally:
        for serial, proc in reversed(processes):
            if proc.poll() is None:
                try:
                    device(serial, "emu", "kill", timeout=8)
                    proc.wait(timeout=20)
                except (sp.SubprocessError, OSError):
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=10)


def summary(data):
    values = [("Preinstall", "seedStart", "seedEnd"),
              ("Toolchain", "start", "installed"), ("Phone", "phoneStart", "phoneReady"),
              ("Wear", "wearStart", "wearReady"), ("Setup to both ready", "start", "ready")]
    return {label: (data[end]-data[begin])/1000 for label, begin, end in values}


def run(stage, data):
    tmp = Path(os.environ["RUNNER_TEMP"])
    sdk = Path.home() / ".android-sdk"
    path = tmp / "measurement.json"
    if stage == "start":
        data.update(arm=os.environ["ARM"], pair=int(os.environ["PAIR"]),
                    commit=os.environ["GITHUB_SHA"], run=int(os.environ["GITHUB_RUN_ID"]),
                    image=os.environ.get("ImageVersion", "unknown"), stage="inputs")
        require(data["arm"] in ("fresh", "preinstalled"), "wrong-arm")
        require(not sdk.exists() and not path.exists(), "dirty-runner")
        data["stage"] = "seed"
        data["seedStart"] = now()
        if data["arm"] == "preinstalled":
            provision(sdk, tmp)
            data["seedPackages"] = fingerprint(sdk)
        data["seedEnd"] = now()
        data["start"] = now()
        path.write_text(json.dumps(data))
        return
    require(stage == "finish", "bad-stage")
    installed = now()
    data.update(json.loads(path.read_text()), installed=installed, stage="inventory")
    require(Path(os.environ["ANDROID_SDK_ROOT"]) == sdk, "wrong-sdk")
    data["packages"] = fingerprint(sdk)
    if data["arm"] == "preinstalled":
        require(data["packages"] == data["seedPackages"], "package-drift")
    boot(sdk, tmp, data)
    data["stage"] = "complete"
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
        print(f"### Android setup · {data['arm']} · pair {data['pair']}\n", file=stream)
        for label, seconds in summary(data).items():
            print(f"- {label} **{seconds:.2f}s**", file=stream)
        print("\nIncludes clean phone and Wear boots. The preinstalled case seeds the SDK on this VM "
              "before the measured interval. No snapshots, app build or application tests.", file=stream)


if __name__ == "__main__":
    result = {}
    try:
        run(sys.argv[1], result)
    except Exception as error:
        result["error"] = str(error) if type(error) is ValueError and str(error).replace("-", "").isalpha() else type(error).__name__
        sys.exit(1)
    finally:
        print("ANDROID_RESULT " + json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
