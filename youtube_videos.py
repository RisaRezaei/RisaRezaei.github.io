"""Keep the homepage's video list in step with the YouTube channel.

Reads the channel's public feed, keeps assets/yt/videos.json at the 10 newest videos (newest first, Shorts left
out, and no ArcGIS Pro course videos) and saves a 640x360 thumbnail for each one as assets/yt/<id>-640.jpg.
When an 11th video arrives, the oldest one drops off the list. Run every 30 minutes from .github/workflows/youtube-videos.yml, which holds the
script that actually runs; this file is a copy of it.

Test without internet:  python3 youtube_videos.py --feed saved-feed.xml --offline
"""
import datetime
import io
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

CHANNEL = 'UCygxEgOUNR5GjXVA-mn8eaA'          # youtube.com/@risarezaei
OUT = 'assets/yt/videos.json'
MAX = 10
NS = {'a': 'http://www.w3.org/2005/Atom', 'yt': 'http://www.youtube.com/xml/schemas/2015', 'm': 'http://search.yahoo.com/mrss/'}
# card title, line and length (seconds) written by hand; any other video uses its YouTube title (the part
# before " | " as the title, the next part as the line, or else the first sentence of its description)
NOTES = {
    'RGWDGXYPWnY': ['How much water did your lake lose?', 'Any lake, one click, with GSW Lake Explorer', 142],
    'bDhEnSg61W8': ['Three days of rain — Iran’s floods and a record El Niño', 'Floods across Iran, 6–8 November 2026', 137],
    'rBgaC2yz1hw': ['A wetland being dug out — 15 years of satellite images', 'Kiakalayeh wetland, Langarud', 63],
    'WuIQjioDGNg': ['Decision Trees Explained Simply', 'Machine Learning for Satellite Images (Part 1 of 3)', 159],
    'uxEp6CAjNRc': ['Random Forest Explained Simply', 'Machine Learning for Satellite Images (Part 2 of 3)', 209],
    '8x9jE1cGbZ8': ['K-Means Explained Simply', 'Machine Learning for Satellite Images (Part 3 of 3)', 204],
}
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'
PERSIAN = re.compile('[؀-ۿ]')
# never shown on the site: the ArcGIS Pro course (any video whose title mentions ArcGIS) and the channel trailer
SKIP = re.compile('arcgis|channel trailer', re.I)
SKIP_IDS = {'8TpNoZsDTYs'}   # Watch the Planet Change from Space (channel trailer)


def get(url, data=None, headers=None):
    h = {'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.8', 'Cookie': 'CONSENT=YES+cb; SOCS=CAI'}
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=30) as r:
        return r.read()


def card_text(title, desc):
    parts = [p.strip() for p in title.split(' | ') if p.strip() and not PERSIAN.search(p)] or [title.strip()]
    head, sub = parts[0], (parts[1] if len(parts) > 1 else '')
    if not sub:
        line = next((l.strip() for l in desc.splitlines() if l.strip() and not PERSIAN.search(l)), '')
        m = re.match(r'(.+?[.?!])(\s|$)', line)
        line = m.group(1) if m else line
        sub = line if len(line) <= 90 else line[:87].rsplit(' ', 1)[0] + '…'
    return head, sub


def length(vid):
    """Video length in seconds: from its YouTube page, or else from YouTube's player data (None if neither gives it)."""
    try:
        html = get('https://www.youtube.com/watch?v=' + vid).decode('utf-8', 'replace')
        m = re.search(r'"lengthSeconds":"(\d+)"', html)
        if m:
            return int(m.group(1))
        m = re.search(r'itemprop="duration" content="PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?"', html)
        if m and any(m.groups()):
            return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1)))
    except Exception as e:
        print('  watch page not readable for', vid, '-', e)
    try:
        body = json.dumps({'videoId': vid, 'context': {'client': {'clientName': 'WEB', 'clientVersion': '2.20250101.00.00', 'hl': 'en'}}}).encode()
        j = json.loads(get('https://www.youtube.com/youtubei/v1/player?prettyPrint=false', body, {'Content-Type': 'application/json'}))
        n = int((j.get('videoDetails') or {}).get('lengthSeconds') or 0)
        if n:
            return n
    except Exception as e:
        print('  player data not readable for', vid, '-', e)
    print('  no length for', vid)
    return None


