"""抓 Steam 資料寫進 steam.json（由 .github/workflows/steam.yml 執行，只用標準函式庫）。

這個 repo 是公開的，所以：
- 金鑰、SteamID、排除清單只從環境變數（GitHub Secrets）讀，不寫進檔案，也不印出來
- 不存最後遊玩時間和近兩週時數
- 遊戲庫清單只有在網頁設定打開（games.json 的 settings.steamLibrary）時才輸出，
  只列玩過 settings.steamMinHours（預設 2）小時以上的，並扣掉 STEAM_EXCLUDE
"""
import json, os, re, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = os.environ.get('STEAM_API_BASE', 'https://api.steampowered.com')   # 測試時可改
CDN = 'https://shared.akamai.steamstatic.com/store_item_assets/'
KEY = os.environ.get('STEAM_API_KEY', '').strip()
SID = os.environ.get('STEAM_ID', '').strip()
EXCLUDE = {int(x) for x in re.findall(r'\d+', os.environ.get('STEAM_EXCLUDE', ''))}
TW = timezone(timedelta(hours=8))


class Fail(Exception):
    """code 會寫進 steam.json 的 error，讓網頁顯示原因"""
    def __init__(self, code): super().__init__(code); self.code = code


def get(path, **params):
    url = f'{API}/{path}/?' + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                if attempt < 2: time.sleep(4 * (attempt + 1)); continue   # Steam 限流時等一下再試
            try: body = json.loads(e.read() or b'{}')
            except ValueError: body = {}
            return e.code, body
        except (urllib.error.URLError, TimeoutError, ValueError):
            time.sleep(1)
            if attempt == 2: raise Fail('network') from None   # 不帶原始錯誤，避免網址裡的金鑰進到紀錄
    raise Fail('network')


def load(name, default):
    p = Path(name)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default


def store_items(appids, lang, country='TW'):
    out = {}
    for i in range(0, len(appids), 50):
        q = {'ids': [{'appid': a} for a in appids[i:i + 50]], 'context': {'language': lang, 'country_code': country},
             'data_request': {'include_assets': True, 'include_basic_info': True, 'include_release': True, 'include_tag_count': 12}}
        code, d = get('IStoreBrowseService/GetItems/v1', input_json=json.dumps(q))
        if code != 200: raise Fail('network')
        for it in d.get('response', {}).get('store_items', []):
            if it.get('name'): out[it.get('appid') or it['id']] = it
    return out


def store_everywhere(appids, language):
    """台灣商店沒上架的（例如只有國際版的遊戲）改查美國商店"""
    out = store_items(appids, language)
    miss = [a for a in appids if not out.get(a, {}).get('visible')]
    if miss: out.update({a: it for a, it in store_items(miss, language, 'US').items() if it.get('visible')})
    return out


def metadata(appids):
    """中文名稱、英文名稱、開發商、發售日、類型標籤、直式封面；不需要金鑰"""
    zh, en = store_everywhere(appids, 'tchinese'), store_everywhere(appids, 'english')
    code, d = get('IStoreService/GetTagList/v1', language='tchinese')
    names = {t['tagid']: t['name'] for t in d.get('response', {}).get('tags', [])} if code == 200 else {}
    out = {}
    for a, it in zh.items():
        m = {'name': it['name']}
        if a in en: m['nameEn'] = en[a]['name']
        dev = [x['name'] for x in it.get('basic_info', {}).get('developers', []) if x.get('name')]
        if dev: m['developer'] = '、'.join(dev[:3])
        ts = it.get('release', {}).get('steam_release_date')
        if ts: m['released'] = datetime.fromtimestamp(ts, TW).strftime('%Y-%m-%d')
        tags = [names[t['tagid']] for t in it.get('tags', []) if t['tagid'] in names]
        if tags: m['tags'] = tags
        assets = it.get('assets', {})
        if assets.get('library_capsule') and assets.get('asset_url_format'):
            m['cover'] = CDN + assets['asset_url_format'].replace('${FILENAME}', assets['library_capsule'])
        out[a] = m
    return out


def steam_id():
    if re.fullmatch(r'\d{17}', SID): return SID
    code, d = get('ISteamUser/ResolveVanityURL/v1', key=KEY, vanityurl=SID.rstrip('/').split('/')[-1])
    if code in (401, 403): raise Fail('bad-key')
    sid = d.get('response', {}).get('steamid')
    if not sid: raise Fail('bad-id')
    return sid


def owned(sid):
    code, d = get('IPlayerService/GetOwnedGames/v1', key=KEY, steamid=sid, include_appinfo=1, include_played_free_games=1, language='tchinese')
    if code in (401, 403): raise Fail('bad-key')
    if code != 200: raise Fail('network')
    if 'games' not in d.get('response', {}): raise Fail('private')   # 沒公開時 Steam 回空的
    return {g['appid']: g for g in d['response']['games']}


def day(t):
    return datetime.fromtimestamp(t, timezone(timedelta(hours=8))).strftime('%Y-%m-%d') if t and t > 86400 else None


