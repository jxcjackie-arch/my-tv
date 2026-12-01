#!/usr/bin/env python3
"""从 GitHub 公共源抓取主流电视台 -> 测速防卡 -> 输出 live.m3u (给 PerfectIPTV 用)"""
import re, time, sys, json, os, ipaddress, requests, concurrent.futures as cf
from urllib.parse import urljoin, urlsplit, parse_qsl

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

# 来自用户PerfectIPTV现有公开订阅；原订阅和收藏保留。
SOURCES += ['https://raw.githubusercontent.com/jxcjackie-arch/my-tv/main/live.m3u', 'https://raw.githubusercontent.com/jxcjackie-arch/my-tv/refs/heads/main/tv_live.m3u', 'https://gh-proxy.com/raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u', 'https://live.zbds.top/tv/iptv4.m3u', 'https://iptv-org.github.io/iptv/countries/cn.m3u', 'https://raw.githubusercontent.com/jxcjackie-arch/my-iptv/refs/heads/main/live.m3u', 'https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8', 'https://iptv-org.github.io/iptv/languages/zho.m3u', 'https://raw.githubusercontent.com/wwb521/live/main/tv.m3u', 'https://live.zbds.top/tv/iptv6.m3u', 'https://gh.tryxd.cn/raw.githubusercontent.com/suxuang/myIPTV/main/ipv6.m3u', 'https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/result.m3u', 'https://iptv-org.github.io/iptv/index.m3u']
SOURCES += ['https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u', 'https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv6.m3u']
SOURCES = list(dict.fromkeys(SOURCES))

KEEP_PER_CHANNEL = 3      # 每个频道保留几条最快的线路
MAX_SEG_RATIO = 0.8       # 下载一个切片的耗时 必须 < 切片时长*0.8 (<1 才能实时播放, 越小越稳)
WORKERS = 12              # 并发太高会把家里带宽占满, 导致好线路被误判失败
TIMEOUT = 8
UA = {"User-Agent": "Mozilla/5.0 (AppleTV; tvOS) AppleWebKit/605.1.15"}

