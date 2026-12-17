# -*- coding: utf-8 -*-
"""行政助手 图标生成器
设计语言：圆角方形底 + 白色台账单据（记录行）+ 金色 ¥ 徽章
输出：多尺寸 .ico（含 16/24/32/48/64/128/256，小尺寸单独简化）、256 PNG、预览板 PNG
用法：python gen_icon.py
"""
import os, io, struct
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
SS = 4  # 超采样倍数

PALETTES = {
    "蓝金": dict(base=(37, 99, 235), base_dark=(29, 78, 216), paper=(255, 255, 255),
               line=(147, 197, 253), line_soft=(219, 234, 254), badge=(245, 158, 11),
               badge_dark=(217, 119, 6), ink=(255, 255, 255)),
    "墨绿金": dict(base=(13, 118, 110), base_dark=(17, 94, 89), paper=(255, 255, 255),
                line=(110, 190, 178), line_soft=(204, 240, 233), badge=(245, 158, 11),
                badge_dark=(217, 119, 6), ink=(255, 255, 255)),
    "深靛蓝": dict(base=(30, 58, 138), base_dark=(23, 46, 110), paper=(255, 255, 255),
                line=(165, 180, 252), line_soft=(224, 231, 255), badge=(96, 165, 250),
                badge_dark=(59, 130, 246), ink=(255, 255, 255)),
}


def rr(d, box, r, fill):
    d.rounded_rectangle(box, radius=r, fill=fill)


def draw_yen(d, cx, cy, s, color, weight):
    """纯几何 ¥：竖 + 两斜 + 两横。s 为整体半径参考。竖线止于第二横，避免底部拖尾。"""
    w = max(2, int(weight))
    top, bot = cy - s * 0.52, cy + s * 0.30
    arm = s * 0.44
    # 两斜（人字）
    d.line([(cx - arm, top), (cx, cy - s * 0.02)], fill=color, width=w, joint="curve")
    d.line([(cx + arm, top), (cx, cy - s * 0.02)], fill=color, width=w, joint="curve")
    # 竖
    d.line([(cx, cy - s * 0.02), (cx, bot)], fill=color, width=w)
    # 两横
    hw = s * 0.50
    d.line([(cx - hw, cy + s * 0.10), (cx + hw, cy + s * 0.10)], fill=color, width=w)
    d.line([(cx - hw, cy + s * 0.30), (cx + hw, cy + s * 0.30)], fill=color, width=w)


def render(size, pal, simple=False):
    """在 size*SS 画布上绘制，再 LANCZOS 缩小到 size。simple=True 用于 <=32px 简化。"""
    W = size * SS
    S = lambda v: int(v * W / 100)  # 百分坐标 -> 像素
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # --- 底板：圆角方形，下缘深色层次 ---
    m = S(5)
    rr(d, (m, m, W - m, W - m), S(22), pal["base_dark"])
    rr(d, (m, m, W - m, W - m - S(4)), S(22), pal["base"])

    # --- 白色台账单据 ---
    px0, py0 = S(23), S(19)
    px1, py1 = S(74), S(79)
    # 单据投影
    rr(d, (px0 + S(1.5), py0 + S(2.5), px1 + S(1.5), py1 + S(2.5)), S(6), (0, 0, 0, 46))
    rr(d, (px0, py0, px1, py1), S(6), pal["paper"])

    # 顶部标题条（蓝色小色块 = 台账表头）
    rr(d, (px0 + S(5), py0 + S(6), px1 - S(5), py0 + S(6) + (S(9) if not simple else S(10))),
       S(2.5), pal["line"] if not simple else pal["line"])

    # 记录行（3 行；小尺寸保留 2 行并加粗）
    lx0 = px0 + S(5)
    rows = [S(38), S(50)] if simple else [S(37), S(48), S(59)]
    lh = S(6.5) if simple else S(5)
    for i, ry in enumerate(rows):
        lx1 = px1 - (S(9) if i == len(rows) - 1 else S(5))
        rr(d, (lx0, ry, lx1, ry + lh), S(2), pal["line_soft"] if i else pal["line"])
        # 行首小圆点（勾选/序号）
        dot = S(2.2) if simple else S(2)
        d.ellipse((lx0, ry + lh / 2 - dot, lx0 + 2 * dot, ry + lh / 2 + dot),
                  fill=pal["line"] if i == 0 else pal["line_soft"])

    # --- 金色 ¥ 徽章（右下，压在单据角上）---
    bc, br = S(72), S(21) if not simple else S(22)
    d.ellipse((bc - br - S(1.5), bc - br - S(1.5) + S(2), bc + br + S(1.5), bc + br + S(1.5) + S(2)),
              fill=(0, 0, 0, 55))
    d.ellipse((bc - br, bc - br, bc + br, bc + br), fill=pal["badge"])
    d.ellipse((bc - br, bc - br, bc + br, bc + br), outline=pal["badge_dark"], width=S(1.2))
    draw_yen(d, bc, bc, br * (1.05 if simple else 0.98), pal["ink"],
             S(6) if simple else S(5.2))

    if SS > 1:
        img = img.resize((size, size), Image.LANCZOS)
    return img


