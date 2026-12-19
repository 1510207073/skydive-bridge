"""Compile the Windows bridge, fixture and offline policy tests. Run none of them."""

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / ".build"
COMMON = ("System.dll", "System.Core.dll")
TARGETS = {
    "sky-uia.exe": (
        "exe",
        ("src/SkyUIA.cs", "src/WindowsPolicy.cs"),
        (
            "System.Web.Extensions.dll",
            "WPF/UIAutomationClient.dll",
            "WPF/UIAutomationTypes.dll",
            "WPF/WindowsBase.dll",
        ),
    ),
    "SkydiveFixture.exe": (
        "winexe",
        ("fixture/SkydiveFixture.cs",),
        ("System.Drawing.dll", "System.Windows.Forms.dll", "System.Web.Extensions.dll"),
    ),
    "WindowsPolicyTests.exe": (
        "exe",
        ("tests/WindowsPolicyTests.cs", "src/WindowsPolicy.cs"),
        (),
    ),
    "FakeLauncher.exe": (
        "winexe",
        ("tests/FakeLauncher.cs",),
        ("System.Drawing.dll", "System.Windows.Forms.dll"),
    ),
}


def framework_dir():
    if os.name != "nt" or not os.environ.get("SystemRoot"):
        raise SystemExit("Build the Windows helpers on Windows.")
    base = Path(os.environ["SystemRoot"]) / "Microsoft.NET"
    required = {"csc.exe", *COMMON}
    for _, _, references in TARGETS.values():
        required.update(references)
    for arch in ("Framework64", "Framework"):
        folder = base / arch / "v4.0.30319"
        if all((folder / name).is_file() for name in required):
            return folder
    raise SystemExit("Missing .NET Framework 4.x compiler, WPF or WinForms assemblies.")


def main():
    framework = framework_dir()
    BUILD.mkdir(exist_ok=True)
    # Keep the previous binaries intact if any compilation fails.
    with tempfile.TemporaryDirectory(dir=BUILD) as stage:
        for name, (kind, sources, references) in TARGETS.items():
            subprocess.run(
                [
                    framework / "csc.exe",
                    "/noconfig",
                    "/nologo",
                    "/optimize+",
                    "/codepage:65001",
                    f"/target:{kind}",
                    f"/out:{Path(stage) / name}",
                    *(f"/reference:{framework / ref}" for ref in COMMON + references),
                    *(ROOT / source for source in sources),
                ],
                cwd=ROOT,
                check=True,
            )
        for name in TARGETS:
            (Path(stage) / name).replace(BUILD / name)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
    except OSError as exc:
        raise SystemExit(f"Windows build failed: {exc}") from None
