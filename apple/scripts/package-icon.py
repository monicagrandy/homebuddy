"""Package native-rendered PNGs as a macOS icon and optional iOS asset catalog."""
import argparse
import json
from pathlib import Path
import shutil
import struct

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("iconset", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--ios-catalog", type=Path)
args = parser.parse_args()
chunks = []
for kind, filename in [
    ("icp4", "icon_16x16.png"), ("icp5", "icon_32x32.png"), ("icp6", "icon_32x32@2x.png"),
    ("ic07", "icon_128x128.png"), ("ic08", "icon_256x256.png"), ("ic09", "icon_512x512.png"),
    ("ic10", "icon_512x512@2x.png"), ("ic11", "icon_16x16@2x.png"), ("ic12", "icon_32x32@2x.png"),
    ("ic13", "icon_128x128@2x.png"), ("ic14", "icon_256x256@2x.png"),
]:
    data = (args.iconset / filename).read_bytes()
    chunks.append(kind.encode() + struct.pack(">I", len(data) + 8) + data)
body = b"".join(chunks)
args.output.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)
if args.ios_catalog:
    catalog = args.ios_catalog
    catalog.mkdir(parents=True, exist_ok=True)
    images = []
    for idiom, sizes, scales in [("iphone", [20, 29, 40, 60], [2, 3]), ("ipad", [20, 29, 40, 76], [1, 2])]:
        for size in sizes:
            for scale in scales:
                pixels = size * scale
                filename = f"ios_{pixels}.png"
                shutil.copyfile(args.iconset / filename, catalog / filename)
                images.append(dict(idiom=idiom, size=f"{size}x{size}", scale=f"{scale}x", filename=filename))
    shutil.copyfile(args.iconset / "ios_167.png", catalog / "ios_167.png")
    images.append(dict(idiom="ipad", size="83.5x83.5", scale="2x", filename="ios_167.png"))
    shutil.copyfile(args.iconset / "ios_1024.png", catalog / "StoreIcon.png")
    images.append(dict(idiom="ios-marketing", size="1024x1024", scale="1x", filename="StoreIcon.png"))
    (catalog / "Contents.json").write_text(json.dumps(dict(images=images, info=dict(version=1, author="xcode")), indent=2) + "\n")
