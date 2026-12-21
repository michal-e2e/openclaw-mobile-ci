"""Verify and move the simulator products that OpenClaw records for a build."""
import hashlib
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import time

PRODUCTS = Path("DerivedData/Build/Products")
RECEIPT = "native-build.json"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(file):
    result = hashlib.sha256()
    with file.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _product(root, path, prefix):
    require(path.startswith(prefix), "unexpected-test-root")
    target = (root / path[len(prefix):]).resolve(strict=True)
    require(root.resolve() in target.parents, "external-test-product")
    return target


def _verify_plan(directory):
    plan, = directory.glob("*.xctestrun")
    tests = plistlib.loads(plan.read_bytes())["OpenClawUITests"]
    runner = _product(directory, tests["TestHostPath"], "__TESTROOT__/")
    app = _product(directory, tests["UITargetAppPath"], "__TESTROOT__/")
    bundle = _product(runner, tests["TestBundlePath"], "__TESTHOST__/")
    for path in tests["DependentProductPaths"]:
        _product(directory, path, "__TESTROOT__/")
    for item in (app, runner, bundle):
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", item],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)


def _allowed(node):
    require(not node.is_symlink(), "link-in-build")
    require(node.is_dir() or node.is_file(), "special-file-in-build")
    blocked = {".p8", ".p12", ".key", ".pem", ".mobileprovision", ".log", ".xcresult"}
    require(node.suffix.lower() not in blocked, "unexpected-product-type")
    require(not node.name.startswith(".env"), "unexpected-product-name")


def inventory(folder):
    """Check the upstream hashes and signatures without changing the build."""
    receipt = folder / RECEIPT
    require(receipt.is_file() and not receipt.is_symlink(), "receipt-missing")
    record = json.loads(receipt.read_bytes())
    require(set(record) == {"signature", "version", "outputs"}, "unexpected-receipt")
    directory = folder / PRODUCTS
    for entry in (folder, folder / "DerivedData", directory.parent, directory):
        require(entry.is_dir() and not entry.is_symlink(), "unexpected-output-path")
    nodes = sorted(directory.rglob("*"))
    for node in nodes:
        _allowed(node)
    files = [node for node in nodes if node.is_file()]
    require({str(f.relative_to(directory)): digest(f) for f in files} == record["outputs"],
            "product-digest-mismatch")
    _verify_plan(directory)
    modes = [(str(f.relative_to(directory)), stat.S_IMODE(f.stat().st_mode)) for f in nodes]
    return {
        "files": len(files), "bytes": sum(f.stat().st_size for f in files),
        "receipt": digest(receipt), "signature": record["signature"],
        "modes": hashlib.sha256(json.dumps(modes).encode()).hexdigest()
    }


def _pipe(first, second):
    with subprocess.Popen(first, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env={**os.environ, "COPYFILE_DISABLE": "1"}) as source:
        try:
            subprocess.run(second, stdin=source.stdout, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True)
        finally:
            source.stdout.close()
        require(source.wait() == 0, "archive-process-failed")


def pack(folder, archive):
    """Only the receipt and audited product subtree are transferred."""
    require(not archive.exists(), "archive-already-present")
    started = time.monotonic()
    _pipe(["/usr/bin/tar", "--no-mac-metadata", "-C", folder, "-cpf", "-", RECEIPT, PRODUCTS],
          ["zstd", "-q", "-T2", "-3", "-o", archive])
    checksum = digest(archive)
    return {"archive": checksum, "packedBytes": archive.stat().st_size,
            "packMs": round(1000 * (time.monotonic() - started))}


def unpack(archive, folder, expected):
    """Check the producer digest on the private local copy before extraction."""
    require(not folder.exists() and not folder.is_symlink(), "existing-output")
    require(archive.is_file() and not archive.is_symlink(), "archive-missing")
    require(digest(archive) == expected, "archive-mismatch")
    folder.mkdir(mode=0o700)
    _pipe(["zstd", "-q", "-d", "-c", archive], ["/usr/bin/tar", "-xpf", "-", "-C", folder])
    require((folder / RECEIPT).is_file(), "no-restored-receipt")
