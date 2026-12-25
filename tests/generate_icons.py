"""Generate high-resolution PNG and multi-size ICO icons matching assets/logo.svg."""

from pathlib import Path
from PIL import Image, ImageDraw


def draw_icon(size: int) -> Image.Image:
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Rounded square studio dark background
    pad = int(s * 0.04)
    radius = int(s * 0.22)
    d.rounded_rectangle([pad, pad, s - pad, s - pad], radius=radius, fill=(15, 23, 42, 255), outline=(30, 58, 95, 255), width=max(2, int(s * 0.02)))

    # Waveform bars matching SVG proportions (128x128 base)
    def rx(x: float) -> float:
        return x * s / 128.0

    bars = [
        (20, 54, 8, 20, (20, 184, 166, 235)),
        (33, 40, 8, 48, (14, 183, 195, 255)),
        (46, 28, 8, 72, (6, 182, 212, 255)),
        (59, 59, 8, 10, (71, 85, 105, 175)),
        (72, 34, 8, 60, (22, 186, 230, 255)),
        (85, 46, 8, 36, (40, 188, 242, 255)),
        (98, 55, 8, 18, (56, 189, 248, 235)),
    ]
    for x, y, w, h, color in bars:
        d.rounded_rectangle([rx(x), rx(y), rx(x + w), rx(y + h)], radius=max(2, rx(w / 2)), fill=color)

    # Dashed cut line at x=63
    cut_x = rx(63)
    dash_y = 30
    while dash_y < 96:
        d.line([(cut_x, rx(dash_y)), (cut_x, rx(min(98, dash_y + 6)))], fill=(249, 115, 22, 220), width=max(2, int(rx(2.4))))
        dash_y += 10

    # Sparkle accent top-right
    sparkle = [
        (rx(98), rx(18)),
        (rx(101.2), rx(26.8)),
        (rx(110), rx(30)),
        (rx(101.2), rx(33.2)),
        (rx(98), rx(42)),
        (rx(94.8), rx(33.2)),
        (rx(86), rx(30)),
        (rx(94.8), rx(26.8)),
    ]
    d.polygon(sparkle, fill=(251, 191, 36, 255))

    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    assets = Path(__file__).resolve().parent.parent / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    icon_512 = draw_icon(512)
    icon_512.save(assets / "icon-512.png", format="PNG")
    draw_icon(192).save(assets / "icon-192.png", format="PNG")
    draw_icon(180).save(assets / "apple-touch-icon.png", format="PNG")

    ico_sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    icon_512.save(assets / "icon.ico", format="ICO", sizes=ico_sizes)
    print("Icons generated successfully.")


if __name__ == "__main__":
    main()
