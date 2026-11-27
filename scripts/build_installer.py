"""Build DocFinder native launcher + Inno Setup 6 optional-components installer.

Usage:
    python scripts/build_installer.py [--skip-iscc] [--python-dir <dir>] [--doubao-dir <dir>]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STAGING_DIR = PROJECT_ROOT / "build" / "installer_staging"
OUTPUT_DIR = PROJECT_ROOT / "dist" / "installer"
ISS_PATH = PROJECT_ROOT / "installer" / "DocFinder.iss"
LAUNCHER_CS = PROJECT_ROOT / "installer" / "DocFinderLauncher.cs"

APP_INCLUDE_DIRS = ("core", "ui", "assets", "scripts", "prompts")
APP_INCLUDE_FILES = ("main.py", "Reset-Database.bat", "LICENSE", "README.md")
IGNORE_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", "tests", "data"}
IGNORE_SUFFIXES = {".pyc", ".pyo"}


def find_csc() -> Path:
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    found = shutil.which("csc.exe")
    if found:
        return Path(found)
    raise FileNotFoundError("找不到 .NET Framework csc.exe，无法编译原生启动器。")


def find_iscc() -> Path | None:
    candidates = [
        Path(r"F:\Antigravity\Workspace\tools\InnoSetup6\ISCC.exe"),
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
        Path(r"D:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    return Path(found) if found else None


def prepare_icon(staging: Path) -> Path:
    sys.path.insert(0, str(PROJECT_ROOT))
    from ui.app_icon import _build_ico_bytes

    ico_path = staging / "docfinder.ico"
    ico_path.write_bytes(_build_ico_bytes())
    return ico_path


def compile_launcher(staging: Path, ico_path: Path) -> Path:
    csc = find_csc()
    out_exe = staging / "DocFinder.exe"
    cmd = [
        str(csc),
        "/nologo",
        "/optimize+",
        "/target:winexe",
        "/codepage:65001",
        "/reference:System.Windows.Forms.dll",
        "/reference:System.Drawing.dll",
        f"/win32icon:{ico_path}",
        f"/out:{out_exe}",
        str(LAUNCHER_CS),
    ]
    print(f"[1/5] 编译原生启动器：{out_exe}")
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not out_exe.is_file():
        raise RuntimeError(f"csc.exe 编译失败：\n{res.stdout}\n{res.stderr}")
    return out_exe


def _copy_ignore(_src: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        if name in IGNORE_DIR_NAMES or any(name.endswith(s) for s in IGNORE_SUFFIXES):
            ignored.add(name)
    return ignored


def stage_app_sources(staging: Path) -> None:
    print("[2/5] 收集 DocFinder 主程序源码...")
    app_dir = staging / "app"
    app_dir.mkdir(parents=True, exist_ok=True)
    for rel_file in APP_INCLUDE_FILES:
        src = PROJECT_ROOT / rel_file
        if src.is_file():
            shutil.copy2(src, app_dir / rel_file)
    for rel_dir in APP_INCLUDE_DIRS:
        src_dir = PROJECT_ROOT / rel_dir
        if src_dir.is_dir():
            shutil.copytree(src_dir, app_dir / rel_dir, ignore=_copy_ignore, dirs_exist_ok=True)


def stage_python_runtime(staging: Path, python_dir: Path) -> None:
    print(f"[3/5] 收集可选内置 Python 运行环境：{python_dir}")
    dst = staging / "runtime" / "python"
    dst.mkdir(parents=True, exist_ok=True)

    for fname in ("python.exe", "pythonw.exe", "python3.dll", "python310.dll",
                  "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        src = python_dir / fname
        if src.is_file():
            shutil.copy2(src, dst / fname)

    # DLLs
    dlls_src = python_dir / "DLLs"
    if dlls_src.is_dir():
        shutil.copytree(
            dlls_src,
            dst / "DLLs",
            ignore=shutil.ignore_patterns("*.pdb", "__pycache__"),
            dirs_exist_ok=True,
        )

    # tcl (Tkinter 需要)
    tcl_src = python_dir / "tcl"
    if tcl_src.is_dir():
        shutil.copytree(
            tcl_src,
            dst / "tcl",
            ignore=shutil.ignore_patterns("demos", "tzdata", "__pycache__"),
            dirs_exist_ok=True,
        )

    # Lib（精简标准库：排除 site-packages、test、idlelib、turtledemo 等无关大目录）
    lib_src = python_dir / "Lib"
    if lib_src.is_dir():
        def _lib_ignore(directory: str, names: list[str]) -> set[str]:
            rel = Path(directory).resolve()
            skip = {"__pycache__", "test", "tests", "idlelib", "turtledemo", "ensurepip", "venv"}
            if rel == lib_src.resolve():
                skip.add("site-packages")
            return {n for n in names if n in skip or n.endswith((".pyc", ".pyo"))}

        shutil.copytree(lib_src, dst / "Lib", ignore=_lib_ignore, dirs_exist_ok=True)


def stage_doubao_engine(staging: Path, doubao_dir: Path | None) -> None:
    dst = staging / "bundled" / "doubao_cli"
    dst.mkdir(parents=True, exist_ok=True)

    if doubao_dir and doubao_dir.is_dir():
        print(f"[4/5] 收集可选内置豆包 AI 引擎：{doubao_dir}")
        shutil.copytree(doubao_dir, dst, dirs_exist_ok=True)
        return

    local_cli = Path(os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli\app\current"))
    if (local_cli / "doubao.exe").is_file():
        print(f"[4/5] 从本机纯净运行时收集豆包 AI 引擎：{local_cli}")
        shutil.copytree(local_cli, dst, dirs_exist_ok=True)
        return

    legacy_zip = PROJECT_ROOT.parent / "DocFinder-v2.7-win64-full.zip"
    if legacy_zip.is_file():
        print(f"[4/5] 从离线归档提取豆包 AI 引擎：{legacy_zip}")
        with zipfile.ZipFile(legacy_zip, "r") as zf:
            for member in zf.infolist():
                norm = member.filename.replace("\\", "/")
                marker = "bundled/doubao_cli/"
                idx = norm.find(marker)
                if idx == -1 or member.is_dir():
                    continue
                rel = norm[idx + len(marker):]
                if not rel:
                    continue
                target = dst / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src_f, open(target, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f)
        return

    raise FileNotFoundError("未找到可用的豆包 AI 引擎源目录，请通过 --doubao-dir 指定。")


def compile_inno_setup() -> Path:
    iscc = find_iscc()
    if iscc is None:
        raise FileNotFoundError(
            "找不到 Inno Setup 6 编译器 ISCC.exe。"
            "请先安装 Inno Setup 6（例如 F:\\Antigravity\\Workspace\\tools\\InnoSetup6）。"
        )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(iscc),
        f"/DStagingDir={STAGING_DIR}",
        f"/DOutputDirPath={OUTPUT_DIR}",
        str(ISS_PATH),
    ]
    print(f"[5/5] 使用 Inno Setup 编译安装包：{iscc}")
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"ISCC.exe 编译失败：\n{res.stdout}\n{res.stderr}")
    sys.path.insert(0, str(PROJECT_ROOT))
    from ui.copy_text import APP_VERSION_V3

    setup_exe = OUTPUT_DIR / f"DocFinder-Setup-{APP_VERSION_V3}.exe"
    if not setup_exe.is_file():
        raise FileNotFoundError(f"编译结束但未找到输出安装包：{setup_exe}")
    size_mb = setup_exe.stat().st_size / (1024 * 1024)
    print(f"[完成] 安装包已生成：{setup_exe} ({size_mb:.2f} MB)")
    return setup_exe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 DocFinder V3.0.0 Inno Setup 安装包")
    parser.add_argument("--skip-iscc", action="store_true", help="在临时目录编译验证启动器，不调用 ISCC")
    parser.add_argument("--python-dir", type=Path, default=Path(sys.executable).resolve().parent)
    parser.add_argument("--doubao-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.skip_iscc:
        sys.dont_write_bytecode = True
        with tempfile.TemporaryDirectory(prefix="docfinder-launcher-") as temp_dir:
            staging = Path(temp_dir)
            compile_launcher(staging, prepare_icon(staging))
        print("[完成] 原生启动器编译通过。")
        return 0

    if STAGING_DIR.exists():
        shutil.rmtree(STAGING_DIR)
    STAGING_DIR.mkdir(parents=True, exist_ok=True)

    ico_path = prepare_icon(STAGING_DIR)
    compile_launcher(STAGING_DIR, ico_path)
    stage_app_sources(STAGING_DIR)
    stage_python_runtime(STAGING_DIR, args.python_dir)
    stage_doubao_engine(STAGING_DIR, args.doubao_dir)

    compile_inno_setup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
