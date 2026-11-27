#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DocFinder V3.0 · 视觉图标资产生成器
================================================================
纯 Python 标准库实现（math / struct / zlib / pathlib），
不依赖 Pillow / cairo / matplotlib / numpy。

渲染管线
    SDF（有符号距离场，逻辑像素坐标）
        → 4x 超采样逐子像素覆盖率（cov = 0.5 - d * SS）
        → 预乘 alpha 浮点合成
        → 4x4 盒式滤波下采样
        → RGBA8 PNG（zlib 压缩）

输出 assets/icons/ 共 21 张：
    badge_{word,excel,ppt,pdf,text,other}.png        22 x 22
    row_{checked,unchecked}_{6 类}.png               44 x 22  （12 张）
    header_{unchecked,checked,mixed}.png             18 x 18

用法：
    python scripts/generate_v3_icons.py
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

# --------------------------------------------------------------------------
# 全局参数
# --------------------------------------------------------------------------
SS = 4                        # 超采样倍率（4x4 = 16 子像素/目标像素）
SS_SAMPLES = float(SS * SS)

RGBA = Tuple[float, float, float, float]
Point = Tuple[float, float]


def hx(value: str, alpha: float = 1.0) -> RGBA:
    """'#RRGGBB' -> 归一化 RGBA 元组。"""
    v = value.lstrip("#")
    return (
        int(v[0:2], 16) / 255.0,
        int(v[2:4], 16) / 255.0,
        int(v[4:6], 16) / 255.0,
        alpha,
    )


WHITE = hx("#FFFFFF")
PRIMARY = hx("#2563EB")        # 勾选主色
BORDER = hx("#C9D0D9")         # 未勾选边框

TOGGLE_OFF = hx("#C9D0D9")     # matches ui.theme.COLORS["toggle.off"]
TOGGLE_W, TOGGLE_H = 36, 20    # matches ui.theme.SIZES["toggle.width" / "toggle.height"]

TYPE_COLORS = {
    "word": hx("#2B579A"),
    "excel": hx("#217346"),
    "ppt": hx("#C43E1C"),
    "pdf": hx("#D93025"),
    "text": hx("#6B7280"),
    "other": hx("#94A3B8"),
}
TYPE_LETTER = {"word": "W", "excel": "X", "ppt": "P", "text": "T", "other": "?"}
TYPE_ORDER = ("word", "excel", "ppt", "pdf", "text", "other")


# --------------------------------------------------------------------------
# 画布：预乘 alpha 浮点 RGBA
# --------------------------------------------------------------------------
def _u8(v: float) -> int:
    if v <= 0.0:
        return 0
    if v >= 1.0:
        return 255
    return int(v * 255.0 + 0.5)


class Canvas:
    __slots__ = ("w", "h", "pw", "ph", "buf")

    def __init__(self, w: int, h: int) -> None:
        self.w, self.h = int(w), int(h)
        self.pw, self.ph = self.w * SS, self.h * SS
        self.buf = [0.0] * (self.pw * self.ph * 4)

    # 覆盖率光栅化：把任意 SDF 以给定颜色合成进画布
    def fill(self, sdf, color: RGBA, bbox=None) -> None:
        r, g, b, pa = color
        if bbox is None:
            bx0, by0, bx1, by1 = 0.0, 0.0, float(self.w), float(self.h)
        else:
            bx0, by0, bx1, by1 = bbox
        ix0 = max(0, int(math.floor(bx0 * SS)))
        iy0 = max(0, int(math.floor(by0 * SS)))
        ix1 = min(self.pw, int(math.ceil(bx1 * SS)))
        iy1 = min(self.ph, int(math.ceil(by1 * SS)))
        if ix1 <= ix0 or iy1 <= iy0:
            return

        inv = 1.0 / SS
        buf = self.buf
        pw = self.pw
        for j in range(iy0, iy1):
            py = (j + 0.5) * inv
            row = j * pw
            for i in range(ix0, ix1):
                cov = 0.5 - sdf((i + 0.5) * inv, py) * SS
                if cov <= 0.0:
                    continue
                if cov > 1.0:
                    cov = 1.0
                a = cov * pa
                if a <= 0.0:
                    continue
                k = (row + i) << 2
                ia = 1.0 - a
                buf[k] = r * a + buf[k] * ia
                buf[k + 1] = g * a + buf[k + 1] * ia
                buf[k + 2] = b * a + buf[k + 2] * ia
                buf[k + 3] = a + buf[k + 3] * ia

    # 4x4 盒式滤波下采样 -> RGBA8 字节流
    def to_rgba(self) -> bytearray:
        w, h, pw, buf = self.w, self.h, self.pw, self.buf
        out = bytearray(w * h * 4)
        for y in range(h):
            for x in range(w):
                sr = sg = sb = sa = 0.0
                base_x = x * SS
                for sy in range(SS):
                    row = (y * SS + sy) * pw + base_x
                    for sx in range(SS):
                        k = (row + sx) << 2
                        sr += buf[k]
                        sg += buf[k + 1]
                        sb += buf[k + 2]
                        sa += buf[k + 3]
                o = (y * w + x) << 2
                if sa > 1e-6:
                    k = 1.0 / sa
                    out[o] = _u8(sr * k)
                    out[o + 1] = _u8(sg * k)
                    out[o + 2] = _u8(sb * k)
                out[o + 3] = _u8(sa / SS_SAMPLES)
        return out


