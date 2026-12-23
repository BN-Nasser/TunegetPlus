"""Generate assets/tuneget.ico + tuneget-icon-512.png (brand mark). Needs Pillow."""
import os
from PIL import Image, ImageDraw

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([0, 0, S, S], radius=104, fill=(23, 24, 28, 255))
d.arc([116, 116, 396, 396], start=55, end=485, fill=(232, 163, 61, 255), width=34)
d.polygon([(216, 176), (338, 248), (216, 320)], fill=(242, 240, 234, 255))
d.line([(256, 356), (256, 432)], fill=(232, 163, 61, 255), width=32)
d.line([(216, 392), (256, 432), (296, 392)], fill=(232, 163, 61, 255), width=32, joint="curve")
here = os.path.join(os.path.dirname(__file__), "..", "assets")
img.save(os.path.join(here, "tuneget-icon-512.png"))
img.save(os.path.join(here, "tuneget.ico"),
         sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("icon written")
