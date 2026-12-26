#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pevc_check.py · 一页纸脚本的确定性检查与计算（只用标准库）

子命令
  page <脚本.md>                       查一页纸齐不齐、字数、来源编号，并带跑 scan
  scan <文件> [--scope spoken|all]      只跑词表扫描（审已有脚本时用；不要求一页纸格式）
  waterfall ...                        算清算优先权退出瀑布（示意数字一律用它算，不手算）
  dilution ...                         算一轮融资后的股权稀释（--pool pre|post）
  vesting ...                          算股份分期兑现，中途离开能带走多少
  ledger check|add <台账.csv> ...       选题去重（8 周内相似度 ≥0.8 视为重复）
  add-word <类别id> <正则> [--note]     把一次人工纠正沉淀成词表项（写用户目录的扩展表）

退出码：0 通过；1 有未过项（red）；2 用法或文件错误。
机检只管能判对错的部分；事实真伪、判级对不对、白话是否失真要靠人和盲评。
"""
import argparse
import csv
import datetime as dt
import difflib
import json
import math
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
USER_HOME = Path(os.environ.get("PEVC_HOME", str(Path.home() / ".pevc-video")))
EXTRA_WORDS = USER_HOME / "wordlists.extra.json"

YEAR = re.compile(r"(?:19|20)\d{2}\s*年(?:\s*\d{1,2}\s*月)?(?:\s*\d{1,2}\s*日)?")
MARKER = re.compile(r"\[(?:F\d+|E|示意|引文)\]")
FACT_ID = re.compile(r"\[(F\d+)\]")
HEADING = re.compile(r"^##\s+(.*)$")
NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|成|元|个点|个月|年|轮)"
                 r"|[一二两三四五六七八九十百千半]+(?:倍|万|亿|成|个点)|百分之")
LAW = re.compile(r"第[〇零一二三四五六七八九十百千\d]+条|《[^》]{2,40}》|[（(]\d{4}[）)][^，。\s]{2,20}号")

FORMATS = {
    "60s": (200, 240),
    "90s": (280, 360),
    "3min": (650, 750),
}
FORMAT_ALIAS = {"60秒": "60s", "90秒": "90s", "3分钟": "3min", "180秒": "3min"}
AUDIENCE = {"企业家", "机构", "双读"}
STYLES = {"故事", "解读", "建议", "双读"}
COVER_RATIOS = ["9:16", "1:1", "16:9"]

# ---------- 基础 ----------
class Bad(Exception):
    """没查成或算不了：一句话说清原因，退出码 2，不和「有红线」混在一起"""


def read_text(path):
    p = Path(path)
    if not p.is_file():
        raise Bad(f"找不到文件：{p}")
    data = p.read_bytes()
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            if not text.strip():
                raise Bad(f"文件是空的：{p}")
            return text.replace("\r\n", "\n").replace("\r", "\n")
    raise Bad(f"{p.name} 不是文本文件，Word 请先另存为 .md 或 .txt")


def no_comments(text):
    return re.sub(r"<!--(?:(?!<!--).)*?-->", "", text, flags=re.S)


def check_pattern(pat):
    try:
        rx = re.compile(pat)
    except re.error as e:
        raise Bad(f"正则写错了「{pat}」：{e}")
    if rx.search(""):
        raise Bad(f"正则「{pat}」什么都能匹配，会让每一行都判红")


def read_extra():
    if not EXTRA_WORDS.exists():
        return {"items": []}
    where = f"扩展词表 {EXTRA_WORDS}"
    try:
        data = json.loads(read_text(EXTRA_WORDS))
    except ValueError as e:
        raise Bad(f"{where} 不是合法 JSON（{e}），先修好再查，不然以前加的词都不生效")
    if not isinstance(data, dict) or not isinstance(data.get("items", []), list):
        raise Bad(f"{where} 格式不对，应为 {{\"items\": [...]}}")
    data.setdefault("items", [])
    return data


def load_words():
    data = json.loads((ASSETS / "wordlists.json").read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in data["categories"]}
    for i, item in enumerate(read_extra()["items"], 1):
        where = f"扩展词表 {EXTRA_WORDS} 第 {i} 项"
        if not isinstance(item, dict) or not isinstance(item.get("pattern"), str):
            raise Bad(f"{where} 缺 pattern")
        if item.get("category") not in by_id:
            raise Bad(f"{where} 的类别「{item.get('category')}」不存在，可选：{list(by_id)}")
        try:
            check_pattern(item["pattern"])
        except Bad as e:
            raise Bad(f"{where}：{e}")
        if item["pattern"] not in by_id[item["category"]]["patterns"]:
            by_id[item["category"]]["patterns"].append(item["pattern"])
    return data


# 只收词表里用得到的字；别的繁体字不影响命中
TRAD = str.maketrans("穩賺漲絕對錢轉監審備稅設冊匯勝訴幾數單際執業級證師務們戶個過這項目資產閉車買賣薦獨說聽內關係體團隊權專發領",
                     "稳赚涨绝对钱转监审备税设册汇胜诉几数单际执业级证师务们户个过这项目资产闭车买卖荐独说听内关系体团队权专发领")


def plain(line):
    """扫描用的写法：去来源标记和加粗，全角字母数字转半角，去掉汉字之间的空格，常见繁体转简体"""
    t = MARKER.sub("", line).replace("**", "").replace("__", "")
    t = "".join(chr(ord(c) - 0xFEE0) if "０" <= c <= "９" or "Ａ" <= c <= "Ｚ" or "ａ" <= c <= "ｚ" or c == "％" else c for c in t)
    t = re.sub(r"(?<=[\u4e00-\u9fff])[ \t\u3000]+(?=[\u4e00-\u9fff])", "", t)
    return t.translate(TRAD)


# 劝阻、否定、转述对方的话：不判红，降为提示，由人看
NEG_BEFORE = re.compile(r"(?:别|不要|不能|不可以?|没有?人|没有|(?<!是)不是|不等于|不代表|未必|谁敢)(?:说|信|去|想|再|敢|能|你|就|是|找|搞|拿|听)*[「“\"]?$")
NEG_AFTER = re.compile(r"^[^。！？]{0,3}[」”\"]?[，,]?(?:你|千万|都|这话)*(?:别信|不要信|不可信|是假的)")


def units(text):
    """口播净字数：汉字每字 1，英文每词 1，数字每位 1；标记与标点不计。"""
    t = MARKER.sub("", text)
    n = len(re.findall(r"[\u4e00-\u9fff]", t))
    n += len(re.findall(r"[A-Za-z]+", t))
    n += len(re.findall(r"\d", t))
    return n


def strip_md(cell):
    return cell.strip().strip("“”\"'「」").strip()


def read_tables(text):
    """返回 [(表头列表, [行列表...]), ...]；忽略 HTML 注释。"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    tables, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.count("|") > 1:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c) and cur:
                continue
            if cur is None:
                cur = (cells, [])
                tables.append(cur)
            else:
                cur[1].append(cells)
        else:
            cur = None
    return tables


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, gate, code, msg, where=""):
        self.items.append({"level": level, "gate": gate, "code": code, "where": where, "msg": msg})

    def red(self, *a, **k):
        self.add("red", *a, **k)

    def yellow(self, *a, **k):
        self.add("yellow", *a, **k)

    @property
    def failed(self):
        return any(i["level"] == "red" for i in self.items)

    def dump(self, title):
        reds = [i for i in self.items if i["level"] == "red"]
        yels = [i for i in self.items if i["level"] == "yellow"]
        print(f"== {title} ==")
        for name, group in (("未过", reds), ("提示", yels)):
            if group:
                print(f"\n{name}（{len(group)}）")
                for i in group:
                    w = f"｜{i['where']}" if i["where"] else ""
                    print(f"  [{i['gate']}·{i['code']}]{w}｜{i['msg']}")
        print(f"\n结论：{'未过闸（先改再跑）' if reds else '机检通过'}｜未过 {len(reds)}｜提示 {len(yels)}")