PROVINCES = "北京 湖南 浙江 江苏 东方 上海 深圳 广东 山东 安徽 四川 湖北 河南 辽宁 黑龙江 天津 重庆 东南 贵州 江西 河北 云南 广西 甘肃 山西 陕西 吉林 海南 内蒙古 宁夏 青海 新疆 西藏 兵团 厦门 大湾区".split()
GROUPS = [  # (分组, 匹配规则) 只保留命中的频道 = 主流台白名单
    ("央视", re.compile(r"^CCTV-?\d{1,2}\+?$|^CCTV-?(4K|8K|5\+)$|^CGTN")),
    ("卫视", re.compile("^(" + "|".join(PROVINCES) + ")卫视$")),
    ("国际新闻", re.compile(r"^(CNN(INTERNATIONAL)?|FOXNEWS(CHANNEL)?|FOXBUSINESS|BBCNEWS|BBCWORLDNEWS|BLOOMBERG(TV|TELEVISION)?(US|EUROPE)?|CNBC(INTERNATIONAL|WORLD|UK|EUROPE|ASIA)?|ALJAZEERA(ENGLISH)?|SKYNEWS|DW(ENGLISH)?|FRANCE24(ENGLISH)?|NHKWORLD(JAPAN)?|EURONEWS(ENGLISH)?|ABCNEWSLIVE|CBSNEWS|NBCNEWSNOW|NEWSMAX|NEWSNATION|CNA|WION)$")),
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
    cgtn_aliases = {"CGTN":"CGTN 英语", "CGTN英语":"CGTN 英语", "CGTNENGLISH":"CGTN 英语",
        "CGTN纪录":"CGTN 纪录", "CGTN记录":"CGTN 纪录", "CGTNDOCUMENTARY":"CGTN 纪录",
        "CGTNARABIC":"CGTN 阿拉伯语", "CGTN阿语":"CGTN 阿拉伯语", "CGTNFRENCH":"CGTN 法语",
        "CGTNRUSSIAN":"CGTN 俄语", "CGTNSPANISH":"CGTN 西班牙语", "CGTN西语":"CGTN 西班牙语"}
    if n in cgtn_aliases: return cgtn_aliases[n]
    if n.startswith("CGTN"): return n
    aliases = {"凤凰中文":"凤凰卫视中文台", "凤凰中文台":"凤凰卫视中文台", "凤凰卫视中文台":"凤凰卫视中文台",
               "凤凰资讯":"凤凰卫视资讯台", "凤凰资讯台":"凤凰卫视资讯台", "凤凰卫视资讯台":"凤凰卫视资讯台",
               "凤凰香港":"凤凰卫视香港台", "凤凰香港台":"凤凰卫视香港台", "凤凰卫视香港台":"凤凰卫视香港台",
               "鳳凰中文":"凤凰卫视中文台", "鳳凰資訊":"凤凰卫视资讯台", "鳳凰香港":"凤凰卫视香港台",
               "PHOENIXCHINESECHANNEL":"凤凰卫视中文台", "PHOENIXINFONEWSCHANNEL":"凤凰卫视资讯台", "TVB翡翠台":"翡翠台", "JADE":"翡翠台"}
    if n in aliases: return aliases[n]
    n = re.sub(r"^(.*?)(卫视).*$", r"\1\2", n) if "卫视" in n else n
    aliases_news = {"BBCWORLDNEWS":"BBCNEWS", "BLOOMBERGTV":"BLOOMBERG", "BLOOMBERGTELEVISION":"BLOOMBERG",
                    "YAHOO!FINANCE":"YAHOOFINANCE", "YAHOOFINANCE":"YAHOOFINANCE"}
    return aliases_news.get(n,n)

def classify(n):
    if n in {"FNX","YAHOOFINANCE","ABC","BLOOMBERGORIGINALS"}: return "原收藏"
    key = n.split(" ")[0].replace("-", "") if n.startswith("CCTV") else n
    for g, rx in GROUPS:
        if rx.search(n) or rx.search(key): return g
    return None

def public_stream_url(url):
    try:
        parsed=urlsplit(url);host=(parsed.hostname or '').lower()
        if not host or parsed.username or parsed.password:return False
        if host=='localhost' or host.endswith('.localhost') or host.endswith('.local'):return False
        if any(key.lower() in {'username','password'} for key,value in parse_qsl(parsed.query)):return False
        try:return ipaddress.ip_address(host).is_global
        except ValueError:return True
    except ValueError:return False

SOURCE_STATUS = []
CANDIDATE_SOURCES = {}

def fetch_sources():
    items=[]
    for number,u in enumerate(SOURCES,1):
        source_id='source-%02d'%number
        try:
            response=requests.get(u,headers=UA,timeout=30)
            response.raise_for_status()
            txt=response.text
            if not txt.lstrip('\ufeff \r\n').startswith('#EXTM3U'):raise ValueError('Not an M3U playlist')
        except Exception as e:
            SOURCE_STATUS.append({'id':source_id,'url':u,'error':type(e).__name__})
            print('源失败:',source_id,type(e).__name__,flush=True)
            continue
        count=0;name=None
        for line in txt.splitlines():
            line=line.strip()
            if line.startswith('#EXTINF'):name=line.rsplit(',',1)[-1].strip()
            elif line and not line.startswith('#') and name:
                if line.startswith(('http://','https://')):
                    n=norm(name);g=classify(n)
                    if g and public_stream_url(line):
                        items.append((g,n,line));count+=1
                        CANDIDATE_SOURCES.setdefault(line,set()).add(source_id)
                name=None
        SOURCE_STATUS.append({'id':source_id,'url':u,'status':response.status_code,'target_entries':count})
        print('抓取:',source_id,'目标条目',count,flush=True)
    seen=set();out=[]
    for item in items:
        if item not in seen:seen.add(item);out.append(item)
    names_by_url={}
    for group,name,url in out:names_by_url.setdefault(url,set()).add(name)
    out=[item for item in out if len(names_by_url[item[2]])==1]
    document={'items':out,'sources':SOURCE_STATUS,'provenance':{u:sorted(ids) for u,ids in CANDIDATE_SOURCES.items()}}
    with open('candidates.json','w',encoding='utf-8') as handle:json.dump(document,handle,ensure_ascii=False,indent=2)
    return out

import collections, urllib3
urllib3.disable_warnings()
FAIL = collections.Counter()
HLS_HINT = set()
NOPROXY = requests.Session(); NOPROXY.trust_env = False   # 测速必须直连, 不能走你电脑上的 VPN/代理
NOPROXY.verify = False
class NonPublicStream(requests.RequestException): pass
class PublicStreamAdapter(requests.adapters.HTTPAdapter):
    def send(self,request,**kwargs):
        if not public_stream_url(request.url):raise NonPublicStream('Non-public or credentialed endpoint excluded')
        return super().send(request,**kwargs)
NOPROXY.mount('http://',PublicStreamAdapter())
NOPROXY.mount('https://',PublicStreamAdapter())

def test(url):
    for _ in range(2):                       # 失败重试一次, 减少偶发超时误杀
        r = _test(url)
        if r is not None: return r
    return None

def _test(url):
    """返回 速度得分(越小越流畅), 失败返回 None"""
    try:
        if not public_stream_url(url):
            FAIL['非公开/账号线路未处理'] += 1;return None
        path=url.split("?")[0].lower()
        if path.endswith(('.mp4','.m4v','.mov','.mp3','.mkv','.avi','.webm')):
            FAIL['静态媒体文件'] += 1; return None
        if 'youtube.com/' in path or 'youtu.be/' in path:
            FAIL['网页链接非直播媒体'] += 1; return None
        if ".m3u8" in path or url in HLS_HINT:
            r = NOPROXY.get(url, headers=UA, timeout=TIMEOUT); r.raise_for_status(); url = r.url
            lines = [l for l in r.text.splitlines() if l.strip()]
            if any(l.startswith("#EXT-X-STREAM-INF") for l in lines):      # master -> 取第一个子流
                sub = urljoin(url, next(l for l in lines if not l.startswith("#")))
                r = NOPROXY.get(sub, headers=UA, timeout=TIMEOUT); r.raise_for_status(); url = r.url
                lines = [l for l in r.text.splitlines() if l.strip()]
            if not r.text.lstrip("\ufeff \r\n").startswith("#EXTM3U"):
                FAIL['非HLS播放清单'] += 1; return None
            if any(l.startswith('#EXT-X-KEY:') and 'METHOD=NONE' not in l for l in lines):
                FAIL['加密清单未处理'] += 1; return None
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
            content_type=r.headers.get('Content-Type','').lower()
            if 'mpegurl' in content_type or '.m3u8' in r.url.split('?')[0].lower():
                target=r.url;HLS_HINT.add(target);r.close();return _test(target)
            for c in r.iter_content(65536):
                if n == 0 and c.lstrip().startswith(b'#EXTM3U'):
                    HLS_HINT.add(url);r.close();return _test(url)
                if n == 0 and ('text/html' in content_type or 'application/json' in content_type):
                    FAIL['网页/JSON错误响应'] += 1;return None
                n += len(c)
                if time.time() - t0 > 4: break
        el = time.time() - t0
        if n / el > 180000 and el > 2.5: return 1 / (n / el / 250000)   # >1.5Mbps
        FAIL['直连流速度不够'] += 1; return None
    except Exception as e:
        key = '非公开/账号线路未处理' if isinstance(e,NonPublicStream) else ('HTTP ' + str(e.response.status_code)) if isinstance(e, requests.HTTPError) and e.response is not None else '连接失败/超时/' + type(e).__name__
        FAIL[key] += 1
        return None

def main():
    if '--test-candidates' in sys.argv:
        candidate_path=sys.argv[sys.argv.index('--test-candidates')+1]
        with open(candidate_path,encoding='utf-8') as handle:cached=json.load(handle)
        items=cached['items']
        CANDIDATE_SOURCES.update({u:set(ids) for u,ids in cached.get('provenance',{}).items()})
        SOURCE_STATUS.extend(cached.get('sources',[]))
    else:
        items=fetch_sources()
    if '--fetch-only' in sys.argv:
        print('候选已保存:',len(items),flush=True);return
    print("待测线路:", len(items))
    good = {}
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        futs = {ex.submit(test, u): (g, n, u) for g, n, u in items}
        completed=0
        for f in cf.as_completed(futs):
            completed+=1
            if completed%50==0 or completed==len(items):print('测速进度:',completed,'/',len(items),flush=True)
            s = f.result()
            if s is not None:
                g, n, u = futs[f]; good.setdefault((g, n), []).append((s, u))
    order = {"央视": 0, "卫视": 1, "港澳台": 2, "国际新闻": 3, "原收藏": 4}
    def sortkey(k):
        m = re.search(r"CCTV-?(\d+)(\+?)", k[1]); 
        return (order[k[0]], int(m.group(1)) if m else 99, k[1])
    lines = ["#EXTM3U"]
    source_urls={record['id']:record['url'] for record in SOURCE_STATUS}
    def preference(item):
        score,url=item
        labels=CANDIDATE_SOURCES.get(url,set())
        operator=any('jiangsu-mobile' in source_urls.get(label,'') for label in labels)
        ipv6=url.startswith('http://[') or url.startswith('https://[')
        return (ipv6,not operator,score)
    for (g, n) in sorted(good, key=sortkey):
        for s, u in sorted(good[(g, n)],key=preference)[:KEEP_PER_CHANNEL]:
            lines += [f'#EXTINF:-1 tvg-name="{n}" group-title="{g}",{n}', u]
    open("live.m3u", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    with open('passed-lines.json','w',encoding='utf-8') as handle:
        json.dump([{'group':g,'name':n,'score':score,'url':url} for (g,n),values in good.items() for score,url in sorted(values)],handle,ensure_ascii=False,indent=2)
    print(f"完成: {len(good)} 个频道可用 -> live.m3u")
    print("失败原因统计:", dict(FAIL))
    want = [CCTV_NAMES[k] for k in CCTV_NAMES] + [p + "卫视" for p in PROVINCES]
    print("国际新闻已通过:", sorted(n for (g, n) in good if g == "国际新闻"))
    miss = [w for w in want if ("央视", w) not in good and ("卫视", w) not in good]
    print("仍缺失:", miss)

if __name__ == "__main__":
    main()
