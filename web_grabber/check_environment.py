import os
import re
import shutil
import subprocess
import sys


def _run_cmd(command):
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=5
        )
        if result.returncode == 0:
            return (result.stdout or result.stderr).strip()
    except Exception:
        pass
    return None


def _get_version_major(output):
    match = re.search(r"(\d+)\.", output or "")
    return match.group(1) if match else None


def check_python_version(min_minor=9):
    version = sys.version_info
    print("[CHECK] Python {}.{}.{}".format(version.major, version.minor, version.micro))
    if version.major < 3 or (version.major == 3 and version.minor < min_minor):
        print("[FAIL] Python 3.{}+ required".format(min_minor))
        return False
    print("[OK] Python version")
    return True


def check_playwright():
    print("[CHECK] Playwright...")
    try:
        import playwright
        print("[OK] Playwright package installed")
    except ImportError:
        print("[FAIL] playwright not installed. Run: pip install playwright && python -m playwright install chromium")
        return False

    result = _run_cmd([sys.executable, "-m", "playwright", "install", "--dry-run"])
    if result and "chromium" in result.lower():
        print("[OK] Chromium browser available")
    else:
        print("[WARN] Chromium may not be installed. Run: python -m playwright install chromium")
    return True


def check_appium():
    print("[CHECK] Appium...")
    try:
        import appium
        print("[OK] appium-python-client installed")
    except ImportError:
        print("[FAIL] Appium-Python-Client not installed. Run: pip install Appium-Python-Client")
        return False

    appium_path = shutil.which("appium")
    if appium_path:
        version = _run_cmd(["appium", "--version"])
        print("[OK] Appium CLI: {}".format(version or "found"))
    else:
        print("[WARN] appium CLI not in PATH. Install: npm install -g appium")
    return True


def check_android_sdk():
    print("[CHECK] Android SDK...")
    android_home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if android_home:
        print("[OK] ANDROID_HOME: {}".format(android_home))
    else:
        print("[WARN] ANDROID_HOME not set")

    adb_path = shutil.which("adb")
    if not adb_path:
        print("[FAIL] adb not found. Install Android SDK platform-tools")
        return False

    output = _run_cmd(["adb", "devices"])
    if output:
        lines = [l.strip() for l in output.splitlines() if l.strip() and "List of devices" not in l]
        if lines:
            print("[OK] {} device(s) connected".format(len(lines)))
            for line in lines:
                print("     {}".format(line))
        else:
            print("[WARN] No devices connected. Start an emulator or connect a device")
    return True


def _find_chrome():
    program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local_appdata = os.environ.get("LOCALAPPDATA")

    candidates = [
        os.path.join(program_files, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(program_files_x86, "Google", "Chrome", "Application", "chrome.exe"),
        *([os.path.join(local_appdata, "Google", "Chrome", "Application", "chrome.exe")] if local_appdata else []),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]
    for cmd in ["chrome", "google-chrome", "chromium"]:
        found = shutil.which(cmd)
        if found:
            candidates.append(found)

    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        if os.path.exists(path):
            version = _run_cmd([path, "--version"])
            if version:
                return path, version

    # Windows registry fallback
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key_path in [
                (winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Google\Chrome\BLBeacon"),
            ]:
                try:
                    with winreg.OpenKey(hive, key_path) as key:
                        ver, _ = winreg.QueryValueEx(key, "version")
                        if ver:
                            return "(registry)", "Google Chrome {}".format(ver)
                except OSError:
                    continue
        except ImportError:
            pass

    return None, None


def check_chrome():
    print("[CHECK] Chrome browser...")
    path, version = _find_chrome()
    if version:
        print("[OK] {}".format(version))
        if path and path != "(registry)":
            print("     Path: {}".format(path))
        return True
    print("[FAIL] Chrome not found. Install: https://www.google.com/chrome/")
    return False


def check_all(mode="all"):
    print("=" * 50)
    print("Environment Check (mode={})".format(mode))
    print("=" * 50)
    print()

    results = []
    results.append(("Python", check_python_version()))

    if mode in ("web", "all"):
        print()
        results.append(("Playwright", check_playwright()))
        print()
        results.append(("Chrome", check_chrome()))

    if mode in ("mobile", "all"):
        print()
        results.append(("Appium", check_appium()))
        print()
        results.append(("Android SDK", check_android_sdk()))

    print()
    print("=" * 50)
    print("Results:")
    all_ok = True
    for name, ok in results:
        status = "PASS" if ok else "FAIL"
        print("  {} {}".format(name, status))
        if not ok:
            all_ok = False
    print("=" * 50)

    if all_ok:
        print("\nAll checks passed!")
    else:
        print("\nSome checks failed. Fix the issues above.")
    return all_ok


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Environment check")
    parser.add_argument(
        "--mode", choices=["web", "mobile", "all"], default="all",
        help="Check mode: web, mobile, or all (default: all)",
    )
    args = parser.parse_args()
    ok = check_all(args.mode)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