def scan_text(words, text, where, rep, scopes=("spoken", "all")):
    """每行每个类别只报一条，列出该行命中的全部词（重叠的只留最先命中的）。"""
    for cat in words["categories"]:
        if cat["scope"] not in scopes:
            continue
        exempt = cat.get("exempt_marker")
        for line in text.splitlines():
            if exempt and exempt in line:
                continue
            clean, spans = plain(line), []
            for pat in cat["patterns"]:
                for m in re.finditer(pat, clean):
                    if m.group(0) and not any(m.start() < e and s_ < m.end() for s_, e, *_ in spans):
                        soft = cat.get("negatable") and (NEG_BEFORE.search(clean[:m.start()]) or NEG_AFTER.search(clean[m.end():]))
                        spans.append((m.start(), m.end(), m.group(0), bool(soft)))
            for soft in (False, True):
                hit = "、".join(f"「{g}」" for _, _, g, k in sorted(spans) if k == soft)
                if hit:
                    rep.add("yellow" if soft else cat["level"], "G4", cat["id"],
                            f"{cat['name']}（{cat['rule']}）命中{hit}：{line.strip()[:60]} → "
                            + ("像是在劝阻或否定，确认不是在推荐就可以留" if soft else cat["fix"]), where)


# ---------- scan ----------
def spoken_part(line, sec):
    """一页纸里，哪部分是观众会听到看到的；引的原文、出处、给主理人的话不按口播判"""
    s = line.strip()
    if sec in ("出处", "要你定的"):
        return ""
    if sec == "条款卡" and s.startswith("|"):
        return "|".join(s.strip("|").split("|")[1:3])
    if sec == "画面" and re.match(r"[-\d.\s]*改写卡", s):
        return s.split("→", 1)[-1] if "→" in s else s
    if sec is None and not s.startswith("#"):
        return ""  # 抬头那几行是给主理人看的
    return line


