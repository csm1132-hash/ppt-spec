"""PPTX 양식 -> 구조 데이터(dict) 추출. 표준 라이브러리만 사용 (zipfile + ElementTree)."""
import colorsys
import io
import posixpath
import struct
import zipfile
import xml.etree.ElementTree as ET

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"a": A, "p": P, "r": R}
EMU_CM = 360000.0
MAX_UNCOMPRESSED = 300 * 1024 * 1024


class SpecError(Exception):
    pass


def local(tag):
    return tag.rsplit("}", 1)[-1]


def qa(t):
    return "{%s}%s" % (A, t)


def qr(t):
    return "{%s}%s" % (R, t)


# ───────────────────────── 패키지 ─────────────────────────
class Package:
    def __init__(self, data):
        try:
            self.z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise SpecError("올바른 .pptx(zip) 파일이 아닙니다. 구버전 .ppt 는 .pptx 로 저장한 뒤 올려 주세요.")
        infos = self.z.infolist()
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise SpecError("압축 해제 크기가 너무 큽니다.")
        self.names = {i.filename for i in infos}
        self._xml = {}

    def read(self, path):
        return self.z.read(path)

    def xml(self, path):
        if path not in self._xml:
            raw = self.z.read(path)
            if b"<!ENTITY" in raw:
                raise SpecError("허용되지 않는 XML(ENTITY)이 포함되어 있습니다.")
            self._xml[path] = ET.fromstring(raw)
        return self._xml[path]

    def rels(self, part):
        d, n = posixpath.split(part)
        rp = posixpath.join(d, "_rels", n + ".rels")
        out = {}
        if rp not in self.names:
            return out
        for rel in self.xml(rp):
            tgt = rel.get("Target", "")
            if rel.get("TargetMode") == "External":
                path = tgt
            elif tgt.startswith("/"):
                path = tgt[1:]
            else:
                path = posixpath.normpath(posixpath.join(d, tgt))
            out[rel.get("Id")] = (rel.get("Type", ""), path)
        return out

    def main_part(self):
        if "_rels/.rels" not in self.names:
            raise SpecError("OOXML 패키지가 아닙니다 (_rels/.rels 없음).")
        for rel in self.xml("_rels/.rels"):
            if rel.get("Type", "").endswith("/officeDocument"):
                return rel.get("Target").lstrip("/")
        raise SpecError("presentation.xml 을 찾지 못했습니다.")


# ───────────────────────── 색 ─────────────────────────
DEFAULT_CLRMAP = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2",
                  "accent1": "accent1", "accent2": "accent2", "accent3": "accent3",
                  "accent4": "accent4", "accent5": "accent5", "accent6": "accent6",
                  "hlink": "hlink", "folHlink": "folHlink"}
PRST = {"black": "000000", "white": "FFFFFF", "red": "FF0000", "green": "008000",
        "blue": "0000FF", "yellow": "FFFF00", "gray": "808080", "grey": "808080"}


class Ctx:
    def __init__(self, colors, fonts, clrmap):
        self.colors, self.fonts, self.clrmap = colors, fonts, clrmap


def _hex_to_rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _rgb_to_hex(rgb):
    return "".join("%02X" % max(0, min(255, round(c * 255))) for c in rgb)