# --------------------------------------------------------------------------
# SDF 图元
# --------------------------------------------------------------------------
def make_round_rect(cx: float, cy: float, w: float, h: float, r: float):
    """圆角矩形 SDF（cx, cy 为中心）。"""
    hw, hh = w * 0.5, h * 0.5
    r = max(0.0, min(r, hw, hh))
    ix, iy = hw - r, hh - r

    def sdf(px: float, py: float) -> float:
        qx = abs(px - cx) - ix
        qy = abs(py - cy) - iy
        return (
            math.hypot(max(qx, 0.0), max(qy, 0.0))
            + min(max(qx, qy), 0.0)
            - r
        )

    return sdf, (cx - hw - 1.0, cy - hh - 1.0, cx + hw + 1.0, cy + hh + 1.0)


def make_polyline(pts: Sequence[Point], radius: float):
    """折线胶囊 SDF（圆头端点，保证笔画粗细均匀）。"""
    segs: List[Tuple[float, float, float, float, float]] = []
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        vx, vy = bx - ax, by - ay
        segs.append((ax, ay, vx, vy, vx * vx + vy * vy))
    if not segs:
        ax, ay = pts[0]
        segs.append((ax, ay, 0.0, 0.0, 0.0))

    def sdf(px: float, py: float) -> float:
        best = float("inf")
        for ax, ay, vx, vy, l2 in segs:
            wx = px - ax
            wy = py - ay
            t = 0.0 if l2 <= 1e-12 else (wx * vx + wy * vy) / l2
            if t < 0.0:
                t = 0.0
            elif t > 1.0:
                t = 1.0
            dx = wx - vx * t
            dy = wy - vy * t
            d2 = dx * dx + dy * dy
            if d2 < best:
                best = d2
        return math.sqrt(best) - radius

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    pad = radius + 1.5
    return sdf, (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def make_circle(cx: float, cy: float, r: float):
    def sdf(px: float, py: float) -> float:
        return math.hypot(px - cx, py - cy) - r

    pad = r + 1.5
    return sdf, (cx - pad, cy - pad, cx + pad, cy + pad)


def fill_round_rect(c: Canvas, cx, cy, w, h, r, color) -> None:
    sdf, box = make_round_rect(cx, cy, w, h, r)
    c.fill(sdf, color, box)


def fill_polyline(c: Canvas, pts: Sequence[Point], radius: float, color) -> None:
    sdf, box = make_polyline(pts, radius)
    c.fill(sdf, color, box)


def fill_circle(c: Canvas, cx, cy, r, color) -> None:
    sdf, box = make_circle(cx, cy, r)
    c.fill(sdf, color, box)


# --------------------------------------------------------------------------
# 字形：归一化坐标（x 右，y 下，0..1 的 box 内）的折线骨架
# --------------------------------------------------------------------------
def arc_points(cx, cy, rx, ry, a0, a1, steps=28) -> List[Point]:
    """椭圆弧采样点（角度为度数，y 轴向下：θ=90 指向下）。"""
    pts = []
    span = a1 - a0
    for i in range(steps + 1):
        a = math.radians(a0 + span * i / steps)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    return pts


def _glyph_skeletons() -> dict:
    sk = {}

    # W ：两个 V 相连的粗体字干
    sk["W"] = [[(0.02, 0.00), (0.27, 1.00), (0.500, 0.34), (0.73, 1.00), (0.98, 0.00)]]

    # X ：两条交叉对角线
    sk["X"] = [
        [(0.03, 0.00), (0.97, 1.00)],
        [(0.97, 0.00), (0.03, 1.00)],
    ]

    # P ：左竖干 + 右上碗形（椭圆弧 + 回接竖干）
    bowl = arc_points(0.45, 0.24, 0.40, 0.24, -90.0, 90.0, 24)
    sk["P"] = [
        [(0.13, 0.00), (0.13, 1.00)],                        # 竖干
        [(0.13, 0.00)] + bowl + [(0.13, 0.48)],              # 碗形
    ]

    # T ：横梁 + 竖干
    sk["T"] = [
        [(0.02, 0.00), (0.98, 0.00)],
        [(0.50, 0.00), (0.50, 1.00)],
    ]

    # D ：左竖干 + 右半圆肚
    belly = arc_points(0.38, 0.50, 0.50, 0.50, -90.0, 90.0, 26)
    sk["D"] = [
        [(0.10, 0.00), (0.10, 1.00)],
        [(0.10, 0.00), (0.38, 0.00)] + belly + [(0.38, 1.00), (0.10, 1.00)],
    ]

    # F ：竖干 + 上横梁 + 中横梁
    sk["F"] = [
        [(0.12, 0.00), (0.12, 1.00)],
        [(0.12, 0.00), (0.88, 0.00)],
        [(0.12, 0.46), (0.66, 0.46)],
    ]

    # ? ：左上起笔的钩形弧 + 下垂笔画（圆点在 draw 时单独补）
    hook = arc_points(0.50, 0.26, 0.33, 0.25, 190.0, 450.0, 30)
    sk["?"] = [hook + [(0.50, 0.56)]]

    return sk


GLYPH_SKELETONS = _glyph_skeletons()


def draw_glyph(c: Canvas, name: str, x0: float, y0: float, w: float, h: float,
               color: RGBA, stroke_frac: float = 0.235) -> None:
    """在 (x0, y0, w, h) 的 box 内绘制粗体字形。stroke_frac = 笔画宽 / box 高。"""
    radius = 0.5 * stroke_frac * h
    for poly in GLYPH_SKELETONS[name]:
        pts = [(x0 + px * w, y0 + py * h) for px, py in poly]
        fill_polyline(c, pts, radius, color)
    if name == "?":
        # 圆点：中心 (0.5, 0.90)，与尾笔画留出清晰间隙
        fill_circle(c, x0 + 0.5 * w, y0 + 0.90 * h, radius * 1.28, color)


def draw_pdf_word(c: Canvas, x0, y0, w, h, color,
                  stroke_frac: float = 0.142) -> None:
    """紧凑三字母 'PDF'：按比例分配 P / D / F 的子盒，保证字间留白可辨。"""
    layout = (("P", 0.000, 0.275), ("D", 0.345, 0.315), ("F", 0.705, 0.285))
    for name, fx, fw in layout:
        draw_glyph(c, name, x0 + fx * w, y0, fw * w, h, color, stroke_frac)


# --------------------------------------------------------------------------
# 组件：文档徽标 / 勾选框
# --------------------------------------------------------------------------
def draw_badge(c: Canvas, x: float, y: float, size: float, kind: str) -> None:
    """在 (x, y) 处绘制 size x size 的圆角文档徽标。"""
    radius = 4.0 * size / 20.0
    fill_round_rect(c, x + size * 0.5, y + size * 0.5, size, size, radius,
                    TYPE_COLORS[kind])

    cx = x + size * 0.5
    if kind == "pdf":
        # PDF 文字：宽 0.70 size，高 0.46 size
        gw, gh = 0.70 * size, 0.46 * size
        draw_pdf_word(c, cx - gw * 0.5, y + (size - gh) * 0.5, gw, gh, WHITE)
        return

    letter = TYPE_LETTER[kind]
    gh = (0.52 if letter == "?" else 0.55) * size
    if letter == "W":
        gw, sw = 0.54 * size, 0.215
    elif letter == "?":
        gw, sw = 0.36 * size, 0.225
    else:
        gw, sw = 0.50 * size, 0.225
    draw_glyph(c, letter, cx - gw * 0.5, y + (size - gh) * 0.5, gw, gh, WHITE,
               stroke_frac=sw)


def draw_checkbox(c: Canvas, x: float, y: float, size: float, state: str) -> None:
    """size x size 圆角勾选框：unchecked / checked / mixed。"""
    r = 3.0 * size / 16.0
    cx, cy = x + size * 0.5, y + size * 0.5
    bw = 1.5 * size / 16.0          # 边框宽度

    if state == "unchecked":
        fill_round_rect(c, cx, cy, size, size, r, BORDER)
        fill_round_rect(c, cx, cy, size - 2 * bw, size - 2 * bw,
                        max(0.0, r - bw), WHITE)
        return

    fill_round_rect(c, cx, cy, size, size, r, PRIMARY)

    if state == "mixed":
        bar_h = 0.130 * size
        fill_round_rect(c, cx, cy, 0.50 * size, bar_h, bar_h * 0.5, WHITE)
        return

    # checked：平滑白色对勾
    pts = [(0.235, 0.545), (0.435, 0.740), (0.775, 0.270)]
    stroke = 0.152 * size
    fill_polyline(c, [(x + px * size, y + py * size) for px, py in pts],
                  stroke * 0.5, WHITE)


# ------------------------------------------------------------------
# 单个图标
# ------------------------------------------------------------------
def render_badge(kind: str) -> Canvas:
    c = Canvas(22, 22)
    draw_badge(c, 1.0, 1.0, 20.0, kind)
    return c


def render_row(checked: bool, kind: str) -> Canvas:
    c = Canvas(44, 22)
    draw_checkbox(c, 2.0, 3.0, 16.0, "checked" if checked else "unchecked")
    draw_badge(c, 24.0, 1.0, 20.0, kind)
    return c


def render_header(state: str) -> Canvas:
    c = Canvas(18, 18)
    draw_checkbox(c, 1.0, 1.0, 16.0, state)
    return c


def render_toggle(on: bool) -> Canvas:
    """36 x 20 toggle: rounded capsule track and 14px white thumb, 4x supersampled."""
    c = Canvas(TOGGLE_W, TOGGLE_H)
    track = PRIMARY if on else TOGGLE_OFF
    fill_round_rect(c, TOGGLE_W * 0.5, TOGGLE_H * 0.5,
                    TOGGLE_W, TOGGLE_H, TOGGLE_H * 0.5, track)
    thumb_r = 7.0
    margin = 3.0
    cx = TOGGLE_W - margin - thumb_r if on else margin + thumb_r
    fill_circle(c, cx, TOGGLE_H * 0.5, thumb_r, WHITE)
    return c


# ------------------------------------------------------------------
# PNG 编码
# ------------------------------------------------------------------
def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def write_png(path: Path, w: int, h: int, rgba: bytearray) -> None:
    stride = w * 4
    raw = bytearray()
    for y in range(h):
        raw.append(0)                       # filter type 0 (None)
        raw += rgba[y * stride:(y + 1) * stride]
    body = zlib.compress(bytes(raw), 9)
    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png += _png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    png += _png_chunk(b"IDAT", body)
    png += _png_chunk(b"IEND", b"")
    path.write_bytes(png)


def png_size(path: Path) -> Tuple[int, int]:
    data = path.read_bytes()
    w, h = struct.unpack(">II", data[16:24])
    return w, h


def png_self_check(path: Path) -> Tuple[int, int]:
    """标准库层面校验：签名 / IHDR / IDAT 可解压 / 行 filter 合法。"""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "PNG 签名错误"
    pos, idat, w, h, depth, ctype = 8, b"", 0, 0, 0, 0
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, depth, ctype = (*struct.unpack(">II", body[:8]), body[8], body[9])
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
    assert depth == 8 and ctype == 6, "位深/色彩类型不是 RGBA8"
    raw = zlib.decompress(idat)
    stride = w * 4
    assert len(raw) == h * (stride + 1), "IDAT 解压后长度不符"
    for y in range(0, len(raw), stride + 1):
        assert raw[y] == 0, "存在非常规 filter 类型"
    return w, h


# ------------------------------------------------------------------
# 主流程
# ------------------------------------------------------------------
def build_all(out_dir: Path):
    jobs = []
    for kind in TYPE_ORDER:
        jobs.append((f"badge_{kind}.png", render_badge(kind)))
    for checked in (True, False):
        for kind in TYPE_ORDER:
            jobs.append((f"row_{'checked' if checked else 'unchecked'}_{kind}.png",
                         render_row(checked, kind)))
    for state in ("unchecked", "checked", "mixed"):
        jobs.append((f"header_{state}.png", render_header(state)))
    jobs.append(("toggle_on.png", render_toggle(True)))
    jobs.append(("toggle_off.png", render_toggle(False)))

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, canvas in jobs:
        path = out_dir / name
        write_png(path, canvas.w, canvas.h, canvas.to_rgba())
        written.append(path)
        print(f"  [draw] {name:<34} {canvas.w}x{canvas.h}  {SS}x 超采样")
    return written


def verify(paths, root_dir: Path):
    print("\n" + "=" * 78)
    print("校验：文件大小 / 分辨率 / tkinter.PhotoImage 加载")
    print("=" * 78)

    tk_result = None
    try:
        import tkinter as tk
    except Exception as exc:                      # pragma: no cover
        tk_result = f"tkinter 不可用：{exc}"
        tk = None

    root = None
    if tk is not None:
        try:
            root = tk.Tk()
            root.withdraw()
        except Exception as exc:                  # 无图形环境
            tk_result = (f"无法创建 Tk 窗口（{exc}）；"
                         "已改用标准库结构自检替代 PhotoImage 校验")
            root = None

    ok_count = 0
    fail = []
    total_bytes = 0
    print(f"{'文件':<36}{'分辨率':<12}{'大小':>9}  校验")
    print("-" * 78)
    for p in paths:
        size = p.stat().st_size
        w, h = png_size(p)
        total_bytes += size
        try:
            self_w, self_h = png_self_check(p)
            assert (self_w, self_h) == (w, h)
            status = "结构自检 OK"
        except Exception as exc:
            print(f"{p.name:<36}{f'{w}x{h}':<12}{size:>7} B  FAIL({exc})")
            fail.append((p.name, str(exc)))
            continue

        if root is not None:
            try:
                photo = tk.PhotoImage(file=str(p))
                assert photo.width() == w and photo.height() == h, "PhotoImage 尺寸不符"
                status = "PhotoImage OK"
                ok_count += 1
            except Exception as exc:
                status = f"PhotoImage FAIL({exc.__class__.__name__}: {exc})"
                fail.append((p.name, str(exc)))
        print(f"{p.name:<36}{f'{w}x{h}':<12}{size:>7} B  {status}")

    print("-" * 78)
    print(f"合计 {len(paths)} 张，{total_bytes / 1024:.1f} KB，目录：{root_dir}")
    if tk_result:
        print(f"[tkinter] {tk_result}")
    elif fail:
        print("[tkinter] 存在加载失败的图片：")
        for name, msg in fail:
            print(f"   - {name}: {msg}")
    else:
        print(f"[tkinter] PhotoImage 全部加载成功：{ok_count}/{len(paths)}，无报错。")

    if root is not None:
        root.destroy()
    return not fail


def main() -> int:
    root_dir = Path(__file__).resolve().parent.parent
    out_dir = root_dir / "assets" / "icons"

    print("DocFinder V3.0 图标资产生成")
    print(f"输出目录：{out_dir}")
    print("-" * 78)
    paths = build_all(out_dir)
    ok = verify(paths, result_dir_rel(out_dir, root_dir))
    return 0 if ok else 1


def result_dir_rel(out_dir: Path, root_dir: Path) -> Path:
    try:
        return out_dir.relative_to(root_dir)
    except ValueError:                            # pragma: no cover
        return out_dir


if __name__ == "__main__":
    raise SystemExit(main())