def scan_into(rep, text, words, scope):
    paged = re.search(r"^## 口播", text, flags=re.M) is not None
    sec = None
    for n, line in enumerate(text.splitlines(), 1):
        if paged and line.startswith("## "):
            sec = re.split(r"[（(\s]", line[3:].strip())[0]
            continue
        if not line.strip():
            continue
        where = f"第{n}行"
        scan_text(words, line, where, rep, scopes=("all",))
        heard = spoken_part(line, sec) if paged else line
        if scope == "spoken" and heard.strip():
            scan_text(words, heard, where, rep, scopes=("spoken",))
        if paged and sec != "口播":
            continue  # 一页纸只查口播段的来源标记
        clean = MARKER.sub("", line)
        if LAW.search(clean) and not FACT_ID.search(line):
            rep.yellow("G3", "law_no_source", f"提到法规／条号／案号，没有来源编号，须回原文核对条号与版本：{clean.strip()[:50]}", where)
        elif NUM.search(YEAR.sub("", clean)) and not FACT_ID.search(line) and "[示意]" not in line and "[E]" not in line and not HEADING.match(line):
            rep.yellow("G3", "number_no_source", f"有数字，没有来源也没标示意：{clean.strip()[:50]}", where)
    if not any(v in text for v in words["disclaimer_variants"]):
        if not paged and words["fixed_spoken"] in text:
            rep.yellow("G4", "disclaimer", "口播里有短句声明；尾屏和简介还要放长的那句")
        else:
            rep.red("G4", "disclaimer", f"免责声明缺失或不逐字一致。固定文本：{words['disclaimer']}")
    if not paged:
        first = next((l for l in text.splitlines() if l.strip() and not l.startswith("#")), "")
        scan_text(words, first, "第一句", rep, scopes=("hook",))


NOTE = "\n注意：词表扫描只抓得到字面命中。虚构场景、把惯例说成法律、个案推成通则、条号版本错、未公开信息，要逐句人工判。"


def scan(path, scope):
    words, rep = load_words(), Report()
    scan_into(rep, no_comments(read_text(path)), words, scope)
    rep.dump(f"pevc scan｜{Path(path).name}")
    print(NOTE)
    return 1 if rep.failed else 0


