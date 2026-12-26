"""Measure compact register rows in the optional WeasyPrint environment."""

import json
import sys


def row_heights(weasyprint, markup, **options):
    heights = {}
    for page in weasyprint.HTML(string=markup).render(**options).pages:
        for box in page._page_box.descendants():
            if box.element is None:
                continue
            key = box.element.get("data-tree-measure")
            if key is not None and not hasattr(box, "text"):
                heights[key] = max(heights.get(key, 0), box.margin_height() * 25.4 / 96)
            elif box.element.get("class") == "bio-entry":
                heights[box.element.get("id")] = box.margin_height() * 25.4 / 96
    return heights


if __name__ == "__main__":
    import weasyprint

    print(json.dumps(row_heights(weasyprint, sys.stdin.buffer.read().decode())))