def save_ico(images, path):
    """手工组装 ICO（PNG-in-ICO，Vista+ 全支持），每尺寸都用各自优化过的图。"""
    hdr = struct.pack("<HHH", 0, 1, len(images))
    off = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, im in images:
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        data = buf.getvalue()
        w = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(data), off)
        blobs += data
        off += len(data)
    with open(path, "wb") as f:
        f.write(hdr + entries + blobs)


def build(pname, pal, outdir, prefix):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [(s, render(s, pal, simple=(s <= 32))) for s in sizes]
    ico = os.path.join(outdir, prefix + ".ico")
    save_ico(imgs, ico)
    big = os.path.join(outdir, prefix + "_256.png")
    render(256, pal).save(big)
    return ico, big, dict(imgs)


def preview_board(outdir, variants):
    """一张对比板：三套配色 + 主方案全尺寸阶梯（真实像素，浅/深任务栏各半）。"""
    W = 660
    pad = 28
    cell = 170
    H = 560
    board = Image.new("RGBA", (W, H), (246, 248, 252, 255))
    d = ImageDraw.Draw(board)
    try:
        f_title = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 19)
        f = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15)
        fs = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
    except Exception:
        f_title = f = fs = ImageFont.load_default()

    d.text((pad, 14), "行政助手 · 图标设计预览", font=f_title, fill=(30, 41, 59, 255))
    d.text((pad, 40), "圆角方底 + 台账单据（记录行）+ ¥ 徽章 · 沿用软件品牌蓝",
           font=fs, fill=(100, 116, 139, 255))

    names = list(variants.keys())
    for ci, name in enumerate(names):
        x = pad + ci * (cell + 26)
        y = 72
        im = variants[name]["256"].convert("RGBA")
        board.alpha_composite(im.resize((cell, cell), Image.LANCZOS), (x, y))
        d.text((x, y + cell + 10), name + ("  · 推荐" if ci == 0 else ""), font=f,
               fill=(30, 41, 59, 255))

    # 主方案尺寸阶梯：真实像素尺寸，浅底/深任务栏各半
    main = variants[names[0]]["imgs"]
    y2 = 300
    d.text((pad, y2 - 24), "尺寸适配（含 16px 托盘；小尺寸已单独简化，大尺寸等比缩入格内）",
           font=f, fill=(71, 85, 105, 255))
    sizes = [16, 24, 32, 48, 64, 128]
    tile, gap = 92, 10
    inner = 78
    x0 = (W - (6 * tile + 5 * gap)) // 2
    for i, s in enumerate(sizes):
        x = x0 + i * (tile + gap)
        im = main[s].convert("RGBA")
        d.rounded_rectangle((x, y2, x + tile, y2 + tile), radius=9, fill=(226, 232, 240, 255))
        d.rounded_rectangle((x, y2 + tile // 2, x + tile, y2 + tile), radius=9,
                            fill=(30, 41, 59, 255))
        shown = min(s, inner)
        disp = im if shown == s else im.resize((shown, shown), Image.LANCZOS)
        ox = x + (tile - shown) // 2
        oy = y2 + (tile - shown) // 2
        board.alpha_composite(disp, (ox, oy))
        d.text((x + 4, y2 + tile + 8), str(s) + "px", font=fs, fill=(100, 116, 139, 255))

    d.text((pad, 432), "16px 托盘场景放大", font=f, fill=(71, 85, 105, 255))
    d.rounded_rectangle((pad, 460, W - pad, 508), radius=8, fill=(30, 41, 59, 255))
    for i in range(5):
        board.alpha_composite(main[16].resize((40, 40), Image.LANCZOS),
                              (pad + 16 + i * 56, 466))
    d.text((pad + 16 + 5 * 56, 476), "← 托盘中仍可辨认单据与 ¥ 角标", font=fs,
           fill=(203, 213, 225, 255))
    d.text((pad, 524), "文件：.ico 内含 16/24/32/48/64/128/256 七种尺寸；另附 256px PNG 预览",
           font=fs, fill=(100, 116, 139, 255))

    out = os.path.join(outdir, "图标预览板.png")
    board.convert("RGB").save(out)
    return out


def main():
    outdir = HERE
    variants = {}
    for i, (name, pal) in enumerate(PALETTES.items()):
        prefix = "行政助手" if i == 0 else "行政助手_" + name
        ico, big, imgs = build(name, pal, outdir, prefix)
        variants[name] = dict(ico=ico, big=big, imgs=imgs,
                              **{"256": Image.open(big).convert("RGBA")})
        print("OK", name, "->", os.path.basename(ico), os.path.getsize(ico), "bytes")
    board = preview_board(outdir, variants)
    print("OK 预览板 ->", os.path.basename(board))


if __name__ == "__main__":
    main()
