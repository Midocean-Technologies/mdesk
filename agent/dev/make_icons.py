"""Draw the source app icon and the macOS tray template icon (run with any Python that has Pillow)."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ICONS = HERE.parent / "src-tauri" / "icons"


def font(size):
	for path in ("/System/Library/Fonts/SFNSRounded.ttf", "/System/Library/Fonts/Helvetica.ttc"):
		try:
			return ImageFont.truetype(path, size)
		except OSError:
			continue
	return ImageFont.load_default(size=size)


def app_icon():
	size = 1024
	img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
	d = ImageDraw.Draw(img)
	d.rounded_rectangle((64, 64, size - 64, size - 64), radius=200, fill=(17, 24, 39, 255))
	# screen outline
	d.rounded_rectangle((232, 270, 792, 650), radius=40, outline=(255, 255, 255, 255), width=44)
	d.rectangle((462, 650, 562, 740), fill=(255, 255, 255, 255))
	d.rounded_rectangle((352, 730, 672, 774), radius=22, fill=(255, 255, 255, 255))
	# activity dot
	d.ellipse((450, 400, 574, 524), fill=(34, 197, 94, 255))
	img.save(HERE / "icon-source.png")


def tray_icon():
	# 44x44 template image (black + alpha); macOS tints it for light/dark menu bars.
	s = 44
	img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
	d = ImageDraw.Draw(img)
	d.rounded_rectangle((5, 8, 39, 31), radius=4, outline=(0, 0, 0, 255), width=4)
	d.rectangle((19, 31, 25, 36), fill=(0, 0, 0, 255))
	d.rounded_rectangle((12, 36, 32, 40), radius=2, fill=(0, 0, 0, 255))
	d.ellipse((17, 15, 27, 25), fill=(0, 0, 0, 255))
	ICONS.mkdir(parents=True, exist_ok=True)
	img.save(ICONS / "tray.png")


if __name__ == "__main__":
	app_icon()
	tray_icon()
	print("icons written")
