"""추출 결과 -> LLM이 읽기 좋은 마크다운 명세서."""
import json
from _extract import extract, SpecError, text_summary, fmt_color  # noqa: F401

TYPE_KO = {"title": "제목", "ctrTitle": "표지 제목", "subTitle": "부제목", "body": "본문", "obj": "콘텐츠(개체)",
           "dt": "날짜", "ftr": "꼬리말", "sldNum": "쪽 번호", "hdr": "머리글", "pic": "그림", "chart": "차트",
           "tbl": "표", "media": "미디어", "clipArt": "클립아트", "dgm": "다이어그램", "sldImg": "슬라이드 이미지"}
ANCHOR = {"t": "위", "ctr": "가운데", "b": "아래", "just": "양쪽", "dist": "분산"}
ALIGN = {"l": "왼쪽", "ctr": "가운데", "r": "오른쪽", "just": "양쪽", "dist": "분산"}
LAYOUT_TYPE = {"title": "표지", "obj": "제목+내용", "secHead": "구역 머리글", "twoObj": "내용 2개",
               "twoTxTwoObj": "비교", "titleOnly": "제목만", "blank": "빈 화면", "objTx": "내용+설명",
               "picTx": "그림+설명", "vertTx": "세로 텍스트", "cust": "사용자 지정", "": "사용자 지정"}
SLIDE_TYPE = {"screen16x9": "와이드 16:9", "screen4x3": "표준 4:3", "screen16x10": "16:10", "custom": "사용자 지정", "A4": "A4",
              "letter": "Letter"}


def ratio_label(sl):
    r = sl["cx"] / float(sl["cy"])
    for v, n in ((16 / 9.0, "와이드 16:9"), (4 / 3.0, "표준 4:3"), (16 / 10.0, "16:10"), (1 / 1.4142, "세로 A4"), (1.4142, "가로 A4")):
        if abs(r - v) < 0.01:
            return n
    return "사용자 지정 비율 %.3f:1" % r


def cm(e):
    return "—" if e is None else "%.2f" % (e / 360000.0)


def esc(s):
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ⏎ ").strip()


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(["---"] * len(head)) + "|"]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def fnt(st):
    lt, ea = st["latin"], st["ea"]
    if lt and ea and lt != ea:
        return "%s / 한글 %s" % (lt, ea)
    return lt or ea


def style_txt(st):
    p = []
    if st["pt"] is not None: p.append("%gpt" % st["pt"])
    if st["bold"]: p.append("굵게")
    if st["italic"]: p.append("기울임")
    if st["color"]: p.append(st["color"])
    f = fnt(st)
    if f: p.append(f)
    return " ".join(p)


def region(g, sl):
    if not g: return ""
    cx, cy = g["x"] + g["cx"] / 2.0, g["y"] + g["cy"] / 2.0
    col = "좌" if cx < sl["cx"] / 3.0 else ("우" if cx > sl["cx"] * 2 / 3.0 else "중앙")
    row = "상" if cy < sl["cy"] / 3.0 else ("하" if cy > sl["cy"] * 2 / 3.0 else "중")
    return "정중앙" if (col, row) == ("중앙", "중") else col + row


def box_txt(ph):
    b, p = ph["bodyPr"], []
    l1 = ph["levels"][1]
    if l1["align"]: p.append("정렬 " + ALIGN.get(l1["align"], l1["align"]))
    if b.get("anchor"): p.append("세로 " + ANCHOR.get(b["anchor"], b["anchor"]))
    ins = [b.get(k) for k in ("lIns", "tIns", "rIns", "bIns")]
    if any(i is not None for i in ins):
        d = (91440, 45720, 91440, 45720)
        p.append("여백(좌상우하cm) " + "/".join(cm(int(i) if i is not None else d[n]) for n, i in enumerate(ins)))
    if ph["autofit"]:
        p.append({"normAutofit": "넘치면 글자 축소", "spAutoFit": "글에 맞춰 상자 크기 조정", "noAutofit": "자동맞춤 없음"}[ph["autofit"]])
    if b.get("wrap") == "none": p.append("줄바꿈 안 함")
    if b.get("vert") and b["vert"] != "horz": p.append("세로쓰기 " + b["vert"])
    if l1["bullet"]: p.append("글머리 " + l1["bullet"])
    return ", ".join(p)


