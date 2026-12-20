#!/usr/bin/env python3
"""
Lightweight Annual Album Video Renderer
用于 Annual Video Director Skill：
- 支持 3:4（1080x1440，推荐）与 9:16（1080x1920）画幅
- 横图自动两两配对上下叠放，绝不暴力裁剪人物
- 自动生成克制高级的片头封面与片尾封底（严格遵守朋友圈上下防遮挡安全区）
- 按 BPM 精准计算每四拍切换时长，支持 --preview 快速输出 25 秒样片试水

依赖：Python 3 + Pillow + 系统 FFmpeg。
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def get_font(size: int, bold: bool = True):
    candidates = [
        r"C:\Windows\Fonts\msyhbd.ttc" if bold else r"C:\Windows\Fonts\msyh.ttc",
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


def load_rgb(path: Path) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def make_text_card(w: int, h: int, title: str, subtitle: str = "") -> Image.Image:
    """生成带微信朋友圈防遮挡安全区的极简深色暖金封面/封底。"""
    img = Image.new("RGB", (w, h), (14, 16, 22))
    draw = ImageDraw.Draw(img)

    # 极简内框（上下预留 14% 以上防朋友圈顶/底角标遮挡）
    mx, my = int(w * 0.08), int(h * 0.14)
    draw.rounded_rectangle((mx, my, w - mx, h - my), radius=24, outline=(226, 185, 111), width=2)

    tf = get_font(int(w * 0.072), bold=True)
    sf = get_font(int(w * 0.038), bold=False)

    tw = draw.textlength(title, font=tf)
    ty = int(h * 0.43)
    draw.text(((w - tw) / 2, ty), title, font=tf, fill=(248, 245, 238))

    # 暖金短分隔线
    bar_w = int(w * 0.12)
    bar_y = ty + int(w * 0.115)
    draw.rounded_rectangle(((w - bar_w) / 2, bar_y, (w + bar_w) / 2, bar_y + 4), radius=2, fill=(226, 185, 111))

    if subtitle:
        sw = draw.textlength(subtitle, font=sf)
        draw.text(((w - sw) / 2, bar_y + 36), subtitle, font=sf, fill=(195, 198, 210))
    return img


def compose_slides(photo_dir: Path, w: int, h: int, tmp_dir: Path, title: str, subtitle: str, ending: str):
    """将竖图铺满、横图两两上下叠放，按顺序生成高清帧图片列表。"""
    paths = sorted(p for p in photo_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS)
    if not paths:
        print(f"未在 {photo_dir} 找到照片。", file=sys.stderr)
        sys.exit(1)

    slides = []
    # 片头封面
    cover = make_text_card(w, h, title, subtitle)
    p_cover = tmp_dir / "slide_0000.jpg"
    cover.save(p_cover, "JPEG", quality=95)
    slides.append(p_cover)

    pending_landscape = None
    idx = 1

    for p in paths:
        try:
            im = load_rgb(p)
        except Exception:
            continue
        iw, ih = im.size
        is_landscape = iw > ih * 1.08

        if is_landscape:
            if pending_landscape is None:
                pending_landscape = im
                continue
            else:
                # 两张横图上下优雅叠放（中间留极细暗线）
                gap = 12
                slot_h = (h - gap) // 2
                canvas = Image.new("RGB", (w, h), (12, 14, 18))
                top_im = ImageOps.fit(pending_landscape, (w, slot_h), method=Image.Resampling.LANCZOS)
                bot_im = ImageOps.fit(im, (w, h - slot_h - gap), method=Image.Resampling.LANCZOS)
                canvas.paste(top_im, (0, 0))
                canvas.paste(bot_im, (0, slot_h + gap))
                out = tmp_dir / f"slide_{idx:04d}.jpg"
                canvas.save(out, "JPEG", quality=94)
                slides.append(out)
                pending_landscape = None
                idx += 1
        else:
            fitted = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS)
            out = tmp_dir / f"slide_{idx:04d}.jpg"
            fitted.save(out, "JPEG", quality=94)
            slides.append(out)
            idx += 1

    # 若剩一张落单横图，居中配柔暗底框展示不强裁
    if pending_landscape is not None:
        canvas = Image.new("RGB", (w, h), (14, 16, 22))
        scaled = ImageOps.contain(pending_landscape, (w, h), method=Image.Resampling.LANCZOS)
        canvas.paste(scaled, ((w - scaled.width) // 2, (h - scaled.height) // 2))
        out = tmp_dir / f"slide_{idx:04d}.jpg"
        canvas.save(out, "JPEG", quality=94)
        slides.append(out)
        idx += 1

    # 片尾封底
    end_card = make_text_card(w, h, ending, title)
    p_end = tmp_dir / f"slide_{idx:04d}.jpg"
    end_card.save(p_end, "JPEG", quality=95)
    slides.append(p_end)

    return slides


def render_video(slides, audio_path: Path, output_path: Path, w: int, h: int, slide_dur: float, preview_sec: float = 0):
    if not shutil.which("ffmpeg"):
        print("未检测到 FFmpeg，请先安装 FFmpeg 并加入环境变量 PATH。", file=sys.stderr)
        sys.exit(1)

    if preview_sec > 0:
        max_slides = max(3, int(preview_sec / slide_dur))
        slides = slides[:max_slides]

    fps = 30
    fade_dur = 0.45
    total_dur = len(slides) * slide_dur - (len(slides) - 1) * fade_dur
    if preview_sec > 0:
        total_dur = min(total_dur, preview_sec)

    # 使用极简 FFmpeg filter_complex：每张图微幅缓推（1.0 -> 1.03）+ 柔和 xfade 转场
    inputs = []
    filters = []
    frames_per_slide = int(round(slide_dur * fps))

    for i, s in enumerate(slides):
        inputs.extend(["-loop", "1", "-t", f"{slide_dur:.3f}", "-i", str(s)])
        # 克制的微幅缓推（zoompan 3%）
        filters.append(
            f"[{i}:v]scale={w*2}:{h*2},"
            f"zoompan=z='min(zoom+0.00035,1.035)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames_per_slide}:s={w}x{h}:fps={fps},format=yuv420p[v{i}]"
        )

    # 串联 xfade
    prev = "v0"
    offset = slide_dur - fade_dur
    for i in range(1, len(slides)):
        nxt = f"xf{i}"
        filters.append(f"[{prev}][v{i}]xfade=transition=fade:duration={fade_dur:.2f}:offset={offset:.3f}[{nxt}]")
        prev = nxt
        offset += slide_dur - fade_dur

    audio_idx = len(slides)
    inputs.extend(["-i", str(audio_path)])
    fade_out_start = max(0.0, total_dur - 2.0)
    filters.append(f"[{audio_idx}:a]atrim=0:{total_dur:.2f},afade=t=out:st={fade_out_start:.2f}:d=2.0[aout]")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filters),
        "-map", f"[{prev}]",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-t", f"{total_dur:.2f}",
        str(output_path),
    ]
    print(f"正在渲染 {len(slides)} 幕（预计总时长 {total_dur:.1f}s）→ {output_path}")
    subprocess.run(cmd, check=True)
    print("渲染完成:", output_path)


def main():
    parser = argparse.ArgumentParser(description="年终电子相册轻量渲染器")
    parser.add_argument("--photos", required=True, help="照片目录（建议为润色后的目录）")
    parser.add_argument("--audio", required=True, help="BGM 音频文件路径")
    parser.add_argument("--output", required=True, help="输出 MP4 路径")
    parser.add_argument("--ratio", choices=["3:4", "9:16"], default="3:4")
    parser.add_argument("--bpm", type=float, default=72.0, help="歌曲 BPM（默认 72，四拍一图）")
    parser.add_argument("--title", default="2026 年度回顾", help="片头主标题")
    parser.add_argument("--subtitle", default="献给最爱的我们", help="片头副标题")
    parser.add_argument("--ending", default="愿新的一年，继续闪闪发光", help="片尾落款")
    parser.add_argument("--preview", type=float, default=0, help="大于 0 时仅渲染前 N 秒样片（如 25）")
    args = parser.parse_args()

    w, h = (1080, 1440) if args.ratio == "3:4" else (1080, 1920)
    slide_dur = (60.0 / args.bpm) * 4.0  # 每 4 拍切一张

    with tempfile.TemporaryDirectory() as tmp:
        slides = compose_slides(Path(args.photos), w, h, Path(tmp), args.title, args.subtitle, args.ending)
        render_video(slides, Path(args.audio), Path(args.output), w, h, slide_dur, preview_sec=args.preview)


if __name__ == "__main__":
    main()
