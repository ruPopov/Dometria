"""Разликата между два набора от snap.py: python docs/perf/snapdiff.py преди след R1,R2 → средна разлика (0–255) и /tmp/capd_<изглед>.jpg"""
import sys
from PIL import Image, ImageChops, ImageStat
a, b_, views = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
for tag in views:
    A = Image.open(f"/tmp/cap_{tag}_{a}.png").convert("RGB"); B = Image.open(f"/tmp/cap_{tag}_{b_}.png").convert("RGB")
    d = ImageChops.difference(A, B)
    w, h = A.size; out = Image.new("RGB", (w * 3 // 2, h // 2))
    out.paste(A.resize((w // 2, h // 2)), (0, 0)); out.paste(B.resize((w // 2, h // 2)), (w // 2, 0))
    out.paste(d.point(lambda x: min(255, x * 4)).resize((w // 2, h // 2)), (w, 0))
    out.save(f"/tmp/capd_{tag}.jpg", quality=86)
    print(tag, round(sum(ImageStat.Stat(d).mean) / 3, 2))