def levels_txt(ph):
    if ph["kind"] != "body":
        return ""
    lv = [(l, ph["levels"][l]["pt"]) for l in range(1, 6) if ph["levels"][l]["pt"] is not None]
    return "단계별 크기: " + " · ".join("%d단계 %gpt" % (l, p) for l, p in lv) if lv else ""


def ph_rows(phs):
    rows = []
    for ph in phs:
        g = ph["geom"]
        note = []
        if ph["geom_inherited"]: note.append("위치·크기는 마스터에서 상속")
        if ph["prompt"]: note.append("안내문구: " + ph["prompt"])
        if ph["group"]: note.append("그룹 " + ph["group"])
        st = style_txt(ph["levels"][1])
        lt = levels_txt(ph)
        rows.append([ph["name"], "%s(%s)" % (TYPE_KO.get(ph["type"], ph["type"]), ph["type"]),
                     "" if ph["idx"] is None else ph["idx"],
                     cm(g["x"]) if g else "—", cm(g["y"]) if g else "—", cm(g["cx"]) if g else "—", cm(g["cy"]) if g else "—",
                     "1단계 " + st + ((" ‖ " + lt) if lt else ""), box_txt(ph), "; ".join(note)])
    return rows


PH_HEAD = ["이름", "종류(type)", "idx", "x", "y", "너비", "높이", "글자 속성", "정렬·상자", "비고"]


def other_shapes(shapes, sl):
    """자리표시자가 아닌 장식 도형/그림/선"""
    deco, pics = [], []
    for s in shapes:
        if "ph" in s or s["hidden"]:
            continue
        g = s["geom"]
        pos = [cm(g["x"]), cm(g["y"]), cm(g["cx"]), cm(g["cy"])] if g else ["—"] * 4
        if s["picture"]:
            p = s["picture"]
            px = "%d×%d" % p["px"] if p["px"] else "—"
            crop = ", ".join("%s %g%%" % (k, v) for k, v in p["crop"].items()) if p.get("crop") else ""
            pics.append([s["name"], p["path"], px, "%.1fKB" % (p["bytes"] / 1024.0) if p["bytes"] else "—"] + pos +
                        [region(g, sl), s["descr"], ("도형 채움" if p.get("as_fill") else "") + crop])
        else:
            tx = " ⏎ ".join(x for x in s["text"]["paras"] if x.strip())
            fr = s["text"]["first_run"]
            ts = ""
            if tx:
                ts = " ".join(x for x in ["%gpt" % (fr["sz"] / 100.0) if "sz" in fr else "", "굵게" if fr.get("b") else "",
                                          fmt_c(fr.get("color")), fr.get("latin", ""),
                                          ("한글 " + fr["ea"]) if fr.get("ea") and fr.get("ea") != fr.get("latin") else "",
                                          ALIGN.get(s["text"].get("algn", ""), "")] if x)
            kind = {"sp": "도형", "cxnSp": "선", "graphicFrame": "표/차트"}.get(s["kind"], s["kind"])
            if s["gtype"]:
                tx = (tx + " ") + s["gtype"] if tx else s["gtype"]
                kind = "차트" if s["gtype"] == "차트" else "표"
            if s["kind"] == "sp" and s["text"]["paras"] and s["fill"] in (None, "없음") and s["line"] in (None, "없음"):
                kind = "텍스트 상자"
            deco.append([s["name"], kind, s["prst"], region(g, sl)] + pos +
                        [s["fill"] or "", s["line"] or "", (tx + ((" [" + ts + "]") if ts else "")) if tx else "",
                         ("회전 %g°" % g["rot"]) if g and g["rot"] else ""])
    return deco, pics


