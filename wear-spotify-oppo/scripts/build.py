#!/usr/bin/env python3
"""Build an aligned, unsigned Spotify Wear APK from a verified Aurora export."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

ASSETS = Path(__file__).resolve().parents[1] / "assets"
VERSION = "9.2.10.3028"
PACKAGE = "package: name='com.spotify.music' versionCode='149705424'"
CERT = "6505b181933344f93893d586e399b94616183f04349cb572a9e81a3335e28ffd"
DEX = {
    "classes.dex": "762fcd3d6eb1b719ba4521db6de5c9fbc170c56ce3d9357a82ff8b24894cb7ac",
    "classes2.dex": "5d082890ccd14ea6badd7a7827b99060acc25d36b83a3706cb89dbb285f7b696",
    "classes3.dex": "6f3be91dd66fd9b9305a6501e4e2638918d3ae0b7e5611d7a105e8471591beb0",
}


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(*args):
    subprocess.run(args, check=True)


def output(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


def tools(cache, fetch):
    cache.mkdir(parents=True, exist_ok=True)
    jars = []
    for line in (ASSETS / "tools.sha256").read_text().splitlines():
        expected, url = line.split()
        path = cache / url.rsplit("/", 1)[1]
        if not path.exists():
            require(fetch, f"Missing {path}. Supply it or use --fetch-tools.")
            print("Fetching", url, flush=True)
            with urlopen(url, timeout=60) as response:
                data = response.read()
            require(digest(data) == expected, f"Download hash mismatch: {path.name}")
            with path.open("xb") as dest:
                dest.write(data)
        require(digest(path.read_bytes()) == expected, f"Tool hash mismatch: {path}")
        jars.append(path)
    editor, *smali = jars
    return editor, os.pathsep.join(map(str, smali))


def verify_export(src, work):
    folder = work / "splits"
    folder.mkdir()
    libs = {}
    splits = set()
    with ZipFile(src) as archive:
        names = archive.namelist()
        require("base.apk" in names and len(set(names)) == len(names), "Expected a flat Aurora ZIP")
        for name in names:
            require(re.fullmatch(r"[\w.-]+\.apk", name), f"Unexpected entry: {name}")
            apk = folder / name
            apk.write_bytes(archive.read(name))
            certs = output("apksigner", "verify", "--print-certs", apk)
            found = re.findall(r"^(?:V[\d.]+ )?Signer(?: #\d+)?: certificate SHA-256 digest: (\w+)$",
                               certs, re.M | re.I)
            require(set(found) == {CERT}, f"Unknown Spotify signer: {name}")
            info = output("aapt2", "dump", "badging", apk)
            header = info.splitlines()[0]
            require(header.startswith(PACKAGE + " "), f"Wrong package or version: {header}")
            if name == "base.apk":
                require(f"versionName='{VERSION}'" in header and "split='" not in header
                        and "android.hardware.type.watch" in info, "Expected Spotify Wear base")
            else:
                match = re.search(r" split='(config\.[^']+)'", header)
                require(match and match[1] not in splits, f"Unexpected split: {header}")
                splits.add(match[1])
            with ZipFile(apk) as part:
                for entry in part.namelist():
                    if entry.startswith("lib/") and entry.endswith(".so"):
                        require(entry not in libs, f"Duplicate native library: {entry}")
                        libs[entry] = digest(part.read(entry))
    abis = {name.split("/")[1] for name in libs}
    require(len(abis) == 1 and abis <= {"armeabi-v7a", "arm64-v8a"}, f"Expected one ARM ABI: {abis}")
    abi = next(iter(abis))
    require(f"lib/{abi}/libfull-jni-spotify.so" in libs, "Missing Spotify native split")
    print("Verified", VERSION, abi, sorted(splits), flush=True)
    return folder, libs


def optional_wear(data):
    # Edit the typed boolean in binary XML without reserializing resources.
    raw = bytearray(data)

    def u32(offset):
        return struct.unpack_from("<I", raw, offset)[0]

    def u16(offset):
        return struct.unpack_from("<H", raw, offset)[0]

    def string(index):
        pos = strings + u32(offsets + index * 4)
        if utf8:
            for _ in range(2):
                pos += 2 if raw[pos] & 128 else 1
            return raw[pos:raw.index(0, pos)].decode("utf-8")
        length = u16(pos)
        require(length < 32768, "Unexpected XML string length")
        return raw[pos + 2:pos + 2 + 2 * length].decode("utf-16-le")

    pos, edits = u16(2), 0
    while pos < len(raw):
        kind, header, size = struct.unpack_from("<HHI", raw, pos)
        require(size >= header > 0 and pos + size <= len(raw), "Malformed binary XML")
        if kind == 1:
            offsets = pos + header
            strings = pos + u32(pos + 20)
            utf8 = u32(pos + 16) & 256
        if kind == 0x102 and string(u32(pos + 20)) == "uses-library":
            attrs = {}
            for i in range(u16(pos + 28)):
                attr = pos + 16 + u16(pos + 24) + i * u16(pos + 26)
                attrs[string(u32(attr + 4))] = attr
            if string(u32(attrs["name"] + 16)) == "com.google.android.wearable":
                req = attrs["required"]
                require(raw[req + 15] == 18 and u32(req + 16), "Expected a required Wear library")
                struct.pack_into("<I", raw, req + 16, 0)
                struct.pack_into("<I", raw, req + 8, 0xffffffff)
                edits += 1
        pos += size
    require(edits == 1, "Unexpected Wear library count")
    return raw


def rebuild(work, merged, cp, android):
    plan = json.loads((ASSETS / f"{VERSION}.json").read_text())
    with ZipFile(merged) as apk:
        require({n for n in apk.namelist() if n.endswith(".dex")} == set(DEX), "Unexpected DEX layout")
        for name, expected in DEX.items():
            data = apk.read(name)
            require(digest(data) == expected, f"{name} changed. Re-locate hooks before porting.")
            (work / name).write_bytes(data)
    changes = {}
    for stem in ("classes", "classes2"):
        folder = work / stem
        name = stem + ".dex"
        print("Patching", name, flush=True)
        run("java", "-cp", cp, "org.jf.baksmali.Main", "d", "-a", "28", "-o", folder, work / name)
        for rel, patch in plan.items():
            if not rel.startswith(stem + "/"):
                continue
            path = work / rel
            src = path.read_bytes()
            require(digest(src) == patch["before"], f"Unexpected smali: {rel}")
            lines = src.decode().splitlines()
            for edit in reversed(patch["edits"]):
                start = edit["at"]
                lines[start:start + edit["remove"]] = edit["insert"]
            data = ("\n".join(lines) + "\n").encode()
            require(digest(data) == patch["after"], f"Patch mismatch: {rel}")
            path.write_bytes(data)
        rebuilt = work / ("new-" + name)
        run("java", "-cp", cp, "org.jf.smali.Main", "a", "-a", "28", "-j", "8", "-o", rebuilt, folder)
        changes[name] = rebuilt.read_bytes()
    classes, dex = work / "java", work / "dex"
    classes.mkdir()
    dex.mkdir()
    run("javac", "--release", "8", "-classpath", android, "-d", classes, ASSETS / "SystemScrollBar.java")
    run("d8", "--min-api", "28", "--lib", android, "--output", dex, *sorted(classes.rglob("*.class")))
    changes["classes4.dex"] = (dex / "classes.dex").read_bytes()
    return changes


def package(work, merged, changes, libs, target):
    raw, aligned = work / "unsigned.apk", work / "aligned.apk"
    with ZipFile(merged) as src, ZipFile(raw, "w") as dest:
        for item in src.infolist():
            name = item.filename
            if name == "stamp-cert-sha256" or re.fullmatch(
                    r"META-INF/(MANIFEST\.MF|[^/]+\.(RSA|DSA|EC|SF))", name, re.I):
                continue
            data = changes[name] if name in changes else src.read(item)
            if name == "AndroidManifest.xml":
                data = optional_wear(data)
            method = item.compress_type
            if name == "resources.arsc":
                method = ZIP_STORED
            elif name.endswith(".dex"):
                method = ZIP_DEFLATED
            dest.writestr(name, data, compress_type=method)
        dest.writestr("classes4.dex", changes["classes4.dex"], compress_type=ZIP_DEFLATED)
    run("zipalign", "-P", "16", "4", raw, aligned)
    run("zipalign", "-c", "-P", "16", "4", aligned)
    info = output("aapt2", "dump", "badging", aligned)
    require(info.startswith(PACKAGE) and "uses-library-not-required:'com.google.android.wearable'" in info,
            "Manifest verification failed")
    with ZipFile(aligned) as apk:
        require(apk.testzip() is None, "ZIP integrity check failed")
        require({n: digest(apk.read(n)) for n in apk.namelist() if n.startswith("lib/")
                 and n.endswith(".so")} == libs, "Native library mismatch")
        require(b"com.android.settings.panel.action.MEDIA_OUTPUT" not in apk.read("classes.dex")
                and b"android.settings.bluetooth.HEADSET" in apk.read("classes.dex"), "Routing mismatch")
    with aligned.open("rb") as src, target.open("xb") as dest:
        shutil.copyfileobj(src, dest)
    print("Unsigned APK:", target, digest(target.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--android-jar", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True, help="Directory of pinned JARs")
    parser.add_argument("--fetch-tools", action="store_true", help="Download missing JARs and verify hashes")
    args = parser.parse_args()
    require(args.android_jar.is_file() and args.archive.is_file(), "Missing android.jar or export ZIP")
    require(not args.output.exists(), "Choose a fresh output path")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        splits, libs = verify_export(args.archive, work)
        editor, cp = tools(args.tools, args.fetch_tools)
        merged = work / "merged.apk"
        run("java", "-jar", editor, "m", "-i", splits, "-o", merged, "-validate-modules",
            "-extractNativeLibs", "true")
        package(work, merged, rebuild(work, merged, cp, args.android_jar), libs, args.output)


if __name__ == "__main__":
    main()