def resolve_color(el, ctx):
    """srgbClr/schemeClr/... 요소 -> {'hex','scheme','alpha','mod'}"""
    tag, val = local(el.tag), el.get("val")
    hexv, scheme = None, None
    if tag == "srgbClr":
        hexv = (val or "").upper()
    elif tag == "sysClr":
        hexv = (el.get("lastClr") or {"window": "FFFFFF", "windowText": "000000"}.get(val, "000000")).upper()
    elif tag == "schemeClr":
        scheme = val
        if val == "phClr":
            return {"hex": None, "scheme": "phClr", "alpha": None, "mod": False}
        hexv = ctx.colors.get(ctx.clrmap.get(val, val))
    elif tag == "prstClr":
        hexv = PRST.get(val)
    if not hexv:
        return {"hex": None, "scheme": scheme or val, "alpha": None, "mod": False}
    alpha, mod = None, False
    rgb = _hex_to_rgb(hexv)
    for t in el:
        n, v = local(t.tag), t.get("val")
        if v is None:
            continue
        f = int(v) / 100000.0
        if n == "alpha":
            alpha = f
        elif n in ("lumMod", "lumOff", "satMod", "satOff", "hueMod"):
            h, l, s = colorsys.rgb_to_hls(*rgb)
            if n == "lumMod": l *= f
            elif n == "lumOff": l += f
            elif n == "satMod": s *= f
            elif n == "satOff": s += f
            l, s = max(0, min(1, l)), max(0, min(1, s))
            rgb = colorsys.hls_to_rgb(h, l, s)
            mod = True
        elif n == "tint":
            rgb = tuple(c * f + (1 - f) for c in rgb); mod = True
        elif n == "shade":
            rgb = tuple(c * f for c in rgb); mod = True
    return {"hex": _rgb_to_hex(rgb), "scheme": scheme, "alpha": alpha, "mod": mod}


def fmt_color(c):
    if not c:
        return ""
    if c["hex"] is None:
        return c["scheme"] or ""
    s = "#" + c["hex"]
    extra = []
    if c["scheme"]:
        extra.append(c["scheme"] + (" 변형" if c["mod"] else ""))
    if c["alpha"] is not None and c["alpha"] < 1:
        extra.append("투명도 %d%%" % round((1 - c["alpha"]) * 100))
    return s + (" (" + ", ".join(extra) + ")" if extra else "")


def first_color(parent, ctx):
    for ch in parent:
        if local(ch.tag) in ("srgbClr", "schemeClr", "sysClr", "prstClr"):
            return resolve_color(ch, ctx)
    return None


# ───────────────────────── 테마 ─────────────────────────
def parse_theme(pkg, path):
    root = pkg.xml(path)
    colors = {}
    cs = root.find(".//a:clrScheme", NS)
    scheme_name = cs.get("name") if cs is not None else ""
    if cs is not None:
        for c in cs:
            sub = next(iter(c), None)
            if sub is None:
                continue
            colors[local(c.tag)] = (sub.get("lastClr") if local(sub.tag) == "sysClr" and sub.get("lastClr")
                                    else sub.get("val", "")).upper()
    fonts = {}
    fs = root.find(".//a:fontScheme", NS)
    font_name = fs.get("name") if fs is not None else ""
    if fs is not None:
        for key, tag in (("major", "majorFont"), ("minor", "minorFont")):
            f = fs.find("a:" + tag, NS)
            if f is None:
                continue
            d = {"latin": (f.find("a:latin", NS).get("typeface") if f.find("a:latin", NS) is not None else ""),
                 "ea": (f.find("a:ea", NS).get("typeface") if f.find("a:ea", NS) is not None else ""),
                 "cs": (f.find("a:cs", NS).get("typeface") if f.find("a:cs", NS) is not None else "")}
            d["scripts"] = {x.get("script"): x.get("typeface") for x in f.findall("a:font", NS)}
            fonts[key] = d
    return {"name": root.get("name", ""), "color_scheme": scheme_name, "font_scheme": font_name,
            "colors": colors, "fonts": fonts}


def resolve_font(tf, ctx, kind="minor", slot="latin"):
    """'+mj-lt' 같은 테마 참조를 실제 글꼴 이름으로."""
    if tf and tf.startswith("+"):
        key = "major" if tf.startswith("+mj") else "minor"
        sl = {"lt": "latin", "ea": "ea", "cs": "cs"}.get(tf[-2:], slot)
        return resolve_font(ctx.fonts.get(key, {}).get(sl, ""), ctx, key, sl)
    if tf:
        return tf
    f = ctx.fonts.get(kind, {})
    v = f.get(slot, "")
    if not v and slot == "ea":
        v = f.get("scripts", {}).get("Hang", "")
    return v


