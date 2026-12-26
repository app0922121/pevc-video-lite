"""python3 -m unittest discover tests   检查脚本的回归测试，只用标准库；扩展词表写在临时目录。"""
import json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.environ.get("PEVC_CHECK") or os.path.join(HERE, "..", "scripts", "pevc_check.py")
LONG = "本视频基于公开信息整理，仅供交流参考，不构成法律意见或投资建议；具体交易请咨询执业律师并结合具体情况判断。"
END = "以上基于公开信息，不构成法律意见或投资建议。"
TALK = "回购条款能签，先把责任人改成公司。" + "投资人要的是退路，你要的是别把家里搭进去，两边都能谈。" * 8 + "你翻一下协议，回购义务人后面写的是谁？"

PAGE = """# 回购条款先看义务人写的是谁

讲给谁：企业家｜讲法：解读｜时长：60s
合规：绿，不需要
为什么能讲：公开判决
近况：2026-12-20 最高法发布案例 [F1]
判断：能签，改了再签｜不成立的情况：公司没有可分配利润｜来自：AI 起草，待确认

## 口播
{talk}
{end}

## 条款卡
| 原文 | 人话 | 谁该怕 | 出处 |
|---|---|---|---|
| 实际控制人承担回购义务 | 公司还不上，找你个人要 | 创始人，触发回购时 | F1 |

## 画面
改写卡：创始人承担 → 公司承担
台阶卡：先要 公司｜退到 股权范围｜守住 不碰家产
尾屏：{long}

## 标题与封面
1. 数字：回购条款里的三个字
2. 反常识：公司回购不等于和你无关
3. 处境：协议发来了先翻哪一页
4. 提问：回购义务人写的是谁
5. 结论：先把义务人改成公司

封面 9:16：义务人写的是谁
封面 1:1：义务人写的是谁
封面 16:9：义务人写的是谁
简介：已经签了的，可以在下一轮谈补充协议。{long}

## 出处
| 编号 | 文件与位置 | 链接 | 状态 |
|---|---|---|---|
| F1 | 某公开判决，第3页 | https://example.com | 读过原文 |

## 要你定的
1. 判断是 AI 起草的，请确认
""".format(talk=TALK, end=END, long=LONG)

BLOCK = """我有一位客户签过这一条
我有两个客户都这样
我有个当事人找过来
我办过的案子里有
做了十年律师
稳 赚
稳**赚**
這是穩賺的
百分之百能赢
１００％能赢
教你怎么搭VIE
把房子过户给父母
让亲戚帮你代持
保证你赢
私聊我
关注我
看我主页
后台回复领取
加 微 信
这条一定要签
这是唯一一家能做的
我们所专门做这个
本所承办
签了这条是不是就稳了""".splitlines()

ALLOW = """如果投资人说稳赚，你别信
不要找人代持
你不必然要赔
没有人敢说必然
这条不是说你一定要签
他肯定要问，凭什么
他是唯一的股东
投资人跟着投了一轮
基本所有协议都有这一条
我们所说的回购
在一定情况下可以免责
达到一定规模才触发
创始人有绝对控制权
这次增加我们的持股
创始人百分百持股的公司
拿回投资款的百分之百，也就是两千万
双方签了跟着我投的协议""".splitlines()


