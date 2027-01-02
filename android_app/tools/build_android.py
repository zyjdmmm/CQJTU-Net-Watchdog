# -*- coding: utf-8 -*-
"""Build CampusNetAndroid.apk without Gradle (aapt2 + javac + d8 + zipalign + apksigner).

Prints ASCII English status only. Uses the portable toolchain under D:\\AndroidToolchain.
"""
import glob
import os
import secrets
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
ROOT = os.path.dirname(APP)
TOOLCHAIN = os.environ.get("ANDROID_TOOLCHAIN", r"D:\AndroidToolchain")
SDK = os.path.join(TOOLCHAIN, "sdk")
ANDROID_JAR = os.path.join(SDK, "platforms", "android-34", "android.jar")
BUILD_TOOLS = os.path.join(SDK, "build-tools", "34.0.0")
AAPT2 = os.path.join(BUILD_TOOLS, "aapt2.exe")
ZIPALIGN = os.path.join(BUILD_TOOLS, "zipalign.exe")
D8_JAR = os.path.join(BUILD_TOOLS, "lib", "d8.jar")
APKSIGNER_JAR = os.path.join(BUILD_TOOLS, "lib", "apksigner.jar")

JDK_DIRS = sorted(glob.glob(os.path.join(TOOLCHAIN, "jdk17", "jdk-*")))
if not JDK_DIRS:
    raise SystemExit("JDK 17 not found under " + TOOLCHAIN)
JDK = JDK_DIRS[-1]
JAVA = os.path.join(JDK, "bin", "java.exe")
JAVAC = os.path.join(JDK, "bin", "javac.exe")
KEYTOOL = os.path.join(JDK, "bin", "keytool.exe")

BUILD = os.path.join(APP, "build")
GEN = os.path.join(BUILD, "gen")
CLASSES = os.path.join(BUILD, "classes")
DEX_DIR = os.path.join(BUILD, "dex")
HOST_CLASSES = os.path.join(BUILD, "host_classes")
DIST = os.path.join(APP, "dist")
KEYSTORE = os.path.join(APP, "keystore", "campusnet.keystore")
KS_PROPERTIES = os.path.join(APP, "keystore", "keystore.properties")
KS_ALIAS = "campusnet"
FINAL_NAME = "重庆交通大学网络看门狗-Android版.apk"
VERSION_CODE = "12"
VERSION_NAME = "2.10"


def load_or_create_keystore_password():
    """Read signing password from env or ignored keystore.properties.

    The password is never stored in source control.  If a brand-new keystore
    must be generated, a random password is created and saved next to it.
    """
    env = os.environ.get("CAMPUS_ANDROID_KS_PASS", "").strip()
    if env:
        return env
    if os.path.exists(KS_PROPERTIES):
        try:
            with open(KS_PROPERTIES, "r", encoding="utf-8") as f:
                for line in f:
                    if "=" in line:
                        k, v = line.split("=", 1)
                        if k.strip() == "store_password" and v.strip():
                            return v.strip()
        except Exception:
            pass
    if os.path.exists(KEYSTORE):
        raise SystemExit(
            "keystore password missing: set CAMPUS_ANDROID_KS_PASS or create "
            "android_app/keystore/keystore.properties with store_password=..."
        )
    os.makedirs(os.path.dirname(KS_PROPERTIES), exist_ok=True)
    pwd = secrets.token_urlsafe(18)
    with open(KS_PROPERTIES, "w", encoding="utf-8") as f:
        f.write("store_password=%s\n" % pwd)
    try:
        os.chmod(KS_PROPERTIES, 0o600)
    except Exception:
        pass
    return pwd


def run(cmd, capture=False):
    print("RUN", os.path.basename(cmd[0]), " ".join(cmd[1:3]), flush=True)
    res = subprocess.run(cmd, stdout=subprocess.PIPE if capture else None,
                         stderr=subprocess.STDOUT if capture else None, text=True,
                         encoding="utf-8", errors="replace")
    if res.returncode != 0:
        if capture and res.stdout:
            print(res.stdout[-4000:], flush=True)
        raise SystemExit("COMMAND_FAILED rc=%d: %s" % (res.returncode, cmd[0]))
    return res.stdout or ""


def host_selftest():
    print("STEP host url selftest", flush=True)
    os.makedirs(HOST_CLASSES, exist_ok=True)
    src = os.path.join(APP, "java", "com", "cqjtu", "campusnet", "PortalUrls.java")
    src_ctx = os.path.join(APP, "java", "com", "cqjtu", "campusnet", "PortalContext.java")
    test = os.path.join(HERE, "PortalUrlsSelfTest.java")
    run([JAVAC, "-encoding", "UTF-8", "-d", HOST_CLASSES, src, src_ctx, test])
    out = run([JAVA, "-cp", HOST_CLASSES, "PortalUrlsSelfTest"], capture=True)
    print(out.strip(), flush=True)