# ───────────────────────── 텍스트 스타일 ─────────────────────────
def parse_lvl(pPr, ctx):
    d = {}
    for k in ("algn", "marL", "indent"):
        if pPr.get(k) is not None:
            d[k] = pPr.get(k)
    for ch in pPr:
        n = local(ch.tag)
        if n == "buNone": d["bullet"] = "없음"
        elif n == "buChar": d["bullet"] = ch.get("char")
        elif n == "buAutoNum": d["bullet"] = "번호:" + (ch.get("type") or "")
        elif n in ("lnSpc", "spcBef", "spcAft"):
            pc, pt = ch.find("a:spcPct", NS), ch.find("a:spcPts", NS)
            if pc is not None: d[n] = "%g%%" % (int(pc.get("val")) / 1000)
            elif pt is not None: d[n] = "%gpt" % (int(pt.get("val")) / 100)
    r = pPr.find("a:defRPr", NS)
    if r is not None:
        if r.get("sz"): d["sz"] = int(r.get("sz"))
        if r.get("b") is not None: d["b"] = r.get("b") in ("1", "true")
        if r.get("i") is not None: d["i"] = r.get("i") in ("1", "true")
        lt, ea = r.find("a:latin", NS), r.find("a:ea", NS)
        if lt is not None: d["latin"] = lt.get("typeface")
        if ea is not None: d["ea"] = ea.get("typeface")
        sf = r.find("a:solidFill", NS)
        if sf is not None: d["color"] = first_color(sf, ctx)
    return d


def parse_liststyle(el, ctx):
    out = {}
    if el is None:
        return out
    for lvl in range(1, 10):
        p = el.find("a:lvl%dpPr" % lvl, NS)
        if p is not None:
            out[lvl] = parse_lvl(p, ctx)
    return out


def eff_levels(chain, maxlvl=5):
    res = {}
    for lvl in range(1, maxlvl + 1):
        d = {}
        for ls in chain:
            d.update(ls.get(lvl, {}))
        res[lvl] = d
    return res


def style_out(d, ctx, kind):
    """병합된 레벨 속성 -> 출력용 dict"""
    fk = "major" if kind == "title" else "minor"
    return {
        "pt": d["sz"] / 100.0 if "sz" in d else None,
        "bold": d.get("b"), "italic": d.get("i"),
        "color": fmt_color(d.get("color")) if d.get("color") else "",
        "latin": resolve_font(d.get("latin", ""), ctx, fk, "latin"),
        "ea": resolve_font(d.get("ea", ""), ctx, fk, "ea"),
        "align": d.get("algn", ""), "bullet": d.get("bullet", ""),
        "marL": d.get("marL"), "indent": d.get("indent"),
        "lnSpc": d.get("lnSpc", ""), "spcBef": d.get("spcBef", ""), "spcAft": d.get("spcAft", ""),
    }


# ───────────────────────── 이미지 정보 ─────────────────────────
def img_size(b):
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", b[16:24])
        if b[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", b[6:10])
        if b[:2] == b"\xff\xd8":
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1; continue
                m = b[i + 1]
                if m == 0xD8 or m == 0x01 or 0xD0 <= m <= 0xD7:
                    i += 2; continue
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9]); return (w, h)
                i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    except Exception:
        pass
    return None


def media_info(pkg, path):
    if path not in pkg.names:
        return {"path": path, "ext": posixpath.splitext(path)[1].lstrip(".").lower(), "bytes": None, "px": None}
    raw = pkg.read(path)
    return {"path": path, "ext": posixpath.splitext(path)[1].lstrip(".").lower(),
            "bytes": len(raw), "px": img_size(raw)}


# ───────────────────────── 도형 ─────────────────────────
def describe_fill(parent, ctx, rels, pkg):
    """spPr / bgPr 안의 채움 -> 문자열. 채움 요소가 없으면 None."""
    for ch in parent:
        n = local(ch.tag)
        if n == "noFill": return "없음"
        if n == "solidFill": return "단색 " + fmt_color(first_color(ch, ctx))
        if n == "gradFill":
            cols = [fmt_color(first_color(g, ctx)) for g in ch.findall("a:gsLst/a:gs", NS)]
            return "그라데이션 " + " → ".join(cols)
        if n == "blipFill":
            b = ch.find("a:blip", NS)
            rid = b.get(qr("embed")) if b is not None else None
            m = rels.get(rid)
            return "그림 채움 " + (m[1] if m else "")
        if n == "pattFill": return "패턴"
    return None


