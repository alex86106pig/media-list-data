#!/usr/bin/env python3
"""用 IMDb 官方免費資料集（每日更新、免金鑰、個人非商業使用）同步評分。

- 已有 imdb ID 的作品：用 title.ratings 更新 imdbScore / imdbVotes。
- 還沒有 ID 的作品：用 title.akas（台灣/香港/中國譯名）+ title.basics（原名/英文名）
  以片名＋年份＋類別配對，只接受把握高的，配不到就留空，不亂猜。
資料來源：https://datasets.imdbws.com/（IMDb Non-Commercial Datasets）
"""
import collections
import datetime
import json
import os
import re
import subprocess
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, 'media.json')
MOVIE = {'電影', '動畫電影'}


def norm(s):
    s = unicodedata.normalize('NFKC', str(s or '')).lower()
    return re.sub(r'[\s\-－—:：·・.,，。!！?？\'’"“”「」『』《》()（）\[\]【】/／&＆+＋~～]+', '', s)


def clean_title(t):
    t = str(t or '').strip()
    t = re.sub(r'\s*[-－]\s*S\d+$', '', t, flags=re.I)
    t = re.sub(r'\s*第[一二三四五六七八九十\d]+[季期]$', '', t)
    return t.strip()


def year_of(it):
    m = re.search(r'(\d{4})', str(it.get('premiere') or ''))
    return int(m.group(1)) if m else None


def stream(name):
    p = subprocess.Popen(['curl', '-sL', f'https://datasets.imdbws.com/{name}'],
                         stdout=subprocess.PIPE)
    g = subprocess.Popen(['gzip', '-dc'], stdin=p.stdout, stdout=subprocess.PIPE,
                         text=True, encoding='utf-8', errors='replace')
    p.stdout.close()
    next(g.stdout)  # header
    return g


def match_unmatched(items):
    """回傳 {item_id: tconst}，只含高把握配對。"""
    todo = [it for it in items if not it.get('imdb')]
    if not todo:
        return {}
    titles = {}
    for it in todo:
        for t in {it.get('title'), clean_title(it.get('title')), it.get('enTitle')}:
            if t:
                titles.setdefault(norm(t), []).append(it['id'])

    aka = collections.defaultdict(list)
    g = stream('title.akas.tsv.gz')
    for line in g.stdout:
        p = line.rstrip('\n').split('\t')
        if len(p) < 5:
            continue
        key = norm(p[2])
        if key in titles:
            for iid in titles[key]:
                aka[iid].append((p[0], p[3], p[4]))
    g.wait()

    want = {t for v in aka.values() for t, _, _ in v}
    info, basic = {}, collections.defaultdict(list)
    g = stream('title.basics.tsv.gz')
    for line in g.stdout:
        p = line.rstrip('\n').split('\t')
        if len(p) < 9:
            continue
        hit = False
        for t in (p[2], p[3]):
            key = norm(t)
            if key in titles:
                for iid in titles[key]:
                    basic[iid].append(p[0])
                hit = True
        if hit or p[0] in want:
            info[p[0]] = {'type': p[1], 'primary': p[2],
                          'year': int(p[5]) if p[5].isdigit() else None}
    g.wait()

    votes = {}
    g = stream('title.ratings.tsv.gz')
    for line in g.stdout:
        p = line.rstrip('\n').split('\t')
        if len(p) >= 3 and p[0] in info:
            votes[p[0]] = int(p[2])
    g.wait()

    def score(it, tconst, via):
        inf = info.get(tconst)
        if not inf:
            return -999
        s = 0
        y = year_of(it)
        if y and inf['year']:
            d = abs(y - inf['year'])
            s += 40 if d == 0 else 25 if d == 1 else 10 if d <= 3 else \
                0 if inf['year'] < y and it.get('category') not in MOVIE else -30
        if it.get('category') in MOVIE:
            s += 30 if inf['type'] in ('movie', 'tvMovie', 'short') else -40
        elif it.get('category') in ('動畫', '劇', '實境秀'):
            s += 30 if inf['type'] in ('tvSeries', 'tvMiniSeries', 'tvSpecial') \
                else 5 if inf['type'] == 'movie' else -40
        s += {'aka-tw': 15, 'aka': 8, 'basic': 12}[via]
        s += min(15, votes[tconst] ** 0.25) if tconst in votes else -5
        return s

    out = {}
    for it in todo:
        cand = {}
        for tconst, region, lang in aka.get(it['id'], []):
            via = 'aka-tw' if region in ('TW', 'HK', 'CN') or lang == 'zh' else 'aka'
            if tconst not in cand or via == 'aka-tw':
                cand[tconst] = via
        for tconst in basic.get(it['id'], []):
            cand.setdefault(tconst, 'basic')
        ranked = sorted(((score(it, t, v), t) for t, v in cand.items()), reverse=True)
        if ranked and ranked[0][0] >= 70 and (len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= 10):
            out[it['id']] = ranked[0][1]
        else:
            print('配不到:', it.get('title'), it.get('category'), it.get('premiere'))
    return out


def main():
    data = json.load(open(PATH, encoding='utf-8'))
    items = data.get('items') or []
    matched = match_unmatched(items)
    for it in items:
        if it['id'] in matched:
            it['imdb'] = matched[it['id']]
            print('配對:', it.get('title'), '->', it['imdb'])

    want = {it['imdb'] for it in items if it.get('imdb')}
    ratings = {}
    g = stream('title.ratings.tsv.gz')
    for line in g.stdout:
        p = line.rstrip('\n').split('\t')
        if len(p) >= 3 and p[0] in want:
            ratings[p[0]] = (float(p[1]), int(p[2]))
    g.wait()

    today = datetime.date.today().isoformat()
    changed = 0
    for it in items:
        r = ratings.get(it.get('imdb') or '')
        if not r:
            continue
        if it.get('imdbScore') != r[0] or it.get('imdbVotes') != r[1]:
            it['imdbScore'], it['imdbVotes'], it['imdbUpdatedAt'] = r[0], r[1], today
            changed += 1
    print(f'新配對 {len(matched)} 部，評分更新 {changed} 部，'
          f'有分數 {sum(1 for it in items if it.get("imdbScore") is not None)}/{len(items)} 部')
    if matched or changed:
        with open(PATH, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write('\n')


if __name__ == '__main__':
    main()