def play_log(mine):
    """Steam 用戶端的遊玩紀錄：有第一次遊玩日期，也有台灣商店沒上架、不在 GetOwnedGames 裡的遊戲。
    非正式介面，抓不到就回空的；內容是金鑰本人的，和 STEAM_ID 不是同一個帳號就不用"""
    try: code, d = get('IPlayerService/ClientGetLastPlayedTimes/v1', key=KEY)
    except Fail: return {}
    log = {g['appid']: g for g in d.get('response', {}).get('games', [])} if code == 200 else {}
    both = [a for a in log if mine.get(a, {}).get('rtime_last_played')]
    same = sum(1 for a in both if log[a].get('last_playtime') == mine[a]['rtime_last_played'])
    return log if both and same * 2 > len(both) else {}


def add_unlisted(mine, log, appids, least):
    """把 GetOwnedGames 漏掉的遊戲補進 mine；工具、試玩版等不是遊戲的不算"""
    extra = [a for a, g in log.items() if a not in mine and (a in appids or g.get('playtime_forever', 0) >= least)]
    items = store_everywhere(extra, 'tchinese') if extra else {}
    for a in extra:
        it = items.get(a, {})
        if a in appids or (it.get('type') == 0 and it.get('name')):
            mine[a] = {'appid': a, 'name': it.get('name'), 'playtime_forever': log[a].get('playtime_forever', 0), 'rtime_last_played': log[a].get('last_playtime', 0)}


def has_achievements(appid):
    code, d = get('ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2', gameid=appid)
    return code == 200 and bool(d.get('achievementpercentages', {}).get('achievements'))


def achievements(sid, appid):
    """[已解鎖, 全部]；沒有成就回 None"""
    code, d = get('ISteamUserStats/GetPlayerAchievements/v1', key=KEY, steamid=sid, appid=appid)
    if code == 401: raise Fail('bad-key')
    # 沒有成就的遊戲，Steam 有時回 403 或 500，要另外查才分得出來
    if (code == 403 or code >= 500) and not has_achievements(appid): return None
    if code == 403: raise Fail('private')
    if code >= 500 or code == 429: raise Fail('network')
    a = d.get('playerstats', {}).get('achievements') or []
    return [sum(1 for x in a if x.get('achieved')), len(a)] if a else None


def main():
    db = load('games.json', {})
    old = load('steam.json', {})
    req = load('steam-request.json', {}).get('id', '')
    appids = sorted({int(i['steam']) for i in db.get('items', []) if str(i.get('steam', '')).isdigit()})
    before = {int(k): v for k, v in old.get('games', {}).items()}
    games = {a: dict(before.get(a, {})) for a in appids}
    out = {'version': 1, 'games': games}
    errors = []

    dates = bool(db.get('settings', {}).get('steamDates'))
    if not dates:
        for g in games.values(): g.pop('first', None); g.pop('last', None)
    try:
        for a, m in metadata(appids).items() if appids else []:
            keep = {k: games[a][k] for k in ('min', 'ach', 'noAch', 'first', 'last') if k in games[a]}
            if a in games: games[a] = {**m, **keep}
    except Fail as e: errors.append(e.code)

    show_library = bool(db.get('settings', {}).get('steamLibrary'))
    hours = db.get('settings', {}).get('steamMinHours', 2)
    least = (hours if isinstance(hours, (int, float)) else 2) * 60
    if show_library and old.get('library'): out['library'] = [x for x in old['library'] if x[0] not in EXCLUDE and x[2] >= least]
    try:
        if not KEY or not SID: raise Fail('no-key')
        sid = steam_id()
        mine = owned(sid)
        log = play_log(mine)
        try: add_unlisted(mine, log, appids, least)
        except Fail as e: errors.append(e.code)
        for a in appids:
            if a in mine: games[a]['min'] = mine[a].get('playtime_forever', 0)
        if dates:
            for a in appids:
                f, l = day(log.get(a, {}).get('first_playtime')), day(mine.get(a, {}).get('rtime_last_played'))
                if f: games[a]['first'] = f
                if l: games[a]['last'] = l
        if show_library:
            lib = [[a, g.get('name') or str(a), g.get('playtime_forever', 0)] for a, g in mine.items()
                   if a not in EXCLUDE and g.get('playtime_forever', 0) >= least]
            out['library'] = sorted(lib, key=lambda x: (-x[2], x[1]))

        def one(a):
            try: return a, achievements(sid, a), None
            except Fail as e: return a, None, e.code
        with ThreadPoolExecutor(8) as ex:
            for a, r, err in ex.map(one, appids):
                if err: errors.append(err)
                elif r: games[a]['ach'] = r; games[a].pop('noAch', None)
                else: games[a].pop('ach', None); games[a]['noAch'] = True
    except Fail as e: errors.append(e.code)

    out['games'] = {str(a): games[a] for a in appids}
    if errors: out['error'] = errors[0] if len(set(errors)) == 1 else next(e for e in errors if e != 'network')
    if req: out['req'] = req
    now = datetime.now(timezone.utc)
    same = {k: v for k, v in old.items() if k != 'syncedAt'} == out
    stamp = old.get('syncedAt')
    fresh = stamp and now - datetime.fromisoformat(stamp.replace('Z', '+00:00')) < timedelta(hours=23)
    print(f"清單 {len(appids)} 款，結果：{out.get('error', '正常')}")
    if same and fresh: return print('沒有變動')   # 每天至少存一次，網頁看得出還在更新
    out['syncedAt'] = now.strftime('%Y-%m-%dT%H:%M:%SZ')
    Path('steam.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
