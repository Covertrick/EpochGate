"""Render every manuscript page and record layout checks."""
from __future__ import annotations
import json
from pathlib import Path
import re

import fitz
from PIL import Image, ImageDraw

WORKSPACE = Path(__file__).resolve().parents[3]
OUT = Path("/tmp/epochgate-paper-build-20261204")
records = []
for name in ("EpochGate_Recovery_Paper", "EpochGate_Recovery_Paper_Anonymous"):
    document = fitz.open(WORKSPACE / f"{name}.pdf")
    text = "\n".join(p.get_text() for p in document)
    logname = "anonymous-build.log" if name.endswith("Anonymous") else "named-build.log"
    log = (OUT / logname).read_text()
    problems = []
    for i, page in enumerate(document):
        if tuple(page.rect) != (0.0, 0.0, 612.0, 792.0):
            problems.append(f"Unexpected page size on page {i + 1}")
        for block in page.get_text("dict")["blocks"]:
            if block["type"] != 0:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    x0, y0, x1, y1 = span["bbox"]
                    if x0 < 30 or x1 > 582 or y0 < 24 or y1 > 774:
                        problems.append({"page": i + 1, "bbox": [x0, y0, x1, y1],
                                         "text": span["text"]})
        if not name.endswith("Anonymous"):
            page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6)).save(OUT / f"page-{i + 1}.png")
    assert len(document) == 7, (name, len(document))
    assert "Overfull" not in log and "undefined" not in log.lower(), log
    assert "??" not in text
    assert not problems, problems
    if name.endswith("Anonymous"):
        assert "Jinsen" not in text and "226040445" not in text
    (OUT / f"{name}.txt").write_text(text)
    records.append({"file": f"{name}.pdf", "pages": len(document),
                    "format": "US Letter 612x792 pt", "overfull_boxes": 0,
                    "undefined_references": 0, "out_of_bounds_text": len(problems)})

thumbs = []
for i in range(1, 8):
    image = Image.open(OUT / f"page-{i}.png").convert("RGB")
    image.thumbnail((480, 630))
    canvas = Image.new("RGB", (510, 665), "#dddddd")
    canvas.paste(image, ((510 - image.width) // 2, 20))
    ImageDraw.Draw(canvas).text((235, 646), f"Page {i}", fill="black")
    thumbs.append(canvas)
contact = Image.new("RGB", (510 * 4, 665 * 2), "#bbbbbb")
for i, image in enumerate(thumbs):
    contact.paste(image, ((i % 4) * 510, (i // 4) * 665))
contact.save(OUT / "contact-sheet.png")
(OUT / "paper-validation.json").write_text(json.dumps(records, indent=2) + "\n")
print(json.dumps(records, indent=2))