def parse_text(txb, ctx):
    d = {"paras": [], "lst": {}, "bodyPr": {}, "autofit": "", "first_run": {}}
    if txb is None:
        return d
    bp = txb.find("a:bodyPr", NS)
    if bp is not None:
        d["bodyPr"] = {k: bp.get(k) for k in ("anchor", "lIns", "tIns", "rIns", "bIns", "wrap", "vert") if bp.get(k) is not None}
        for ch in bp:
            n = local(ch.tag)
            if n in ("normAutofit", "spAutoFit", "noAutofit"):
                d["autofit"] = n
    d["lst"] = parse_liststyle(txb.find("a:lstStyle", NS), ctx)
    for p in txb.findall("a:p", NS):
        pp = p.find("a:pPr", NS)
        if pp is not None and pp.get("algn") and "algn" not in d:
            d["algn"] = pp.get("algn")
        parts = []
        for ch in p:
            n = local(ch.tag)
            if n == "r":
                t = ch.find("a:t", NS)
                parts.append(t.text or "" if t is not None else "")
                rp = ch.find("a:rPr", NS)
                if rp is not None and not d["first_run"]:
                    fr = {}
                    if rp.get("sz"): fr["sz"] = int(rp.get("sz"))
                    if rp.get("b") is not None: fr["b"] = rp.get("b") in ("1", "true")
                    lt, ea = rp.find("a:latin", NS), rp.find("a:ea", NS)
                    if lt is not None: fr["latin"] = lt.get("typeface")
                    if ea is not None: fr["ea"] = ea.get("typeface")
                    if rp.get("i") == "1": fr["i"] = True
                    sf = rp.find("a:solidFill", NS)
                    if sf is not None: fr["color"] = first_color(sf, ctx)
                    d["first_run"] = fr
            elif n == "br":
                parts.append(" / ")
            elif n == "fld":
                ft = ch.get("type", "")
                if ft.startswith("slidenum"): parts.append("‹쪽번호›")
                elif ft.startswith("datetime"): parts.append("‹날짜›")
                else:
                    t = ch.find("a:t", NS)
                    parts.append(t.text or "" if t is not None else "")
        d["paras"].append("".join(parts))
    return d


