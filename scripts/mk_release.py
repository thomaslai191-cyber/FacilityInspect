#!/usr/bin/env python3
"""重打发布三件（zip + SHA256SUMS.txt + .sha.txt），并自检。

为什么要有这个脚本：12-07 出现过"发布件比源码旧 30 分钟"的事故 —— 手工打包一旦忘了重跑，
门槛就悄悄回到未完成状态。这里把顺序钉死，并且**任何一步不过就 exit 1**。

用法：python scripts/mk_release.py [版本号]   （默认 v1.2.0）
"""
import hashlib
import io
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    ver = (sys.argv[1] if len(sys.argv) > 1 else "v1.2.0").lstrip("v")
    outdir = os.path.join(ROOT, "release", "v" + ver)
    exe = os.path.join(ROOT, "dist", "FacilityInspect.exe")
    readme = os.path.join(ROOT, "release", "README.txt")
    lic = os.path.join(ROOT, "LICENSE")
    for f, why in ((readme, "zip 里的使用说明"), (lic, "MIT 授权文本")):
        if not os.path.exists(f):
            print("BREAK|缺 %s（%s）" % (f, why))
            return 1
    os.makedirs(outdir, exist_ok=True)

    if not os.path.exists(exe):
        print("BREAK|没有 dist/FacilityInspect.exe，先跑 pyinstaller")
        return 1
    # 只比"真的会打进包"的文件：顶层 .py、static/、docs/、tools/、presets/、spec、以及 zip 里的 README。
    # 第一版这里扫全项目，结果把自己（scripts/mk_release.py）也算成源码，
    # 每次刚写完脚本就报"exe 过期"——那是误报，不是信号。
    bundle_dirs = ["static", "docs", "tools", "presets"]
    cand = [os.path.join(ROOT, f) for f in os.listdir(ROOT)
            if f.endswith((".py", ".spec")) or f == "FacilityInspect.spec"]
    # README.txt 与 LICENSE 只进 zip、不进 exe，所以不参与"exe 是否过期"的判断（否则每次改说明都要重打 90 秒）
    for d in bundle_dirs:
        for dp, _dns, fns in os.walk(os.path.join(ROOT, d)):
            cand += [os.path.join(dp, fn) for fn in fns]
    cand = [c for c in cand if os.path.isfile(c)]
    newest = max(cand, key=os.path.getmtime)
    newest_src = os.path.getmtime(newest)
    if os.path.getmtime(exe) < newest_src:
        print("BREAK|exe 比打进包的源码旧 —— exe mtime %s，最新文件 %s mtime %s，必须重打"
              % (int(os.path.getmtime(exe)), os.path.relpath(newest, ROOT), int(newest_src)))
        return 1

    zipname = "FacilityInspect-win64.zip"
    zpath = os.path.join(outdir, zipname)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(exe, "FacilityInspect.exe")
        z.write(readme, "README.txt")
        # MIT 要求授权文本随发行件走；之前 zip 里只有 README.txt，等于发二进制不带许可证
        z.write(lic, "LICENSE")
        z.writestr("data/.keep", b"")
    zs = sha(zpath)
    zb = os.path.getsize(zpath)

    # SHA256SUMS：文件名字段只能是纯文件名。v1.1.0 那份把字节数写进文件名，
    # 结果 `sha256sum -c` 永远 FAILED（12-07 实测）。也不要留空行：空行被判 improperly formatted。
    sums = os.path.join(outdir, "SHA256SUMS.txt")
    io.open(sums, "w", encoding="utf-8", newline="\n").write(zs + "  " + zipname + "\n")

    side = os.path.join(outdir, zipname + ".sha.txt")
    io.open(side, "w", encoding="utf-8", newline="\n").write(
        zs + "  " + zipname + " (" + str(zb) + "B)\n"
        + "exe sha256 " + sha(exe) + " (" + str(os.path.getsize(exe)) + "B)\n")

    # zip 必须同时不比 exe 与 README 旧（这次事故的形状就是 zip 里装着旧 exe）
    stale = [os.path.basename(f) for f in (exe, readme, lic)
             if os.path.getmtime(zpath) < os.path.getmtime(f)]
    if stale:
        print("BREAK|zip 比这些文件旧:", stale)
        return 1

    r = subprocess.run(["sha256sum", "-c", "SHA256SUMS.txt"], cwd=outdir,
                       capture_output=True, text=True)
    print("zip      %d B  sha256 %s" % (zb, zs))
    print("exe      %d B  sha256 %s" % (os.path.getsize(exe), sha(exe)))
    print("manifest %d B" % os.path.getsize(sums))
    print("sha256sum -c → exit=%s | %s" % (r.returncode, (r.stdout or r.stderr).strip()))
    if r.returncode != 0 or "OK" not in (r.stdout or ""):
        print("BREAK|自校验没过")
        return 1
    print("OK|发布三件已重打且自校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