# ---------- page ----------
def section(text, name):
    m = re.search(rf"^## {name}[^\n]*\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M)
    return m.group(1).strip() if m else ""


def page(path):
    words, rep = load_words(), Report()
    text = no_comments(read_text(path))
    red = lambda code, msg: rep.red("页", code, msg)
    if "{{" in text:
        red("placeholder", "还有没填的 {{占位}}")
    # 抬头
    h1 = re.search(r"^# (.+)$", text, flags=re.M)
    if not h1 or units(h1.group(1)) > 25:
        red("pitch", "第一行要是 25 字以内的主推句")
    def field(k):
        m = re.search(rf"(?:^|[｜|])[ \t]*{k}[:：][ \t]*([^｜|\n]+)", text, flags=re.M)
        return m.group(1).strip() if m else ""
    if field("讲给谁") not in AUDIENCE:
        red("audience", f"「讲给谁」只能填 {sorted(AUDIENCE)} 之一，读到的是「{field('讲给谁')}」")
    if field("讲法") not in STYLES:
        red("style", f"「讲法」只能填 {sorted(STYLES)} 之一，读到的是「{field('讲法')}」")
    comp = field("合规")
    if not re.match(r"[绿黄]", comp):
        red("level", "「合规」要以绿或黄开头；红的不出稿")
    elif comp.startswith("黄") and "复核" not in comp:
        red("reviewer", "黄的要写请谁复核哪一句")
    if not field("为什么能讲"):
        red("source_of_idea", "「为什么能讲」没填")
    # 近况与判断
    news = field("近况")
    if not re.search(r"20\d\d-\d\d-\d\d", news):
        red("news", "「近况」要写日期（2026-12-27 这种）：查到的写发布日期，没查到、没联网的写当天")
    elif re.search(r"[没未]联网", news):
        rep.yellow("页", "offline", "这条没联网查近况：条号、数字、案例都不能算核过，发布前补查")
    elif "没查到" not in news and not FACT_ID.search(news):
        red("news_source", "「近况」要挂出处编号，如 [F2]；没有就写「没查到」和查过哪里；没法联网就写「没联网，未查」")
    stance = field("判断")
    if not stance:
        red("stance", "「判断」没填，要一句明确立场")
    elif re.search(r"各有利弊|具体情况具体分析|见仁见智|视情况而定", stance):
        red("stance_vague", "「判断」没有立场")
    if not field("不成立的情况"):
        red("stance_limit", "「判断」要写什么情况下不成立")
    if not re.match(r"主理人|AI ?起草，待确认", field("来自")):
        red("stance_owner", "「来自」只能填：主理人，或 AI 起草，待确认")
    # 口播
    body = section(text, "口播")
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    if not lines or lines[-1] != words["fixed_spoken"]:
        red("fixed_spoken", f"口播最后一行要逐字是：{words['fixed_spoken']}")
    talk = [l for l in lines if l != words["fixed_spoken"]]
    n, fmt = sum(units(l) for l in talk), field("时长").replace(" ", "")
    fmt = FORMAT_ALIAS.get(fmt, fmt)
    if fmt not in FORMATS:
        red("format", f"「时长」只能填 {list(FORMATS)} 之一，读到的是「{fmt}」")
    else:
        lo, hi = FORMATS[fmt]
        if n > hi * 1.1 or n < lo * 0.9:
            red("word_count", f"口播 {n} 字，{fmt} 要 {lo}–{hi}")
        elif not lo <= n <= hi:
            rep.yellow("页", "word_count", f"口播 {n} 字，略出 {fmt} 的 {lo}–{hi}，念着顺就不用改")
    if talk and not re.search(r"[？?]", MARKER.sub("", talk[-1])):
        red("ending_question", "片尾那句之前，要问一个他翻协议就能答的问题")
    if talk:
        scan_text(words, talk[0], "第一句", rep, scopes=("hook",))
    # 出处
    rows = [r for h, rs in read_tables(section(text, "出处")) for r in rs]
    known = {r[0].strip("[]【】* "): r for r in rows}
    read_ok = {k for k, r in known.items() if len(r) > 3 and r[3].strip("* ").startswith("读过原文")}
    if re.search(r"F\d+", FACT_ID.sub("", body + news)):
        red("source_mark", "来源编号要一个一个写成 [F1][F2]，别的写法查不到")
    for fid in sorted(set(FACT_ID.findall(text)) - set(known)):
        red("source_unknown", f"正文用了 {fid}，出处表里没有")
    for fid, r in known.items():
        if len(r) < 4 or not all(r[:4]):
            red("source_fields", f"{fid} 出处没填全")
        elif fid not in read_ok and re.search(rf"\[{fid}\]", body):
            red("unread_in_spoken", f"{fid} 的状态是「{r[3]}」，不是「读过原文」，不能进口播")
    # 条款卡
    cards = read_tables(section(text, "条款卡"))
    if not cards or cards[0][0][:3] != ["原文", "人话", "谁该怕"] or not cards[0][1]:
        red("card", "条款卡至少一张，三栏：原文｜人话｜谁该怕，再加出处")
    else:
        for r in cards[0][1]:
            ids = set(re.findall(r"F\d+", r[3])) if len(r) > 3 else set()
            if r[0].startswith("没找到公开原文"):
                rep.yellow("页", "card_no_text", f"条款卡{r[0][:40]}：这一栏不能上屏，也不能用自己拟的句子冒充原文")
            elif len(r) < 4 or not all(r[:4]):
                red("card_fields", f"条款卡没填全：{r[0][:20]}")
            elif not ids or ids - set(known):
                red("card_source", f"条款卡的出处要写出处表里有的编号：{r[0][:20]}")
            elif ids - read_ok:
                red("card_unread", f"条款卡要上屏，{'、'.join(sorted(ids - read_ok))} 没读到原文，不能当原文引：{r[0][:20]}")
    # 标题封面
    tc = section(text, "标题与封面")
    for k in ("数字", "反常识", "处境", "提问", "结论"):
        m = re.search(rf"^\d\.\s*{k}[:：]\s*(.+)$", tc, flags=re.M)
        if not m:
            red("title_missing", f"缺「{k}」式标题")
        elif units(m.group(1)) > 26:
            red("title_len", f"「{k}」标题 {units(m.group(1))} 字，上限 26")
    for r in COVER_RATIOS:
        if not re.search(rf"^封面\s*{r.replace(':', '[:：]')}\s*[:：]\s*\S", tc, flags=re.M):
            red("cover", f"缺 {r} 封面")
    intro = re.search(r"^简介[:：](.*)$", tc, flags=re.M)
    if not intro or not any(v in intro.group(1) for v in words["disclaimer_variants"]):
        red("intro_disclaimer", "简介缺逐字免责声明")
    if not any(v in section(text, "画面") for v in words["disclaimer_variants"]):
        red("endcard", "画面里缺尾屏逐字免责声明")
    for k in ("改写卡", "台阶卡"):
        if not re.search(rf"^[-\d.\s]*{k}[:：]\s*\S", section(text, "画面"), flags=re.M):
            red("cards", f"画面里缺「{k}」")
    asks = [l for l in section(text, "要你定的").splitlines() if re.match(r"\s*(\d+[.、．]|[-*]\s)", l)]
    if not 1 <= len(asks) <= 5:
        red("asks", f"「要你定的」要 1–5 条，每条前面写「1.」，现在 {len(asks)} 条")
    elif len(asks) > 3:
        rep.yellow("页", "asks", f"「要你定的」有 {len(asks)} 条，能合并就合并，最要紧的放前面")
    scan_into(rep, text, words, "spoken")
    rep.dump(f"pevc page｜{Path(path).name}｜口播 {n} 字")
    print(NOTE)
    return 1 if rep.failed else 0


# ---------- 计算 ----------
def need(ok, msg):
    if not ok:
        raise Bad(msg)


def numbers(**k):
    for name, v in k.items():
        need(v is None or math.isfinite(v), f"{name} 要是一个数")


def share(name, v):
    need(0 <= v <= 1, f"{name} 要写成 0 到 1 之间的小数，20% 写 0.2，现在是 {v:g}")


def r2(x):
    return round(x + 1e-9, 2)


def waterfall_calc(invest, ownership, multiple, kind, exits, cap=None):
    """单一优先股对普通股的退出分配。金额单位自定（建议万元）；ownership 为投资人转换后持股比例（0–1）。
    kind: non_participating｜participating｜capped（cap 为封顶倍数，含优先额）。"""
    numbers(投资额=invest, 倍数=multiple, 封顶=cap, **{f"退出金额{i}": e for i, e in enumerate(exits, 1)})
    share("--ownership", ownership)
    need(invest > 0 and multiple > 0, "投资额和倍数要大于 0")
    need(all(e >= 0 for e in exits), "退出金额不能是负数")
    if kind == "capped":
        need(cap is not None, "封顶型要加 --cap，写封顶倍数")
        need(cap >= multiple, f"封顶倍数 {cap:g} 比优先倍数 {multiple:g} 还低，请核对条款")
    rows = []
    pref = invest * multiple
    for e in exits:
        if kind == "non_participating":
            take = max(min(e, pref), ownership * e)
            path = "拿优先额" if min(e, pref) >= ownership * e else "放弃优先额，按比例分"
        elif kind == "participating":
            first = min(e, pref)
            take = first + ownership * max(0, e - first)
            path = "先拿优先额，再按比例分剩余"
        elif kind == "capped":
            first = min(e, pref)
            part = min(first + ownership * max(0, e - first), cap * invest)
            take = max(part, ownership * e)
            path = "参与分配至封顶" if part >= ownership * e else "放弃优先额，按比例分"
        else:
            raise ValueError("kind 只能是 non_participating／participating／capped")
        rows.append({"退出金额": r2(e), "投资人拿": r2(take), "其他股东拿": r2(e - take),
                     "投资人占比": r2(take / e * 100) if e else 0.0, "路径": path})
    return {"rows": rows}


def dilution_calc(pre_money, invest, esop_post=0.0, pool="pre"):
    """一轮融资后的持股：投后估值＝投前＋投资额；esop_post 为新设期权池占全部股份的比例。
    pool=pre：池子放投前，全由老股东出；pool=post：钱进来后再设，老股东和投资人一起摊。"""
    numbers(投前估值=pre_money, 投资额=invest, 期权池=esop_post)
    need(pre_money > 0 and invest > 0, "投前估值和投资额都要大于 0")
    share("--esop-post", esop_post)
    post = pre_money + invest
    inv = invest / post
    if pool == "post":
        inv, old = inv * (1 - esop_post), (1 - inv) * (1 - esop_post)
    else:
        old = 1 - inv - esop_post
    if old < 0:
        raise Bad("期权池＋投资人比例超过 100%")
    return {"rows": [{"项目": "投后估值", "值": r2(post)},
                     {"项目": "本轮投资人持股%", "值": r2(inv * 100)},
                     {"项目": "新设期权池%", "值": r2(esop_post * 100)},
                     {"项目": "原股东合计持股%", "值": r2(old * 100)},
                     {"项目": "原股东被稀释幅度%", "值": r2((1 - old) * 100)}]}


def vesting_calc(ownership, years, leave, credit=0.0, cliff=0.0):
    """匀速兑现：years 总年限，leave 交割后第几年离开，credit 交割前已干、约定算进去的年数，cliff 干满几年才有第一批。"""
    numbers(持股=ownership, 年限=years, 离开=leave, 抵算=credit, cliff=cliff)
    share("--ownership", ownership)
    need(years > 0 and min(leave, credit, cliff) >= 0, "总年限要大于 0，其余年数不能是负数")
    served = leave + credit
    got = 0.0 if served < cliff else min(served / years, 1.0)
    return {"rows": [{"项目": "已兑现、能带走%", "值": r2(ownership * got * 100)},
                     {"项目": "未兑现、要交出%", "值": r2(ownership * (1 - got) * 100)}]}


def emit(kind, inputs, result, out, unit):
    data = {"kind": kind, "label": "示意，基于假设，非预测", "unit": unit, "inputs": inputs, "rows": result["rows"],
            "generated_by": "pevc_check.py", "generated_at": dt.date.today().isoformat()}
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        with open(Path(out).with_suffix(".csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(result["rows"][0].keys()))
            w.writeheader()
            w.writerows(result["rows"])
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


# ---------- 去重台账 ----------
def ledger(action, path, pitch, date, weeks=8, threshold=0.8):
    p = Path(path)
    rows = []
    if p.exists():
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        need(not rows or {"date", "pitch"} <= set(rows[0]), f"台账 {p} 的表头要是 date,pitch")
    try:
        today = dt.date.fromisoformat(date) if date else dt.date.today()
    except ValueError:
        raise Bad("--date 要写成 2026-12-27 这种")
    if action == "check":
        hits, bad = [], 0
        for r in rows:
            try:
                d = dt.date.fromisoformat(r["date"])
            except (TypeError, ValueError):
                bad += 1
                continue
            if (today - d).days <= weeks * 7:
                ratio = difflib.SequenceMatcher(None, pitch, r["pitch"]).ratio()
                if ratio >= threshold:
                    hits.append((r["date"], r["pitch"], round(ratio, 2)))
        if bad:
            print(f"有 {bad} 行日期读不懂，没有比到（要写成 2026-12-27 这种）")
        if hits:
            print(f"重复：近 {weeks} 周内有相似选题（≥{threshold}），折叠为补位，换切口：")
            for h in hits:
                print(f"  {h[0]}｜{h[1]}｜相似度 {h[2]}")
            return 1
        print(f"未发现近 {weeks} 周内的同题同切口。注意：这只比字面相似，同一条款换了说法要人判。")
        return 0
    new = not p.exists() or not p.stat().st_size
    p.parent.mkdir(parents=True, exist_ok=True)
    if not new and not p.read_bytes().endswith(b"\n"):
        with open(p, "ab") as f:
            f.write(b"\n")
    with open(p, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "pitch"])
        w.writerow([today.isoformat(), pitch])
    print(f"已记入台账：{today.isoformat()}｜{pitch}")
    return 0


def add_word(category, pattern, note):
    words = json.loads((ASSETS / "wordlists.json").read_text(encoding="utf-8"))
    ids = [c["id"] for c in words["categories"]]
    if category not in ids:
        print(f"没有这个类别。可选：{ids}", file=sys.stderr)
        return 2
    check_pattern(pattern)
    load_words()  # 旧的扩展表坏了先报出来，不在坏表上接着写
    data = read_extra()
    if any(i["category"] == category and i["pattern"] == pattern for i in data["items"]):
        print(f"已经有了：{category} ← {pattern}")
        return 0
    USER_HOME.mkdir(parents=True, exist_ok=True)
    data["items"].append({"category": category, "pattern": pattern, "note": note,
                          "added": dt.date.today().isoformat()})
    EXTRA_WORDS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {EXTRA_WORDS}：{category} ← {pattern}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("page"); a.add_argument("file")
    a = sub.add_parser("scan"); a.add_argument("file"); a.add_argument("--scope", default="spoken", choices=["spoken", "all"])
    a = sub.add_parser("waterfall")
    a.add_argument("--invest", type=float, required=True, help="投资额")
    a.add_argument("--ownership", type=float, required=True, help="投资人持股比例，如 0.2")
    a.add_argument("--multiple", type=float, default=1.0, help="优先倍数，默认 1")
    a.add_argument("--kind", required=True, choices=["non_participating", "participating", "capped"])
    a.add_argument("--cap", type=float, help="capped 时的封顶倍数")
    a.add_argument("--exits", type=float, nargs="+", required=True, help="若干个退出金额")
    a.add_argument("--unit", default="万元"); a.add_argument("--out")
    a = sub.add_parser("dilution")
    a.add_argument("--pre-money", type=float, required=True); a.add_argument("--invest", type=float, required=True)
    a.add_argument("--esop-post", type=float, default=0.0, help="投后口径新设期权池比例，如 0.1")
    a.add_argument("--unit", default="万元"); a.add_argument("--out")
    a.add_argument("--pool", choices=["pre", "post"], default="pre", help="期权池放投前还是投后")
    a = sub.add_parser("vesting")
    a.add_argument("--ownership", type=float, required=True, help="持股比例，如 0.6")
    a.add_argument("--years", type=float, default=4); a.add_argument("--leave", type=float, required=True, help="交割后第几年离开")
    a.add_argument("--credit", type=float, default=0.0, help="交割前已干、约定算进去的年数"); a.add_argument("--cliff", type=float, default=0.0)
    a.add_argument("--unit", default="%"); a.add_argument("--out")
    a = sub.add_parser("ledger"); a.add_argument("action", choices=["check", "add"]); a.add_argument("file")
    a.add_argument("--pitch", required=True); a.add_argument("--date")
    a = sub.add_parser("add-word"); a.add_argument("category"); a.add_argument("pattern"); a.add_argument("--note", default="")
    args = ap.parse_args()

    if args.cmd == "page":
        return page(args.file)
    if args.cmd == "scan":
        return scan(args.file, args.scope)
    if args.cmd == "waterfall":
        inputs = {"invest": args.invest, "ownership": args.ownership, "multiple": args.multiple,
                  "kind": args.kind, "exits": args.exits, "cap": args.cap}
        return emit("waterfall", inputs, waterfall_calc(**inputs), args.out, args.unit)
    if args.cmd == "dilution":
        inputs = {"pre_money": args.pre_money, "invest": args.invest, "esop_post": args.esop_post, "pool": args.pool}
        return emit("dilution", inputs, dilution_calc(**inputs), args.out, args.unit)
    if args.cmd == "vesting":
        inputs = {k: getattr(args, k) for k in ("ownership", "years", "leave", "credit", "cliff")}
        return emit("vesting", inputs, vesting_calc(**inputs), args.out, args.unit)
    if args.cmd == "ledger":
        return ledger(args.action, args.file, args.pitch, args.date)
    if args.cmd == "add-word":
        return add_word(args.category, args.pattern, args.note)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Bad, OSError) as e:
        print(f"没查成：{e}", file=sys.stderr)
        sys.exit(2)