def parse_shape(el, tag, ctx, rels, pkg, T, group):
    nv = el.find("./*/p:cNvPr", NS)
    s = {"kind": tag, "id": nv.get("id") if nv is not None else "",
         "name": nv.get("name", "") if nv is not None else "",
         "descr": nv.get("descr", "") if nv is not None else "",
         "hidden": nv is not None and nv.get("hidden") == "1", "group": group}
    ph = el.find("./*/p:nvPr/p:ph", NS)
    if ph is not None:
        s["ph"] = {"type": ph.get("type") or "obj", "raw_type": ph.get("type"),
                   "idx": int(ph.get("idx")) if ph.get("idx") is not None else None}
    xf = el.find("p:xfrm", NS) if tag == "graphicFrame" else el.find("p:spPr/a:xfrm", NS)
    s["geom"] = None
    if xf is not None and xf.find("a:off", NS) is not None and xf.find("a:ext", NS) is not None:
        off, ext = xf.find("a:off", NS), xf.find("a:ext", NS)
        sx, sy, tx, ty = T
        s["geom"] = {"x": round(tx + sx * int(off.get("x"))), "y": round(ty + sy * int(off.get("y"))),
                     "cx": round(sx * int(ext.get("cx"))), "cy": round(sy * int(ext.get("cy"))),
                     "rot": int(xf.get("rot", 0)) / 60000.0,
                     "flipH": xf.get("flipH") == "1", "flipV": xf.get("flipV") == "1"}
    spPr = el.find("p:spPr", NS)
    s["prst"], s["fill"], s["line"] = "", None, None
    if spPr is not None:
        pg = spPr.find("a:prstGeom", NS)
        s["prst"] = pg.get("prst") if pg is not None else ("custom" if spPr.find("a:custGeom", NS) is not None else "")
        s["fill"] = describe_fill(spPr, ctx, rels, pkg)
        ln = spPr.find("a:ln", NS)
        if ln is not None:
            w = ln.get("w")
            if ln.find("a:noFill", NS) is not None:
                s["line"] = "없음"
            elif ln.find("a:solidFill", NS) is not None:
                s["line"] = fmt_color(first_color(ln.find("a:solidFill", NS), ctx)) + (" %gpt" % (int(w) / 12700.0) if w else "")
    st = el.find("p:style", NS)
    if st is not None:
        if s["fill"] is None:
            fr = st.find("a:fillRef", NS)
            if fr is not None and fr.get("idx") != "0":
                c = first_color(fr, ctx)
                s["fill"] = "스타일참조 " + fmt_color(c) if c else None
        if s["line"] is None:
            lr = st.find("a:lnRef", NS)
            if lr is not None and lr.get("idx") != "0":
                c = first_color(lr, ctx)
                s["line"] = "스타일참조 " + fmt_color(c) if c else None
    s["text"] = parse_text(el.find("p:txBody", NS), ctx) if tag in ("sp", "cxnSp") else parse_text(None, ctx)
    s["gtype"] = ""
    if tag == "graphicFrame":
        gd = el.find("a:graphic/a:graphicData", NS)
        uri = gd.get("uri", "") if gd is not None else ""
        if uri.endswith("/chart"):
            s["gtype"] = "차트"
        elif uri.endswith("/table"):
            tbl = gd.find("a:tbl", NS)
            rows, cols = tbl.findall("a:tr", NS), tbl.findall("a:tblGrid/a:gridCol", NS)
            info = "표 %d행×%d열, 열너비(cm) %s" % (len(rows), len(cols), "/".join("%.2f" % (int(c.get("w")) / EMU_CM) for c in cols))
            if rows:
                info += ", 행높이 %.2fcm" % (int(rows[0].get("h", 0)) / EMU_CM)
                tc = rows[0].find("a:tc", NS)
                tcPr = tc.find("a:tcPr", NS) if tc is not None else None
                f = describe_fill(tcPr, ctx, rels, pkg) if tcPr is not None else None
                rp = tc.find(".//a:rPr", NS) if tc is not None else None
                info += "; 첫 행 셀: " + ", ".join(x for x in [
                    "채움 " + f if f else "", ("%gpt" % (int(rp.get("sz")) / 100.0)) if rp is not None and rp.get("sz") else "",
                    "굵게" if rp is not None and rp.get("b") == "1" else ""] if x)
            s["gtype"] = info
    s["picture"] = None
    if tag == "pic":
        b = el.find("p:blipFill/a:blip", NS)
        m = rels.get(b.get(qr("embed"))) if b is not None else None
        pic = media_info(pkg, m[1]) if m else {"path": "", "ext": "", "bytes": None, "px": None}
        sr = el.find("p:blipFill/a:srcRect", NS)
        pic["crop"] = {k: int(v) / 1000 for k, v in sr.attrib.items()} if sr is not None else {}
        s["picture"] = pic
    elif s["fill"] and s["fill"].startswith("그림 채움") and spPr is not None:
        b = spPr.find("a:blipFill/a:blip", NS)
        m = rels.get(b.get(qr("embed"))) if b is not None else None
        if m:
            s["picture"] = dict(media_info(pkg, m[1]), crop={}, as_fill=True)
    return s


