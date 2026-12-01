import pathlib,requests,re,time,tempfile,subprocess,urllib.parse,ipaddress,urllib3
urllib3.disable_warnings()
UA={'User-Agent':'Mozilla/5.0 (AppleTV; tvOS) AppleWebKit/605.1.15'}

def public(url):
 try:
  p=urllib.parse.urlsplit(url);h=(p.hostname or '').lower()
  if not h or h=='localhost' or h.endswith(('.localhost','.local')) or p.username or p.password:return False
  try:return ipaddress.ip_address(h).is_global
  except ValueError:return True
 except ValueError:return False
class Adapter(requests.adapters.HTTPAdapter):
 def send(self,request,**kwargs):
  if not public(request.url):raise requests.RequestException('Non-public endpoint excluded')
  return super().send(request,**kwargs)

def check(row,ffmpeg,folder):
 started=time.monotonic();events=[];s=requests.Session();s.trust_env=False;s.verify=False;s.mount('http://',Adapter());s.mount('https://',Adapter())
 def get(url,cap=16*1024*1024):
  with s.get(url,headers={'User-Agent':row.get('user_agent',UA['User-Agent'])},timeout=8,stream=True) as r:
   r.raise_for_status();chunks=[];size=0
   for chunk in r.iter_content(65536):
    chunks.append(chunk);size+=len(chunk)
    if size>cap:raise ValueError('Media response exceeds QA cap')
    if time.monotonic()-started>40:raise TimeoutError('Media QA deadline')
   b=b''.join(chunks);events.append({'status':r.status_code,'bytes':len(b)});return b,r.url
 try:
  body,base=get(row['url'],2*1024*1024)
  if not body.lstrip().startswith(b'#EXTM3U'):raise ValueError('Not an HLS playlist')
  for depth in range(3):
   text=body.decode('utf-8-sig',errors='replace');lines=[l.strip() for l in text.splitlines() if l.strip()]
   if any(l.startswith('#EXT-X-KEY:') and 'METHOD=NONE' not in l for l in lines):raise ValueError('Encrypted playlist excluded')
   if '#EXT-X-ENDLIST' in lines:raise ValueError('Ended/static playlist excluded')
   if not any(l.startswith('#EXT-X-STREAM-INF:') for l in lines):break
   sub=next(l for l in lines if not l.startswith('#'));body,base=get(urllib.parse.urljoin(base,sub),2*1024*1024)
  init=b'';segments=[]
  for l in lines:
   if l.startswith('#EXT-X-MAP:'):
    m=re.search(r'URI="([^"]+)"',l)
    if m:init,_=get(urllib.parse.urljoin(base,m[1]))
   elif not l.startswith('#'):segments.append(urllib.parse.urljoin(base,l))
  if len(segments)<2:raise ValueError('Not enough HLS segments')
  payload=bytearray(init)
  for url in segments[-3:-1]:
   b,_=get(url)
   if b.lstrip().lower().startswith((b'<html',b'<!doctype',b'{"')):raise ValueError('HTML/JSON instead of video segment')
   payload.extend(b)
  with tempfile.TemporaryDirectory(prefix='media-qa-',dir=str(folder)) as temp:
   p=pathlib.Path(temp)/'sample.bin';p.write_bytes(payload)
   cmd=[ffmpeg,'-nostdin','-hide_banner','-loglevel','info','-i',str(p),'-map','0:v:0','-map','0:a:0','-t','1','-f','null','-']
   r=subprocess.run(cmd,capture_output=True,timeout=10);text=r.stderr.decode(errors='replace')
  frames=[int(x) for x in re.findall(r'frame=\s*(\d+)',text)];audio=re.findall(r'audio:\s*([\d.]+)(?:[kKmMgG]i?B|bytes)',text)
  decoded=r.returncode==0 and 'Video:'in text and 'Audio:'in text and max(frames or [0])>0 and any(float(x)>0 for x in audio)
  names=re.findall(r'service_name\s*:\s*(.+)',text);mismatch=False
  if row['name'].startswith('CCTV-'):
   expected=re.search(r'CCTV-(\d+)(\+?)',row['name'])
   for service in names:
    actual=re.search(r'CCTV[ -]?(\d+)(\+?)',service,re.I)
    if actual and expected and actual.groups()!=expected.groups():mismatch=True
  elif row['group']=='卫视':
   for service in names:
    service=service.replace('上海卫视','东方卫视').replace('福建卫视','东南卫视')
    for province in '北京 湖南 浙江 江苏 东方 上海 深圳 广东 山东 安徽 四川 湖北 河南 辽宁 黑龙江 天津 重庆 东南 贵州 江西 河北 云南 广西 甘肃 山西 陕西 吉林 海南 内蒙古 宁夏 青海 新疆 西藏 兵团 厦门 大湾区'.split():
     actual=province+'卫视'
     if actual in service and actual!=row['name']:mismatch=True
  errors=[]
  if mismatch:decoded=False;errors=['channel service metadata mismatch']
  elif not decoded:errors=['Downloaded media failed video/audio decoding']
  return dict(row,decoded=decoded,method='python-download-local-decode',frames=max(frames or [0]),audio_output=audio,service_names=names,seconds=round(time.monotonic()-started,2),errors=errors,events=events)
 except Exception as e:
  status=e.response.status_code if isinstance(e,requests.HTTPError) and e.response is not None else None
  return dict(row,decoded=False,method='python-download-local-decode',seconds=round(time.monotonic()-started,2),errors=[('HTTP '+str(status)) if status else str(e) if isinstance(e,(ValueError,TimeoutError)) else type(e).__name__],events=events)
