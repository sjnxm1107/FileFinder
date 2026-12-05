# -*- coding: utf-8 -*-
"""把你给的图片转成 exe 需要的多尺寸图标。

用法：
    C:\\Windows\\py.exe tools\\make_icon.py 你的图.png

输出：
    icon.ico            —— 打包 exe 用的图标（含 16/24/32/48/64/128/256）
    web\\favicon.ico      —— 网页标签页图标
    web\\icon-512.png     —— 网页里要用的高清图（可选）

建议原图：正方形、至少 512×512、透明背景或纯色底。
"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZES = [16, 24, 32, 48, 64, 128, 256]


def main():
    if len(sys.argv) < 2:
        print("用法: py tools\\make_icon.py 图片路径")
        return 1
    src = sys.argv[1]
    if not os.path.exists(src):
        print("找不到文件:", src)
        return 1

    img = Image.open(src).convert("RGBA")
    w, h = img.size
    if w != h:
        side = max(w, h)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(img, ((side - w) // 2, (side - h) // 2))
        img = canvas
        print("原图不是正方形(%dx%d)，已加透明边补成 %dx%d" % (w, h, side, side))

    if img.size[0] > 512:
        img = img.resize((512, 512), Image.LANCZOS)

    ico_path = os.path.join(HERE, "icon.ico")
    img.save(ico_path, format="ICO", sizes=[(s, s) for s in SIZES])

    web = os.path.join(HERE, "web")
    os.makedirs(web, exist_ok=True)
    img.save(os.path.join(web, "favicon.ico"), format="ICO",
             sizes=[(16, 16), (32, 32), (48, 48)])
    img.resize((180, 180), Image.LANCZOS).save(os.path.join(web, "apple-touch-icon.png"))

    print("已生成:")
    print("  ", ico_path, "(%d 个尺寸)" % len(SIZES))
    print("  ", os.path.join(web, "favicon.ico"))
    print("  ", os.path.join(web, "apple-touch-icon.png"))
    return 0


if __name__ == "__main__":
    sys.exit(main())