def parse_tree(tree, ctx, rels, pkg, T=(1.0, 1.0, 0.0, 0.0), group=None):
    out = []
    for el in tree:
        tag = local(el.tag)
        if tag in ("sp", "pic", "cxnSp", "graphicFrame"):
            out.append(parse_shape(el, tag, ctx, rels, pkg, T, group))
        elif tag == "grpSp":
            nv = el.find("./p:nvGrpSpPr/p:cNvPr", NS)
            xf = el.find("p:grpSpPr/a:xfrm", NS)
            T2 = T
            if xf is not None and xf.find("a:chExt", NS) is not None:
                off, ext = xf.find("a:off", NS), xf.find("a:ext", NS)
                co, ce = xf.find("a:chOff", NS), xf.find("a:chExt", NS)
                kx = int(ext.get("cx")) / (int(ce.get("cx")) or 1)
                ky = int(ext.get("cy")) / (int(ce.get("cy")) or 1)
                sx, sy, tx, ty = T
                T2 = (sx * kx, sy * ky,
                      tx + sx * (int(off.get("x")) - int(co.get("x")) * kx),
                      ty + sy * (int(off.get("y")) - int(co.get("y")) * ky))
            out.extend(parse_tree(el, ctx, rels, pkg, T2, (nv.get("name") if nv is not None else "그룹")))
    return out


def parse_bg(cSld, ctx, rels, pkg):
    bg = cSld.find("p:bg", NS)
    if bg is None:
        return None
    bp = bg.find("p:bgPr", NS)
    if bp is not None:
        return describe_fill(bp, ctx, rels, pkg)
    ref = bg.find("p:bgRef", NS)
    if ref is not None:
        c = first_color(ref, ctx)
        return "테마 배경 스타일 %s %s" % (ref.get("idx"), fmt_color(c))
    return None


# ───────────────────────── 문서 전체 ─────────────────────────
def norm_ph(t):
    if t in ("title", "ctrTitle"): return "title"
    if t in ("dt", "ftr", "sldNum", "hdr"): return t
    return "body"


def style_kind(t):
    n = norm_ph(t)
    return n if n in ("title", "body") else "other"


def analyze_part(pkg, path, ctx):
    root = pkg.xml(path)
    rels = pkg.rels(path)
    cSld = root.find("p:cSld", NS)
    shapes = parse_tree(cSld.find("p:spTree", NS), ctx, rels, pkg)
    hf = root.find("p:hf", NS)
    return {"path": path, "name": cSld.get("name", ""), "root": root, "rels": rels, "shapes": shapes,
            "bg": parse_bg(cSld, ctx, rels, pkg),
            "hf": ({k: v for k, v in hf.attrib.items()} if hf is not None else None)}


def text_summary(s):
    return " ⏎ ".join(p for p in s["text"]["paras"] if p.strip())


def resolve_ph(s, ctx, master_ph, tx_styles, default_style):
    """자리표시자 하나의 위치·크기·글자 속성을 상속 끝까지 해석."""
    kind = style_kind(s["ph"]["type"])
    chain = [default_style, tx_styles.get(kind, {})]
    body = {}
    geom, inherited = s["geom"], False
    if master_ph is not None:
        chain.append(master_ph["text"]["lst"])
        body.update(master_ph["text"]["bodyPr"])
        if geom is None:
            geom, inherited = master_ph["geom"], True
    chain.append(s["text"]["lst"])
    body.update(s["text"]["bodyPr"])
    autofit = s["text"]["autofit"] or (master_ph["text"]["autofit"] if master_ph else "")
    levels = eff_levels(chain, 5)
    return {
        "name": s["name"], "type": s["ph"]["type"], "idx": s["ph"]["idx"], "kind": kind,
        "geom": geom, "geom_inherited": inherited,
        "levels": {l: style_out(d, ctx, kind) for l, d in levels.items()},
        "bodyPr": body, "autofit": autofit, "prompt": text_summary(s), "group": s["group"],
    }


