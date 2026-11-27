"""Zero-dependency app icon (32x32 32-bit BGRA Windows .ico).

The icon is rasterised in pure Python (``struct`` only) and written as a
standard ICO container wrapping a single BMP/DIB image, so it loads cleanly in
Windows ``LoadImageW`` and in Tkinter's ``root.iconbitmap()``.

Design: deep-blue (#2563EB) rounded square, a white document page with a folded
corner and blue text lines, plus a gold magnifier.
"""

from __future__ import annotations

import os
import struct

_SIZE = 32
_ICON_NAME = "docfinder.ico"

# Colours (RGB)
_BG = (0x25, 0x63, 0xEB)        # #2563EB deep blue
_WHITE = (0xFF, 0xFF, 0xFF)
_LINE = (0x25, 0x63, 0xEB)      # document text lines
_FOLD = (0xBF, 0xDB, 0xFE)      # folded corner (light blue)
_GOLD = (0xFB, 0xBF, 0x24)      # magnifier (#FBBF24)


# --------------------------------------------------------------------------- #
# Geometry helpers (float coords in a 0..32 canvas)
# --------------------------------------------------------------------------- #
def _in_rounded_rect(x, y, x0, y0, x1, y1, r):
    if x < x0 or x > x1 or y < y0 or y > y1:
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= r * r


def _in_doc(x, y):
    """White document page (8..21 x, 6..21 y) with a cut top-right corner."""
    if not (8.0 <= x <= 21.0 and 6.0 <= y <= 21.0):
        return False
    # Remove the top-right triangle that becomes the folded corner.
    return not ((x - 16.0) + (y - 6.0) > 5.0)


def _in_fold(x, y):
    """The folded corner triangle: (16,6) - (21,6) - (21,11)."""
    return (16.0 <= x <= 21.0) and (6.0 <= y <= 11.0) and (x - 16.0) + (y - 6.0) <= 5.0


def _in_doc_line(x, y):
    if not (9.5 <= x <= 19.5 and 9.0 <= y <= 18.5):
        return False
    for cy in (11.0, 14.0, 17.0):
        if abs(y - cy) <= 0.9:
            # Keep the last line shorter so the magnifier reads clearly.
            if cy == 17.0 and x > 16.5:
                continue
            return True
    return False


def _seg_dist(px, py, ax, ay, bx, by):
    vx = bx - ax
    vy = by - ay
    wx = px - ax
    wy = py - ay
    seg_len2 = vx * vx + vy * vy
    t = 0.0 if seg_len2 == 0.0 else max(0.0, min(1.0, (wx * vx + wy * vy) / seg_len2))
    dx = px - (ax + t * vx)
    dy = py - (ay + t * vy)
    return (dx * dx + dy * dy) ** 0.5


_MAG_CX = 20.0
_MAG_CY = 20.5
_MAG_R_OUT = 4.7
_MAG_R_IN = 3.2


def _in_magnifier(x, y):
    dx = x - _MAG_CX
    dy = y - _MAG_CY
    dist = (dx * dx + dy * dy) ** 0.5
    if _MAG_R_IN <= dist <= _MAG_R_OUT:
        return True
    return _seg_dist(x, y, 24.2, 24.2, 27.2, 27.2) <= 1.15


def _sample(x, y):
    """Return straight RGBA (0..255) for a single sub-pixel sample."""
    if not _in_rounded_rect(x, y, 0.5, 0.5, 31.5, 31.5, 7.0):
        return (0, 0, 0, 0)
    if _in_magnifier(x, y):
        r, g, b = _GOLD
    elif _in_fold(x, y):
        r, g, b = _FOLD
    elif _in_doc(x, y):
        r, g, b = _LINE if _in_doc_line(x, y) else _WHITE
    else:
        r, g, b = _BG
    return (r, g, b, 255)


