"""Trace the supplied G+ mark and render the application icons."""

from io import BytesIO
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
import resvg_py
import vtracer

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def main():
    with Image.open(ASSETS / "gplus_mark_source.png") as source:
        alpha = source.getchannel("A")
        bounds = alpha.point(lambda v: 255 if v >= 128 else 0).getbbox()
        if not bounds:
            raise ValueError("The supplied mark is empty.")
        alpha = alpha.crop(bounds)
    width, height = alpha.size
    # Trace an enlarged mask to preserve the straight edges and small circuit nodes.
    mask = alpha.resize((width * 4, height * 4), Image.Resampling.LANCZOS)
    image = Image.eval(mask, lambda v: 255 - v).convert("RGB")
    data = BytesIO()
    image.save(data, format="PNG")
    config = vtracer.Config.bw()
    config.mode = "polygon"
    config.filter_speckle = 2
    config.length_threshold = 8
    traced = ET.fromstring(vtracer.convert_bytes(data.getvalue(), config=config, format="png"))
    paths = [node.attrib["d"] for node in traced.iter() if node.tag.endswith("}path")]
    scale = min(700 / (width * 4), 740 / (height * 4))
    x = (1024 - width * 4 * scale) / 2
    y = (1024 - height * 4 * scale) / 2
    paths = "".join(f'<path d="{path}"/>' for path in paths)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2=".85" y2="1">
      <stop stop-color="#8a00ff"/><stop offset=".28" stop-color="#d500c5"/>
      <stop offset=".52" stop-color="#f00081"/><stop offset=".76" stop-color="#ff1744"/>
      <stop offset="1" stop-color="#ff5a1f"/>
    </linearGradient>
    <radialGradient id="glow" cx="12%" cy="100%" r="68%">
      <stop stop-color="#ffdc80"/><stop offset=".28" stop-color="#fcaf45"/>
      <stop offset=".65" stop-color="#f77737" stop-opacity=".65"/>
      <stop offset="1" stop-color="#f77737" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="mark" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#ffffff"/><stop offset="1" stop-color="#fff8f3"/></linearGradient>
    <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="{8 / scale:g}"/></filter>
    <g id="symbol">{paths}</g>
  </defs>
  <rect x="28" y="28" width="968" height="968" rx="220" fill="url(#bg)"/>
  <rect x="28" y="28" width="968" height="968" rx="220" fill="url(#glow)"/>
  <rect x="30" y="30" width="964" height="964" rx="218" fill="none" stroke="#ffffff" stroke-opacity=".3" stroke-width="2"/>
  <g transform="translate({x:g} {y + 5:g}) scale({scale:g})" fill="#65133f" opacity=".35" filter="url(#shadow)"><use href="#symbol"/></g>
  <g transform="translate({x:g} {y:g}) scale({scale:g})" fill="url(#mark)"><use href="#symbol"/></g>
</svg>
'''
    for suffix in ("", "_light"):
        variant = svg
        if suffix:
            variant = variant.replace('stroke-opacity=".3"', 'stroke-opacity=".55"')
        (ASSETS / f"gplus_logo{suffix}.svg").write_text(variant, encoding="utf-8")
        png = resvg_py.svg_to_bytes(svg_string=variant, width=2048, height=2048)
        with Image.open(BytesIO(png)) as rendered:
            icon = rendered.convert("RGBA").resize((1024, 1024), Image.Resampling.LANCZOS)
        icon.save(ASSETS / f"gplus_icon{suffix}.png")
        icon.save(ASSETS / f"gplus_icon{suffix}.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                                          (64, 64), (128, 128), (256, 256)])


if __name__ == "__main__":
    main()