def compile_android():
    print("STEP aapt2 compile", flush=True)
    compiled = os.path.join(BUILD, "compiled_res.zip")
    run([AAPT2, "compile", "--dir", os.path.join(APP, "res"), "-o", compiled])

    print("STEP aapt2 link", flush=True)
    os.makedirs(GEN, exist_ok=True)
    base_apk = os.path.join(BUILD, "base.apk")
    run([
        AAPT2, "link",
        "-o", base_apk,
        "-I", ANDROID_JAR,
        "--manifest", os.path.join(APP, "AndroidManifest.xml"),
        "--java", GEN,
        "-A", os.path.join(APP, "assets"),
        "--min-sdk-version", "26",
        "--target-sdk-version", "34",
        "--version-code", VERSION_CODE,
        "--version-name", VERSION_NAME,
        "--auto-add-overlay",
        compiled,
    ])

    print("STEP javac", flush=True)
    os.makedirs(CLASSES, exist_ok=True)
    java_files = glob.glob(os.path.join(GEN, "**", "*.java"), recursive=True)
    java_files += glob.glob(os.path.join(APP, "java", "**", "*.java"), recursive=True)
    boot_cp = ANDROID_JAR + os.pathsep + os.path.join(BUILD_TOOLS, "core-lambda-stubs.jar")
    run([
        JAVAC, "-J-Duser.language=en", "-J-Duser.country=US",
        "-encoding", "UTF-8", "-source", "8", "-target", "8",
        "-Xlint:-options", "-bootclasspath", boot_cp, "-classpath", ANDROID_JAR,
        "-d", CLASSES,
    ] + java_files)

    print("STEP d8", flush=True)
    os.makedirs(DEX_DIR, exist_ok=True)
    class_files = glob.glob(os.path.join(CLASSES, "**", "*.class"), recursive=True)
    run([
        JAVA, "-cp", D8_JAR, "com.android.tools.r8.D8",
        "--release", "--min-api", "26",
        "--lib", ANDROID_JAR,
        "--output", DEX_DIR,
    ] + class_files)
    dex = os.path.join(DEX_DIR, "classes.dex")
    if not os.path.exists(dex):
        raise SystemExit("classes.dex not generated")

    print("STEP package classes.dex", flush=True)
    unsigned = os.path.join(BUILD, "unsigned.apk")
    with zipfile.ZipFile(base_apk, "r") as zin, zipfile.ZipFile(unsigned, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = item.compress_type
            zi.external_attr = item.external_attr
            zi.internal_attr = item.internal_attr
            zi.create_system = item.create_system
            zout.writestr(zi, data)
        zi = zipfile.ZipInfo("classes.dex", date_time=(2026, 1, 1, 0, 0, 0))
        zi.compress_type = zipfile.ZIP_DEFLATED
        zout.writestr(zi, open(dex, "rb").read())

    print("STEP zipalign", flush=True)
    aligned = os.path.join(BUILD, "aligned.apk")
    run([ZIPALIGN, "-f", "4", unsigned, aligned])

    print("STEP sign", flush=True)
    os.makedirs(os.path.dirname(KEYSTORE), exist_ok=True)
    ks_pass = load_or_create_keystore_password()
    if not os.path.exists(KEYSTORE):
        run([
            KEYTOOL, "-genkeypair", "-v",
            "-keystore", KEYSTORE, "-storetype", "PKCS12",
            "-storepass", ks_pass, "-keypass", ks_pass,
            "-alias", KS_ALIAS, "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-dname", "CN=Chongqing Jiaotong University Network Watchdog, OU=CQJTU, O=CQJTU, L=Chongqing, ST=Chongqing, C=CN",
        ])
    os.makedirs(DIST, exist_ok=True)
    final_apk = os.path.join(DIST, FINAL_NAME)
    run([
        JAVA, "-jar", APKSIGNER_JAR, "sign",
        "--ks", KEYSTORE, "--ks-key-alias", KS_ALIAS,
        "--ks-pass", "pass:" + ks_pass, "--key-pass", "pass:" + ks_pass,
        "--out", final_apk, aligned,
    ])
    verify = run([JAVA, "-jar", APKSIGNER_JAR, "verify", "--verbose", "--print-certs", final_apk], capture=True)
    print(verify.strip(), flush=True)

    badging = run([AAPT2, "dump", "badging", final_apk], capture=True)
    for line in badging.splitlines():
        if line.startswith(("package:", "sdkVersion:", "targetSdkVersion:", "uses-permission:", "application-label:", "launchable-activity:")):
            print("BADGING", line, flush=True)
    with zipfile.ZipFile(final_apk) as z:
        names = set(z.namelist())
        for needed in ("classes.dex", "AndroidManifest.xml", "resources.arsc",
                       "assets/www/index.html", "assets/www/app.css", "assets/www/app.js"):
            if needed not in names:
                raise SystemExit("missing in APK: " + needed)
        print("APK_ENTRIES", len(names), flush=True)

    root_copy = os.path.join(ROOT, FINAL_NAME)
    shutil.copyfile(final_apk, root_copy)
    size = os.path.getsize(final_apk)
    print("BUILD_OK size=%d root_copy=%s" % (
        size, root_copy.encode("unicode_escape").decode("ascii")), flush=True)


def main():
    if os.path.exists(BUILD):
        shutil.rmtree(BUILD)
    os.makedirs(BUILD, exist_ok=True)
    host_selftest()
    compile_android()


if __name__ == "__main__":
    main()