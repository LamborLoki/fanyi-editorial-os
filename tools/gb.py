#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""古騰堡翻譯專案（claude.ai 聊天版）的共用工具。只用標準函式庫。

用法：python gb.py <指令> [參數]   （工作資料夾預設是 ./book，可用 --book 改）

  path   <編號>                  印出這本書在本機古騰堡書庫（預設 ./gutenberg_library，可用 GUTENBERG_DIR 覆寫）的路徑
  prep   <txt檔> <編號>          留底本、量規模、建各表、列章節標題候選、列大寫詞
  split  [切章檔]                照 book/切章.txt 切成 原文/NN.txt，超過 5000 詞再切份
  check  [--full] [檔號…]        中途整理的兩項檢查；加 --full 是通讀的全部檢查
  sample [段數]                  盲測抽樣，存成 book/盲測.md
  build                          組 EPUB（加括號原文、分節記號、書名頁、導讀、版權頁、目錄）
  omit   [編號 "開頭幾個詞" "結尾幾個詞"]   算略去處在底本的行號
  pack                           把要存到電腦上的東西放進 book/out/
  score                          成績單的數字
"""
import argparse
import collections
import datetime
import html
import json
import math
import os
import random
import re
import shutil
import sys
import uuid
import zipfile
import xml.dom.minidom

HERE = os.path.dirname(os.path.abspath(__file__))
B = 'book'

LETTER = 'A-Za-zÀ-ÖØ-öø-ÿĀ-žА-Яа-яЁёΑ-Ωα-ω'
CJK = re.compile(r'[\u4e00-\u9fff]')
PAREN = re.compile(r'（[^（）]*）|\([^()]*\)')
SEP_LINE = re.compile(r'^\s*(?:[\*＊·•\-—_]\s*){3,}$')
SEP_OUT = '＊　＊　＊'
NOTE = '【譯註】'
OMIT = '〔略〕'


# ───────────── 基本讀寫 ─────────────

def P(*a):
    return os.path.join(B, *a)


def rd(path):
    with open(path, 'rb') as f:
        raw = f.read()
    for enc in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def wr(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def die(msg):
    print('【停】' + msg)
    sys.exit(1)


def paras(text):
    return [p.strip('\n') for p in re.split(r'\n[ \t]*\n', text) if p.strip()]


def words(text):
    return len(text.split())


def meta_load():
    p = P('書.json')
    if not os.path.exists(p):
        die('找不到 book/書.json，先跑 prep。')
    return json.loads(rd(p))


def meta_save(m):
    wr(P('書.json'), json.dumps(m, ensure_ascii=False, indent=1) + '\n')


def base_lines():
    p = P('底本.txt')
    if not os.path.exists(p):
        die('找不到 book/底本.txt，先跑 prep。')
    return rd(p).replace('\r\n', '\n').replace('\r', '\n').split('\n')


def table(path):
    """讀表：| a | b | 的表格列，或 a｜b｜c 的列。標題列和分隔列不算。"""
    rows = []
    if not os.path.exists(path):
        return rows
    for l in rd(path).split('\n'):
        s = l.strip()
        if not s or s.startswith('#'):
            continue
        if s.startswith('|'):
            cells = [c.strip() for c in s.strip('|').split('|')]
        elif '｜' in s:
            cells = [c.strip() for c in s.split('｜')]
        else:
            continue
        if not cells or all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c) and any(cells):
            continue
        if cells[0] in ('編號', '檔號', '位置', '類型', '格式'):
            continue
        rows.append(cells)
    return rows


# ───────────── 章節檔 ─────────────

def chap_files():
    """回傳 {檔號: [原文檔名…]}，照順序。"""
    d = collections.OrderedDict()
    src = P('原文')
    if not os.path.isdir(src):
        return d
    for f in sorted(os.listdir(src)):
        m = re.match(r'^(\d+)([a-z]?)\.txt$', f)
        if m:
            d.setdefault(m.group(1), []).append(f)
    return d


def src_text(n):
    return '\n\n'.join(rd(P('原文', f)).strip('\n') for f in chap_files().get(n, []))


def tr_path(n):
    return P('譯文', n + '.md')


def tr_raw(n):
    p = tr_path(n)
    return rd(p) if os.path.exists(p) else ''


def tr_split(n):
    """回傳 (章名, [段…])。段裡包含【譯註】段、分節記號段。"""
    t = tr_raw(n).replace('\r\n', '\n')
    ps = paras(t)
    title = ''
    if ps and ps[0].lstrip().startswith('#'):
        first = ps[0].split('\n')
        title = first[0].lstrip('#').strip()
        rest = '\n'.join(first[1:]).strip('\n')
        ps = ([rest] if rest.strip() else []) + ps[1:]
    return title, ps


def is_note(p):
    return p.lstrip().startswith(NOTE)


def body_paras(n):
    """譯文正文段（不含章名、不含【譯註】）。"""
    return [p for p in tr_split(n)[1] if not is_note(p)]


def chap_table():
    rows = []
    p = P('章節表.tsv')
    if os.path.exists(p):
        for l in rd(p).split('\n')[1:]:
            c = l.split('\t')
            if len(c) >= 5:
                rows.append({'檔': c[0], '章名': c[1], '起': int(c[2]), '迄': int(c[3]), '詞': int(c[4])})
    return rows


def src_para_lines(n):
    """這一章原文的每一段在底本的 (起行, 迄行)，行號從 1 算。"""
    L = base_lines()
    out = []
    for r in chap_table():
        if re.match(r'^(\d+)', r['檔']).group(1) != n:
            continue
        start = None
        for i in range(r['起'], r['迄'] + 1):
            blank = not L[i - 1].strip()
            if not blank and start is None:
                start = i
            if blank and start is not None:
                out.append((start, i - 1))
                start = None
        if start is not None:
            out.append((start, r['迄']))
    return out


# ───────────── 譯名表 ─────────────

def glossary():
    """回傳 [(類型, 原文, 中文, 說明)]。格式：類型｜原文 → 中文｜說明"""
    out = []
    p = P('譯名表.md')
    if not os.path.exists(p):
        return out
    for l in rd(p).split('\n'):
        s = l.strip().lstrip('-').strip()
        if '｜' not in s:
            continue
        cells = [c.strip() for c in s.split('｜')]
        if len(cells) < 2 or cells[0] not in ('專名', '詞'):
            continue
        m = re.split(r'\s*(?:→|->|=>)\s*', cells[1], maxsplit=1)
        if len(m) != 2 or not m[0] or not m[1]:
            continue
        out.append((cells[0], m[0], m[1], cells[2] if len(cells) > 2 else ''))
    return out


def g_base(s):
    return re.sub(r'\s+', ' ', PAREN.sub('', s)).strip()


def g_ctx(s):
    return ''.join(PAREN.findall(s))


def zh_variants(z):
    out = set()
    for part in re.split(r'／', z):
        for v in (part, PAREN.sub('', part)):
            v = v.strip().strip('《》〈〉「」')
            if v:
                out.add(v)
    return out


def norm_src(t):
    t = t.lower().replace('’', "'").replace('‘', "'").replace('_', '')
    t = re.sub(r'[\-‐‑–]', ' ', t)
    return re.sub(r'\s+', ' ', t)


def src_has(name, normed):
    n = norm_src(name).strip()
    if not n:
        return False
    return re.search(r'(?<![\w])' + re.escape(n) + r'(?![\w])', normed) is not None


# ───────────── path ─────────────

def cmd_path(a):
    n = int(a.num)
    lo = n // 1000 * 1000
    root = os.environ.get('GUTENBERG_DIR', os.path.join('.', 'gutenberg_library'))
    print(os.path.join(root, '%05d-%05d' % (lo, lo + 999), 'pg%d.txt' % n))


# ───────────── prep ─────────────

TABLES = {
    '譯名表.md': '# 譯名表\n\n格式：類型｜原文 → 中文｜（可省略）為什麼這樣譯\n類型只有「專名」和「詞」。一行一條，往下附加。\n\n',
    '筆記.md': '# 筆記\n\n',
    '問題表.md': '| 編號 | 位置 | 問題 | 建議 |\n|---|---|---|---|\n',
    '略去表.md': '| 編號 | 位置 | 約幾個詞 | 概括 | 為什麼略 |\n|---|---|---|---|---|\n',
    '回改表.md': '| 位置 | 要改什麼 |\n|---|---|\n',
    '改動表.md': '| 檔號 | 類別 | 相關通則 |\n|---|---|---|\n',
}


def cmd_prep(a):
    os.makedirs(P('原文'), exist_ok=True)
    os.makedirs(P('譯文'), exist_ok=True)
    dst = P('底本.txt')
    if os.path.abspath(a.txt) != os.path.abspath(dst):
        shutil.copyfile(a.txt, dst)
    L = base_lines()
    s = e = None
    for i, l in enumerate(L, 1):
        u = l.upper().replace(' ', '')
        if s is None and u.startswith('***START'):
            s = i + 1
        if u.startswith('***END') or l.startswith('End of Project Gutenberg') or l.startswith('End of the Project Gutenberg'):
            e = i - 1
            break
    warn = []
    if s is None:
        s = 1
        warn.append('找不到「*** START OF」，正文從第 1 行算。')
    if e is None:
        e = len(L)
        warn.append('找不到「*** END OF」，正文算到最後一行。')
    head = {}
    for l in L[:s]:
        m = re.match(r'^(Title|Author|Language|Translator|Editor|Release date|Release Date)\s*:\s*(.+)$', l.strip())
        if m:
            head.setdefault(m.group(1).lower(), m.group(2).strip())
    body = '\n'.join(L[s - 1:e])
    translated = bool(head.get('translator')) or bool(re.search(r'\bTranslated\s+(?:from|by|into)\b', '\n'.join(L[s - 1:s + 150]), re.I))
    today = datetime.date.today().isoformat()
    mp = P('書.json')
    m = json.loads(rd(mp)) if os.path.exists(mp) else {}
    defaults = collections.OrderedDict([
        ('編號', str(a.num)), ('中文書名', ''), ('副標題譯文', ''), ('書名根據', ''),
        ('原書名', head.get('title', '')), ('作者中文名', ''), ('作者原名', head.get('author', '')),
        ('生年', ''), ('卒年', ''), ('原著出版年', ''), ('原文語言', ''),
        ('底本語言', ''), ('底本譯者', head.get('translator', '')),
        ('日期', today), ('正文起行', s), ('正文迄行', e), ('全書詞數', words(body)),
        ('不加括號', []),
    ])
    for k, v in defaults.items():
        if k not in m or k in ('正文起行', '正文迄行', '全書詞數', '日期'):
            m[k] = v
    meta_save(m)
    for name, text in TABLES.items():
        if not os.path.exists(P(name)):
            wr(P(name), text)
    # 大寫詞
    cap = re.compile(r"(?<![\w])[A-ZÀ-ÖØ-ÞА-ЯЁ][\w’'\-]+(?:\s+[A-ZÀ-ÖØ-ÞА-ЯЁ][\w’'\-]+)*")
    cnt = collections.Counter(re.sub(r'\s+', ' ', x) for x in cap.findall(body))
    low = collections.Counter(re.findall(r"[^\W\d_][\w’'\-]*", body))
    rows = []
    for k, v in cnt.most_common():
        if v < 3:
            break
        if ' ' not in k and (low.get(k.lower(), 0) >= v or k.isupper() and len(k) < 4):
            continue
        rows.append('%s\t%d' % (k, v))
    wr(P('大寫詞.txt'), '\n'.join(rows[:400]) + '\n')
    # 章節標題候選
    cand = []
    pat = re.compile(r'^\s*(CHAPTER|CHAPITRE|KAPITEL|CAP[IÍ]TULO|CAPITOLO|BOOK|PART|PARTE|LIVRE|TEIL|ACT|SCENE|LETTER|PREFACE|PR[ÉE]FACE|VORWORT|PR[ÓO]LOGO|INTRODUCTION|CONTENTS|EPILOGUE|[ÉE]PILOGUE|APPENDIX|FOOTNOTES|NOTES?|POSTSCRIPT|ГЛАВА|ЧАСТЬ)\b', re.I)
    for i in range(s, e + 1):
        l = L[i - 1]
        t = l.strip()
        if not t or len(t) > 80:
            continue
        prev_blank = i == s or not L[i - 2].strip()
        if not prev_blank:
            continue
        if pat.match(t) or re.fullmatch(r'[IVXLC]+\.?', t) or re.fullmatch(r'\d{1,3}\.?', t) or (t.upper() == t and re.search('[A-ZÀ-ÞА-Я]{3}', t)):
            cand.append('%d\t%s' % (i, t))
    wr(P('標題候選.txt'), '\n'.join(cand) + '\n')
    print('底本：book/底本.txt，共 %d 行；正文第 %d–%d 行，約 %d 詞。日期 %s。' % (len(L), s, e, m['全書詞數'], today))
    print('開頭資料：' + '；'.join('%s=%s' % kv for kv in head.items()))
    if translated:
        print('注意：底本看起來本身是譯本（有 Translator／Translated），把底本語言和譯者填進 book/書.json。')
    for w in warn:
        print('注意：' + w)
    print('章節標題候選 %d 行 → book/標題候選.txt（行號是底本的行號）。' % len(cand))
    for c in cand[:40]:
        print('  ' + c)
    if len(cand) > 40:
        print('  …（其餘看檔）')
    print('大寫詞 %d 個 → book/大寫詞.txt。各表已建好。書的資料填進 book/書.json。' % min(len(rows), 400))


# ───────────── split ─────────────

def cmd_split(a):
    spec = a.spec or P('切章.txt')
    if not os.path.exists(spec):
        die('找不到 %s。一行一章：「起始行號｜章名」，行號是底本的行號；不要的區段寫「行號｜-」；結尾可寫「行號｜END」。' % spec)
    m = meta_load()
    L = base_lines()
    ent = []
    for l in rd(spec).split('\n'):
        s = l.strip()
        if not s or s.startswith('#'):
            continue
        c = re.split(r'[｜|\t]', s, maxsplit=1)
        if len(c) != 2 or not c[0].strip().isdigit():
            die('看不懂這一行：' + s)
        ent.append((int(c[0]), c[1].strip()))
    ent.sort()
    end = int(m.get('正文迄行') or len(L))
    out = []
    for k, (start, name) in enumerate(ent):
        if name.upper() == 'END':
            break
        stop = ent[k + 1][0] - 1 if k + 1 < len(ent) else end
        if name == '-':
            continue
        while start <= stop and not L[start - 1].strip():
            start += 1
        while stop >= start and not L[stop - 1].strip():
            stop -= 1
        if start > stop:
            die('「%s」是空的（第 %d 行起）。' % (name, ent[k][0]))
        out.append((name, start, stop))
    if not out:
        die('切章檔裡沒有章。')
    width = 2 if len(out) <= 99 else 3
    for f in os.listdir(P('原文')):
        if re.match(r'^\d+[a-z]?\.txt$', f):
            os.remove(P('原文', f))
    rows = ['檔\t章名\t起行\t迄行\t詞數']
    limit, target = a.limit, a.target
    for idx, (name, start, stop) in enumerate(out, 1):
        n = str(idx).zfill(width)
        w = words('\n'.join(L[start - 1:stop]))
        if w <= limit:
            parts = [(start, stop)]
        else:
            # 段落邊界
            ps, st = [], None
            for i in range(start, stop + 1):
                blank = not L[i - 1].strip()
                if not blank and st is None:
                    st = i
                if blank and st is not None:
                    ps.append((st, i - 1))
                    st = None
            if st is not None:
                ps.append((st, stop))
            k = int(math.ceil(w / float(target)))
            goal = w / float(k)
            parts, cur, cw = [], None, 0
            for (ps_, pe_) in ps:
                if cur is None:
                    cur = [ps_, pe_]
                cur[1] = pe_
                cw += words('\n'.join(L[ps_ - 1:pe_]))
                if cw >= goal and len(parts) < k - 1:
                    parts.append(tuple(cur))
                    cur, cw = None, 0
            if cur is not None:
                parts.append(tuple(cur))
        for j, (ps_, pe_) in enumerate(parts):
            fn = n + ('abcdefghijklmnopqrstuvwxyz'[j] if len(parts) > 1 else '')
            text = '\n'.join(L[ps_ - 1:pe_])
            wr(P('原文', fn + '.txt'), text + '\n')
            rows.append('%s\t%s\t%d\t%d\t%d' % (fn, name, ps_, pe_, words(text)))
    wr(P('章節表.tsv'), '\n'.join(rows) + '\n')
    print('切成 %d 章、%d 個檔 → book/原文/，清單在 book/章節表.tsv：' % (len(out), len(rows) - 1))
    for r in rows[1:]:
        c = r.split('\t')
        print('  %s\t%s\t%s 詞' % (c[0], c[1], c[4]))


# ───────────── check ─────────────

def check_names(only):
    g = glossary()
    out = []
    d = collections.defaultdict(set)
    for t, s, z, _ in g:
        d[(g_base(s).lower(), g_ctx(s))].add(z)
    for (s, c), zs in d.items():
        if len(zs) > 1:
            out.append('兩種譯法｜%s%s → %s' % (s, c, ' / '.join(sorted(zs))))
    names = collections.defaultdict(set)
    for t, s, z, _ in g:
        if t == '專名' and g_base(s):
            names[g_base(s)] |= zh_variants(z)
    for n in chap_files():
        if only and n not in only:
            continue
        tr = tr_raw(n)
        if not tr.strip():
            continue
        S = norm_src(src_text(n))
        for s, zs in names.items():
            if src_has(s, S) and not any(z in tr for z in zs):
                out.append('專名沒照表｜%s 檔｜%s → %s' % (n, s, ' / '.join(sorted(zs))))
    return out


def cmd_check(a):
    only = set(a.chapters)
    out = check_names(only)
    if a.full:
        files = chap_files()
        diffs = {}
        for n in files:
            if only and n not in only:
                continue
            raw = tr_raw(n)
            if not raw.strip():
                out.append('缺譯文｜%s 檔不在或是空的' % n)
                continue
            if not raw.lstrip().startswith('#'):
                out.append('格式｜%s 檔第一行不是「# 章名」' % n)
            sp = paras(src_text(n))
            bp = body_paras(n)
            diffs[n] = len(sp) - len(bp)
            # 殘留原文
            for i, p in enumerate(bp, 1):
                for mm in re.finditer(r'(?:[%s’\'\-]+[ ,;:.!?]+){4,}[%s’\'\-]+' % (LETTER, LETTER), p):
                    out.append('殘留原文｜%s 檔第 %d 段｜%s' % (n, i, mm.group(0)[:60]))
                for mm in re.finditer(r'[（(][^（）()]*[%s]{2,}[^（）()]*[）)]' % LETTER, p):
                    out.append('括號原文｜%s 檔第 %d 段｜%s' % (n, i, mm.group(0)[:40]))
            # 略與譯註
            allp = tr_split(n)[1]
            for i, p in enumerate(allp):
                if OMIT in p and not is_note(p):
                    nxt = allp[i + 1] if i + 1 < len(allp) else ''
                    if not (is_note(nxt) and '略去' in nxt):
                        out.append('略去沒有譯註｜%s 檔｜%s' % (n, p[:30].replace('\n', ' ')))
            # 譯註獨立成段
            ls = raw.replace('\r\n', '\n').split('\n')
            for i, l in enumerate(ls):
                if l.lstrip().startswith(NOTE):
                    if (i > 0 and ls[i - 1].strip()) or (i + 1 < len(ls) and ls[i + 1].strip()):
                        out.append('譯註沒有獨立成段｜%s 檔第 %d 行' % (n, i + 1))
            # 粗體
            src = src_text(n)
            bold = len(re.findall(r'\*\*.+?\*\*', '\n'.join(bp), re.S))
            emph = len(re.findall(r'_[^_\n]+(?:\n[^_\n]+)*_', src)) + len(re.findall(r'(?<![\w])[A-ZÀ-ÞА-ЯЁ]{2,}(?![\w])', src))
            if bold > emph:
                out.append('粗體太多｜%s 檔｜粗體 %d、原文強調 %d' % (n, bold, emph))
            # 用字
            body = '\n'.join(bp)
            bad = []
            for label, pat in (('彎引號', r'[“”‘’]'), ('間隔號不是・', r'[·‧•]'), ('秘密', '秘密'),
                               ('破折號', r'(?<!—)—(?!—)|──|－－'), ('直引號', r'"')):
                c = len(re.findall(pat, body))
                if c:
                    bad.append('%s %d' % (label, c))
            if bad:
                out.append('用字｜%s 檔｜%s' % (n, '、'.join(bad)))
        if diffs:
            common = collections.Counter(diffs.values()).most_common(1)[0][0] if len(diffs) >= 3 else 0
            for n, dv in diffs.items():
                if dv != common:
                    out.append('段數對不上｜%s 檔｜原文比譯文多 %d 段（各章通常差 %d）' % (n, dv, common))
        if not only:
            tw = '\n'.join('\n'.join(body_paras(n)) for n in files)
            if '台灣' in tw and '臺灣' in tw or re.search('台[北中南東]', tw) and re.search('臺[北中南東]', tw):
                out.append('用字｜全書｜「台」「臺」兩種寫法都有')
            marks = sum('\n'.join(body_paras(n)).count(OMIT) for n in files)
            rows = len(table(P('略去表.md')))
            if marks != rows:
                out.append('略去數對不上｜譯文裡〔略〕%d 處、略去表 %d 列' % (marks, rows))
    wr(P('檢查結果.txt'), '\n'.join(out) + '\n')
    kinds = collections.Counter(o.split('｜')[0] for o in out)
    if not out:
        print('檢查完，沒有列出問題。')
        return
    print('共 %d 項（%s）。全部在 book/檢查結果.txt。' % (len(out), '、'.join('%s %d' % kv for kv in kinds.most_common())))
    for o in out[:a.show]:
        print('  ' + o)
    if len(out) > a.show:
        print('  …其餘看檔')


# ───────────── sample ─────────────

def cmd_sample(a):
    m = meta_load()
    pool, loose = [], []
    for n in chap_files():
        sp = paras(src_text(n))
        bp = body_paras(n)
        if not bp:
            continue
        d = len(sp) - len(bp)
        if d < 0:
            continue
        for i, p in enumerate(bp):
            s = sp[i + d]
            if words(s) >= 25 and not SEP_LINE.match(p):
                (pool if d <= 2 else loose).append((n, i + 1, s, p))
    if len(pool) < a.n:
        pool += loose
    if not pool:
        die('沒有可抽的段落。')
    random.seed(int(re.sub(r'\D', '', str(m.get('編號', '0'))) or 0))
    pick = random.sample(pool, min(a.n, len(pool)))
    out = ['# 盲測\n\n只看這個檔。逐段判斷譯文有沒有譯錯、漏譯、加料。\n']
    for k, (n, i, s, p) in enumerate(pick, 1):
        out.append('## %d．%s 檔第 %d 段\n\n原文：\n%s\n\n譯文：\n%s\n' % (k, n, i, s.strip(), p.strip()))
    wr(P('盲測.md'), '\n'.join(out))
    print('抽了 %d 段 → book/盲測.md：%s' % (len(pick), '、'.join('%s檔%d段' % (n, i) for n, i, _, _ in pick)))


# ───────────── build ─────────────

CSS = '''body{font-family:serif;line-height:1.8;margin:0 1em;}
h1{font-size:1.4em;text-align:center;margin:2em 0 1.5em;}
h2{font-size:1.2em;text-align:center;margin:1.5em 0 1em;}
h3{font-size:1.05em;text-align:center;margin:1.2em 0 .8em;}
p{text-indent:2em;margin:0 0 .6em;}
p.sep{text-align:center;text-indent:0;margin:1em 0;}
p.note{text-indent:0;font-size:.9em;color:#555;}
p.verse{text-indent:0;margin-left:3em;}
p.lead{text-indent:0;}
pre{font-family:monospace;font-size:.7em;line-height:1.2;white-space:pre;overflow-x:auto;}
.title p{text-indent:0;text-align:center;}
.title p.t{font-size:2em;margin-top:3em;}
.title p.s{font-size:1.1em;}
.title p.o{margin-top:3em;font-style:italic;}
.cp p{text-indent:0;margin:0;}
.cp p.gap{margin-top:1em;}
table{border-collapse:collapse;font-size:.9em;}
td,th{border:1px solid #999;padding:.2em .4em;}
'''

COPYRIGHT = '''{中文書名}（{原書名}，{原著出版年}）
作者：{作者中文名}（{作者原名}，{生年}–{卒年}）

原著收錄於 Project Gutenberg，在美國屬公有領域。
底本：Project Gutenberg 第 {編號} 號電子書。

翻譯：AI 翻譯（Claude，Anthropic 的 AI 模型）
編輯審訂：{編輯審訂}
導讀：AI 撰寫，{編輯審訂}審訂
出版：{出版}
版次：{年} 年 {月} 月　初版

{來源句}

授權：本書以「創用 CC 姓名標示 4.0 國際」（CC BY 4.0）釋出。
歡迎自由轉載、改作與利用，包括商業用途，只需標示出處。
https://creativecommons.org/licenses/by/4.0/deed.zh-hant

標示方式：
《{中文書名}》，{出版}／{編輯審訂}編，CC BY 4.0

譯文中依法不受著作權保護的部分，編者不主張權利，仍請標示出處。

勘誤與建議：{信箱}'''


def blocks(n):
    """把一章譯文變成 [(類別, 文字)]。類別：h2 h3 pre note sep verse p"""
    title, _ = tr_split(n)
    t = tr_raw(n).replace('\r\n', '\n').strip('\n')
    ls = t.split('\n')
    if ls and ls[0].lstrip().startswith('#'):
        ls = ls[1:]
    out, buf, pre = [], [], None

    def flush():
        if buf:
            out.append(['p', '\n'.join(buf)])
            del buf[:]
    for l in ls:
        if pre is not None:
            if l.strip().startswith('```'):
                out.append(['pre', '\n'.join(pre)])
                pre = None
            else:
                pre.append(l)
            continue
        s = l.strip()
        if s.startswith('```'):
            flush()
            pre = []
        elif not s:
            flush()
        elif s.startswith(NOTE):
            flush()
            out.append(['note', s])
        elif s.startswith('### '):
            flush()
            out.append(['h3', s[4:].strip()])
        elif s.startswith('## '):
            flush()
            out.append(['h2', s[3:].strip()])
        elif SEP_LINE.match(s) or s == SEP_OUT:
            flush()
            out.append(['sep', SEP_OUT])
        else:
            buf.append(s)
    if pre is not None:
        out.append(['pre', '\n'.join(pre)])
    flush()
    for b in out:
        if b[0] == 'p' and '\n' in b[1]:
            b[0] = 'verse'
    # 分節記號：章首、章尾的拿掉，連續的併成一個
    res = []
    for b in out:
        if b[0] == 'sep' and (not any(x[0] in ('p', 'verse', 'pre') for x in res) or res[-1][0] == 'sep'):
            continue
        res.append(b)
    while res and res[-1][0] == 'sep':
        res.pop()
    return title, res


def annotate(chs, skip):
    """全書正文第一次出現的專名後面加（原文）。回傳 (加了的清單, 沒加上的清單)。"""
    pairs = collections.OrderedDict()
    for typ, s, z, _ in glossary():
        if typ != '專名':
            continue
        s0 = g_base(s)
        z0 = PAREN.sub('', z).strip()
        ss = [x.strip() for x in re.split(r'／| / ', s0) if x.strip()]
        zz = [x.strip().strip('《》〈〉「」') for x in z0.split('／') if x.strip()]
        if not ss or not zz:
            continue
        if len(ss) == len(zz):
            pp = list(zip(zz, ss))
        else:
            pp = [(zz[0], ss[0])]
        for zh, src in pp:
            if len(zh) < 2 or not CJK.search(zh) or not re.search('[%s]' % LETTER, src) or zh in skip:
                continue
            pairs.setdefault(zh, [])
            if src not in pairs[zh]:
                pairs[zh].append(src)
    names = sorted(pairs, key=lambda x: (-len(x), x))
    longer = {z: [L for L in names if len(L) > len(z) and z in L] for z in names}
    for ch in chs:
        ch['S'] = norm_src(src_text(ch['n']))
    inserts = collections.defaultdict(list)
    done, missing = [], []

    def ok(p, st, en, z):
        for L in longer[z]:
            for mm in re.finditer(re.escape(z), L):
                k = mm.start()
                if st - k >= 0 and p[st - k:st - k + len(L)] == L:
                    return False
        if p[st - 1:st] == '・' or p[en:en + 1] == '・':
            return False
        tail = p[en:].lstrip('》〉」')
        if tail[:1] in ('（', '('):
            return False
        pre = p[:st]
        if pre.count('（') > pre.count('）') or pre.count('(') > pre.count(')'):
            return False
        return True
    for z in names:
        placed = False
        for rnd in (0, 1):
            for ci, ch in enumerate(chs):
                cand = [s for s in pairs[z] if src_has(s, ch['S'])]
                if rnd == 0 and not cand:
                    continue
                src = (cand or pairs[z])[0]
                for pi, (kind, p) in enumerate(ch['blocks']):
                    if kind not in ('p', 'verse'):
                        continue
                    for mm in re.finditer(re.escape(z), p):
                        st, en = mm.start(), mm.end()
                        if not ok(p, st, en, z):
                            continue
                        ins = en
                        while ins < len(p) and p[ins] in '》〉':
                            ins += 1
                        inserts[(ci, pi)].append((ins, '（%s）' % src))
                        done.append('%s 檔｜%s（%s）｜%s' % (ch['n'], z, src, p[max(0, st - 8):en + 8].replace('\n', ' ')))
                        placed = True
                        break
                    if placed:
                        break
                if placed:
                    break
            if placed:
                break
        if not placed:
            missing.append('%s（%s）' % (z, pairs[z][0]))
    for (ci, pi), lst in inserts.items():
        p = chs[ci]['blocks'][pi][1]
        for ins, txt in sorted(lst, reverse=True):
            p = p[:ins] + txt + p[ins:]
        chs[ci]['blocks'][pi][1] = p
    return done, missing


def inline(t):
    t = html.escape(t, quote=False)
    return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t, flags=re.S)


def block_html(kind, t):
    if kind == 'sep':
        return '<p class="sep">%s</p>' % SEP_OUT
    if kind == 'note':
        return '<p class="note">%s</p>' % inline(t)
    if kind == 'pre':
        return '<pre>%s</pre>' % html.escape(t, quote=False)
    if kind in ('h2', 'h3'):
        return '<%s>%s</%s>' % (kind, inline(t), kind)
    if kind == 'verse':
        return '<p class="verse">%s</p>' % '<br/>'.join(inline(l.strip()) for l in t.split('\n'))
    return '<p>%s</p>' % inline(t)


def page(title, body):
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-TW" lang="zh-TW">\n'
            '<head><meta charset="utf-8"/><title>%s</title><link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
            '<body>\n%s\n</body></html>' % (html.escape(title, quote=False), body))


def sign_load():
    p = os.path.join(HERE, '署名.json')
    if not os.path.exists(p):
        die('找不到 %s（裡面要有「編輯審訂」「出版」「信箱」三項）。' % p)
    s = json.loads(rd(p))
    for k in ('編輯審訂', '出版', '信箱'):
        if not s.get(k) or '〔' in s[k]:
            die('署名.json 的「%s」還沒填。' % k)
    return s


def epub_name(m):
    return 'PG%s_%s.epub' % (m['編號'], m['中文書名'])


def cmd_build(a):
    m = meta_load()
    sign = sign_load()
    need = ['編號', '中文書名', '原書名', '作者中文名', '作者原名', '生年', '卒年', '原著出版年', '原文語言', '日期']
    lack = [k for k in need if not str(m.get(k, '')).strip()]
    if lack:
        die('book/書.json 還沒填：' + '、'.join(lack))
    if re.search(r'[《》（）()]', m['中文書名']):
        die('中文書名裡不能有括號或《》。')
    files = chap_files()
    chs = []
    for n in files:
        if not tr_raw(n).strip():
            die('%s 檔沒有譯文。' % n)
        title, bl = blocks(n)
        if not title:
            die('%s 檔第一行不是「# 章名」。' % n)
        chs.append({'n': n, 'title': title, 'blocks': bl})
    done, missing = annotate(chs, set(m.get('不加括號') or []))
    wr(P('括號原文.txt'), '\n'.join(done) + '\n\n沒加上（譯文裡找不到這個譯名）：\n' + '\n'.join(missing) + '\n')
    items = []
    # 書名頁
    tp = ['<p class="t">%s</p>' % html.escape(m['中文書名'])]
    if str(m.get('底本語言', '')).strip():
        tp.append('<p class="s">轉譯自%s譯本（%s譯）</p>' % (html.escape(m['底本語言']), html.escape(m.get('底本譯者', ''))))
    if str(m.get('副標題譯文', '')).strip():
        tp.append('<p class="s">%s</p>' % html.escape(m['副標題譯文']))
    tp.append('<p class="o">%s</p>' % html.escape(m['原書名']))
    tp.append('<p>%s</p>' % html.escape(m['作者中文名']))
    items.append(('titlepage', '書名頁', page(m['中文書名'], '<div class="title">\n%s\n</div>' % '\n'.join(tp)), False))
    # 導讀
    ip = P('導讀.md')
    if not os.path.exists(ip):
        die('找不到 book/導讀.md。')
    ips = paras(rd(ip).replace('\r\n', '\n'))
    if ips and ips[0].lstrip('#').strip() == '導讀':
        ips = ips[1:]
    lead = ''
    ib = ['<h1>導讀</h1>']
    for p in ips:
        s = p.strip()
        mm = re.fullmatch(r'\*\*(.+?)\*\*', s, re.S)
        if mm and not lead:
            lead = re.sub(r'\s+', '', mm.group(1))
            ib.append('<p class="lead"><b>%s</b></p>' % html.escape(lead, quote=False))
        else:
            ib.append('<p>%s</p>' % inline(s.replace('\n', '')))
    if not lead:
        die('導讀裡找不到那一句粗體標題句（要自己一段，前後用 ** 包起來）。')
    items.append(('intro', '導讀', page('導讀', '\n'.join(ib)), True))
    # 版權頁
    y, mo = m['日期'].split('-')[0], str(int(m['日期'].split('-')[1]))
    if str(m.get('底本語言', '')).strip():
        src_line = '本譯本從%s譯本（%s譯）轉譯，未參考任何現有中文譯本。' % (m['底本語言'], m.get('底本譯者', ''))
    else:
        src_line = '本譯本直接從%s原文翻譯，未參考任何現有中文譯本。' % m['原文語言']
    cp = COPYRIGHT.format(年=y, 月=mo, 來源句=src_line, 編輯審訂=sign['編輯審訂'], 出版=sign['出版'], 信箱=sign['信箱'],
                          **{k: m[k] for k in ('中文書名', '原書名', '原著出版年', '作者中文名', '作者原名', '生年', '卒年', '編號')})
    if '〔' in cp or '{' in cp:
        die('版權頁裡還有沒填的地方。')
    cb, gap = [], False
    for l in cp.split('\n'):
        if not l.strip():
            gap = True
            continue
        cb.append('<p%s>%s</p>' % (' class="gap"' if gap else '', html.escape(l, quote=False)))
        gap = False
    items.append(('copyright', '版權頁', page('版權頁', '<div class="cp">\n%s\n</div>' % '\n'.join(cb)), False))
    # 各章
    for ch in chs:
        body = '<h1>%s</h1>\n%s' % (inline(ch['title']), '\n'.join(block_html(k, t) for k, t in ch['blocks']))
        items.append(('c' + ch['n'], ch['title'], page(ch['title'], body), True))
    # 略去表
    om = table(P('略去表.md'))
    if om:
        hdr = '<tr><th>編號</th><th>位置</th><th>約幾個詞</th><th>概括</th><th>為什麼略</th></tr>'
        ob = '<h1>略去表</h1>\n<table>%s%s</table>' % (hdr, ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % html.escape(c, quote=False) for c in r) for r in om))
    else:
        ob = '<h1>略去表</h1>\n<p class="lead">無。本書沒有略去任何段落。</p>'
    items.append(('omit', '略去表', page('略去表', ob), True))
    nav = page('目錄', '<nav epub:type="toc" id="toc"><h1>目錄</h1><ol>\n%s\n</ol></nav>' % '\n'.join(
        '<li><a href="%s.xhtml">%s</a></li>' % (i, html.escape(t, quote=False)) for i, t, _, toc in items if toc))
    order = items[:3] + [('nav', '目錄', nav, False)] + items[3:]
    bid = 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'gutenberg-%s-zh-TW' % m['編號']))
    now = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    e = lambda s: html.escape(str(s), quote=False)
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="zh-TW">\n'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
           '<dc:identifier id="bookid">%s</dc:identifier>\n<dc:title>%s</dc:title>\n<dc:creator>%s</dc:creator>\n'
           '<dc:contributor>AI 翻譯（Claude）</dc:contributor>\n<dc:contributor>%s（編輯審訂）</dc:contributor>\n'
           '<dc:publisher>%s</dc:publisher>\n<dc:language>zh-TW</dc:language>\n<dc:description>%s</dc:description>\n'
           '<dc:source>https://www.gutenberg.org/ebooks/%s</dc:source>\n'
           '<dc:rights>CC BY 4.0 — %s／%s編 — https://creativecommons.org/licenses/by/4.0/</dc:rights>\n'
           '<meta property="dcterms:modified">%s</meta>\n</metadata>\n<manifest>\n'
           '<item id="css" href="style.css" media-type="text/css"/>\n%s\n</manifest>\n<spine>\n%s\n</spine>\n</package>' % (
               bid, e(m['中文書名']), e(m['作者中文名']), e(sign['編輯審訂']), e(sign['出版']), e(lead), e(m['編號']),
               e(sign['出版']), e(sign['編輯審訂']), now,
               '\n'.join('<item id="%s" href="%s.xhtml" media-type="application/xhtml+xml"%s/>' % (i, i, ' properties="nav"' if i == 'nav' else '') for i, _, _, _ in order),
               '\n'.join('<itemref idref="%s"/>' % i for i, _, _, _ in order)))
    container = ('<?xml version="1.0" encoding="utf-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>\n</container>')
    for name, x in [('content.opf', opf)] + [(i, x) for i, _, x, _ in order]:
        try:
            xml.dom.minidom.parseString(x.replace('<!DOCTYPE html>', '').encode('utf-8'))
        except Exception as ex:
            die('%s 的格式有錯：%s' % (name, ex))
    os.makedirs(P('out'), exist_ok=True)
    path = P('out', epub_name(m))
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(zipfile.ZipInfo('mimetype'), 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        z.writestr('META-INF/container.xml', container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('OEBPS/content.opf', opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr('OEBPS/style.css', CSS, compress_type=zipfile.ZIP_DEFLATED)
        for i, _, x, _ in order:
            z.writestr('OEBPS/%s.xhtml' % i, x, compress_type=zipfile.ZIP_DEFLATED)
    print('EPUB：%s（%d KB）。共 %d 章。' % (path, os.path.getsize(path) // 1024, len(chs)))
    print('括號原文加了 %d 處，清單在 book/括號原文.txt（看一下有沒有加在普通詞上的；有的話把那個中文詞加進 書.json 的「不加括號」再跑一次）。' % len(done))
    if missing:
        print('沒加上 %d 個（譯文裡找不到）：%s%s' % (len(missing), '、'.join(missing[:15]), '…' if len(missing) > 15 else ''))
    print('簡介句：' + lead)


# ───────────── omit / pack ─────────────

def omit_marks():
    """照書裡出現的順序列出每個〔略〕：[(檔號, 譯文正文第幾段)]"""
    out = []
    for n in chap_files():
        for i, p in enumerate(body_paras(n), 1):
            for _ in range(p.count(OMIT)):
                out.append((n, i))
    return out


def omit_rows():
    rows = {}
    p = P('略去行號.tsv')
    if os.path.exists(p):
        for l in rd(p).split('\n'):
            c = l.split('\t')
            if len(c) >= 4 and c[0].isdigit():
                rows[int(c[0])] = (int(c[1]), int(c[2]), c[3])
    return rows


def omit_para_range(n, i):
    """譯文第 i 段對到的原文段，在底本的行號範圍；對不上就給整章。回傳 (起, 迄, 第幾段或 None, 全部段)"""
    sp = src_para_lines(n)
    d = len(sp) - len(body_paras(n))
    if sp and 0 <= d <= 3 and i + d - 1 < len(sp):
        k = i + d - 1
        return sp[k][0], sp[k][1], k, sp
    if sp:
        return sp[0][0], sp[-1][1], None, sp
    return None, None, None, sp


def flat(L, a, b):
    """底本第 a–b 行接成一行字，回傳 (字串, 每個字在第幾行)。"""
    s, where = [], []
    for i in range(a, b + 1):
        t = norm_src(L[i - 1]).strip()
        if not t:
            continue
        if s:
            s.append(' ')
            where.append(i)
        s.append(t)
        where.extend([i] * len(t))
    return ''.join(s), where


def find_span(L, a, b, head, tail):
    text, where = flat(L, a, b)
    h, t = norm_src(head).strip(), norm_src(tail).strip()
    hs = [mm.start() for mm in re.finditer(re.escape(h), text)]
    if len(hs) != 1:
        return None, len(hs)
    st = hs[0]
    te = text.find(t, st)
    if te < 0:
        return None, -1
    return (where[st], where[te + len(t) - 1]), 1


def cmd_omit(a):
    marks = omit_marks()
    rows = omit_rows()
    L = base_lines()
    if a.args:
        if len(a.args) != 3 or not a.args[0].isdigit():
            die('用法：omit 編號 "被略去那部分開頭的幾個詞" "結尾的幾個詞"')
        k = int(a.args[0])
        if not 1 <= k <= len(marks):
            die('編號 %d 不存在；譯文裡共有 %d 處〔略〕。' % (k, len(marks)))
        n, i = marks[k - 1]
        s, e, idx, sp = omit_para_range(n, i)
        scopes = []
        if idx is not None:
            scopes.append((s, e))
            scopes.append((sp[max(0, idx - 2)][0], sp[min(len(sp) - 1, idx + 2)][1]))
        if sp:
            scopes.append((sp[0][0], sp[-1][1]))
        m = meta_load()
        scopes.append((int(m['正文起行']), int(m['正文迄行'])))
        for (x, y) in scopes:
            span, cnt = find_span(L, x, y, a.args[1], a.args[2])
            if span:
                rows[k] = (span[0], span[1], '詞')
                break
            if cnt > 1:
                die('開頭那幾個詞在第 %d–%d 行裡出現 %d 次，多給幾個詞。' % (x, y, cnt))
            if cnt == -1:
                die('開頭找到了，結尾那幾個詞找不到，照底本的字再給一次。')
        else:
            die('開頭那幾個詞在底本裡找不到，照底本的字再給一次（不要跨段）。')
    for k, (n, i) in enumerate(marks, 1):
        if k not in rows:
            s, e, idx, _ = omit_para_range(n, i)
            if s:
                rows[k] = (s, e, '段' if idx is not None else '章')
    rows = {k: v for k, v in rows.items() if k <= len(marks)}
    wr(P('略去行號.tsv'), '編號\t起行\t迄行\t方式\n' + ''.join('%d\t%d\t%d\t%s\n' % (k, v[0], v[1], v[2]) for k, v in sorted(rows.items())))
    tb = len(table(P('略去表.md')))
    print('譯文裡〔略〕%d 處，略去表 %d 列%s。' % (len(marks), tb, '' if tb == len(marks) else '（對不上，先查）'))
    for k, (n, i) in enumerate(marks, 1):
        v = rows.get(k)
        how = {'詞': '已照詞定位', '段': '整段（還沒照詞定位）', '章': '整章（段數對不上，一定要照詞定位）'}.get(v[2] if v else '', '沒有行號')
        print('  %d｜%s 檔第 %d 段｜%s｜%s' % (k, n, i, ('%d–%d' % v[:2] if v and v[0] != v[1] else str(v[0]) if v else '?'), how))


def cmd_pack(a):
    m = meta_load()
    ep = P('out', epub_name(m))
    if not os.path.exists(ep):
        die('還沒有 EPUB，先跑 build。')
    marks = omit_marks()
    if not marks:
        print('這本沒有略去。要存到電腦上的只有一個檔：%s' % ep)
        return
    rows = omit_rows()
    tb = len(table(P('略去表.md')))
    if tb != len(marks) or any(k not in rows for k in range(1, len(marks) + 1)):
        die('略去的數量對不上（譯文 %d、略去表 %d、有行號 %d）。先跑 omit 看哪裡不對。' % (len(marks), tb, len(rows)))
    rough = [k for k in range(1, len(marks) + 1) if rows[k][2] != '詞']
    if rough and not a.force:
        die('編號 %s 還沒照詞定位（現在是整段或整章的行號）。跑：omit 編號 "開頭幾個詞" "結尾幾個詞"。真的定不出來才加 --force。' % '、'.join(map(str, rough)))
    d = P('out', m['中文書名'])
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)
    shutil.copyfile(ep, os.path.join(d, epub_name(m)))
    shutil.copyfile(P('底本.txt'), os.path.join(d, 'pg%s.txt' % m['編號']))
    out = ['# 略去詞：%s（PG%s）' % (m['中文書名'], m['編號']), '',
           '行號是 pg%s.txt 的行號。編號照〔略〕在書裡出現的順序。' % m['編號'], '', '| 編號 | 行號 |', '|---|---|']
    for k in range(1, len(marks) + 1):
        s, e, _ = rows[k]
        out.append('| %d | %s |' % (k, str(s) if s == e else '%d–%d' % (s, e)))
    wr(os.path.join(d, '略去詞.md'), '\n'.join(out) + '\n')
    print('這本有略去 %d 處。要存到電腦上的是整個資料夾：%s' % (len(marks), d))
    print('裡面三個檔：%s、pg%s.txt、略去詞.md。' % (epub_name(m), m['編號']))


# ───────────── score ─────────────

def cmd_score(a):
    m = meta_load()
    rows = [r for r in table(P('改動表.md')) if len(r) >= 2]
    w = int(m.get('全書詞數') or 0)
    ct = chap_table()
    if ct:
        w = sum(r['詞'] for r in ct)
    cat = collections.Counter(re.split(r'[（(：:]', r[1])[0].strip() for r in rows)
    rule = collections.Counter()
    for r in rows:
        v = r[2].strip() if len(r) > 2 else '無'
        nums = re.findall(r'\d+', v)
        if nums:
            for x in nums:
                rule[int(x)] += 1
        else:
            rule['無'] += 1
    print('書名：%s　全書約 %d 詞' % (m.get('中文書名', ''), w))
    print('各類別：' + ('、'.join('%s %d' % kv for kv in cat.most_common()) or '無'))
    print('合計 %d 處，每一萬詞 %.1f 處' % (len(rows), len(rows) * 10000.0 / w if w else 0))
    print('相關通則：' + '、'.join('第 %d 條 %d' % (k, rule[k]) for k in range(1, 11)) + '、無 %d' % rule['無'])
    print('問題表 %d 條、略去表 %d 列、譯文裡〔略〕%d 處、章數 %d' % (
        len(table(P('問題表.md'))), len(table(P('略去表.md'))), len(omit_marks()), len(chap_files())))


# ───────────── 主程式 ─────────────

def main():
    global B
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--book', default='book')
    sub = ap.add_subparsers(dest='cmd')
    s = sub.add_parser('path'); s.add_argument('num')
    s = sub.add_parser('prep'); s.add_argument('txt'); s.add_argument('num')
    s = sub.add_parser('split'); s.add_argument('spec', nargs='?')
    s.add_argument('--limit', type=int, default=5000); s.add_argument('--target', type=int, default=4500)
    s = sub.add_parser('check'); s.add_argument('--full', action='store_true')
    s.add_argument('--show', type=int, default=60); s.add_argument('chapters', nargs='*')
    s = sub.add_parser('sample'); s.add_argument('n', nargs='?', type=int, default=12)
    sub.add_parser('build')
    s = sub.add_parser('omit'); s.add_argument('args', nargs='*')
    s = sub.add_parser('pack'); s.add_argument('--force', action='store_true')
    sub.add_parser('score')
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return
    B = a.book
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    globals()['cmd_' + a.cmd](a)


if __name__ == '__main__':
    main()
