#!/usr/bin/env python3
"""Render LINE Flex message JSON to a static HTML page that approximates the LINE chat (phone width 390 px, dark chat ground).

Offline and dependency-free. It is an approximation for design review, not LINE's own renderer: text metrics and some defaults differ.
Supported: bubble (nano..giga) / carousel / text messages; box (vertical, horizontal, baseline; flex, spacing, margin, padding*, width, height,
backgroundColor, linearGradient, cornerRadius, borderColor / borderWidth, justifyContent, alignItems, offset*, position), text (size xxs..5xl, weight,
color, wrap, maxLines, align, gravity, decoration, style, spans), separator, filler, button (primary / secondary / link), image and icon (placeholders).
Anything else is drawn as a red dashed "unsupported" box and listed in the warnings printed on stderr and under the message.

  python tools/flex_preview.py card.json [more.json ...] --out-dir DIR [--banner "MOCK ..."]
  python tools/flex_preview.py card.json -o card.html
An input file holds one message, a list of messages, {"messages": [...]}, a bare bubble or a bare carousel.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

PHONE_W = 390
BUBBLE_W = {"nano": 120, "micro": 180, "deca": 220, "hecto": 260, "kilo": 260, "mega": 300, "giga": 320}
SIZE_PX = {"xxs": 11, "xs": 13, "sm": 14, "md": 16, "lg": 19, "xl": 22, "xxl": 29, "3xl": 35, "4xl": 40, "5xl": 46}
GAP_PX = {"none": 0, "xs": 2, "sm": 4, "md": 8, "lg": 12, "xl": 16, "xxl": 20}
RADIUS_PX = {"none": 0, "xs": 2, "sm": 4, "md": 6, "lg": 10, "xl": 14, "xxl": 20}
BORDER_PX = {"none": 0, "light": 0.5, "normal": 1, "medium": 2, "semi-bold": 3, "bold": 4}
BUTTON_H = {"sm": 32, "md": 40}
JUSTIFY = {"flex-start": "flex-start", "center": "center", "flex-end": "flex-end", "space-between": "space-between", "space-around": "space-around", "space-evenly": "space-evenly"}
ALIGN = {"flex-start": "flex-start", "center": "center", "flex-end": "flex-end"}
GRAVITY = {"top": "flex-start", "center": "center", "bottom": "flex-end"}
TEXT_ALIGN = {"start": "left", "center": "center", "end": "right"}

CSS = """
body{margin:0;background:#0b0e11;color:#e6e9ed;font-family:'Noto Sans TC','PingFang TC','Microsoft JhengHei',system-ui,sans-serif}
.page{display:flex;flex-direction:column;align-items:center;padding:16px 8px 48px}
.banner{width:%(w)dpx;max-width:100%%;box-sizing:border-box;background:#7a1f1f;color:#fff;font-size:13px;padding:8px 12px;border-radius:8px;margin-bottom:10px}
.phone{width:%(w)dpx;max-width:100%%;background:#161b22;border-radius:18px;padding:12px 0 18px;box-sizing:border-box}
.wide .phone{width:auto;max-width:none}
.msg{display:flex;gap:8px;margin:10px 8px 0 8px;align-items:flex-start}
.avatar{flex:0 0 36px;height:36px;border-radius:50%%;background:#394150;color:#cbd2dc;font-size:11px;display:flex;align-items:center;justify-content:center}
.col{min-width:0;flex:1}
.meta{font-size:10px;color:#7d8794;margin:3px 2px 0 2px}
.chat-text{display:inline-block;background:#2a3038;color:#f2f4f7;border-radius:14px;padding:9px 12px;font-size:14px;line-height:1.5;white-space:pre-wrap;max-width:300px;box-sizing:border-box}
.car{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;align-items:flex-start}
.wide .car{flex-wrap:wrap;overflow:visible}
.bubble{flex:0 0 auto;background:#fff;border-radius:12px;overflow:hidden;box-sizing:border-box;color:#111}
.bubble .sec{box-sizing:border-box}
.fx{box-sizing:border-box;display:flex;min-width:0}
.fx.v{flex-direction:column}.fx.h{flex-direction:row}.fx.b{flex-direction:row;align-items:baseline}
.t{box-sizing:border-box;line-height:1.4;overflow-wrap:anywhere;min-width:0}
.t.nw{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.t.w{white-space:pre-wrap}
.sep{box-sizing:border-box;flex:0 0 auto}
.btn{box-sizing:border-box;display:flex;align-items:center;justify-content:center;border-radius:8px;font-size:14px;text-align:center;overflow:hidden;white-space:nowrap}
.ph{box-sizing:border-box;background:#d8dce2;color:#6b7380;font-size:11px;display:flex;align-items:center;justify-content:center}
.bad{box-sizing:border-box;border:1px dashed #d32f2f;color:#d32f2f;font-size:11px;padding:2px}
.warn{font-size:10px;color:#f2a8a8;margin:3px 2px}
.tog{margin:0 0 10px;font-size:12px;color:#9aa4b2}
"""


def px(v, table=GAP_PX):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return f"{v}px"
    if v in table:
        return f"{table[v]}px"
    return v if isinstance(v, str) and (v.endswith("px") or v.endswith("%")) else None


def style_attr(css: list[str]) -> str:
    """The style attribute value: every interpolated colour or size is escaped, so a crafted value cannot leave the attribute."""
    return html.escape(";".join(css), quote=True)


class Ctx:
    def __init__(self):
        self.warnings: list[str] = []

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)


def esc(t) -> str:
    return html.escape(str(t), quote=True)


def gradient(bg: dict) -> str:
    stops = [f"{bg['startColor']} 0%"]
    if bg.get("centerColor"):
        stops.append(f"{bg['centerColor']} {bg.get('centerPosition', '50%')}")
    stops.append(f"{bg['endColor']} 100%")
    return f"linear-gradient({bg.get('angle', '0deg')},{','.join(stops)})"


def box_style(n: dict, parent_layout: str, gap: str | None, first: bool) -> list[str]:
    """CSS shared by every component: its place in the parent (flex, margin) and the box model."""
    css: list[str] = []
    flex = n.get("flex")
    main = "width" if parent_layout in ("horizontal", "baseline") else "height"
    if flex is None:
        flex = 1 if n.get("type") == "filler" else 0 if n.get(main) else 1 if parent_layout in ("horizontal", "baseline") else 0
    css.append("flex:0 0 auto" if flex == 0 else f"flex:{flex} 1 0%")
    m = px(n.get("margin")) or (gap if not first else None)
    if m and m != "0px":
        css.append(f"margin-{'left' if parent_layout in ('horizontal', 'baseline') else 'top'}:{m}")
    for key, prop in (("width", "width"), ("height", "height"), ("maxWidth", "max-width"), ("maxHeight", "max-height")):
        v = px(n.get(key))
        if v:
            css.append(f"{prop}:{v}")
    if "position" in n and n["position"] == "absolute":
        css.append("position:absolute")
    elif any(k in n for k in ("offsetTop", "offsetBottom", "offsetStart", "offsetEnd")):
        css.append("position:relative")
    for key, prop in (("offsetTop", "top"), ("offsetBottom", "bottom"), ("offsetStart", "left"), ("offsetEnd", "right")):
        v = px(n.get(key))
        if v:
            css.append(f"{prop}:{v}")
    if n.get("gravity") in GRAVITY and parent_layout in ("horizontal", "baseline"):
        css.append(f"align-self:{GRAVITY[n['gravity']]}")
    if n.get("align") in ALIGN and parent_layout == "vertical" and n.get("type") != "text":
        css.append(f"align-self:{ALIGN[n['align']]}")
    return [c for c in css if c]


def render_box(n: dict, parent_layout: str, gap: str | None, first: bool, ctx: Ctx) -> str:
    layout = n.get("layout", "vertical")
    css = box_style(n, parent_layout, gap, first)
    if n.get("backgroundColor"):
        css.append(f"background-color:{n['backgroundColor']}")
    if isinstance(n.get("background"), dict) and n["background"].get("type") == "linearGradient":
        css.append(f"background-image:{gradient(n['background'])}")
    r = px(n.get("cornerRadius"), RADIUS_PX)
    if r:
        css.append(f"border-radius:{r};overflow:hidden")
    bw = n.get("borderWidth")
    if bw is not None:
        w = BORDER_PX.get(bw, None) if isinstance(bw, str) and bw in BORDER_PX else px(bw)
        w = f"{w}px" if isinstance(w, (int, float)) else w
        if w:
            css.append(f"border:{w} solid {n.get('borderColor', '#000')}")
    pads = {"paddingAll": ("padding", None), "paddingTop": ("padding-top", None), "paddingBottom": ("padding-bottom", None),
            "paddingStart": ("padding-left", None), "paddingEnd": ("padding-right", None)}
    for key, (prop, _) in pads.items():
        v = px(n.get(key))
        if v:
            css.append(f"{prop}:{v}")
    if n.get("justifyContent") in JUSTIFY:
        css.append(f"justify-content:{JUSTIFY[n['justifyContent']]}")
    if n.get("alignItems") in ALIGN:
        css.append(f"align-items:{ALIGN[n['alignItems']]}")
    inner_gap = px(n.get("spacing"))
    kids = n.get("contents") or []
    body = "".join(render(k, layout, inner_gap, i == 0, ctx) for i, k in enumerate(kids))
    cls = {"vertical": "v", "horizontal": "h", "baseline": "b"}.get(layout, "v")
    return f'<div class="fx {cls}" style="{style_attr(css)}">{body}</div>'


def font_px(size) -> str | None:
    return f"{SIZE_PX[size]}px" if size in SIZE_PX else px(size)


def span_html(s: dict) -> str:
    css = []
    if font_px(s.get("size")):
        css.append(f"font-size:{font_px(s['size'])}")
    if s.get("weight") in ("bold", "regular"):
        css.append(f"font-weight:{700 if s['weight'] == 'bold' else 400}")
    if s.get("color"):
        css.append(f"color:{s['color']}")
    if s.get("decoration") in ("underline", "line-through"):
        css.append(f"text-decoration:{s['decoration']}")
    if s.get("style") == "italic":
        css.append("font-style:italic")
    return f'<span style="{style_attr(css)}">{esc(s.get("text", ""))}</span>'


def render_text(n: dict, parent_layout: str, gap: str | None, first: bool, ctx: Ctx) -> str:
    css = box_style(n, parent_layout, gap, first)
    css.append(f"font-size:{font_px(n.get('size', 'md')) or '16px'}")
    if n.get("weight") == "bold":
        css.append("font-weight:700")
    css.append(f"color:{n.get('color', '#111111')}")
    if n.get("align") in TEXT_ALIGN:
        css.append(f"text-align:{TEXT_ALIGN[n['align']]}")
    if n.get("decoration") in ("underline", "line-through"):
        css.append(f"text-decoration:{n['decoration']}")
    if n.get("style") == "italic":
        css.append("font-style:italic")
    if n.get("lineSpacing"):
        css.append(f"line-height:calc(1.4em + {px(n['lineSpacing'])})")
    cls = "t w" if n.get("wrap") else "t nw"
    if n.get("maxLines"):
        css.append(f"display:-webkit-box;-webkit-line-clamp:{int(n['maxLines'])};-webkit-box-orient:vertical;overflow:hidden")
    if n.get("action", {}).get("type") in ("uri", "message", "postback"):
        css.append("cursor:pointer")
    if isinstance(n.get("contents"), list) and n["contents"]:
        inner = "".join(span_html(x) for x in n["contents"] if x.get("type") == "span")   # LINE ignores `text` when spans exist
    else:
        inner = esc(n.get("text", ""))
    return f'<div class="{cls}" style="{style_attr(css)}">{inner}</div>'


def render_button(n: dict, parent_layout: str, gap: str | None, first: bool, ctx: Ctx) -> str:
    css = box_style(n, parent_layout, gap, first)
    style = n.get("style", "link")
    color = n.get("color")
    h = BUTTON_H.get(n.get("height", "md"), 40)
    css.append(f"height:{h}px;min-height:{h}px")
    if style == "primary":
        css += [f"background:{color or '#06C755'}", "color:#fff"]
    elif style == "secondary":
        css += [f"background:{color or '#DDDDDD'}", "color:#111"]
    else:
        css += ["background:transparent", f"color:{color or '#42659A'}"]
    label = (n.get("action") or {}).get("label", "")
    return f'<div class="btn" style="{style_attr(css)}" title="{esc(json.dumps(n.get("action", {}), ensure_ascii=False))}">{esc(label)}</div>'


def render(n, parent_layout: str, gap: str | None, first: bool, ctx: Ctx) -> str:
    t = n.get("type") if isinstance(n, dict) else None
    if t == "box":
        return render_box(n, parent_layout, gap, first, ctx)
    if t == "text":
        return render_text(n, parent_layout, gap, first, ctx)
    if t == "separator":
        css = box_style(n, parent_layout, gap, first)
        css = [c for c in css if not c.startswith("flex:")]
        css.append("flex:0 0 auto")
        css.append(f"background:{n.get('color', '#B7B7B7')}")
        css.append("width:1px;align-self:stretch" if parent_layout in ("horizontal", "baseline") else "height:1px;align-self:stretch")
        return f'<div class="sep" style="{style_attr(css)}"></div>'
    if t == "filler":
        return f'<div style="{style_attr(box_style(n, parent_layout, gap, first))}"></div>'
    if t == "button":
        return render_button(n, parent_layout, gap, first, ctx)
    if t in ("image", "icon", "video"):
        css = box_style(n, parent_layout, gap, first)
        ratio = str(n.get("aspectRatio", "1:1")).split(":")
        if t == "image":
            css += ["width:100%", f"aspect-ratio:{ratio[0]}/{ratio[-1]}"]
        else:
            css += [f"width:{SIZE_PX.get(n.get('size', 'md'), 16)}px", f"height:{SIZE_PX.get(n.get('size', 'md'), 16)}px", "border-radius:50%"]
        return f'<div class="ph" style="{style_attr(css)}">{t}</div>'
    ctx.warn(f"unsupported component type {t!r}")
    return f'<div class="bad">unsupported: {esc(t)}</div>'


def render_bubble(b: dict, ctx: Ctx, size_hint: str | None = None) -> str:
    size = b.get("size", size_hint or "mega")
    if size not in BUBBLE_W:
        ctx.warn(f"unknown bubble size {size!r}, drawn as mega")
        size = "mega"
    styles = b.get("styles") or {}
    parts = []
    for part in ("header", "hero", "body", "footer"):
        node = b.get(part)
        if not node:
            continue
        st = styles.get(part) or {}
        wrapper_css = [f"background:{st['backgroundColor']}"] if st.get("backgroundColor") else []
        sep = ""
        if parts and (styles.get(part) or {}).get("separator"):
            sep = f'<div style="height:1px;background:{esc((styles.get(part) or {}).get("separatorColor", "#B7B7B7"))}"></div>'
        if part == "hero":
            parts.append(f'<div class="sec">{render(node, "vertical", None, True, ctx)}</div>')
        else:
            parts.append(f'{sep}<div class="sec" style="{style_attr(wrapper_css)}">{render(node, "vertical", None, True, ctx)}</div>')
    return f'<div class="bubble" style="width:{BUBBLE_W[size]}px">{"".join(parts)}</div>'


def render_contents(c: dict, ctx: Ctx) -> str:
    if c.get("type") == "carousel":
        size = next((b.get("size") for b in c["contents"] if b.get("size")), None)
        return f'<div class="car">{"".join(render_bubble(b, ctx, size) for b in c["contents"])}</div>'
    if c.get("type") == "bubble":
        return f'<div class="car">{render_bubble(c, ctx)}</div>'
    ctx.warn(f"unsupported flex contents type {c.get('type')!r}")
    return '<div class="bad">unsupported contents</div>'


def as_messages(data) -> list[dict]:
    if isinstance(data, dict) and "messages" in data:
        data = data["messages"]
    if isinstance(data, dict):
        data = [{"type": "flex", "altText": "", "contents": data}] if data.get("type") in ("bubble", "carousel") else [data]
    return list(data)


def render_page(data, title: str = "Flex preview", banner: str | None = None) -> tuple[str, list[str]]:
    ctx = Ctx()
    rows = []
    for m in as_messages(data):
        raw = json.dumps(m, ensure_ascii=False, separators=(",", ":"))
        size = len(raw.encode("utf-8"))
        if m.get("type") == "text":
            body = f'<div class="chat-text">{esc(m.get("text", ""))}</div><div class="meta">文字訊息｜{size:,} B</div>'
        elif m.get("type") == "flex":
            n = len(m["contents"].get("contents", [])) if m["contents"].get("type") == "carousel" else 1
            body = (render_contents(m["contents"], ctx)
                    + f'<div class="meta">Flex｜{n} bubble｜{size:,} B｜altText：{esc(m.get("altText", ""))}</div>')
        else:
            ctx.warn(f"unsupported message type {m.get('type')!r}")
            body = f'<div class="bad">unsupported message: {esc(m.get("type"))}</div>'
        rows.append(f'<div class="msg"><div class="avatar">Bot</div><div class="col">{body}</div></div>')
    warn = "".join(f'<div class="warn">⚠ {esc(w)}</div>' for w in ctx.warnings)
    doc = (f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{esc(title)}</title><style>{CSS % {"w": PHONE_W}}</style></head><body><div class="page" id="pg">'
           + (f'<div class="banner">{esc(banner)}</div>' if banner else "")
           + '<label class="tog"><input type="checkbox" onchange="document.getElementById(\'pg\').classList.toggle(\'wide\',this.checked)"> 展開輪播（總覽用，非手機實際排列）</label>'
           + f'<div class="phone">{"".join(rows)}{warn}</div></div></body></html>')
    return doc, ctx.warnings


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("-o", "--out", type=Path, help="output file (one input only)")
    ap.add_argument("--out-dir", type=Path, help="one <stem>.html per input")
    ap.add_argument("--banner", help="a notice drawn above the phone (for example that the data is MOCK)")
    a = ap.parse_args(argv)
    if bool(a.out) == bool(a.out_dir) or (a.out and len(a.inputs) != 1):
        ap.error("give -o with one input, or --out-dir")
    if a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
    for src in a.inputs:
        doc, warnings = render_page(json.loads(src.read_text(encoding="utf-8")), title=src.stem, banner=a.banner)
        dst = a.out or a.out_dir / f"{src.stem}.html"
        dst.write_text(doc, encoding="utf-8", newline="\n")
        for w in warnings:
            print(f"{src.name}: warning: {w}", file=sys.stderr)
        print(dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