def extract(data):
    pkg = Package(data)
    main = pkg.main_part()
    prs = pkg.xml(main)
    prels = pkg.rels(main)

    sz = prs.find("p:sldSz", NS)
    if sz is None:
        raise SpecError("슬라이드 크기(sldSz)를 찾지 못했습니다.")
    slide = {"cx": int(sz.get("cx")), "cy": int(sz.get("cy")), "type": sz.get("type", "custom")}
    ns_ = prs.find("p:notesSz", NS)
    notes = {"cx": int(ns_.get("cx")), "cy": int(ns_.get("cy"))} if ns_ is not None else None

    masters = []
    layout_master = {}
    for mid in prs.findall("p:sldMasterIdLst/p:sldMasterId", NS):
        mpath = prels[mid.get(qr("id"))][1]
        mrels = pkg.rels(mpath)
        mroot = pkg.xml(mpath)
        theme_path = next((p for t, p in mrels.values() if t.endswith("/theme")), None)
        theme = parse_theme(pkg, theme_path) if theme_path else {"name": "", "colors": {}, "fonts": {}, "color_scheme": "", "font_scheme": ""}
        cm = mroot.find("p:clrMap", NS)
        clrmap = dict(DEFAULT_CLRMAP)
        if cm is not None:
            clrmap.update(cm.attrib)
        ctx = Ctx(theme["colors"], theme["fonts"], clrmap)
        default_style = parse_liststyle(prs.find("p:defaultTextStyle", NS), ctx)
        tx = {}
        ts = mroot.find("p:txStyles", NS)
        if ts is not None:
            for key, tag in (("title", "titleStyle"), ("body", "bodyStyle"), ("other", "otherStyle")):
                tx[key] = parse_liststyle(ts.find("p:" + tag, NS), ctx)

        m = analyze_part(pkg, mpath, ctx)
        m["theme"], m["theme_path"], m["clrmap"] = theme, theme_path, clrmap
        m["phs"] = []
        for s in m["shapes"]:
            if "ph" in s:
                m["phs"].append(dict(resolve_ph(s, ctx, None, tx, default_style), shape=s))
        master_ph_shapes = [s for s in m["shapes"] if "ph" in s]
        m["tx_levels"] = {k: {l: style_out(d, ctx, k) for l, d in eff_levels([default_style, v], 5).items()}
                          for k, v in tx.items()}

        layouts = []
        for i, lid in enumerate(mroot.findall("p:sldLayoutIdLst/p:sldLayoutId", NS)):
            lpath = mrels[lid.get(qr("id"))][1]
            lroot = pkg.xml(lpath)
            lctx = ctx
            ov = lroot.find("p:clrMapOvr/a:overrideClrMapping", NS)
            if ov is not None:
                mp = dict(clrmap); mp.update(ov.attrib)
                lctx = Ctx(ctx.colors, ctx.fonts, mp)
            L = analyze_part(pkg, lpath, lctx)
            L["index"], L["type"] = i, lroot.get("type", "")
            L["showMasterSp"] = lroot.get("showMasterSp", "1") != "0"
            L["phs"] = []
            for s in L["shapes"]:
                if "ph" not in s:
                    continue
                n = norm_ph(s["ph"]["type"])
                cands = [x for x in master_ph_shapes if norm_ph(x["ph"]["type"]) == n]
                mph = cands[0] if cands else None
                L["phs"].append(resolve_ph(s, lctx, mph, tx, default_style))
            layout_master[lpath] = (len(masters), L)
            layouts.append(L)
        m["layouts"], m["ctx"] = layouts, ctx
        masters.append(m)

    slides = []
    for i, sid in enumerate(prs.findall("p:sldIdLst/p:sldId", NS), 1):
        spath = prels[sid.get(qr("id"))][1]
        srels = pkg.rels(spath)
        lp = next((p for t, p in srels.values() if t.endswith("/slideLayout")), None)
        mi, L = layout_master.get(lp, (0, None))
        ctx = masters[mi]["ctx"] if masters else Ctx({}, {}, DEFAULT_CLRMAP)
        S = analyze_part(pkg, spath, ctx)
        S["no"], S["layout"] = i, (L["name"] if L else "?")
        S["master"] = masters[mi]["name"] if masters else ""
        slides.append(S)

    return {"slide": slide, "notes": notes, "masters": masters, "slides": slides, "pkg": pkg}
