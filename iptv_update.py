#!/usr/bin/env python3
"""从 GitHub 公共源抓取主流电视台 -> 测速防卡 -> 输出 live.m3u (给 PerfectIPTV 用)"""
import re, time, sys, requests, concurrent.futures as cf
from urllib.parse import urljoin

SOURCES = [
    "https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/result.m3u",
    "https://raw.githubusercontent.com/fanmingming/live/main/tv/m3u/ipv6.m3u",
    "https://raw.githubusercontent.com/YueChan/Live/main/IPTV.m3u",
    "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8",
    # 以下为补充候选源, 访问不了的会自动跳过
    "https://iptv-org.github.io/iptv/countries/cn.m3u",
    "https://iptv-org.github.io/iptv/countries/hk.m3u",
    "https://iptv-org.github.io/iptv/countries/tw.m3u",
    "https://iptv-org.github.io/iptv/countries/us.m3u",
    "https://iptv-org.github.io/iptv/countries/uk.m3u",
    "https://iptv-org.github.io/iptv/categories/news.m3u",
    "https://raw.githubusercontent.com/YanG-1989/m3u/main/Gather.m3u",
    "https://raw.githubusercontent.com/Kimentanm/aptv/master/m3u/iptv.m3u",
    "https://raw.githubusercontent.com/fanmingming/live/main/tv/m3u/global.m3u",
]
# 已核验的补充公开M3U仓库（用户已授权加入）
SOURCES += ['https://raw.githubusercontent.com/best-fan/iptv-sources/main/cn_cctv.m3u8', 'https://raw.githubusercontent.com/best-fan/iptv-sources/main/cn_province.m3u8', 'https://raw.githubusercontent.com/JianghaoPi/my-tvbox-sources/main/output/live.m3u', 'https://raw.githubusercontent.com/cupid940322/iptv-playlist/main/china.m3u8', 'https://raw.githubusercontent.com/cupid940322/iptv-playlist/main/jiangsu-mobile.m3u8', 'https://raw.githubusercontent.com/iptvjs/iptv/main/o_s_cn_cctv.m3u', 'https://raw.githubusercontent.com/peterHchina/iptv/main/IPTV-V6.m3u', 'https://raw.githubusercontent.com/hujingguang/ChinaIPTV/main/cnTV_AutoUpdate.m3u8']

KEEP_PER_CHANNEL = 3      # 每个频道保留几条最快的线路
MAX_SEG_RATIO = 0.8       # 下载一个切片的耗时 必须 < 切片时长*0.8 (<1 才能实时播放, 越小越稳)
WORKERS = 12              # 并发太高会把家里带宽占满, 导致好线路被误判失败
TIMEOUT = 8
UA = {"User-Agent": "Mozilla/5.0 (AppleTV; tvOS) AppleWebKit/605.1.15"}

PROVINCES = "北京 湖南 浙江 江苏 东方 上海 深圳 广东 山东 安徽 四川 湖北 河南 辽宁 黑龙江 天津 重庆 东南 贵州 江西 河北 云南 广西 甘肃 山西 陕西 吉林 海南 内蒙古 宁夏 青海 新疆 西藏 兵团 厦门 大湾区".split()
GROUPS = [  # (分组, 匹配规则) 只保留命中的频道 = 主流台白名单
    ("央视", re.compile(r"^CCTV-?\d{1,2}\+?$|^CCTV-?(4K|8K|5\+)$|^CGTN")),
    ("卫视", re.compile("^(" + "|".join(PROVINCES) + ")卫视$")),
    ("国际新闻", re.compile(r"^(CNN(INTERNATIONAL)?|FOXNEWS(CHANNEL)?|FOXBUSINESS|BBCNEWS|BBCWORLDNEWS|BLOOMBERG(TV|TELEVISION)?(US|EUROPE)?|CNBC(INTERNATIONAL)?|ALJAZEERA(ENGLISH)?|SKYNEWS|DW(ENGLISH)?|FRANCE24(ENGLISH)?|NHKWORLD(JAPAN)?|EURONEWS(ENGLISH)?|ABCNEWSLIVE|CBSNEWS|NBCNEWSNOW|NEWSMAX|NEWSNATION|CNA|WION)$")),
    ("港澳台", re.compile(r"^(凤凰卫视中文台|凤凰卫视资讯台|凤凰卫视香港台|TVB翡翠台|翡翠台|明珠台|J2|无线新闻|港台电视31|港台电视32|民视|台视|中视|华视|三立新闻|东森新闻|TVBS新闻)$")),
]
CCTV_NAMES = {"CCTV1":"CCTV-1 综合","CCTV2":"CCTV-2 财经","CCTV3":"CCTV-3 综艺","CCTV4":"CCTV-4 中文国际",
 "CCTV5":"CCTV-5 体育","CCTV5+":"CCTV-5+ 体育赛事","CCTV6":"CCTV-6 电影","CCTV7":"CCTV-7 国防军事",
 "CCTV8":"CCTV-8 电视剧","CCTV9":"CCTV-9 纪录","CCTV10":"CCTV-10 科教","CCTV11":"CCTV-11 戏曲",
 "CCTV12":"CCTV-12 社会与法","CCTV13":"CCTV-13 新闻","CCTV14":"CCTV-14 少儿","CCTV15":"CCTV-15 音乐","CCTV16":"CCTV-16 奥林匹克","CCTV17":"CCTV-17 农业农村"}

