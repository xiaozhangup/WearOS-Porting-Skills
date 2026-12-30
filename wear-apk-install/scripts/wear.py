#!/usr/bin/env python3
"""Inspect a Wear APK or Aurora export. Only --install changes the target."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args):
    p = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    check(not p.returncode, (p.stdout + p.stderr).strip() or f"{args[0]} 失败")
    return p.stdout.strip()


def sha(path):
    with path.open("rb") as fh:
        digest = hashlib.sha256()
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def certificates(path):
    report = run("apksigner", "verify", "--verbose", "--print-certs", path)
    signers = set(re.findall(r"^(?!Source Stamp).*?Signer[^\n]*?certificate SHA-256 digest: ([a-f0-9]{64})", report, re.M | re.I))
    check(signers, f"无法识别 {path.name} 的签名证书，请使用新版 Android Build Tools")
    stamp = re.search(r"^Source Stamp Signer.*?certificate SHA-256 digest: (\w+)", report, re.M)
    source = stamp[1] if stamp and "Verified for SourceStamp: true" in report else "未核实"
    return signers, source


def unpack(src, dest):
    if src.suffix.lower() == ".apk":
        return [src]
    files = []
    with zipfile.ZipFile(src) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            check(entry.filename.lower().endswith(".apk") and "/" not in entry.filename,
                  f"含其他资源或子目录，请另行核实导出结构：{entry.filename}")
            path = dest / f"part-{len(files)}.apk"
            with archive.open(entry) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)
            files.append(path)
    check(files, "导出中没有 APK")
    return files


def inspect(files, package):
    parts, versions, signatures, stamps, abis = {}, set(), set(), set(), set()
    for path in files:
        info = run("aapt2", "dump", "badging", path)
        fields = dict(re.findall(r"(\w+)='([^']*)'", info.splitlines()[0]))
        check(fields.get("name") == package, f"包名不匹配，实际为 {fields.get('name')}")
        split = fields.get("split", "")
        check(split not in parts, f"重复的 APK 分片：{split or 'base'}")
        parts[split] = path
        versions.add(fields["versionCode"])
        cert, stamp = certificates(path)
        signatures.add(tuple(sorted(cert)))
        stamps.add(stamp)
        if not split:
            base, version = info, fields["versionName"]
        with zipfile.ZipFile(path) as apk:
            abis.update(n.split("/")[1] for n in apk.namelist() if n.startswith("lib/") and n.endswith(".so"))
        print(f"{split or 'base'}  {sha(path)}")
    check("" in parts and len(versions) == 1 and len(signatures) == 1, "缺少主包或版本码、签名不一致")
    check(re.search(r"uses-feature: name='android.hardware.type.watch'", base), "未确认手表版，停止安装")
    sdk = re.search(r"^(?:minSdkVersion|sdkVersion):'([0-9]+)'", base, re.M)
    check(sdk, "无法确定最低系统版本")
    required = set(re.findall(r"^uses-library:'([^']+)'", base, re.M))
    manifest = run("aapt2", "dump", "xmltree", "--file", "AndroidManifest.xml", parts[""])
    if len(parts) == 1:
        check(not re.search(r'isSplitRequired\([^)]*\)=true|requiredSplitTypes\([^)]*\)="[^"]+"|com\.android\.vending\.splits\.required[^\n]*\n[^\n]*=true', manifest),
              "主包声明需要分片，不能单独安装")
    code = versions.pop()
    certs = set(signatures.pop())
    print(package, version, "versionCode", code, "minSdk", sdk[1], "ABI", sorted(abis) or "无原生库")
    print("APK 签名 SHA-256", *sorted(certs))
    print("来源签章 SHA-256", *sorted(stamps))
    print("必需共享库", sorted(required))
    return parts, code, int(sdk[1]), required, abis, certs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("package")
    parser.add_argument("--watch", help="ADB 手表序列号，默认只核验")
    parser.add_argument("--install", action="store_true", help="核验后安装或覆盖更新，保留数据")
    args = parser.parse_args()
    check(re.fullmatch(r"[A-Za-z][\w]*(?:\.[A-Za-z][\w]*)+", args.package), "包名无效")
    check(not args.install or args.watch, "安装必须提供 --watch")
    check(args.file.is_file(), "找不到导出文件")
    print(args.file.name, "SHA-256", sha(args.file))
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        files = unpack(args.file.resolve(), dest)
        parts, code, sdk, required, abis, certs = inspect(files, args.package)
        if not args.watch:
            return

        def adb(*cmd):
            return run("adb", "-s", args.watch, *cmd)

        def prop(name):
            return adb("shell", "getprop", name)

        check("feature:android.hardware.type.watch" in adb("shell", "pm", "list", "features").splitlines(),
              "目标设备未报告手表特征，停止安装")
        api = int(prop("ro.build.version.sdk"))
        supported = prop("ro.product.cpu.abilist").split(",")
        libs = {s[8:] for s in adb("shell", "pm", "list", "libraries").splitlines() if s.startswith("library:")}
        print("目标", args.watch, prop("ro.product.model"), "API", api, "ABI", supported, adb("shell", "wm", "density"))
        problems = []
        if api < sdk:
            problems.append(f"系统 API {api} 低于 {sdk}")
        if abis and abis.isdisjoint(supported):
            problems.append("处理器架构不匹配")
        if required - libs:
            problems.append("缺少必需共享库 " + ", ".join(sorted(required - libs)))
        existing = adb("shell", "pm", "list", "packages", args.package).splitlines()
        update = "package:" + args.package in existing
        if update:
            old = adb("shell", "pm", "path", args.package).splitlines()[0].removeprefix("package:")
            adb("pull", old, dest / "installed.apk")
            if not certs.intersection(certificates(dest / "installed.apk")[0]):
                problems.append("已装版与下载版签名不匹配，保留已装应用")
        check(not problems, "未安装。" + "，".join(problems))
        if not args.install:
            print("已完成只读预检，未安装")
            return
        ordered = [parts[k] for k in sorted(parts)]
        print(adb("install-multiple" if len(parts) > 1 else "install", *(["-r"] if update else []), *ordered))
        info = adb("shell", "dumpsys", "package", args.package)
        check(re.search(r"\bversionCode=" + code + r"\b", info), "安装后版本码未通过核对")
        paths = adb("shell", "pm", "path", args.package).splitlines()
        remote = [adb("shell", "sha256sum", p.removeprefix("package:")).split()[0] for p in paths]
        check(sorted(remote) == sorted(sha(p) for p in ordered), "安装后分片哈希不一致，请核实设备状态")
        print("已安装，版本码和所有 APK 的 SHA-256 均已核对")


if __name__ == "__main__":
    main()
