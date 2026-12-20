#!/usr/bin/env python3
"""
Adaptive Color Grading & Extreme-Contrast Preview Generator
用于 Annual Video Director Skill：
- 自动测算文件夹内所有照片的饱和度分布
- preview 模式：挑出饱和度反差跨度最大的 6 张代表图，生成「原图 / A档温润 / B档明快」三列对比图
- batch 模式：按选定档位（A 或 B）批量自适应润色（灰淡提鲜、高饱和防爆、温和保护肤色）

仅依赖 Pillow（可选 pillow-heif 支持 iPhone .heic 照片）。
"""

import argparse
import os
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def list_images(folder: Path):
    return sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )


def load_rgb(path: Path) -> Image.Image:
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


def estimate_saturation(img: Image.Image) -> float:
    thumb = img.copy()
    thumb.thumbnail((160, 160))
    hsv = thumb.convert("HSV")
    s_band = list(hsv.getdata(1))
    if not s_band:
        return 0.0
    return sum(s_band) / (len(s_band) * 255.0)


def adaptive_grade(img: Image.Image, sat: float, grade: str = "A") -> Image.Image:
    """
    自适应润色：
    - 灰淡图（低饱和）：提亮通透度 + 温和拉高饱和度与对比度
    - 高饱和图（如舞台/银杏）：自动收力防爆色
    - 肤色保护：通过克制增益上限（A档最高 ~1.30，B档最高 ~1.42）与轻微对比度平衡，避免人脸发橘
    """
    grade = grade.upper()
    if grade == "B":
        target_sat = 0.42
        max_boost = 1.42
        contrast_boost = 1.08
        bright_boost = 1.03
    else:  # Grade A: 温润耐看（默认推荐）
        target_sat = 0.35
        max_boost = 1.28
        contrast_boost = 1.05
        bright_boost = 1.02

    # 根据当前饱和度动态计算增益，高饱和图自动收力至 1.0
    if sat >= target_sat:
        sat_factor = 1.0 + max(0.0, (0.55 - sat)) * (0.18 if grade == "B" else 0.10)
        sat_factor = min(sat_factor, 1.08 if grade == "B" else 1.04)
    else:
        ratio = (target_sat - sat) / max(target_sat, 0.01)
        sat_factor = 1.0 + ratio * (max_boost - 1.0)

    out = ImageEnhance.Color(img).enhance(sat_factor)
    # 灰淡图额外给一点通透对比度，高饱和图保持自然
    c_factor = contrast_boost if sat < 0.30 else 1.02
    b_factor = bright_boost if sat < 0.25 else 1.00
    out = ImageEnhance.Contrast(out).enhance(c_factor)
    if b_factor != 1.0:
        out = ImageEnhance.Brightness(out).enhance(b_factor)
    return out


def pick_extreme_six(scored):
    """挑出反差跨度最大的 6 张图（最低 4 张 + 最高 2 张）。"""
    if len(scored) <= 6:
        return scored
    return scored[:4] + scored[-2:]


def get_font(size: int):
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_preview(input_dir: Path, output_path: Path):
    paths = list_images(input_dir)
    if not paths:
        print(f"未在 {input_dir} 找到有效照片。", file=sys.stderr)
        sys.exit(1)

    scored = []
    for p in paths:
        try:
            img = load_rgb(p)
            sat = estimate_saturation(img)
            scored.append((sat, p))
        except Exception as e:
            print(f"跳过无法读取的文件 {p.name}: {e}", file=sys.stderr)

    scored.sort(key=lambda x: x[0])
    chosen = pick_extreme_six(scored)

    cell_w, cell_h = 460, 345
    pad = 24
    header_h = 84
    cols = 3
    rows = len(chosen)

    canvas_w = pad * (cols + 1) + cell_w * cols
    canvas_h = header_h + pad * (rows + 1) + cell_h * rows
    canvas = Image.new("RGB", (canvas_w, canvas_h), (16, 18, 24))
    draw = ImageDraw.Draw(canvas)
    title_font = get_font(28)
    label_font = get_font(20)

    headers = ["原图（实测饱和度）", "A 档：温润鲜亮（推荐）", "B 档：明快浓郁"]
    for c, h_text in enumerate(headers):
        cx = pad + c * (cell_w + pad)
        draw.text((cx + 8, 28), h_text, font=title_font, fill=(238, 224, 192) if c == 1 else (230, 232, 240))

    for r, (sat, p) in enumerate(chosen):
        raw = load_rgb(p)
        variants = [
            raw,
            adaptive_grade(raw, sat, "A"),
            adaptive_grade(raw, sat, "B"),
        ]
        y = header_h + pad + r * (cell_h + pad)
        for c, v_img in enumerate(variants):
            x = pad + c * (cell_w + pad)
            fitted = ImageOps.fit(v_img, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
            canvas.paste(fitted, (x, y))
            if c == 0:
                tag = f"{p.name[:16]}  S={sat:.2f}"
                draw.rectangle((x, y + cell_h - 34, x + cell_w, y + cell_h), fill=(0, 0, 0))
                draw.text((x + 10, y + cell_h - 30), tag, font=label_font, fill=(240, 240, 245))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, "JPEG", quality=92)
    print(f"已扫描 {len(scored)} 张照片，生成 {rows} 张极差对比图：{output_path}")


def run_batch(input_dir: Path, output_dir: Path, grade: str):
    paths = list_images(input_dir)
    if not paths:
        print(f"未在 {input_dir} 找到有效照片。", file=sys.stderr)
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for p in paths:
        try:
            img = load_rgb(p)
            sat = estimate_saturation(img)
            graded = adaptive_grade(img, sat, grade)
            out_file = output_dir / f"{p.stem}.jpg"
            graded.save(out_file, "JPEG", quality=94)
            count += 1
        except Exception as e:
            print(f"跳过 {p.name}: {e}", file=sys.stderr)
    print(f"批量润色完成（{grade.upper()} 档），共处理 {count} 张照片 → {output_dir}")


def main():
    parser = argparse.ArgumentParser(description="年终视频照片自适应统一润色工具")
    parser.add_argument("--input", required=True, help="原始照片目录")
    parser.add_argument("--output", required=True, help="输出路径（preview 模式为图片文件，batch 模式为目录）")
    parser.add_argument("--mode", choices=["preview", "batch"], default="preview")
    parser.add_argument("--grade", choices=["A", "B", "a", "b"], default="A", help="batch 模式的润色档位")
    args = parser.parse_args()

    if args.mode == "preview":
        build_preview(Path(args.input), Path(args.output))
    else:
        run_batch(Path(args.input), Path(args.output), args.grade)


if __name__ == "__main__":
    main()
