"""Builds GameLogger.apk, the Android app (a window onto the GameLogger dashboard of a PC on the same Wi-Fi), from this
folder with a JDK (11 or newer) and the Android SDK's build-tools and one platform. No Gradle or Android Studio.

    python build_apk.py [--out FILE] [--sdk DIR] [--jdk DIR]

The SDK is looked for in --sdk, ANDROID_HOME, ANDROID_SDK_ROOT, phone\\android\\tools\\sdk and %LOCALAPPDATA%\\Android\\Sdk;
the JDK in --jdk, phone\\android\\tools\\jdk, JAVA_HOME and PATH. When either is missing it says so and exits with 3,
so the installers can still be built without the app.

Signing: phones only install an update of the app when it's signed with the same key as before, so the key is kept:
phone\\android\\signing\\gamelogger.keystore, made on the first build (keep it and back it up; it's never committed).
GL_APK_KEYSTORE (a keystore file) and GL_APK_KEYSTORE_PASS use another one, for example in GitHub Actions."""
import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = os.name == "nt"
EXE = ".exe" if WIN else ""
BAT = ".bat" if WIN else ""
MISSING = 3


def say(t):
    print(t, flush=True)


def run(cmd, env):
    r = subprocess.run([str(c) for c in cmd], env=env, text=True, capture_output=True)
    if r.returncode != 0:
        say(r.stdout + r.stderr)
        sys.exit(f"failed: {Path(str(cmd[0])).name} (exit {r.returncode})")
    return r.stdout + r.stderr


def find_sdk(arg):
    for c in (arg, os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"), HERE / "tools" / "sdk",
              Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" if WIN else None):
        if c and (Path(c) / "build-tools").is_dir() and (Path(c) / "platforms").is_dir():
            return Path(c)
    return None


def find_jdk(arg):
    for c in (arg, HERE / "tools" / "jdk", os.environ.get("JAVA_HOME")):
        if c and (Path(c) / "bin" / f"javac{EXE}").is_file():
            return Path(c)
    javac = shutil.which("javac")
    return Path(javac).resolve().parent.parent if javac else None


def ver_key(name):
    return [int(x) for x in re.findall(r"\d+", name)] or [0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(HERE / "build" / "GameLogger.apk"))
    ap.add_argument("--sdk")
    ap.add_argument("--jdk")
    a = ap.parse_args()

    sdk, jdk = find_sdk(a.sdk), find_jdk(a.jdk)
    if not sdk or not jdk:
        say("The Android app wasn't built: " + ("no Android SDK found (set ANDROID_HOME)" if not sdk else "no JDK found (set JAVA_HOME)"))
        return MISSING
    tools = [d for d in sorted((sdk / "build-tools").iterdir(), key=lambda d: ver_key(d.name), reverse=True)
             if all((d / f).is_file() for f in (f"aapt2{EXE}", f"d8{BAT}", f"zipalign{EXE}", f"apksigner{BAT}"))]
    plats = [d for d in sorted((sdk / "platforms").iterdir(), key=lambda d: ver_key(d.name), reverse=True)
             if (d / "android.jar").is_file() and ver_key(d.name)[0] >= 26
             and re.fullmatch(r"android-\d+(\.\d+)?", d.name)]          # released platforms, not betas or previews
    if not tools or not plats:
        say(f"The Android app wasn't built: the SDK in {sdk} has no " + ("build-tools" if not tools else "platform (android-26 or newer)"))
        return MISSING
    bt, jar = tools[0], plats[0] / "android.jar"
    env = dict(os.environ, JAVA_HOME=str(jdk), PATH=str(jdk / "bin") + os.pathsep + os.environ.get("PATH", ""))
    jv = run([jdk / "bin" / f"javac{EXE}", "-version"], env).strip()
    if ver_key(jv.split()[-1])[0] < 11:
        say(f"The Android app wasn't built: the JDK in {jdk} is {jv}; it needs 11 or newer")
        return MISSING
    say(f"Android app: {jv}, build-tools {bt.name}, {plats[0].name}")

    work = HERE / "build" / "work"
    if work.exists():
        shutil.rmtree(work)
    for d in ("gen", "classes", "dex"):
        (work / d).mkdir(parents=True)
    res, unaligned, aligned = work / "res.zip", work / "unaligned.apk", work / "aligned.apk"
    run([bt / f"aapt2{EXE}", "compile", "--dir", HERE / "res", "-o", res], env)
    run([bt / f"aapt2{EXE}", "link", "-I", jar, "--manifest", HERE / "AndroidManifest.xml", "--java", work / "gen",
         "-o", unaligned, res], env)
    sources = sorted((HERE / "src").rglob("*.java")) + sorted((work / "gen").rglob("*.java"))
    run([jdk / "bin" / f"javac{EXE}", "--release", "11", "-encoding", "UTF-8", "-classpath", jar, "-d", work / "classes", *sources], env)
    run([bt / f"d8{BAT}", "--release", "--min-api", "26", "--lib", jar, "--output", work / "dex",
         *sorted((work / "classes").rglob("*.class"))], env)
    with zipfile.ZipFile(unaligned, "a", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(work / "dex" / "classes.dex", "classes.dex")
    run([bt / f"zipalign{EXE}", "-f", "-p", "4", unaligned, aligned], env)

    ks = Path(os.environ.get("GL_APK_KEYSTORE") or HERE / "signing" / "gamelogger.keystore")
    pw = os.environ.get("GL_APK_KEYSTORE_PASS") or "gamelogger-phone"
    if not ks.is_file():
        ks.parent.mkdir(parents=True, exist_ok=True)
        run([jdk / "bin" / f"keytool{EXE}", "-genkeypair", "-keystore", ks, "-alias", "gamelogger", "-keyalg", "RSA",
             "-keysize", "2048", "-validity", "10000", "-storepass", pw, "-keypass", pw, "-dname", "CN=Hamiltons GameLogger"], env)
        say(f"  made a new signing key: {ks} (keep it and back it up: app updates need the same key)")
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    run([bt / f"apksigner{BAT}", "sign", "--ks", ks, "--ks-key-alias", "gamelogger", "--ks-pass", f"pass:{pw}",
         "--key-pass", f"pass:{pw}", "--out", out, aligned], env)
    run([bt / f"apksigner{BAT}", "verify", out], env)
    idsig = Path(str(out) + ".idsig")
    if idsig.exists():
        idsig.unlink()
    say(f"  {out} ({out.stat().st_size:,} bytes, signature checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