def fmt_c(c):
    from _extract import fmt_color
    return fmt_color(c) if c else ""


DECO_HEAD = ["이름", "종류", "도형", "위치", "x", "y", "너비", "높이", "채움", "선", "텍스트", "비고"]
PIC_HEAD = ["이름", "파일(zip 내부)", "원본 px", "용량", "x", "y", "너비", "높이", "위치", "대체텍스트", "비고"]


def render(spec, filename):
    sl, out = spec["slide"], []
    w = out.append
    ratio = sl["cx"] / float(sl["cy"])
    masters = spec["masters"]

    w("# %s — PPT 양식 명세서\n" % filename)
    w("> 이 문서는 `%s` 에서 자동 추출한 양식 명세서입니다. **원본 .pptx 와 함께** 사용하세요. 수치는 원본 XML 에서 읽은 값이며 "
      "(상속 해석 완료), 1cm = 360,000 EMU 입니다. 정확한 EMU 값은 문서 끝 부록(JSON)에 있습니다.\n" % filename)

    # 0. 지침
    w("## 0. 이 양식으로 장표 만드는 법 (LLM 지침)\n")
    w("1. **원본 .pptx 를 템플릿으로 연다.** 새 파일을 만들지 말고 `Presentation('원본.pptx')` 로 열어 슬라이드를 추가한다. "
      "그래야 마스터의 로고·배경·테마가 그대로 따라온다.")
    w("2. **레이아웃은 이름으로 고른다** (`prs.slide_layouts.get_by_name('…')`, 이름은 §3 의 표). 마스터가 여럿이면 "
      "`prs.slide_masters[n].slide_layouts` 에서 찾는다. 용도에 맞는 레이아웃이 있으면 직접 도형을 그리지 않는다.")
    w("3. **내용은 자리표시자(`placeholder`)에 넣는다.** `slide.placeholders[idx]` 의 idx 는 레이아웃 표의 idx 열이다. "
      "자리표시자의 위치·크기를 바꾸지 말고, 글자 크기·색·글꼴도 지정하지 않아 상속을 유지한다 (표의 '글자 속성'이 상속된 결과값이다).")
    w("4. **색은 테마색으로**: RGB 하드코딩 대신 §2 의 테마색 이름(accent1 등)을 쓴다 (`MSO_THEME_COLOR`). 글꼴도 테마 글꼴을 따른다.")
    w("5. **로고·배경 그림·고정 장식은 마스터/레이아웃에 이미 있다.** 슬라이드에 다시 넣지 않는다 (§4). "
      "단 레이아웃의 '마스터 도형 표시'가 '아니오'면 그 레이아웃에서는 마스터 장식이 숨겨져 있다.")
    w("6. **꼬리말·쪽 번호·날짜는 새 슬라이드에 자동 복사되지 않는다** (python-pptx 기준). 해당 레이아웃에 날짜/꼬리말/쪽번호 "
      "자리표시자가 있으면 그 `<p:sp>` 를 레이아웃에서 슬라이드로 복제(deepcopy)하고, 쪽 번호는 필드(‹쪽번호›)를 유지한다 (§5).")
    w("7. **원본에 들어 있는 샘플 슬라이드(§6)는 결과물에서 삭제**한다.")
    if spec["slides"] and not any(any("ph" not in s for s in m["shapes"]) for m in masters):
        w("8. **(이 양식 특이사항) 디자인이 마스터가 아니라 샘플 슬라이드의 도형으로 그려져 있다.** 새 슬라이드는 §6.1 의 공통 요소(제목, 구분선, "
          "꼬리말, 쪽 번호 등)를 같은 위치·서식으로 복제해 만들고, 쪽 번호·문구만 바꾼다. 원본 슬라이드를 복제해 내용만 바꾸는 방식이 가장 정확하다.")
    w("9. 텍스트가 자리표시자를 넘치면 글자를 줄이기 전에 내용을 줄이거나 장표를 나눈다. 단계(들여쓰기) 구조는 1~5단계 크기를 따른다.\n")

    # 1. 슬라이드 크기
    w("## 1. 슬라이드 크기\n")
    rows = [["슬라이드", "%s cm × %s cm" % (cm(sl["cx"]), cm(sl["cy"])),
             "%.3f × %.3f in" % (sl["cx"] / 914400.0, sl["cy"] / 914400.0),
             "%d × %d EMU" % (sl["cx"], sl["cy"]), "%s (파일 sldSz type=%s)" % (ratio_label(sl), sl["type"])]]
    w(table(["대상", "cm", "inch", "EMU", "비고"], rows))
    if spec["notes"]:
        w("노트 페이지 크기: %s × %s cm\n" % (cm(spec["notes"]["cx"]), cm(spec["notes"]["cy"])))
    w("마스터 %d개, 레이아웃 %d개, 샘플 슬라이드 %d장.\n" % (len(masters), sum(len(m["layouts"]) for m in masters), len(spec["slides"])))

    # 2. 테마
    w("## 2. 테마 (색·글꼴)\n")
    for mi, m in enumerate(masters, 1):
        th = m["theme"]
        w("### 2.%d 마스터 %d `%s` 의 테마 `%s`\n" % (mi, mi, m["name"], th["name"]))
        order = ["dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"]
        role = {"dk1": "어두운 색 1 (기본 글자색)", "lt1": "밝은 색 1 (기본 배경색)", "dk2": "어두운 색 2", "lt2": "밝은 색 2",
                "hlink": "하이퍼링크", "folHlink": "방문한 하이퍼링크"}
        w("색 구성표: `%s`\n" % th["color_scheme"])
        w(table(["테마색", "HEX", "용도"], [[k, "#" + th["colors"][k], role.get(k, "강조색 " + k[-1])] for k in order if k in th["colors"]]))
        cmap = m["clrmap"]
        w("색 매핑(clrMap): " + ", ".join("%s→%s" % (k, cmap[k]) for k in ("bg1", "tx1", "bg2", "tx2") if k in cmap) +
          " — 즉 슬라이드의 '배경1'은 %s, '텍스트1'은 %s 입니다.\n" % ("#" + th["colors"].get(cmap.get("bg1"), "?"), "#" + th["colors"].get(cmap.get("tx1"), "?")))
        f = th["fonts"]
        frows = []
        for key, ko in (("major", "제목용(+mj)"), ("minor", "본문용(+mn)")):
            d = f.get(key, {})
            ea = d.get("ea") or d.get("scripts", {}).get("Hang", "")
            frows.append([ko, d.get("latin", ""), ea + ("" if d.get("ea") else " (스크립트 Hang 지정)" if ea else ""),
                          d.get("scripts", {}).get("Jpan", "") and "일본어 " + d["scripts"]["Jpan"] or ""])
        w("글꼴 구성표: `%s`\n" % th["font_scheme"])
        w(table(["구분", "영문(latin)", "동아시아·한글(ea)", "비고"], frows))
        w("기본 글자 스타일 (마스터 txStyles 해석 결과):\n")
        trows = []
        for k, ko in (("title", "제목"), ("body", "본문"), ("other", "기타(날짜·꼬리말 등)")):
            for l in range(1, 6 if k == "body" else 2):
                st = m["tx_levels"].get(k, {}).get(l)
                if st: trows.append([ko, "%d단계" % l, style_txt(st), st["align"] and ALIGN.get(st["align"], st["align"]) or "", st["bullet"]])
        w(table(["구분", "단계", "글자 속성", "정렬", "글머리"], trows))

    # 3. 마스터/레이아웃
    w("## 3. 마스터와 레이아웃\n")
    empty = all(not any("ph" not in s for s in m["shapes"]) and not any(any("ph" not in s for s in L["shapes"]) for L in m["layouts"]) for m in masters)
    if empty and spec["slides"]:
        w("> ⚠️ **이 양식의 마스터·레이아웃에는 로고·선·배경 같은 장식이 하나도 없습니다.** 실제 디자인(제목 위치, 구분선, 꼬리말, 쪽 번호 등)은 "
          "샘플 슬라이드에 도형으로 직접 그려져 있으므로 **§6 을 양식의 기준으로 삼으세요.** 마스터의 테마색·글꼴은 이 문서(§2)와 다를 수 있습니다 — "
          "슬라이드에 쓰인 색·글꼴은 §6 표의 값이 우선입니다.\n")
    for mi, m in enumerate(masters, 1):
        w("### 마스터 %d: `%s`\n" % (mi, m["name"] or "(이름 없음)"))
        w("- 파일: `%s`, 테마: `%s`" % (m["path"], m["theme_path"]))
        w("- 배경: %s\n" % (m["bg"] or "지정 없음(테마 기본)"))
        w("**마스터 자리표시자** (모든 레이아웃의 상속 원본)\n")
        w(table(PH_HEAD, ph_rows([{k: v for k, v in p.items() if k != "shape"} for p in m["phs"]])))
        deco, pics = other_shapes(m["shapes"], sl)
        if deco:
            w("**마스터 장식 도형·선·텍스트** (모든 슬라이드 뒤에 깔림)\n"); w(table(DECO_HEAD, deco))
        if pics:
            w("**마스터 그림 (로고 등)**\n"); w(table(PIC_HEAD, pics))
        if not deco and not pics:
            w("마스터에는 장식 도형·그림이 없습니다.\n")

        w("**레이아웃 목록** (index 는 `slide_layouts[index]`)\n")
        rows = []
        for L in m["layouts"]:
            kinds = {p["type"] for p in L["phs"]}
            _, lp = other_shapes(L["shapes"], sl)
            rows.append([L["index"], L["name"], LAYOUT_TYPE.get(L["type"], L["type"]),
                         ", ".join("%s%s" % (TYPE_KO.get(p["type"], p["type"]), "" if p["idx"] is None else "[%d]" % p["idx"])
                                   for p in L["phs"] if p["type"] not in ("dt", "ftr", "sldNum")),
                         "O" if "dt" in kinds else "—", "O" if "ftr" in kinds else "—", "O" if "sldNum" in kinds else "—",
                         "예" if L["showMasterSp"] else "아니오", len(lp)])
        w(table(["index", "이름", "유형", "내용 자리표시자[idx]", "날짜", "꼬리말", "쪽번호", "마스터 도형 표시", "고유 그림 수"], rows))

        for L in m["layouts"]:
            w("#### 레이아웃 %d: `%s`  (%s)\n" % (L["index"], L["name"], LAYOUT_TYPE.get(L["type"], L["type"])))
            w("- 마스터 도형 표시: %s / 배경: %s\n" % ("예" if L["showMasterSp"] else "아니오(마스터의 로고·장식이 이 레이아웃에서는 숨김)",
                                                   L["bg"] or "마스터 배경 상속"))
            main_phs = [p for p in L["phs"]]
            if main_phs:
                w(table(PH_HEAD, ph_rows(main_phs)))
            else:
                w("자리표시자 없음.\n")
            deco, pics = other_shapes(L["shapes"], sl)
            if deco: w("고유 장식:\n"); w(table(DECO_HEAD, deco))
            if pics: w("고유 그림:\n"); w(table(PIC_HEAD, pics))

    # 4. 그림
    w("## 4. 그림·로고 목록\n")
    allp, seen = [], {}
    for mi, m in enumerate(masters, 1):
        parts = [("마스터 %d" % mi, m["shapes"])] + [("레이아웃 %d `%s`" % (L["index"], L["name"]), L["shapes"]) for L in m["layouts"]]
        for where, shapes in parts:
            _, pics = other_shapes(shapes, sl)
            for r in pics:
                allp.append([where] + r)
                seen[r[1]] = r
    if allp:
        w(table(["위치"] + PIC_HEAD, allp))
        w("그림 원본 파일은 .pptx 를 zip 으로 풀었을 때의 `ppt/media/…` 에 있습니다 (고유 파일 %d개). "
          "마스터/레이아웃의 그림은 슬라이드를 만들면 자동으로 보이므로 다시 삽입하지 않습니다.\n" % len(seen))
    else:
        w("마스터·레이아웃에 그림이 없습니다.\n")

    # 5. 꼬리말
    w("## 5. 꼬리말 · 날짜 · 쪽 번호\n")
    for mi, m in enumerate(masters, 1):
        w("### 마스터 %d `%s`\n" % (mi, m["name"]))
        w("- 마스터 `hf` 설정: %s\n" % (("`" + json.dumps(m["hf"], ensure_ascii=False) + "` (값 0 = 해당 항목 끔)") if m["hf"] else "없음(기본)"))
        fr = [p for p in m["phs"] if p["type"] in ("dt", "ftr", "sldNum")]
        rows = []
        for p in fr:
            g = p["geom"]
            rows.append([TYPE_KO[p["type"]], p["name"], cm(g["x"]), cm(g["y"]), cm(g["cx"]), cm(g["cy"]),
                         style_txt(p["levels"][1]), ALIGN.get(p["levels"][1]["align"], p["levels"][1]["align"]), p["prompt"]])
        if rows:
            w(table(["항목", "이름", "x", "y", "너비", "높이", "글자 속성", "정렬", "마스터의 내용"], rows))
        else:
            w("마스터에 날짜·꼬리말·쪽번호 자리표시자가 없습니다.\n")
        lrows = []
        for L in m["layouts"]:
            row = [L["index"], L["name"]]
            for t in ("dt", "ftr", "sldNum"):
                ph = next((p for p in L["phs"] if p["type"] == t), None)
                if not ph: row.append("—")
                else:
                    g = ph["geom"]
                    row.append("O" + (" “%s”" % ph["prompt"] if ph["prompt"] else "") + ("" if not ph["geom_inherited"] else "") +
                               (" 위치 다름" if g and not ph["geom_inherited"] else ""))
            lrows.append(row)
        w("레이아웃별 포함 여부 (O = 있음, 따옴표 = 레이아웃에 들어 있는 고정 문구, ‹쪽번호›·‹날짜› = 자동 필드):\n")
        w(table(["index", "레이아웃", "날짜", "꼬리말", "쪽번호"], lrows))
    used = []
    for S in spec["slides"]:
        for s in S["shapes"]:
            if "ph" in s and s["ph"]["type"] in ("dt", "ftr", "sldNum"):
                used.append([S["no"], S["layout"], TYPE_KO[s["ph"]["type"]], text_summary(s)])
    w("샘플 슬라이드에서 실제로 쓰인 꼬리말류(자리표시자):\n")
    w(table(["슬라이드", "레이아웃", "항목", "내용"], used) if used else "없음 (자리표시자 방식의 꼬리말·쪽번호는 샘플 슬라이드에 쓰이지 않았습니다).\n")
    low = [(k, v) for k, v in find_common(spec).items() if k[2] * 36000 > sl["cy"] * 0.85]
    if low:
        w("**대신 슬라이드 하단에 직접 그려진 반복 요소 (실제 꼬리말·쪽번호 역할)** — 상세 서식은 §6.1:\n")
        rows = []
        for k, v in sorted(low, key=lambda kv: (kv[0][2], kv[0][1])):
            s = v[0][1]
            g = s["geom"]
            ts = sorted({" ⏎ ".join(x for x in sh["text"]["paras"] if x.strip()) for _, sh in v})
            rows.append([s["name"], "선" if s["kind"] == "cxnSp" else "텍스트/도형", cm(g["x"]), cm(g["y"]), cm(g["cx"]), cm(g["cy"]),
                         " / ".join(t[:30] for t in ts[:5])])
        w(table(["이름", "종류", "x", "y", "너비", "높이", "텍스트(슬라이드별)"], rows))

    # 6. 샘플 슬라이드
    w("## 6. 원본에 포함된 샘플 슬라이드\n")
    rows = []
    for S in spec["slides"]:
        title = next((text_summary(s) for s in S["shapes"] if "ph" in s and s["ph"]["type"] in ("title", "ctrTitle")), "")
        phs = ", ".join("%s%s" % (TYPE_KO.get(s["ph"]["type"], s["ph"]["type"]), "" if s["ph"]["idx"] is None else "[%d]" % s["ph"]["idx"])
                        for s in S["shapes"] if "ph" in s)
        rows.append([S["no"], S["layout"], title[:60], phs, sum(1 for s in S["shapes"] if "ph" not in s and not s["picture"]),
                     sum(1 for s in S["shapes"] if s["picture"])])
    w(table(["번호", "레이아웃", "제목", "자리표시자", "추가 도형 수", "그림 수"], rows) if rows else "샘플 슬라이드가 없는 순수 템플릿입니다.\n")
    if spec["slides"]:
        render_slide_design(spec, sl, w)

    # 부록
    w("## 부록. 정확한 값 (JSON, 단위 EMU)\n")
    w("`x,y,cx,cy` 는 EMU, `pt` 는 글자 크기(1단계). python-pptx 의 `Emu(값)` 로 그대로 쓸 수 있습니다.\n")
    w("```json")
    w(json.dumps(appendix(spec), ensure_ascii=False, indent=1))
    w("```\n")
    return "\n".join(out)


