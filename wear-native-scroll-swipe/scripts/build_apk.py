#!/usr/bin/env python3
"""Compile NativeWearUi and insert it beside caller-supplied rebuilt DEX files."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

DEX = re.compile(r"classes([2-9]|[1-9][0-9]+)?\.dex")
OLD_SIG = re.compile(r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC))", re.I)
BRIDGE = b"Llocal/wear/NativeWearUi;"
ASSET = Path(__file__).resolve().parents[1] / "assets" / "NativeWearUi.java"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args):
    subprocess.run(args, check=True)


def compile_bridge(temp, android_jar, minimum):
    classes, dex = temp / "classes", temp / "dex"
    classes.mkdir()
    dex.mkdir()
    run("javac", "--release", "8", "-classpath", android_jar, "-d", classes, ASSET)
    run("d8", "--lib", android_jar, "--min-api", str(minimum), "--output", dex,
        *sorted(classes.rglob("*.class")))
    return (dex / "classes.dex").read_bytes()


def dex_number(name):
    match = DEX.fullmatch(name)
    return int(match[1] or "1")


def repack(src, raw, changed, bridge):
    with zipfile.ZipFile(src) as old:
        names = old.namelist()
        require(len(names) == len(set(names)), "Duplicate ZIP entries")
        dexes = {n for n in names if DEX.fullmatch(n)}
        require("classes.dex" in dexes and changed.keys() <= dexes,
                "Use a standalone APK and original DEX names for --replace")
        count = max(map(dex_number, dexes))
        require(count == len(dexes), "Non-contiguous multidex APK")
        extra = f"classes{count + 1}.dex"
        require(not any(BRIDGE in old.read(n) for n in dexes),
                "Bridge already present; rebuild from a clean input")
        require(any(BRIDGE in b for b in changed.values()), "No reference to NativeWearUi in replacements")
        with zipfile.ZipFile(raw, "w") as out:
            for entry in old.infolist():
                name = entry.filename
                if name == "stamp-cert-sha256" or OLD_SIG.fullmatch(name):
                    continue
                payload = changed[name] if name in changed else old.read(entry)
                # Keep the original storage method, especially on native libraries.
                out.writestr(name, payload, compress_type=entry.compress_type)
            out.writestr(extra, bridge, compress_type=zipfile.ZIP_STORED)
        print("Bridge:", extra)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("apk", type=Path)
    ap.add_argument("output", type=Path, help="New aligned, unsigned APK")
    ap.add_argument("--replace", action="append", required=True, metavar="classesN.dex=FILE")
    ap.add_argument("--android-jar", type=Path, required=True, help="Android SDK android.jar, API 30+")
    args = ap.parse_args()
    require(args.apk.is_file() and args.android_jar.is_file(), "Missing APK or android.jar")
    require(not args.output.exists(), "Output exists; choose a fresh path")
    info = subprocess.check_output(["aapt2", "dump", "badging", args.apk], text=True)
    sdk = re.search(r"^(?:minSdkVersion|sdkVersion):'(\d+)'", info, re.M)
    require(sdk and int(sdk[1]) >= 24, "This bridge targets API 24+")
    require("split='" not in info.splitlines()[0], "Input is a split")
    manifest = subprocess.check_output(
        ["aapt2", "dump", "xmltree", "--file", "AndroidManifest.xml", args.apk], text=True)
    require(not re.search(r'isSplitRequired\([^)]*\)=true|requiredSplitTypes\([^)]*\)="[^"]+"|com\.android\.vending\.splits\.required[^\n]*\n[^\n]*=true', manifest),
            "Required splits detected; supply an already standalone APK")
    changed = {}
    for spec in args.replace:
        name, sep, path = spec.partition("=")
        require(sep and DEX.fullmatch(name) and name not in changed,
                "Invalid or duplicate --replace: " + spec)
        changed[name] = Path(path).read_bytes()
        require(changed[name].startswith(b"dex\n"), "Not a DEX file: " + path)
    with tempfile.TemporaryDirectory() as d:
        temp = Path(d)
        raw, aligned = temp / "raw.apk", temp / "aligned.apk"
        bridge = compile_bridge(temp, args.android_jar, int(sdk[1]))
        repack(args.apk, raw, changed, bridge)
        run("zipalign", "-P", "16", "4", raw, aligned)
        run("zipalign", "-c", "-P", "16", "4", aligned)
        with zipfile.ZipFile(aligned) as apk:
            require(apk.testzip() is None, "ZIP integrity check failed")
        with aligned.open("rb") as source, args.output.open("xb") as dest:
            shutil.copyfileobj(source, dest)
    print("Unsigned:", args.output)


if __name__ == "__main__":
    main()