def _render_pixels():
    """Render 32x32 pixels with 4x4 supersampling; returns top-down BGRA bytes."""
    samples = 4
    step = 1.0 / samples
    offset = step / 2.0
    rows = []
    for py in range(_SIZE):
        row = bytearray()
        for px in range(_SIZE):
            # Accumulate premultiplied colour to avoid dark antialiased edges.
            pr = pg = pb = pa = 0.0
            for sy in range(samples):
                for sx in range(samples):
                    x = px + offset + sx * step
                    y = py + offset + sy * step
                    r, g, b, a = _sample(x, y)
                    af = a / 255.0
                    pr += r * af
                    pg += g * af
                    pb += b * af
                    pa += af
            count = samples * samples
            if pa <= 0.0:
                row += b"\x00\x00\x00\x00"
                continue
            a_out = pa / count
            r_out = int(round(pr / pa))
            g_out = int(round(pg / pa))
            b_out = int(round(pb / pa))
            row += bytes((b_out & 0xFF, g_out & 0xFF, r_out & 0xFF,
                          int(round(a_out * 255)) & 0xFF))
        rows.append(bytes(row))
    return rows


def _build_ico_bytes() -> bytes:
    rows = _render_pixels()                      # top-down
    xor = bytearray()
    for row in reversed(rows):                   # DIB is bottom-up
        xor += row

    # AND mask: 1 bpp, rows padded to 4 bytes (32 px -> 4 bytes).
    and_mask = bytearray()
    for row in reversed(rows):
        bits = 0
        for i in range(_SIZE):
            alpha = row[i * 4 + 3]
            bits = (bits << 1) | (1 if alpha < 128 else 0)
        and_mask += struct.pack(">I", bits)      # 32 bits packed MSB-first

    xor_size = _SIZE * _SIZE * 4
    and_size = len(and_mask)
    bi_size_image = xor_size + and_size

    # BITMAPINFOHEADER (40 bytes). Height is doubled to cover XOR + AND mask.
    bmp_header = struct.pack(
        "<IiiHHIIiiII",
        40,              # biSize
        _SIZE,           # biWidth
        _SIZE * 2,       # biHeight (XOR + AND)
        1,               # biPlanes
        32,              # biBitCount
        0,               # biCompression = BI_RGB
        bi_size_image,   # biSizeImage
        0, 0, 0, 0,      # ppm, clrUsed, clrImportant
    )

    image = bmp_header + bytes(xor) + bytes(and_mask)
    image_offset = 6 + 16

    icondir = struct.pack("<HHH", 0, 1, 1)       # reserved, type=icon, count
    entry = struct.pack(
        "<BBBBHHII",
        _SIZE,           # width  (32)
        _SIZE,           # height (32)
        0,               # colour count (0 for >=8bpp)
        0,               # reserved
        1,               # planes
        32,              # bit count
        len(image),      # bytes in resource
        image_offset,    # offset of image data
    )
    return icondir + entry + image


def _is_valid_ico(path: str) -> bool:
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            head = fh.read(6 + 16)
        if len(head) < 22:
            return False
        reserved, ico_type, count = struct.unpack("<HHH", head[:6])
        if reserved != 0 or ico_type != 1 or count < 1:
            return False
        (w, h, _cc, _rsv, _planes, bpp, nbytes, offset) = struct.unpack(
            "<BBBBHHII", head[6:22]
        )
        if w != _SIZE or h != _SIZE or bpp != 32:
            return False
        return size >= offset + nbytes > 22
    except OSError:
        return False


def ensure_app_icon(app_dir: str) -> str:
    """Ensure ``<app_dir>/data/docfinder.ico`` exists and is valid.

    Generates (or regenerates) a 32x32 32-bit BGRA icon when missing or corrupt.
    Returns the absolute icon path. Never raises for ordinary I/O problems — the
    caller may still use the returned path (it is simply absent on failure).
    """
    data_dir = os.path.join(app_dir, "data")
    ico_path = os.path.abspath(os.path.join(data_dir, _ICON_NAME))

    if os.path.isfile(ico_path) and _is_valid_ico(ico_path):
        return ico_path

    try:
        os.makedirs(data_dir, exist_ok=True)
        payload = _build_ico_bytes()
        tmp_path = ico_path + ".tmp"
        with open(tmp_path, "wb") as fh:
            fh.write(payload)
        os.replace(tmp_path, ico_path)
    except OSError:
        pass
    return ico_path