def thumb(vid, refresh=False):
    """Save a 640x360 thumbnail; with refresh, fetch it again so a thumbnail changed on YouTube is picked up."""
    path = 'assets/yt/%s-640.jpg' % vid
    if os.path.exists(path) and not refresh:
        return True
    from PIL import Image
    for name in ('maxresdefault', 'hq720', 'sddefault', 'hqdefault'):
        try:
            im = Image.open(io.BytesIO(get('https://i.ytimg.com/vi/%s/%s.jpg' % (vid, name)))).convert('RGB')
        except Exception:
            continue
        if im.width < 400:          # YouTube's small placeholder when that size doesn't exist
            continue
        w, h = im.size
        th = round(w * 9 / 16)      # the 4:3 sizes carry black bars: keep the 16:9 middle
        if th < h:
            top = (h - th) // 2
            im = im.crop((0, top, w, top + th))
        buf = io.BytesIO()
        im.resize((640, 360), Image.LANCZOS).save(buf, 'JPEG', quality=84, optimize=True, progressive=True)
        if os.path.exists(path) and open(path, 'rb').read() == buf.getvalue():
            return True             # unchanged
        open(path, 'wb').write(buf.getvalue())
        print('  thumbnail saved:', path, 'from', name)
        return True
    print('  no thumbnail for', vid)
    return os.path.exists(path)


def recent(published, days=7):
    try:
        t = datetime.datetime.fromisoformat(published.replace('Z', '+00:00'))
    except ValueError:
        return False
    return datetime.datetime.now(datetime.timezone.utc) - t < datetime.timedelta(days=days)


def main():
    args = sys.argv[1:]
    offline = '--offline' in args
    try:
        if '--feed' in args:
            xml = open(args[args.index('--feed') + 1], 'rb').read()
        else:
            xml = get('https://www.youtube.com/feeds/videos.xml?channel_id=' + CHANNEL)
        root = ET.fromstring(xml)
    except Exception as e:
        print('feed not readable, list left as it is:', e)
        return
    old = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
    known = {v['id']: v for v in old.get('videos', [])}
    vids = []
    for e in root.findall('a:entry', NS):
        vid = e.findtext('yt:videoId', '', NS).strip()
        link = (e.find('a:link', NS).get('href', '') if e.find('a:link', NS) is not None else '')
        if not vid or '/shorts/' in link or vid in SKIP_IDS:
            continue
        title = e.findtext('a:title', '', NS).strip()
        if SKIP.search(title):
            continue
        desc = e.findtext('m:group/m:description', '', NS) or ''
        note = NOTES.get(vid)
        head, sub = note[:2] if note else card_text(title, desc)
        pub = e.findtext('a:published', '', NS).strip()
        # the length is looked up while a video is less than a week old; after that it stays as it is
        ln = (note[2] if note else None) or known.get(vid, {}).get('len')
        if not ln and not offline and recent(pub):
            ln = length(vid)
        if not offline:
            thumb(vid, refresh=recent(pub, days=30))   # a new video's thumbnail can still change
        vids.append({'id': vid, 'title': head, 'sub': sub, 'published': pub, 'len': ln})
    # the feed holds only the 15 newest uploads, shorts and skipped videos included. A video already on the list that
    # has dropped out of the feed (older than everything still in it) stays; one missing from inside the feed's
    # time span was deleted or made private, so it goes
    seen = {v['id'] for v in vids}
    oldest = min((e.findtext('a:published', '', NS).strip() for e in root.findall('a:entry', NS)), default='')
    for v in old.get('videos', []):
        if v.get('id') not in seen and v.get('id') not in SKIP_IDS and oldest and v.get('published', '') < oldest and not SKIP.search(v.get('title', '') + ' ' + v.get('sub', '')):
            vids.append(v)
    vids.sort(key=lambda v: v['published'], reverse=True)
    vids = vids[:MAX]
    if not vids:
        print('feed had no videos, list left as it is')
        return
    now = datetime.datetime.now(datetime.timezone.utc)
    try:
        age = (now - datetime.datetime.strptime(old.get('checked', ''), '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)).days
    except ValueError:
        age = 999
    # rewritten when the list changes, and at least every 25 days: GitHub pauses a scheduled job in a
    # repository with no activity for 60 days, and this small update keeps it running
    if vids == old.get('videos') and age < 25:
        print('no change:', ', '.join(v['id'] for v in vids))
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump({'channel': CHANNEL, 'checked': now.strftime('%Y-%m-%dT%H:%M:%SZ'), 'videos': vids}, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('list updated:', ', '.join(v['id'] for v in vids))


if __name__ == '__main__':
    main()