"""tools/flex_preview.py: the LINE Flex JSON to static HTML renderer used for the v3.5.2 design previews (offline, approximate LINE layout)."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import flex_preview as fp  # noqa: E402

PREVIEWS = sorted((ROOT / "docs/v351-card-previews").glob("*.json"))
VOID = {"meta", "br", "hr", "img", "input", "link"}


class Balanced(HTMLParser):
    """Counts open / close tags so a broken nesting fails the test."""

    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            self.errors.append(tag)


def texts(node) -> list[str]:
    if isinstance(node, list):
        return [t for n in node for t in texts(n)]
    if isinstance(node, dict):
        own = [node["text"]] if isinstance(node.get("text"), str) and node.get("type") in ("text", "span") else []
        return own + [t for v in node.values() for t in texts(v)]
    return []


def bubbles(messages) -> int:
    return sum(len(m["contents"]["contents"]) if m["contents"]["type"] == "carousel" else 1 for m in messages if m["type"] == "flex")


def flex(contents) -> dict:
    return {"type": "flex", "altText": "t", "contents": contents}


def bubble(body, **extra) -> dict:
    return {"type": "bubble", "body": body, **extra}


class RealCards(unittest.TestCase):
    def test_every_committed_v351_preview_renders_cleanly(self):
        self.assertTrue(PREVIEWS, "docs/v351-card-previews must hold the committed previews")
        for path in PREVIEWS:
            data = json.loads(path.read_text(encoding="utf-8"))
            doc, warnings = fp.render_page(data, title=path.stem)
            self.assertEqual(warnings, [], path.name)
            parser = Balanced()
            parser.feed(doc)
            self.assertEqual((parser.stack, parser.errors), ([], []), path.name)
            self.assertEqual(doc.count('class="bubble"'), bubbles(data), path.name)
            for t in texts(data):   # every visible string reaches the page, escaped
                self.assertIn(fp.esc(t.replace("\n", "\n")), doc, f"{path.name}: {t[:30]}")


class Layout(unittest.TestCase):
    def render(self, body, **extra):
        doc, warnings = fp.render_page([flex(bubble(body, **extra))])
        return doc, warnings

    def test_vertical_spacing_goes_between_children_and_horizontal_uses_left_margin(self):
        doc, _ = self.render({"type": "box", "layout": "vertical", "spacing": "md", "contents": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]})
        self.assertEqual(doc.count("margin-top:8px"), 1)
        doc, _ = self.render({"type": "box", "layout": "horizontal", "spacing": "lg", "contents": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]})
        self.assertEqual(doc.count("margin-left:12px"), 1)

    def test_a_child_margin_overrides_the_spacing(self):
        doc, _ = self.render({"type": "box", "layout": "vertical", "spacing": "xs", "contents": [{"type": "text", "text": "a"}, {"type": "text", "text": "b", "margin": "xxl"}]})
        self.assertIn("margin-top:20px", doc)
        self.assertNotIn("margin-top:2px", doc)

    def test_flex_defaults_and_ratios(self):
        doc, _ = self.render({"type": "box", "layout": "horizontal", "contents": [{"type": "text", "text": "a"}, {"type": "text", "text": "b", "flex": 3}, {"type": "text", "text": "c", "flex": 0}]})
        self.assertIn("flex:1 1 0%", doc)
        self.assertIn("flex:3 1 0%", doc)
        self.assertIn("flex:0 0 auto", doc)
        doc, _ = self.render({"type": "box", "layout": "vertical", "contents": [{"type": "text", "text": "a"}]})
        self.assertIn("flex:0 0 auto", doc)
        doc, _ = self.render({"type": "box", "layout": "horizontal", "contents": [{"type": "box", "layout": "vertical", "width": "36px", "contents": []}]})
        self.assertIn("width:36px", doc)
        self.assertIn("flex:0 0 auto", doc)   # a fixed width is not stretched

    def test_box_model(self):
        doc, _ = self.render({"type": "box", "layout": "vertical", "paddingAll": "xl", "paddingStart": "sm", "backgroundColor": "#112233", "cornerRadius": "xxl",
                              "borderWidth": "medium", "borderColor": "#445566", "contents": []})
        for css in ("padding:16px", "padding-left:4px", "background-color:#112233", "border-radius:20px", "border:2px solid #445566"):
            self.assertIn(css, doc)

    def test_gradient_and_bubble_sizes(self):
        g = {"type": "linearGradient", "angle": "135deg", "startColor": "#000000", "centerColor": "#1E2228", "centerPosition": "45%", "endColor": "#4A525E"}
        doc, _ = self.render({"type": "box", "layout": "vertical", "background": g, "contents": []})
        self.assertIn("linear-gradient(135deg,#000000 0%,#1E2228 45%,#4A525E 100%)", doc)
        for size, width in (("nano", 120), ("kilo", 260), ("mega", 300), ("giga", 320)):
            doc, _ = fp.render_page([flex(bubble({"type": "box", "layout": "vertical", "contents": []}, size=size))])
            self.assertIn(f'class="bubble" style="width:{width}px"', doc)

    def test_carousel_puts_bubbles_side_by_side_at_the_bubble_width(self):
        doc, _ = fp.render_page([flex({"type": "carousel", "contents": [bubble({"type": "box", "layout": "vertical", "contents": []}, size="mega") for _ in range(3)]})])
        self.assertEqual(doc.count('class="bubble"'), 3)
        self.assertEqual(doc.count('class="bubble" style="width:300px"'), 3)
        self.assertIn(".car{display:flex", doc)
        self.assertIn("width:390px", doc)   # phone width

    def test_text_sizes_weight_wrap_spans_decoration(self):
        for size, px in (("xxs", 11), ("xs", 13), ("md", 16), ("xl", 22), ("3xl", 35), ("5xl", 46)):
            doc, _ = self.render({"type": "text", "text": "x", "size": size})
            self.assertIn(f"font-size:{px}px", doc)
        doc, _ = self.render({"type": "text", "text": "x", "weight": "bold", "color": "#C62828", "wrap": True, "maxLines": 2, "decoration": "underline", "align": "end"})
        for css in ("font-weight:700", "color:#C62828", "-webkit-line-clamp:2", "text-decoration:underline", "text-align:right", 'class="t w"'):
            self.assertIn(css, doc)
        doc, _ = self.render({"type": "text", "text": "ignored", "contents": [{"type": "span", "text": "A", "weight": "bold", "size": "xl"}, {"type": "span", "text": "B", "color": "#111111", "decoration": "line-through"}]})
        self.assertIn("A</span>", doc)
        self.assertNotIn("ignored", doc)   # LINE ignores `text` when spans exist
        self.assertIn("text-decoration:line-through", doc)
        doc, _ = self.render({"type": "text", "text": "<b>&</b>"})
        self.assertIn("&lt;b&gt;&amp;&lt;/b&gt;", doc)   # never raw HTML

    def test_separator_filler_button_image(self):
        doc, _ = self.render({"type": "box", "layout": "vertical", "contents": [
            {"type": "separator", "color": "#E5E7EB", "margin": "md"}, {"type": "filler"},
            {"type": "button", "style": "primary", "color": "#06C755", "height": "sm", "action": {"type": "message", "label": "OK", "text": "ok"}},
            {"type": "button", "style": "secondary", "action": {"type": "message", "label": "Two", "text": "two"}},
            {"type": "image", "url": "https://example.invalid/x.png", "aspectRatio": "20:13"}]})
        for part in ("background:#E5E7EB", "height:1px", "background:#06C755", "height:32px", "background:#DDDDDD", ">OK<", ">Two<", "aspect-ratio:20/13"):
            self.assertIn(part, doc)
        self.assertNotIn("example.invalid", doc)   # no network: an image is a placeholder

    def test_baseline_layout_and_alignment(self):
        doc, _ = self.render({"type": "box", "layout": "baseline", "justifyContent": "space-between", "alignItems": "center", "contents": [{"type": "text", "text": "a", "gravity": "bottom"}]})
        for part in ('class="fx b"', "justify-content:space-between", "align-items:center", "align-self:flex-end"):
            self.assertIn(part, doc)

    def test_text_message_unknown_component_and_input_shapes(self):
        doc, warnings = fp.render_page([{"type": "text", "text": "第一行\n第二行"}])
        self.assertIn("chat-text", doc)
        self.assertEqual(warnings, [])
        doc, warnings = self.render({"type": "box", "layout": "vertical", "contents": [{"type": "mystery"}]})
        self.assertEqual(warnings, ["unsupported component type 'mystery'"])
        self.assertIn("unsupported: mystery", doc)
        b = bubble({"type": "box", "layout": "vertical", "contents": []})
        for data in (flex(b), [flex(b)], {"messages": [flex(b)]}, b, {"type": "carousel", "contents": [b, b]}):
            self.assertIn("bubble", fp.render_page(data)[0])
        self.assertEqual(fp.render_page({"type": "carousel", "contents": [b, b]})[0].count('class="bubble"'), 2)

    def test_a_crafted_style_value_cannot_leave_the_attribute(self):
        evil = 'red" onmouseover="alert(1)'
        doc, _ = self.render({"type": "box", "layout": "vertical", "backgroundColor": evil, "borderWidth": "light", "borderColor": evil,
                              "background": {"type": "linearGradient", "startColor": evil, "endColor": "#000000"},
                              "contents": [{"type": "text", "text": "x", "color": evil}, {"type": "separator", "color": evil}]},
                             styles={"body": {"backgroundColor": evil}})
        self.assertNotIn('" onmouseover=', doc)
        self.assertIn("&quot; onmouseover=&quot;", doc)
        parser = Balanced()
        parser.feed(doc)
        self.assertEqual((parser.stack, parser.errors), ([], []))

    def test_banner_and_byte_size_are_shown(self):
        doc, _ = fp.render_page([flex(bubble({"type": "box", "layout": "vertical", "contents": []}))], banner="MOCK data")
        self.assertIn("MOCK data", doc)
        self.assertRegex(doc, r"\d+ B")
        self.assertIn("展開輪播", doc)


class Cli(unittest.TestCase):
    def test_out_dir_writes_one_html_per_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            proc = subprocess.run([sys.executable, "-I", str(ROOT / "tools/flex_preview.py"), *map(str, PREVIEWS[:2]), "--out-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(f"{p.stem}.html" for p in PREVIEWS[:2]))
            self.assertEqual(proc.stderr, "")

    def test_out_with_two_inputs_is_refused(self):
        proc = subprocess.run([sys.executable, "-I", str(ROOT / "tools/flex_preview.py"), *map(str, PREVIEWS[:2]), "-o", "x.html"], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