def open_windows_tray_settings() -> bool:
    """Open the Windows taskbar settings page (tray icon visibility)."""
    if os.name != "nt":
        return False
    try:
        os.startfile("ms-settings:taskbar")
        return True
    except OSError:
        return False


def apply_window_icon(window, app_dir: str | None = None) -> str | None:
    """Set the shared icon on a Tk root or titled Toplevel."""
    from core.config import get_app_dir

    try:
        icon = None
        if app_dir is None:
            parent = getattr(window, "master", None)
            while parent is not None and icon is None:
                icon = getattr(parent, "_docfinder_icon_path", None)
                parent = getattr(parent, "master", None)
        if icon is None:
            app_dir = app_dir or get_app_dir()
            icon = ensure_app_icon(app_dir)
        if os.path.isfile(icon):
            window.iconbitmap(icon)
            window._docfinder_icon_path = icon
            return icon
    except Exception:
        pass
    return None


def create_desktop_shortcut(app_dir: str) -> str:
    """Create or refresh this installation's native Windows desktop shortcut."""
    import base64
    import subprocess
    from core.autostart import startup_target
    from core.config import desktop_dir

    if os.name != "nt":
        raise OSError("仅 Windows 支持创建 DocFinder 桌面快捷方式。")
    app_dir = os.path.abspath(app_dir)
    target, arguments = startup_target(app_dir)
    source_script = os.path.join(app_dir, "main.py")
    if arguments:
        if not os.path.isfile(source_script):
            raise FileNotFoundError(f"找不到启动脚本：{source_script}")
        if os.path.basename(target).casefold() != "pythonw.exe":
            raise FileNotFoundError("找不到图形版 Python：pythonw.exe")
    if not os.path.isfile(target):
        raise FileNotFoundError(f"找不到启动程序：{target}")
    icon = ensure_app_icon(app_dir)
    if not os.path.isfile(icon):
        raise OSError(f"无法生成 DocFinder 图标：{icon}")
    shortcut = os.path.join(desktop_dir(), "DocFinder.lnk")
    script = """
$ErrorActionPreference = 'Stop'
try {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($env:DOCFINDER_SHORTCUT)
    $arguments = [string]$env:DOCFINDER_SHORTCUT_ARGS
    if (Test-Path -LiteralPath $env:DOCFINDER_SHORTCUT) {
        $same = $link.TargetPath -ieq $env:DOCFINDER_SHORTCUT_EXE -and
                $link.Arguments -ieq $arguments
        $legacyArgs = '"' + (Join-Path $env:DOCFINDER_SHORTCUT_DIR 'main.py') + '"'
        $legacy = -not $arguments -and
                  (Split-Path -Leaf $link.TargetPath) -ieq 'pythonw.exe' -and
                  $link.Arguments -ieq $legacyArgs
        if (-not ($same -or $legacy)) {
            throw 'An unrelated DocFinder.lnk already exists; move it before retrying.'
        }
    }
    $link.TargetPath = $env:DOCFINDER_SHORTCUT_EXE
    $link.Arguments = $arguments
    $link.WorkingDirectory = $env:DOCFINDER_SHORTCUT_DIR
    $link.IconLocation = $env:DOCFINDER_SHORTCUT_ICON + ',0'
    $link.Description = 'DocFinder'
    $link.Save()
} catch {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    [Console]::WriteLine($_.Exception.Message)
    exit 1
}
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    env = dict(os.environ, DOCFINDER_SHORTCUT=shortcut, DOCFINDER_SHORTCUT_EXE=target,
               DOCFINDER_SHORTCUT_ARGS=arguments, DOCFINDER_SHORTCUT_DIR=app_dir,
               DOCFINDER_SHORTCUT_ICON=icon)
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode or not os.path.isfile(shortcut):
        raise OSError((completed.stdout or completed.stderr).strip() or "Windows 未能创建桌面快捷方式。")
    return shortcut