def norm(name):
    n = re.sub(r"[\s\-_]|[\u24b6-\u24e9]|高清|超清|标清|HD|FHD|UHD|综合频道|频道|\(.*?\)|（.*?）|\[.*?\]", "", name, flags=re.I).upper()
    n = re.sub(r"^CCTV0*(\d)", r"CCTV\1", n)
    m = re.match(r"^(CCTV\d{1,2}\+?)", n)
    if m and m.group(1) in CCTV_NAMES: return CCTV_NAMES[m.group(1)]
    if n.startswith("CGTN"): return n
    aliases = {"凤凰中文":"凤凰卫视中文台", "凤凰中文台":"凤凰卫视中文台", "凤凰卫视中文台":"凤凰卫视中文台",
               "凤凰资讯":"凤凰卫视资讯台", "凤凰资讯台":"凤凰卫视资讯台", "凤凰卫视资讯台":"凤凰卫视资讯台",
               "凤凰香港":"凤凰卫视香港台", "凤凰香港台":"凤凰卫视香港台", "凤凰卫视香港台":"凤凰卫视香港台",
               "鳳凰中文":"凤凰卫视中文台", "鳳凰資訊":"凤凰卫视资讯台", "鳳凰香港":"凤凰卫视香港台",
               "PHOENIXCHINESECHANNEL":"凤凰卫视中文台", "PHOENIXINFONEWSCHANNEL":"凤凰卫视资讯台", "TVB翡翠台":"翡翠台", "JADE":"翡翠台"}
    if n in aliases: return aliases[n]
    n = re.sub(r"^(.*?)(卫视).*$", r"\1\2", n) if "卫视" in n else n
    return n

def classify(n):
    key = n.split(" ")[0].replace("-", "") if n.startswith("CCTV") else n
    for g, rx in GROUPS:
        if rx.search(n) or rx.search(key): return g
    return None

def fetch_sources():
    items = []
    for u in SOURCES:
        try:
            response = requests.get(u, headers=UA, timeout=30)
            response.raise_for_status()
            txt = response.text
        except Exception as e:
            print("源失败", u, e, file=sys.stderr); continue
        name = None
        for line in txt.splitlines():
            line = line.strip()
            if line.startswith("#EXTINF"):
                name = line.rsplit(",", 1)[-1].strip()
            elif line and not line.startswith("#") and name:
                if line.startswith("http"):
                    n = norm(name); g = classify(n)
                    if g: items.append((g, n, line))
                name = None
        print(f"{u.split('/')[-1]}: 累计候选 {len(items)}")
    seen, out = set(), []
    for it in items:
        if it[2] not in seen: seen.add(it[2]); out.append(it)
    return out

import collections, urllib3
urllib3.disable_warnings()
FAIL = collections.Counter()
NOPROXY = requests.Session(); NOPROXY.trust_env = False   # 测速必须直连, 不能走你电脑上的 VPN/代理
NOPROXY.verify = False

