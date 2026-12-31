#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generate Microsoft Edge Neural TTS (vi-VN-HoaiMyNeural) 16kbps mono MP3 audio library
for the Traditional Roman Liturgical Readings page (`baidocroma.html`).

Usage:
  python generate_audio.py --wave wave1   # Common prayers + all cues + Dec 24 - Jan 31 + Epiphany + Sundays
  python generate_audio.py --wave all     # Remaining full liturgical year (resumable via manifest/existing files)
"""
import argparse
import asyncio
import glob
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

import edge_tts

AUDIO_REPO = Path(r'C:\Users\HP\Desktop\Traduction\Github\webdockinhtruyenthong-audio')
ROMA_DATA_DIR = Path(r'C:\Users\HP\Desktop\Traduction\Github\webdockinhtruyenthong\data\baidoc\roma\d')
FFMPEG_EXE = Path(r'C:\Users\HP\AppData\Local\ffmpegio\ffmpeg-downloader\ffmpeg\bin\ffmpeg.exe')
VOICE = 'vi-VN-HoaiMyNeural'
PAGES_BASE = 'https://blablapro.github.io/webdockinhtruyenthong-audio/'

ROMA_PRAYER_LAY_CHA = (
    'Lạy Cha chúng tôi ở trên trời, chúng tôi nguyện danh Cha cả sáng, nước Cha trị đến, vâng ý Cha dưới đất bằng trên trời vậy. '
    'Xin Cha cho chúng tôi rầy hằng ngày dùng đủ; và tha nợ chúng tôi, như chúng tôi cũng tha kẻ có nợ chúng tôi, lại chớ để chúng tôi sa chước cám dỗ, bèn chữa chúng tôi cho khỏi sự dữ. Amen.'
)
ROMA_PRAYER_KINH_MUNG = (
    'Kính mừng Maria đầy ơn phúc, Đức Chúa Trời ở cùng Bà, Bà có phúc lạ hơn mọi người nữ, và Giêsu Con lòng Bà gồm phúc lạ. '
    'Thánh Maria Đức Mẹ Chúa Trời, cầu cho chúng tôi là kẻ có tội, khi nay và trong giờ lâm tử. Amen.'
)
ROMA_PRAYER_SANG_DANH = (
    'Sáng danh Đức Chúa Cha, và Đức Chúa Con, và Đức Chúa Thánh Thần. '
    'Như đã có trước vô cùng, và bây giờ, và hằng có, và đời đời chẳng cùng. Amen.'
)

COMMON_SPECS = {
    'end_so': 'Song phần Người, Lạy Chúa, xin thương xót chúng tôi cùng. Cám đội ơn Chúa.',
    'end_ep': 'Cám đội ơn Chúa.',
    'end_ev': 'Lạy Đức Chúa Kirixitô, ngợi khen Chúa.',
    'prayers_3': f'{ROMA_PRAYER_LAY_CHA} {ROMA_PRAYER_KINH_MUNG} {ROMA_PRAYER_SANG_DANH}',
    'chung_ta_cau_nguyen': 'Chúng ta hãy cầu nguyện.',
    'kinh_nho': 'Kính nhớ.',
    'amen': 'Amen.',
}

ROMAN_ORD_VI = {
    'I': 'thứ nhất', 'II': 'thứ hai', 'III': 'thứ ba', 'IV': 'thứ tư',
    'V': 'thứ năm', 'VI': 'thứ sáu', 'VII': 'thứ bảy', 'VIII': 'thứ tám',
    'IX': 'thứ chín', 'X': 'thứ mười', 'XI': 'thứ mười một', 'XII': 'thứ mười hai',
}


def strip_html_for_dom_parity(s: str) -> str:
    """Match baidoc.js DOM clone text extraction exact whitespace & dropcap behavior."""
    if not s:
        return ''
    s = re.sub(r'<sup class="ayat"[^>]*>.*?</sup>', '', s, flags=re.S)
    paras = [p.strip() for p in re.split(r'\n+', s) if p.strip()]
    out = []
    for p in paras:
        txt = re.sub(r'<[^>]+>', '', p)
        txt = html.unescape(txt)
        out.append(txt.strip())
    return ' '.join(x for x in out if x)


def norm_hash_key(raw: str) -> str:
    """EXACT parity with normTtsHashKey() in baidoc.js."""
    s = unicodedata.normalize('NFC', str(raw or ''))
    s = re.sub(r'[✠✝*℣℟]', ' ', s)
    s = s.replace('—', ' ').replace('–', ' ')
    s = re.sub(r'\s+', ' ', s).strip()
    return s


def hash12(raw: str) -> str:
    return hashlib.sha256(norm_hash_key(raw).encode('utf-8')).hexdigest()[:12]


DICT_PATH = AUDIO_REPO / 'tu_dien_phat_am.txt'
SIGS_PATH = AUDIO_REPO / '.speech_sigs.json'
_CACHED_DICT = None

VOWELS_VI = 'aàáảãạăằắẳẵặâầấẩẫậeèéẻẽẹêềếểễệiìíỉĩịoòóỏõọôồốổỗộơờớởỡợuùúủũụưừứửữựyỳýỷỹỵ'
VOWEL_SET = set(VOWELS_VI + VOWELS_VI.upper())
VI_SYLLABLE_RE = re.compile(
    rf'^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdđghklmnprstvx])?[{VOWELS_VI}]+(?:ch|ng|nh|[cmnpt])?$',
    re.I,
)
SAC_MAP = {
    'a': 'á', 'ă': 'ắ', 'â': 'ấ', 'e': 'é', 'ê': 'ế',
    'i': 'í', 'o': 'ó', 'ô': 'ố', 'ơ': 'ớ', 'u': 'ú', 'ư': 'ứ', 'y': 'ý',
}
CODA_MAP = {
    'm': 'm', 'n': 'n', 'ng': 'ng', 'nh': 'nh',
    'c': 'c', 'k': 'c', 'q': 'c', 'p': 'p', 'b': 'p', 'v': 'p', 'ph': 'p',
    't': 't', 'd': 't', 'đ': 't', 's': 't', 'x': 't', 'th': 't',
    'l': 'n', 'r': 'c', 'g': 'c', 'h': '',
}
LIQUID_ONSETS = {'bl', 'br', 'cl', 'cr', 'dl', 'dr', 'đl', 'đr', 'fl', 'fr', 'gl', 'gr', 'kl', 'kr', 'phl', 'phr', 'pl', 'pr', 'tr', 'xm', 'xn', 'xp', 'xt', 'xk'}


def load_pronunciation_dict() -> list:
    """Load user-editable pronunciation overrides from tu_dien_phat_am.txt (longest key first)."""
    global _CACHED_DICT
    if _CACHED_DICT is not None:
        return _CACHED_DICT
    pairs = []
    if DICT_PATH.exists():
        for raw_ln in DICT_PATH.read_text(encoding='utf-8').splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith('#') or '=' not in ln:
                continue
            k, v = ln.split('=', 1)
            k, v = k.strip(), v.strip()
            if k and v:
                pairs.append((k, v))
    pairs.sort(key=lambda kv: -len(kv[0]))
    _CACHED_DICT = pairs
    return pairs


def is_vietnamese_word(w: str) -> bool:
    w = unicodedata.normalize('NFC', w).lower()
    if re.search(r'[fjwz]', w):
        return False
    parts = [pt for pt in w.split('-') if pt]
    if not parts:
        return False
    for pt in parts:
        if not VI_SYLLABLE_RE.match(pt):
            return False
        m = re.search(rf'([{VOWELS_VI}]+)', pt)
        if m and len(m.group(1)) > 3:
            return False
    return True


def _add_sac_if_plain(syl: str) -> str:
    if any(ch.lower() in 'àáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ' for ch in syl):
        return syl
    m = re.search(rf'([{VOWELS_VI}]+)(?=[^ {VOWELS_VI}]*$)', syl, re.I)
    if not m:
        return syl
    vg = m.group(1)
    idx = len(vg) - 1
    if len(vg) >= 2 and vg.lower() in ('ia', 'ua', 'ưa', 'ai', 'au', 'âu', 'ay', 'ây', 'eo', 'êu', 'ôi', 'ơi', 'ui', 'ưi', 'uô'):
        idx = 0
    ch = vg[idx]
    if ch in SAC_MAP:
        return syl[:m.start(1)] + vg[:idx] + SAC_MAP[ch] + vg[idx + 1:] + syl[m.end(1):]
    return syl


def _append_coda(prev_syl: str, c_tok: str) -> str:
    if c_tok == 'r':
        if prev_syl.endswith(('u', 'ú', 'ù', 'ủ', 'ũ', 'ụ')):
            if re.search(r'(?:[cmnpt]|ng|nh|ch)$', prev_syl):
                return prev_syl
            return prev_syl[:-1] + 'uộc'
        if prev_syl.endswith(('o', 'ó', 'ò', 'ô', 'ố')):
            if re.search(r'(?:[cmnpt]|ng|nh|ch)$', prev_syl):
                return prev_syl
            return prev_syl[:-1] + 'oóc'
    coda = CODA_MAP.get(c_tok, '')
    if not coda or re.search(r'(?:[cmnpt]|ng|nh|ch)$', prev_syl):
        return prev_syl
    out = prev_syl + coda
    if re.search(r'[cpt]$', out) and not out.endswith('ng'):
        out = _add_sac_if_plain(out)
    return out


def transcribe_foreign_vi(word: str) -> str:
    """General phonetic rule engine for Latin, French, European, and Hebrew names -> Vietnamese syllables."""
    w_orig = unicodedata.normalize('NFC', word.strip())
    low = w_orig.lower()
    if len(low) < 2 or low in ('ng', 'nógười', 'pahsn', 'tn'):
        return w_orig

    s = low
    # 1. Ligatures & Latin/French/Hebrew vowel digraphs (preserve -ael/-ael like Israel, Michael -> a-en)
    s = s.replace('æ', 'ê').replace('œ', 'ê')
    s = re.sub(r'ae(?!l\b)', 'ê', s)
    s = re.sub(r'oe(?!l\b)', 'ê', s).replace('ee', 'ê').replace('oo', 'ô')
    s = s.replace('ë', 'e').replace('ï', 'i').replace('ü', 'u').replace('ö', 'ơ').replace('ä', 'e').replace('ç', 'x').replace('ñ', 'nh')
    s = s.replace('oy', 'ôi').replace('ey', 'êi')
    s = re.sub(r'([aeiouà-ỹ])h$', r'\1', s)

    # 2. Protect double consonant clusters before collapsing doubles
    s = s.replace('tth', 't@th').replace('cch', 'c@k')
    s = re.sub(r'cc(?=[eiêy])', 'c@x', s)
    s = re.sub(r'([bcdfghklmnpqrstvx])\1+', r'\1', s)
    s = s.replace('t@th', 'tth').replace('c@k', 'ck').replace('c@x', 'cx')

    # 3. Consonant & soft-vowel mappings (Latin/French/Hebrew)
    s = s.replace('d', 'đ').replace('w', 'v').replace('f', 'ph')
    s = re.sub(r'([aeiouà-ỹ])y(?=[aeiouà-ỹ])', r'\1i', s)
    s = s.replace('y', 'i')
    # Church Latin / French soft g before e/ê/i BEFORE j->gi & z->d
    s = re.sub(r'(?<!n)g(?=[eêi])', 'gi', s)
    s = s.replace('j', 'gi').replace('z', 'd')
    s = s.replace('gigi', 'gi')
    s = re.sub(r'^s(?=[bcdfghklmnpqrstvwxz])', 'x', s)
    s = re.sub(r'c(?=[eiê])', 'x', s)
    s = s.replace('sch', 'xk').replace('sh', 's').replace('ch', 'k')
    # Latin -ti- + vowel -> -xi- (except after s/x/t)
    s = re.sub(r'(?<![sx@t])ti(?=[aăâeêoôơuư])', 'xi', s)
    # x after vowel before vowel: keep x (Phêlixê -> Phê-li-xê, Kirixitô -> Ki-ri-xi-tô), x before cons -> c-
    s = re.sub(r'([aeiouà-ỹ])x$', r'\1ch', s)
    s = re.sub(r'([aeiouà-ỹ])x([^aeiouà-ỹ-])', r'\1c-\2', s)

    tokens = re.findall(rf'ngh|ng|nh|gh|gi(?=[{VOWELS_VI}])|kh|ph|qu|th|tr|[a-zà-ỹ]', s)
    parts = []
    i = 0
    while i < len(tokens):
        tk = tokens[i]
        if tk == '-':
            i += 1
            continue
        onset = ''
        if tk not in VOWEL_SET:
            onset = tk
            i += 1
            while i < len(tokens) and tokens[i] not in VOWEL_SET and tokens[i] != '-':
                nxt = tokens[i]
                # Keep liquid onset clusters (bl, br, cl, cr, dr, đr, fl, fr, gl, gr, pl, pr, tr) intact!
                if (onset + nxt) in LIQUID_ONSETS and i + 1 < len(tokens) and tokens[i + 1] in VOWEL_SET:
                    onset = onset + nxt
                    i += 1
                    break
                if parts and not re.search(r'(?:[cmnpt]|ng|nh|ch)$', parts[-1]) and onset in CODA_MAP:
                    parts[-1] = _append_coda(parts[-1], onset)
                    onset = ''
                    break
                if len(onset) >= 2:
                    i += 1
                    continue
                onset = onset + nxt
                i += 1
        if i >= len(tokens):
            if onset and parts:
                # Trailing 'r' at word end in French-Latin (-or, -ar, -er) is silent (Nabuchodonosor -> -do)
                if onset != 'r':
                    parts[-1] = _append_coda(parts[-1], onset)
            elif onset:
                parts.append(onset)
            break

        nuc = ''
        while i < len(tokens) and tokens[i] in VOWEL_SET:
            v = tokens[i]
            if not nuc:
                nuc = v
                i += 1
            elif (nuc + v) in ('au', 'âu', 'ai', 'ay', 'ây', 'ôi', 'ơi', 'ui', 'ưi', 'eo', 'êu', 'oi', 'oe', 'uy', 'uê', 'iê', 'uô', 'ươ'):
                if i + 1 < len(tokens) and tokens[i + 1] in VOWEL_SET:
                    break
                if (nuc + v) == 'au' and i == len(tokens) - 2 and tokens[i + 1] == 'l':
                    break  # Saul -> Sa-un
                if (nuc + v) == 'oi' and i == len(tokens) - 1:
                    break
                nuc += v
                i += 1
            else:
                break

        coda = ''
        if i < len(tokens) and tokens[i] not in VOWEL_SET and tokens[i] != '-':
            c1 = tokens[i]
            is_end = (i == len(tokens) - 1)
            next_is_cons = (i + 1 < len(tokens) and tokens[i + 1] not in VOWEL_SET and tokens[i + 1] != '-')
            if is_end:
                if c1 != 'r' and c1 in CODA_MAP:
                    coda = CODA_MAP[c1]
                    i += 1
                elif c1 == 'r':
                    i += 1  # silent trailing -r
            elif next_is_cons:
                c2 = tokens[i + 1]
                # Keep liquid clusters like -br-, -cl-, -dr-, -gr-, -pr-, -tr- as next syllable's onset!
                if (c1 + c2) in LIQUID_ONSETS and i + 2 < len(tokens) and tokens[i + 2] in VOWEL_SET:
                    pass
                elif c1 in CODA_MAP:
                    if c1 == 'r' and nuc in ('u', 'o', 'ô', 'i'):
                        if nuc == 'u':
                            nuc = 'uộ'
                            coda = 'c'
                        elif nuc == 'i':
                            nuc = 'iế'
                            coda = 'c'
                        else:
                            nuc = 'oó'
                            coda = 'c'
                        i += 1
                    else:
                        coda = CODA_MAP[c1]
                        i += 1

        # Vietnamese-Latin open vowel rounding: plain 'o' -> 'ô', plain 'e' -> 'ê' in open syllables (unless -o/-e already accented or followed by coda)
        if not coda and nuc == 'o':
            nuc = 'ô'
        elif not coda and nuc == 'e':
            nuc = 'ê'

        syl = onset + nuc + coda
        if re.search(r'[cpt]$', syl) and not syl.endswith('ng'):
            syl = _add_sac_if_plain(syl)
        parts.append(syl)

    out = '-'.join(pt for pt in parts if pt)
    out = re.sub(r'(^|-)k([aăâoôơuưáàảãạắằẳẵặấầẩẫậóòỏõọốồổỗộớờởỡợúùủũụứừửữự])', r'\1c\2', out)
    out = re.sub(r'(^|-)c([eiêyéèẻẽẹếềểễệíìỉĩịýỳỷỹỵ])', r'\1k\2', out)
    if w_orig and w_orig[0].isupper() and out:
        out = out[0].upper() + out[1:]
    return out


def prep_speech_vi(raw: str) -> str:
    """Apply user dictionary overrides + automatic phonetic rules for all foreign words."""
    s = unicodedata.normalize('NFC', str(raw or ''))
    s = re.sub(r'[✠✝*]', ' ', s)
    s = re.sub(r'[℣℟]\.\s*', '', s)
    s = s.replace('—', ', ').replace('–', ', ')
    s = re.sub(r'\s+', ' ', s).strip()
    s = re.sub(
        r'\b(Bài đọc|Bài tiên tri|Phiên canh thứ)\s+(XII|XI|IX|VIII|VII|VI|IV|III|II|I|V|X)\b',
        lambda m: ('Phiên canh ' + ROMAN_ORD_VI[m.group(2)]) if m.group(1).endswith('thứ') else (m.group(1) + ' ' + ROMAN_ORD_VI[m.group(2)]),
        s,
    )
    dict_map = {k.lower(): v for k, v in load_pronunciation_dict()}

    def _repl_word(m):
        w = m.group(0)
        low = w.lower()
        if w == 'Amen':
            return dict_map.get('amen', 'A-men')
        if low in dict_map and low != 'amen':
            return dict_map[low]
        if not is_vietnamese_word(w):
            return transcribe_foreign_vi(w)
        return w

    return re.sub(r'[A-Za-zÀ-Ỹà-ỹĂăÂâĐđÊêÔôƠơƯư]+', _repl_word, s)


def export_foreign_words(files: list, out_path: Path):
    import collections
    c = collections.Counter()
    for fn in files:
        obj = json.loads(Path(fn).read_text(encoding='utf-8'))
        for it in obj.get('it', []):
            if 'x' not in it:
                continue
            txt = strip_html_for_dom_parity((it.get('x') or '') + ' ' + (it.get('i') or '') + ' ' + (it.get('c') or ''))
            for w in re.findall(r'[A-Za-zÀ-Ỹà-ỹĂăÂâĐđÊêÔôƠơƯư-]+', txt):
                w = w.strip('-')
                if len(w) >= 2 and not is_vietnamese_word(w):
                    c[w] += 1
    existing = {k.lower() for k, _ in load_pronunciation_dict()}
    lines = [
        f'# TOAN BO {len(c)} TU KHONG PHAI AM TIET TIENG VIET TRONG SACH DOC LE',
        '# Loc theo quy tac am tiet tieng Viet (co ca chinh ta An Nam xua), xep theo tan suat giam dan.',
        '# Muon sua cach doc tu nao, copy sang tu_dien_phat_am.txt theo dang: Tu goc = Cach doc',
        '',
    ]
    for w, cnt in c.most_common():
        mark = '  [da co]' if w.lower() in existing else ''
        lines.append(f'{w} =    # ({cnt} lan){mark}')
    out_path.write_text('\n'.join(lines), encoding='utf-8')
    print(f'Exported ALL {len(c)} non-Vietnamese words -> {out_path}')


def extract_units_from_day(day_obj: dict):
    """Collect (cues_list, readings_list) matching baidoc.js buildRomaSpeechBlocks."""
    cues = set()
    readings = {}  # h12 -> raw_key_text

    if day_obj.get('t'):
        cues.add(norm_hash_key(day_obj['t']))

    # Hours in baidoc.js are fixed labels + any M/N/S items
    for h_lbl in ('Giờ Kinh Nhất', 'Giờ Kinh Ban mai', 'Lễ Missa', 'Bài đọc'):
        cues.add(norm_hash_key(h_lbl))

    items = day_obj.get('it', [])
    # Group h == '' continuation with preceding reading, identical to baidoc.js
    units = []
    for it in items:
        if it.get('k') in ('M', 'N', 'S'):
            s_lbl = it.get('s', '')
            if s_lbl:
                cues.add(norm_hash_key(s_lbl))
            if it.get('k') == 'N' and it.get('l') and '_N' in it['l']:
                cues.add(norm_hash_key('Kính nhớ ở Bài đọc IX'))
            continue
        if 'x' in it:
            h_txt = (it.get('h') or '').strip()
            if h_txt == '' and units:
                units[-1]['els'].append(it)
            else:
                units.append({'h': h_txt, 'els': [it]})

    for u in units:
        h_txt = u['h']
        if h_txt:
            cues.add(norm_hash_key(h_txt))
        parts = []
        for idx, it in enumerate(u['els']):
            i1 = strip_html_for_dom_parity(it.get('i', '') or '')
            i2 = strip_html_for_dom_parity(it.get('i2', '') or '')
            cit = strip_html_for_dom_parity(it.get('c', '') or '')
            body = strip_html_for_dom_parity(it.get('x', '') or '')
            h_low = h_txt.lower()
            is_ora = ('lời nguyện' in h_low) or ('alia oratio' in h_low) or (h_low == 'kính nhớ')
            if is_ora:
                if body:
                    parts.append(body)
            else:
                if i1:
                    parts.append(i1)
                if i2:
                    parts.append(i2)
                if cit and not re.search(r'\d+\s*,\s*\d+', cit):
                    parts.append(cit + ('.' if not cit.endswith('.') else ''))
                if body:
                    parts.append(body)
        key_txt = norm_hash_key(' '.join(parts))
        if key_txt:
            readings[hash12(key_txt)] = key_txt

    return cues, readings


def chunk_text_for_edge(text: str, max_len: int = 320) -> list:
    cleaned = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_len:
        return [cleaned]
    sentences = re.split(r'(?<=[.!?;:])\s+', cleaned)
    chunks = []
    cur = ''
    for sent in sentences:
        s = sent.strip()
        if not s:
            continue
        if len(s) > max_len:
            if cur:
                chunks.append(cur)
                cur = ''
            while len(s) > max_len:
                cut = s.rfind(',', 0, max_len)
                if cut < 60:
                    cut = s.rfind(' ', 0, max_len)
                if cut < 40:
                    cut = max_len
                chunks.append(s[:cut + 1].strip())
                s = s[cut + 1:].strip()
            if s:
                cur = s
            continue
        cand = (cur + ' ' + s).strip() if cur else s
        if len(cand) <= max_len:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = s
    if cur:
        chunks.append(cur)
    return chunks


def encode_16k_mp3(src_files: list, dst_mp3: Path):
    dst_mp3.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dst_mp3.with_suffix('.tmp.mp3')
    if len(src_files) == 1:
        cmd = [
            str(FFMPEG_EXE), '-y', '-i', src_files[0],
            '-c:a', 'libmp3lame', '-b:a', '16k', '-ar', '22050', '-ac', '1',
            str(tmp_out), '-loglevel', 'error',
        ]
        res = subprocess.run(cmd, capture_output=True)
    else:
        fd, lst_path = tempfile.mkstemp(suffix='.txt')
        os.close(fd)
        try:
            with open(lst_path, 'w', encoding='utf-8') as f:
                for sp in src_files:
                    safe_p = str(sp).replace('\\', '/').replace("'", "'\\''")
                    f.write(f"file '{safe_p}'\n")
            cmd = [
                str(FFMPEG_EXE), '-y', '-f', 'concat', '-safe', '0', '-i', lst_path,
                '-c:a', 'libmp3lame', '-b:a', '16k', '-ar', '22050', '-ac', '1',
                str(tmp_out), '-loglevel', 'error',
            ]
            res = subprocess.run(cmd, capture_output=True)
        finally:
            try:
                os.remove(lst_path)
            except OSError:
                pass
    if res.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size == 0:
        raise RuntimeError(f'ffmpeg failed for {dst_mp3}: {res.stderr.decode(errors="replace")}')
    tmp_out.replace(dst_mp3)


CHUNK_CACHE = AUDIO_REPO / '_chunks'


async def synth_chunk(ch_txt: str, cache_file: Path, args, label: str, max_attempts: int = 8):
    """Tao 1 doan nho; luu dem tren dia de lan thu lai/lan chay sau khong phai lam lai doan da xong."""
    if cache_file.exists() and cache_file.stat().st_size > 200:
        return True
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix('.part')
    for attempt in range(max_attempts):
        try:
            comm = edge_tts.Communicate(ch_txt, VOICE)
            await asyncio.wait_for(comm.save(str(tmp)), timeout=75)
            if tmp.exists() and tmp.stat().st_size > 200:
                tmp.replace(cache_file)
                return True
            raise RuntimeError('Empty MP3 chunk from edge_tts')
        except Exception as exc:
            wait_s = min(15 * (attempt + 1), 90)
            print(f'    chunk loi ({label}, lan {attempt + 1}/{max_attempts}): {type(exc).__name__}; nghi {wait_s}s', flush=True)
            await asyncio.sleep(wait_s)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    return False


async def synth_one(sem: asyncio.Semaphore, spoken_text: str, dst_path: Path, counters: dict, args, retries: int = 1):
    if dst_path.exists() and dst_path.stat().st_size > 256:
        counters['skipped'] += 1
        return True
    chunks = chunk_text_for_edge(spoken_text, args.chunk_chars)
    if not chunks:
        return True
    async with sem:
        stem = dst_path.stem
        cache_files = [CHUNK_CACHE / f'{dst_path.parent.name}_{stem}_{i:03d}.mp3' for i in range(len(chunks))]
        ok_all = True
        for i, (ch_txt, cf) in enumerate(zip(chunks, cache_files)):
            ok = await synth_chunk(ch_txt, cf, args, f'{dst_path.name} {i + 1}/{len(chunks)}')
            if not ok:
                ok_all = False
                break
            await asyncio.sleep(args.delay)
        if not ok_all:
            counters['failed'] += 1
            print(f'  ERR {dst_path.name}: con doan chua xong (se giu lai doan da xong, thu lai o luot sau)', flush=True)
            return False
        try:
            await asyncio.to_thread(encode_16k_mp3, [str(c) for c in cache_files], dst_path)
        except Exception as exc:
            counters['failed'] += 1
            print(f'  ERR ghep {dst_path.name}: {exc}', flush=True)
            return False
        for c in cache_files:
            try:
                c.unlink()
            except OSError:
                pass
        counters['done'] += 1
        finished = counters['done'] + counters['skipped']
        print(f'  [{finished}/{counters["total"]}] +1 {dst_path.name} ({len(chunks)} doan; new={counters["done"]}, err={counters["failed"]})', flush=True)
        if args.push_every > 0 and counters['done'] % args.push_every == 0:
            await asyncio.to_thread(rebuild_and_push)
        return True


def is_wave1_file(path_str: str) -> bool:
    bn = os.path.basename(path_str)
    return any(k in bn for k in [
        'Sancti_12_2', 'Sancti_12_3', 'Sancti_01_',
        'Tempora_Nat', 'Tempora_Epi',
        'Tempora_Adv4_', '_0.json', '_0a.json',
    ])


def rebuild_manifest():
    common_files = sorted(f.stem for f in (AUDIO_REPO / 'common').glob('*.mp3'))
    cues_files = sorted(f.stem for f in (AUDIO_REPO / 'cues').glob('*.mp3'))
    read_files = sorted(f.stem for f in (AUDIO_REPO / 'r').glob('*.mp3'))
    dict_map = dict(load_pronunciation_dict())
    manifest = {
        'v': 1,
        'voice': VOICE,
        'base': PAGES_BASE,
        'dict': dict_map,
        'common': {k: 1 for k in common_files},
        'cues': {k: 1 for k in cues_files},
        'r': {k: 1 for k in read_files},
    }
    (AUDIO_REPO / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8',
    )
    print(f'Updated manifest.json -> common={len(common_files)}, cues={len(cues_files)}, readings={len(read_files)}')


def rebuild_and_push():
    rebuild_manifest()
    try:
        subprocess.run(['git', '-C', str(AUDIO_REPO), 'add', 'common', 'cues', 'r', 'manifest.json'], check=True)
        st = subprocess.run(['git', '-C', str(AUDIO_REPO), 'status', '--porcelain'], capture_output=True, text=True)
        if not st.stdout.strip():
            return
        subprocess.run(['git', '-C', str(AUDIO_REPO), 'commit', '-m', 'Cap nhat dot am thanh MP3 tu dong'], check=True)
        subprocess.run(['git', '-C', str(AUDIO_REPO), 'push', 'origin', 'main'], check=True)
        print('  >>> Da push dot moi len GitHub Pages!', flush=True)
    except Exception as ex:
        print(f'  WARN git push: {ex}', flush=True)


async def main_async(args):
    def _prio_key(fpath: str):
        bn = os.path.basename(fpath)
        if any(k in bn for k in ('Nat30', 'Nat31', '12_30', '12_31', '01_01', '01_02')):
            return (0, bn)
        if any(k in bn for k in ('01_', 'Tempora_Nat', 'Tempora_Epi')):
            return (1, bn)
        if '02_' in bn or '_0.json' in bn or '_0a.json' in bn:
            return (2, bn)
        if bn.startswith('mart_'):
            return (3, bn)
        return (4, bn)

    files = sorted(glob.glob(str(ROMA_DATA_DIR / '*.json')), key=_prio_key)
    if args.wave == 'today2':
        files = [f for f in files if os.path.basename(f) in (
            'temp_Tempora_Nat30.json', 'temp_Tempora_Nat31.json',
            'temp_Sancti_12_31.json', 'temp_Sancti_01_01.json',
        )]
    elif args.wave == 'dec30_jan02':
        files = [f for f in files if any(os.path.basename(f) == k for k in [
            'temp_Tempora_Nat30.json', 'temp_Tempora_Nat31.json',
            'temp_Sancti_12_31.json', 'temp_Sancti_01_01.json', 'temp_Sancti_01_02.json',
            'temp_Sancti_12_25.json', 'temp_Sancti_12_26.json', 'temp_Tempora_Nat1_0.json',
            'comm_Commune_C2b.json', 'comm_Commune_C4a.json', 'comm_Commune_C5.json',
        ])]
    elif args.wave == 'near':
        files = [f for f in files if any(k in os.path.basename(f) for k in [
            'Tempora_Nat29', 'Tempora_Nat30', 'Sancti_12_29', 'Sancti_12_30', 'Sancti_12_31',
            'Sancti_01_01', 'Sancti_01_02', 'Sancti_01_03', 'Sancti_01_04', 'Sancti_01_05',
            'Sancti_01_06', 'Tempora_Epi1_0', 'Tempora_P12_25',
        ])]
    elif args.wave == 'today':
        files = [f for f in files if any(k in os.path.basename(f) for k in [
            'Sancti_12_29', 'Sancti_12_30', 'Sancti_12_31', 'Sancti_01_01', 'Sancti_01_02',
            'Sancti_01_03', 'Sancti_01_04', 'Sancti_01_05', 'Sancti_01_06',
            'Tempora_Nat', 'Tempora_Epi1_0', 'Tempora_Epi2_0',
        ])]
    elif args.wave == 'wave1':
        files = [f for f in files if is_wave1_file(f)]

    all_cues = {}     # h12 -> raw_cue_text
    all_readings = {} # h12 -> raw_key_text

    # Add fixed cue headers & Roman hour labels
    for fpath in files:
        day_obj = json.loads(Path(fpath).read_text(encoding='utf-8'))
        cues, reads = extract_units_from_day(day_obj)
        for c in cues:
            if c:
                all_cues[hash12(c)] = c
        for h12, txt in reads.items():
            if h12 not in all_readings:
                all_readings[h12] = txt

    jobs = []
    # 1. Common liturgical refrains & prayers
    for name, raw in COMMON_SPECS.items():
        jobs.append((prep_speech_vi(raw), AUDIO_REPO / 'common' / f'{name}.mp3'))
    # 2. Cues (titles, hours, nocturns) preserving priority order
    for h12, raw in all_cues.items():
        sp = prep_speech_vi(raw)
        if sp and not sp.endswith(('.', '!', '?')):
            sp += '.'
        jobs.append((sp, AUDIO_REPO / 'cues' / f'{h12}.mp3'))
    # 3. Reading / Oratio bodies preserving priority order (Dec 30 -> Jan -> Feb -> Sundays -> Year)
    for h12, raw in all_readings.items():
        sp = prep_speech_vi(raw)
        if sp:
            jobs.append((sp, AUDIO_REPO / 'r' / f'{h12}.mp3'))

    if args.export_foreign:
        export_foreign_words(files, AUDIO_REPO / 'danh_sach_tu_nuoc_ngoai.txt')
        return

    sigs = json.loads(SIGS_PATH.read_text(encoding='utf-8')) if SIGS_PATH.exists() else {}
    if args.rebuild_changed:
        removed = 0
        for sp, dst in jobs:
            rel = f'{dst.parent.name}/{dst.name}'
            cur_sig = hashlib.md5(sp.encode('utf-8')).hexdigest()[:10]
            if dst.exists() and rel in sigs and sigs[rel] != cur_sig:
                dst.unlink()
                removed += 1
            elif args.rebuild_word:
                w_re = re.compile(r'\b' + re.escape(args.rebuild_word) + r'\b', re.I)
                if dst.exists() and (w_re.search(sp) or (rel not in sigs)):
                    dst.unlink()
                    removed += 1
        print(f'Da danh dau tao lai {removed} tep co thay doi phat am.')

    # Luu chu ky phat am cho cac tep se tao/da tao
    for sp, dst in jobs:
        rel = f'{dst.parent.name}/{dst.name}'
        sigs[rel] = hashlib.md5(sp.encode('utf-8')).hexdigest()[:10]
    SIGS_PATH.write_text(json.dumps(sigs, ensure_ascii=False), encoding='utf-8')

    if args.limit and args.limit > 0:
        jobs = jobs[:args.limit]

    print(f'Wave="{args.wave}" -> {len(files)} days | {len(all_cues)} cues | {len(all_readings)} readings | total jobs={len(jobs)} | delay={args.delay}s')
    sem = asyncio.Semaphore(args.concurrency)
    counters = {'done': 0, 'skipped': 0, 'failed': 0, 'total': len(jobs)}

    pending = list(jobs)
    for pass_no in range(1, args.passes + 1):
        counters['failed'] = 0
        counters['total'] = len(pending)
        results = await asyncio.gather(*[synth_one(sem, sp, dst, counters, args) for sp, dst in pending])
        pending = [j for j, ok in zip(pending, results) if not ok]
        if not pending:
            break
        print(f'--- Luot {pass_no}: con {len(pending)} tep loi, nghi {args.pass_wait}s roi thu lai ---', flush=True)
        await asyncio.sleep(args.pass_wait)

    rebuild_manifest()
    if args.push_every > 0 and counters['done'] > 0:
        rebuild_and_push()
    total_mb = sum(p.stat().st_size for p in AUDIO_REPO.rglob('*.mp3')) / 1048576.0
    print(f'Finished wave="{args.wave}": done={counters["done"]}, cached={counters["skipped"]}, failed={counters["failed"]}, total_audio_size={total_mb:.2f} MB')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--wave', choices=['today2', 'dec30_jan02', 'near', 'today', 'wave1', 'all'], default='all')
    parser.add_argument('--concurrency', type=int, default=1)
    parser.add_argument('--delay', type=float, default=3.0, help='Seconds to wait between TTS requests (to avoid rate limits)')
    parser.add_argument('--chunk-chars', type=int, default=220)
    parser.add_argument('--push-every', type=int, default=50, help='Auto-commit & push to GitHub every N new files (0=off)')
    parser.add_argument('--passes', type=int, default=6)
    parser.add_argument('--pass-wait', type=int, default=600)
    parser.add_argument('--export-foreign', action='store_true', help='Export top foreign words to danh_sach_tu_nuoc_ngoai.txt')
    parser.add_argument('--rebuild-changed', action='store_true', help='Regenerate existing MP3s whose pronunciation changed in tu_dien_phat_am.txt')
    parser.add_argument('--rebuild-word', type=str, default='', help='Force regenerate existing MP3s containing this word')
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    asyncio.run(main_async(args))