class T(unittest.TestCase):
    def setUp(self): self.d = tempfile.mkdtemp(prefix="稿 件 ")
    def tearDown(self): shutil.rmtree(self.d)

    def w(self, s, name="脚本.md", enc="utf-8"):
        p = os.path.join(self.d, name)
        with open(p, "wb") as f: f.write(s if isinstance(s, bytes) else s.encode(enc))
        return p

    def c(self, *a):
        r = subprocess.run([sys.executable, PY, *map(str, a)], capture_output=True, text=True, cwd=self.d,
                           env={**os.environ, "PEVC_HOME": self.d})
        self.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def page(self, old="", new="", **k):
        s = PAGE
        if old:
            self.assertIn(old, s); s = s.replace(old, new, 1)
        return self.c("page", self.w(s, **k))

    def scan(self, line): return self.c("scan", self.w("回购条款怎么看。\n" + line + "\n" + LONG))

    def test_good_page(self):
        c, o = self.page(); self.assertEqual(c, 0, o)

    # 来源：显示通过、其实没查
    def test_unread_source_in_talk(self):
        for st in ("没读到", "没读过原文", "还没读过原文，只看了律所文章"):
            s = PAGE.replace("| 读过原文 |", "| %s |" % st).replace("能谈。你翻", "能谈[F1]。你翻")
            self.assertEqual(self.c("page", self.w(s))[0], 1, st)
    def test_odd_source_mark(self):
        for m in ("[F1、F9]", "【F1】", "（F1）"): self.assertEqual(self.page("能谈。你翻", "能谈%s。你翻" % m)[0], 1, m)
    def test_unread_source_in_card(self): self.assertEqual(self.page("| 读过原文 |", "| 没读到 |")[0], 1)

    # 词表：两张清单要一起跑
    def test_block(self):
        self.assertEqual([x for x in BLOCK if self.scan(x)[0] != 1], [])
    def test_allow(self):
        self.assertEqual([x for x in ALLOW if self.scan(x)[0] != 0], [])
    def test_negated_is_still_shown(self): self.assertIn("稳赚", self.scan("如果投资人说稳赚，你别信")[1])
    def test_quote_cells_not_judged(self):
        self.assertEqual(self.page("| 实际控制人承担", "| 若公司必然无法上市，实际控制人承担")[0], 0)
        self.assertEqual(self.page("某公开判决，第3页", "《对赌回购必看：一定要减资吗》")[0], 0)
        self.assertEqual(self.page("公司还不上，找你个人要", "公司必然还不上")[0], 1)
    def test_notes_to_lawyer_not_judged(self): self.assertEqual(self.page("请确认", "原话是「一定能赢」，已改")[0], 0)

    # 如实的写法要能过
    def test_offline(self):
        c, o = self.page("2026-12-20 最高法发布案例 [F1]", "没联网，未查，2026-12-27"); self.assertEqual(c, 0); self.assertIn("没联网", o)
    def test_no_public_clause(self):
        c, o = self.page("| 实际控制人承担回购义务 | 公司还不上，找你个人要 | 创始人，触发回购时 | F1 |", "| 没找到公开原文（查过巨潮、最高法） | 公司还不上，找你个人要 | 创始人 | 无 |")
        self.assertEqual(c, 0, o); self.assertIn("没找到公开原文", o)
    def test_asks(self):
        ask = lambda n, sep=". ": "\n".join("%d%s事项" % (i + 1, sep) for i in range(n))
        for n, sep, want in ((4, ". ", 0), (5, "、", 0), (6, ". ", 1), (0, ". ", 1)):
            self.assertEqual(self.page("1. 判断是 AI 起草的，请确认", ask(n, sep))[0], want, (n, sep))

    # 计算
    def test_waterfall(self):
        o = self.c("waterfall", "--invest", 1000, "--ownership", 0.2, "--kind", "participating", "--exits", 5000)[1]; self.assertIn('"投资人拿": 1800', o)
    def test_dilution(self):
        a = ("dilution", "--pre-money", 8000, "--invest", 2000, "--esop-post", 0.1)
        self.assertIn('"值": 70.0', self.c(*a)[1]); self.assertIn('"值": 72.0', self.c(*a, "--pool", "post")[1])
    def test_vesting(self): self.assertIn('"值": 15.0', self.c("vesting", "--ownership", 0.6, "--leave", 1)[1])
    def test_bad_numbers(self):
        wf = ("waterfall", "--invest", 1000, "--exits", 5000)
        for a in ((*wf, "--ownership", 20, "--kind", "participating"), (*wf, "--ownership", "nan", "--kind", "participating"),
                  (*wf, "--ownership", 0.2, "--kind", "capped"), (*wf, "--ownership", 0.2, "--kind", "capped", "--multiple", 2, "--cap", 1),
                  (*wf[:-1], -5, "--ownership", 0.2, "--kind", "participating"),
                  ("vesting", "--ownership", 60, "--leave", 1), ("vesting", "--ownership", 0.6, "--leave", 1, "--years", 0),
                  ("dilution", "--pre-money", -8000, "--invest", 2000), ("dilution", "--pre-money", 0, "--invest", 0),
                  ("dilution", "--pre-money", 8000, "--invest", 2000, "--esop-post", 10)):
            self.assertEqual(self.c(*a)[0], 2, a)

    # 扩展词表
    def test_add_word(self):
        self.assertEqual(self.c("add-word", "promise", "绝招")[0], 0); self.assertEqual(self.scan("这是绝招")[0], 1)
        self.c("add-word", "promise", "绝招")
        with open(os.path.join(self.d, "wordlists.extra.json"), encoding="utf-8") as f: self.assertEqual(len(json.load(f)["items"]), 1)
    def test_add_word_rejects(self):
        for p in ("", "a*", "("): self.assertEqual(self.c("add-word", "promise", p)[0], 2, p)
    def test_broken_extra(self):
        for s in ("{", "[]", '{"items":[{"category":"promis","pattern":"x"}]}', '{"items":[{"category":"promise"}]}', '{"items":[{"category":"promise","pattern":"("}]}'):
            self.w(s, "wordlists.extra.json"); self.assertEqual(self.scan("好的")[0], 2, s)
        self.assertEqual(self.c("add-word", "promise", "绝招")[0], 2)

    # 文件
    def test_encodings(self):
        self.assertEqual(self.c("page", self.w("\ufeff" + PAGE))[0], 0); self.assertEqual(self.c("page", self.w(PAGE.replace("\n", "\r\n")))[0], 0)
        self.assertEqual(self.c("page", self.w(PAGE, enc="gb18030"))[0], 0)
    def test_unreadable(self):
        for f in (self.w(b"PK\x03\x04\x00\x00\xff"), self.w("", "空.md"), self.d, os.path.join(self.d, "没有.md")):
            self.assertEqual(self.c("scan", f)[0], 2, f); self.assertEqual(self.c("page", f)[0], 2, f)

    # 报告读得懂
    def test_one_verdict(self):
        c, o = self.page("1. 数字：回购条款里的三个字", "1. 数字：加我微信领模板"); self.assertEqual(c, 1); self.assertNotIn("机检通过", o)
    def test_scan_talk_only(self):
        self.assertEqual(self.c("scan", self.w("回购条款怎么看。\n" + END))[0], 0)
        self.assertEqual(self.c("scan", self.w("大家好，今天来聊聊回购。\n" + LONG))[0], 1)
    def test_small_format_variants(self):
        s = PAGE.replace("企业家｜讲法：解读｜时长：60s", "企业家 | 讲法：解读 | 时长：60秒").replace("封面 1:1：", "封面1:1：").replace("| F1 | 某公开", "| [F1] | 某公开").replace("| 读过原文 |", "| 读过原文")
        c, o = self.c("page", self.w(s)); self.assertEqual(c, 0, o)

    # 台账
    def test_ledger(self):
        f = self.w("date,pitch\n2026-12-01,回购写了连带就找你", "台账.csv")
        self.assertEqual(self.c("ledger", "add", f, "--pitch", "期权池谁出", "--date", "2026-12-02")[0], 0)
        self.assertEqual(self.c("ledger", "check", f, "--pitch", "回购写了连带就找你", "--date", "2026-12-20")[0], 1)
        self.assertEqual(self.c("ledger", "check", f, "--pitch", "期权池谁出", "--date", "2026-12-20")[0], 1)
        self.assertEqual(self.c("ledger", "check", f, "--pitch", "x", "--date", "2026/12/1")[0], 2)
        self.assertEqual(self.c("ledger", "check", self.w("日期,选题\n2026-12-01,甲", "b.csv"), "--pitch", "甲")[0], 2)


if __name__ == "__main__":
    unittest.main()