def test(url):
    for _ in range(2):                       # 失败重试一次, 减少偶发超时误杀
        r = _test(url)
        if r is not None: return r
    return None

def _test(url):
    """返回 速度得分(越小越流畅), 失败返回 None"""
    try:
        if ".m3u8" in url.split("?")[0].lower():
            r = NOPROXY.get(url, headers=UA, timeout=TIMEOUT); r.raise_for_status()
            lines = [l for l in r.text.splitlines() if l.strip()]
            if any(l.startswith("#EXT-X-STREAM-INF") for l in lines):      # master -> 取第一个子流
                sub = urljoin(url, next(l for l in lines if not l.startswith("#")))
                r = NOPROXY.get(sub, headers=UA, timeout=TIMEOUT); r.raise_for_status(); url = sub
                lines = [l for l in r.text.splitlines() if l.strip()]
            if not r.text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
                FAIL['非HLS播放清单'] += 1; return None
            if any(l.strip() == "#EXT-X-ENDLIST" for l in lines):
                FAIL['已结束/静态清单'] += 1; return None
            segs, dur = [], 0
            for i, l in enumerate(lines):
                if l.startswith("#EXTINF"): dur = float(l.split(":")[1].split(",")[0])
                elif not l.startswith("#"): segs.append((urljoin(url, l), dur))
            if len(segs) < 2: FAIL['m3u8无足够切片'] += 1; return None
            ratios = []
            for su, d in segs[-3:-1]:                                         # 测最近的两个切片
                t0 = time.time(); segment = NOPROXY.get(su, headers=UA, timeout=TIMEOUT); segment.raise_for_status(); b = segment.content
                if len(b) < 5000: FAIL['切片太小/无内容'] += 1; return None
                ratios.append((time.time() - t0) / max(d, 1))
            worst = max(ratios)
            if worst < MAX_SEG_RATIO: return worst
            FAIL['速度不够(会卡)'] += 1; return None
        # 直连 ts/flv 流: 读4秒, 吞吐需稳定
        t0, n = time.time(), 0
        with NOPROXY.get(url, headers=UA, timeout=TIMEOUT, stream=True) as r:
            r.raise_for_status()
            for c in r.iter_content(65536):
                n += len(c)
                if time.time() - t0 > 4: break
        el = time.time() - t0
        if n / el > 180000 and el > 2.5: return 1 / (n / el / 250000)   # >1.5Mbps
        FAIL['直连流速度不够'] += 1; return None
    except Exception as e:
        key = ('HTTP ' + str(e.response.status_code)) if isinstance(e, requests.HTTPError) and e.response is not None else '连接失败/超时/' + type(e).__name__
        FAIL[key] += 1
        return None

def main():
    items = fetch_sources()
    print("待测线路:", len(items))
    good = {}
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(test, u): (g, n, u) for g, n, u in items}
        for f in cf.as_completed(futs):
            s = f.result()
            if s is not None:
                g, n, u = futs[f]; good.setdefault((g, n), []).append((s, u))
    order = {"央视": 0, "卫视": 1, "港澳台": 2, "国际新闻": 3}
    def sortkey(k):
        m = re.search(r"CCTV-?(\d+)(\+?)", k[1]); 
        return (order[k[0]], int(m.group(1)) if m else 99, k[1])
    lines = ["#EXTM3U"]
    for (g, n) in sorted(good, key=sortkey):
        for s, u in sorted(good[(g, n)])[:KEEP_PER_CHANNEL]:
            lines += [f'#EXTINF:-1 tvg-name="{n}" group-title="{g}",{n}', u]
    open("live.m3u", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"完成: {len(good)} 个频道可用 -> live.m3u")
    print("失败原因统计:", dict(FAIL))
    want = [CCTV_NAMES[k] for k in CCTV_NAMES] + [p + "卫视" for p in PROVINCES]
    print("国际新闻已通过:", sorted(n for (g, n) in good if g == "国际新闻"))
    miss = [w for w in want if ("央视", w) not in good and ("卫视", w) not in good]
    print("仍缺失:", miss)

if __name__ == "__main__":
    main()