def slide_key(s, sl):
    g = s["geom"]
    return (s["kind"], round(g["x"] / 36000.0), round(g["y"] / 36000.0), round(g["cx"] / 36000.0), round(g["cy"] / 36000.0))


def find_common(spec):
    """같은 종류·같은 자리(±1mm)가 슬라이드 과반수에 나오는 도형(마스터 밖에 직접 그려진 공통 양식)."""
    sl, slides = spec["slide"], spec["slides"]
    n = len(slides)
    groups = {}
    for S in slides:
        for s in S["shapes"]:
            if "ph" in s or s["hidden"] or not s["geom"]:
                continue
            groups.setdefault(slide_key(s, sl), []).append((S["no"], s))
    need = max(2, (n + 1) // 2) if n > 1 else 1
    return {k: v for k, v in groups.items() if len({no for no, _ in v}) >= need}


def used_styles(spec):
    from collections import Counter
    fonts, colors, sizes = Counter(), Counter(), Counter()
    for S in spec["slides"]:
        for s in S["shapes"]:
            fr = s["text"]["first_run"]
            if fr.get("latin"): fonts[fr["latin"]] += 1
            if fr.get("color"): colors[fmt_c(fr["color"])] += 1
            if fr.get("sz"): sizes["%gpt" % (fr["sz"] / 100.0)] += 1
            for k in ("fill", "line"):
                v = s[k]
                if v and "#" in v: colors[v[v.index("#"):].split(" ")[0] + " (도형 " + ("채움" if k == "fill" else "선") + ")"] += 1
    return fonts, colors, sizes


def render_slide_design(spec, sl, w):
    slides = spec["slides"]
    n = len(slides)
    common = find_common(spec)
    fonts, colors, sizes = used_styles(spec)
    if fonts or colors:
        w("### 6.0 슬라이드에 실제로 쓰인 글꼴·색·크기 (첫 글자 서식 기준 집계)\n")
        w(table(["구분", "값 (사용 횟수)"], [
            ["글꼴", ", ".join("%s (%d)" % kv for kv in fonts.most_common())],
            ["색", ", ".join("%s (%d)" % kv for kv in colors.most_common(12))],
            ["글자 크기", ", ".join("%s (%d)" % kv for kv in sorted(sizes.items(), key=lambda kv: -float(kv[0][:-2])))]]))
        w("글꼴이 테마 글꼴(§2)과 다르면 회사 전용 글꼴일 수 있습니다. 해당 글꼴이 없는 PC에서는 다른 글꼴로 바뀌어 보이니, 글꼴 이름은 그대로 지정하세요.\n")
    if n > 1 and common:
        w("### 6.1 모든(거의 모든) 슬라이드에 같은 자리로 반복되는 요소 — 실질적인 공통 양식\n")
        w("마스터가 아니라 슬라이드마다 직접 그려진 도형입니다. 새 슬라이드에도 이 요소를 **같은 위치·서식으로 복제**해야 양식과 같아집니다. "
          "텍스트가 슬라이드마다 다르면 '텍스트 예시'에 슬라이드별로 적었습니다.\n")
        rows = []
        for k, v in sorted(common.items(), key=lambda kv: (kv[0][2], kv[0][1])):
            s = v[0][1]
            deco, _ = other_shapes([s], sl)
            if not deco:
                continue
            d = deco[0]
            texts = []
            for no, sh in v:
                t = " ⏎ ".join(x for x in sh["text"]["paras"] if x.strip())
                texts.append((no, t))
            uniq = {t for _, t in texts}
            if len(uniq) == 1:
                tx = d[10]
            else:
                tx = "슬라이드별 상이: " + " / ".join("%d장: %s" % (no, t[:25]) for no, t in texts[:4])
                m = d[10].rfind(" [")
                if m >= 0: tx += d[10][m:]
            rows.append([d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7], d[8], d[9], tx, "%d/%d장" % (len({no for no, _ in v}), n)])
        w(table(DECO_HEAD[:-1] + ["등장"], rows))
    w("### 6.%d 슬라이드별 전체 도형 (위→아래 순)\n" % (2 if n > 1 and common else 1))
    for S in slides:
        deco, pics = other_shapes(S["shapes"], sl)
        deco.sort(key=lambda r: (float(r[5]) if r[5] != "—" else 0, float(r[4]) if r[4] != "—" else 0))
        w("**슬라이드 %d** (레이아웃 `%s`, 배경: %s)\n" % (S["no"], S["layout"], S["bg"] or "기본"))
        if deco: w(table(DECO_HEAD, deco))
        if pics: w(table(PIC_HEAD, pics))


