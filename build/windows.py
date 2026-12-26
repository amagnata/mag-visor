"""Assembles the Windows folder and the installer on Linux (needs mingw-w64 and NSIS)."""
import os, shutil, subprocess, tarfile, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
WIN = Path(os.environ.get("MAG_WIN", "/home/user/win")); DL = Path("/home/user/dl"); X = Path("/home/user/x")
OUT = WIN / "MAG"
shutil.rmtree(OUT, ignore_errors=True); shutil.rmtree(WIN / "python", ignore_errors=True)
with tarfile.open(next(DL.glob("cpython-3.13*windows*.tar.gz"))) as t: t.extractall(WIN, filter="data")
base = WIN / "python"
OUT.mkdir()
for f in base.glob("*.dll"): shutil.copy(f, OUT)
skip = shutil.ignore_patterns("test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "lib2to3", "__pycache__", "pydoc_data", "turtle.py")
shutil.copytree(base / "Lib", OUT / "Lib", ignore=skip)
shutil.copytree(base / "DLLs", OUT / "DLLs", ignore=shutil.ignore_patterns("tcl*", "tk*", "_tkinter*", "_test*", "*.ico"))
site = OUT / "Lib/site-packages"; site.mkdir()
for wheel in (WIN / "wheels").glob("*.whl"):
    with zipfile.ZipFile(wheel) as z: z.extractall(site)
    for data in site.glob("*.data"):
        for part in ("purelib", "platlib"):
            if (data / part).is_dir(): shutil.copytree(data / part, site, dirs_exist_ok=True)
        shutil.rmtree(data)
qt = site / "PySide6"
keep = {"QtCore", "QtGui", "QtWidgets", "QtNetwork"}
for p in list(qt.iterdir()):
    n = p.name
    if p.is_dir():
        if n not in ("plugins", "support"): shutil.rmtree(p)
    elif n.endswith(".pyd"):
        if n.split(".")[0] not in keep: p.unlink()
    elif n.endswith(".dll"):
        if n.startswith("Qt6") and n[3:-4] not in {"Core", "Gui", "Widgets", "Network"} or n.startswith(("opengl32sw", "d3dcompiler", "av", "sw")): p.unlink()
    elif n.endswith((".exe", ".pyi", ".lib")): p.unlink()
for p in list((qt / "plugins").iterdir()):
    if p.name not in ("platforms", "styles", "imageformats", "tls"): shutil.rmtree(p)
for p in (qt / "plugins/platforms").iterdir():
    if p.name != "qwindows.dll": p.unlink()
for p in (qt / "plugins/imageformats").iterdir():
    if p.stem not in ("qico", "qjpeg"): p.unlink()
for d in ("numpy/tests", "numpy/f2py", "numpy/_core/tests", "numpy/_core/lib", "numpy/_core/include"): shutil.rmtree(site / d, ignore_errors=True)
for p in list(site.rglob("tests")):
    if p.is_dir(): shutil.rmtree(p)
for p in list(site.rglob("*.pyi")) + list(site.rglob("*.pdb")) + list(site.rglob("*.lib")): p.unlink()
app = OUT / "app"
# Mono keeps some types in other assemblies than Windows does, so the helper is built against Microsoft's own references.
net = DL / "net472/build/.NETFramework/v4.7.2"
subprocess.run(["mcs", "-nostdlib", "-noconfig", "-sdk:4.5", "-optimize", "-platform:x64", "-target:winexe", f"-out:{ROOT}/sensores/MagSensores.exe",
                *(f"-r:{net}/{n}.dll" for n in ("mscorlib", "System", "System.Core", "Facades/netstandard")),
                f"-r:{ROOT}/sensores/lib/LibreHardwareMonitorLib.dll", f"{ROOT}/sensores/MagSensores.cs"], check=True)
shutil.copytree(ROOT / "app", app, ignore=shutil.ignore_patterns("__pycache__", "tools"))
(app / "firmware").mkdir()
for v in ("ili9341", "st7789"): shutil.copy(ROOT / f"firmware/bin/mag-{v}.bin", app / "firmware")
shutil.copytree(ROOT / "sensores/lib", app / "sensores")
shutil.copy(ROOT / "sensores/MagSensores.exe", app / "sensores"); shutil.copy(ROOT / "app/tools/PresentMon.exe", app / "sensores")
(app / "sensores/tarefa.xml").write_bytes((ROOT / "build/tarefa.xml").read_text(encoding="utf-8").encode("utf-16"))
shutil.copytree(ROOT / "licencas", OUT / "licencas")
for info in site.glob("*.dist-info"):
    for lic in [p for p in info.rglob("*") if p.is_file() and any(w in p.name.upper() for w in ("LICEN", "COPYING", "NOTICE"))]:
        shutil.copy(lic, OUT / "licencas" / f"{info.name.split('-')[0]}-{lic.name}")
b = WIN / "obj"; b.mkdir(exist_ok=True)
for n in ("launcher.rc", "launcher.manifest"): shutil.copy(ROOT / "build" / n, b)
shutil.copy(ROOT / "app/mag.ico", b)
run = lambda *a, **k: subprocess.run([str(x) for x in a], check=True, **k)
run("x86_64-w64-mingw32-windres", "--codepage=65001", "launcher.rc", "launcher.o", cwd=b)
run("x86_64-w64-mingw32-gcc", "-O2", "-s", "-municode", "-mwindows", f"-I{base}/include", ROOT / "build/launcher.c", b / "launcher.o",
    base / "python313.dll", "-lshell32", "-o", OUT / "MAG.exe")
run("python3", "-m", "compileall", "-q", "-j4", "--invalidation-mode", "unchecked-hash", "-s", OUT, OUT / "Lib", app) if os.sys.version_info[:2] == (3, 13) else None
size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()); print("pasta", size // 2**20, "MB")
shutil.copy(DL / "pawnio.exe", b / "PawnIO_setup.exe")
target = WIN / "MAG-Instalador.exe"
if "--sem-instalador" not in os.sys.argv:
    run("makensis", "-V2", f"-DSAIDA={target}", f"-DFONTE={OUT}", f"-DPAWNIO={b}/PawnIO_setup.exe", ROOT / "build/instalador.nsi"); print(target.stat().st_size / 2**20)
