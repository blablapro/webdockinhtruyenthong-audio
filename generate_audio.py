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


def prep_speech_vi(raw: str) -> str:
    """Apply natural pronunciation rules ONLY when feeding text to Microsoft Neural TTS."""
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
    repls = [
        (r'\bJêsu\b', 'Giê-su'),
        (r'\bJêrusalem\b', 'Giê-ru-sa-lem'),
        (r'\bJacobê\b', 'Gia-cô-bê'),
        (r'\bJoanne\b', 'Giô-an-nê'),
        (r'\bJuong\b', 'Du-ông'),
        (r'\bKirixitô\b', 'Ki-ri-xi-tô'),
        (r'\bKhirixitô\b', 'Ki-ri-xi-tô'),
        (r'\bÊvan\b', 'Ê-van'),
        (r'\bRoma\b', 'Rô-ma'),
        (r'\bMissa\b', 'Mi-xa'),
        (r'\bAmen\b', 'A-men'),
    ]
    for pat, sub in repls:
        s = re.sub(pat, sub, s, flags=re.IGNORECASE if pat != r'\bAmen\b' else 0)
    return s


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


async def synth_one(sem: asyncio.Semaphore, spoken_text: str, dst_path: Path, counters: dict, args, retries: int = 3):
    if dst_path.exists() and dst_path.stat().st_size > 256:
        counters['skipped'] += 1
        return True
    chunks = chunk_text_for_edge(spoken_text, args.chunk_chars)
    if not chunks:
        return True
    async with sem:
        for attempt in range(retries):
            tmp_files = []
            try:
                for ci, ch_txt in enumerate(chunks):
                    fd, tmp_raw = tempfile.mkstemp(suffix='.mp3')
                    os.close(fd)
                    tmp_files.append(tmp_raw)
                    comm = edge_tts.Communicate(ch_txt, VOICE)
                    await asyncio.wait_for(comm.save(tmp_raw), timeout=40)
                    if os.path.getsize(tmp_raw) < 200:
                        raise RuntimeError('Empty MP3 chunk from edge_tts')
                    if ci < len(chunks) - 1:
                        await asyncio.sleep(max(1.5, args.delay * 0.5))
                await asyncio.to_thread(encode_16k_mp3, tmp_files, dst_path)
                counters['done'] += 1
                total = counters['total']
                finished = counters['done'] + counters['skipped']
                print(f'  [{finished}/{total}] +1 {dst_path.name} (new={counters["done"]}, skip={counters["skipped"]}, err={counters["failed"]})', flush=True)
                if args.push_every > 0 and counters['done'] % args.push_every == 0:
                    await asyncio.to_thread(rebuild_and_push)
                return True
            except Exception as exc:
                if attempt == retries - 1:
                    counters['failed'] += 1
                    print(f'  ERR {dst_path.name}: {exc}', file=sys.stderr, flush=True)
                    return False
                wait_s = 25 * (attempt + 1)
                print(f'  Thử lại sau {wait_s}s ({dst_path.name})...', flush=True)
                await asyncio.sleep(wait_s)
            finally:
                for tf in tmp_files:
                    try:
                        if os.path.exists(tf):
                            os.remove(tf)
                    except OSError:
                        pass
                await asyncio.sleep(args.delay)
    return False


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
    manifest = {
        'v': 1,
        'voice': VOICE,
        'base': PAGES_BASE,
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

    if args.limit and args.limit > 0:
        jobs = jobs[:args.limit]

    print(f'Wave="{args.wave}" -> {len(files)} days | {len(all_cues)} cues | {len(all_readings)} readings | total jobs={len(jobs)} | delay={args.delay}s')
    sem = asyncio.Semaphore(args.concurrency)
    counters = {'done': 0, 'skipped': 0, 'failed': 0, 'total': len(jobs)}

    tasks = [synth_one(sem, sp, dst, counters, args) for sp, dst in jobs]
    await asyncio.gather(*tasks)

    rebuild_manifest()
    if args.push_every > 0 and counters['done'] > 0:
        rebuild_and_push()
    total_mb = sum(p.stat().st_size for p in AUDIO_REPO.rglob('*.mp3')) / 1048576.0
    print(f'Finished wave="{args.wave}": done={counters["done"]}, cached={counters["skipped"]}, failed={counters["failed"]}, total_audio_size={total_mb:.2f} MB')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--wave', choices=['today2', 'dec30_jan02', 'near', 'today', 'wave1', 'all'], default='all')
    parser.add_argument('--concurrency', type=int, default=1)
    parser.add_argument('--delay', type=float, default=8.0, help='Seconds to wait between TTS requests (to avoid rate limits)')
    parser.add_argument('--chunk-chars', type=int, default=900)
    parser.add_argument('--push-every', type=int, default=50, help='Auto-commit & push to GitHub every N new files (0=off)')
    parser.add_argument('--limit', type=int, default=0)
    args = parser.parse_args()
    asyncio.run(main_async(args))
