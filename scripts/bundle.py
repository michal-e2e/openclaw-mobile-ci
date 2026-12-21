"""Check only the pinned runtime bundle. No device or test output goes into it."""
from pathlib import Path, PurePosixPath
from hashlib import sha256
import json
import posixpath
import sys
import tarfile

EXPECTED = "2841e8daa05a68e979c083018f90c51a0369a734"


def valid(path):
    parts = PurePosixPath(path).parts
    if ".." in parts or "node_modules" in parts or not parts:
        return False
    return parts[0] in ("dist", "dist-runtime") or (
        len(parts) > 2 and parts[0] == "packages" and parts[2] == "dist"
    )


def check_member(item):
    if not valid(item.name) or not (item.isdir() or item.isfile() or item.issym()):
        raise ValueError("Unexpected member in runtime archive")
    if item.name.endswith((".env", ".npmrc", ".pem", ".key", ".crt", ".log")):
        raise ValueError("Unexpected file type in runtime archive")
    if item.issym():
        target = posixpath.normpath(posixpath.join(posixpath.dirname(item.name), item.linkname))
        if not valid(target):
            raise ValueError("Unexpected link in runtime archive")


def check(path):
    with tarfile.open(path, "r:gz") as package:
        for item in package:
            check_member(item)
        if json.load(package.extractfile("dist/build-info.json"))["commit"] != EXPECTED:
            raise ValueError("Runtime is for a different revision")
        if not package.getmember("dist/extensions/openai/package.json").isfile():
            raise ValueError("Missing provider")
    with path.open("rb") as f:
        digest = sha256()
        for data in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(data)
    print("PHASE archive " + digest.hexdigest())


if __name__ == "__main__":
    check(Path(sys.argv[1]))