def appendix(spec):
    def g(x):
        return None if not x else {"x": x["x"], "y": x["y"], "cx": x["cx"], "cy": x["cy"]}
    res = {"slide": spec["slide"], "masters": []}
    for m in spec["masters"]:
        def phj(p):
            return {"name": p["name"], "type": p["type"], "idx": p["idx"], "geom": g(p["geom"]),
                    "pt": p["levels"][1]["pt"], "font": fnt(p["levels"][1]), "color": p["levels"][1]["color"]}
        ent = {"name": m["name"], "theme_colors": m["theme"]["colors"],
               "fonts": {k: {"latin": v.get("latin"), "ea": v.get("ea")} for k, v in m["theme"]["fonts"].items()},
               "placeholders": [phj(p) for p in m["phs"]],
               "pictures": [{"name": s["name"], "file": s["picture"]["path"], "geom": g(s["geom"])} for s in m["shapes"] if s["picture"]],
               "layouts": []}
        for L in m["layouts"]:
            ent["layouts"].append({"index": L["index"], "name": L["name"], "type": L["type"],
                                   "placeholders": [phj(p) for p in L["phs"]],
                                   "pictures": [{"name": s["name"], "file": s["picture"]["path"], "geom": g(s["geom"])} for s in L["shapes"] if s["picture"]]})
        res["masters"].append(ent)
    return res


def build_markdown(data, filename):
    return render(extract(data), filename)
