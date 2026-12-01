#!/usr/bin/env python3
import argparse,ipaddress,collections,concurrent.futures,json,os,pathlib,re,subprocess,time,urllib.parse

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--directory',default='.');ap.add_argument('--ffmpeg',required=True);args=ap.parse_args()
 base=pathlib.Path(args.directory);all_rows=json.loads((base/'passed-lines.json').read_text());cached=json.loads((base/'candidates.json').read_text()) if (base/'candidates.json').exists() else {}
 source_url={x['id']:x['url'] for x in cached.get('sources',[])};provenance=cached.get('provenance',{})
 selected=[];name=None;group=None
 for l in (base/'live.m3u').read_text().splitlines():
  if l.startswith('#EXTINF'):
   name=l.rsplit(',',1)[1];group=re.search('group-title="([^"]+)"',l)[1]
  elif name and l and not l.startswith('#'):selected.append((group,name,l));name=None
 preferred={row:i for i,row in enumerate(selected)}
 groups=collections.defaultdict(list)
 for row in all_rows:groups[(row['group'],row['name'])].append(row)
 def preference(row):
  u=row['url'];operator=any('jiangsu-mobile' in source_url.get(s,'') for s in provenance.get(u,[]))
  v6=bool(urllib.parse.urlsplit(u).hostname and ':' in urllib.parse.urlsplit(u).hostname)
  return (v6,not operator,preferred.get((row['group'],row['name'],u),99999),row['score'])
 results=[];retained=[];start=time.monotonic()
 def check(row):
  parsed=urllib.parse.urlsplit(row['url']);host=(parsed.hostname or '').lower()
  denied=host=='localhost' or host.endswith('.local') or host.endswith('.localhost') or bool(parsed.username or parsed.password)
  try:denied=denied or not ipaddress.ip_address(host).is_global
  except ValueError:pass
  if denied:return dict(row,decoded=False,seconds=0,errors=['non-public endpoint excluded'])
  cmd=[args.ffmpeg,'-nostdin','-hide_banner','-loglevel','info','-rw_timeout','8000000','-user_agent','Mozilla/5.0 (AppleTV; tvOS) AppleWebKit/605.1.15','-i',row['url'],'-map','0:v:0','-map','0:a:0','-t','1','-f','null','-']
  begin=time.monotonic()
  try:
   p=subprocess.run(cmd,capture_output=True,timeout=25)
   text=p.stderr.decode(errors='replace');frames=[int(x) for x in re.findall(r'frame=\s*(\d+)',text)]
   audio=re.findall(r'audio:\s*([\d.]+)(?:[kKmMgG]i?B|bytes)',text)
   ok=p.returncode==0 and 'Video:'in text and 'Audio:'in text and max(frames or [0])>0 and any(float(x)>0 for x in audio)
   service_names=re.findall(r'service_name\s*:\s*(.+)',text)
   mismatch=False
   if row['name'].startswith('CCTV-'):
    expected=re.search(r'CCTV-(\d+)(\+?)',row['name'])
    for service in service_names:
     actual=re.search(r'CCTV[ -]?(\d+)(\+?)',service,re.I)
     if actual and expected and actual.groups()!=expected.groups():mismatch=True
   elif row['group']=='卫视':
    known=[name for group,name in groups if group=='卫视']
    for service in service_names:
     service=service.replace('上海卫视','东方卫视').replace('福建卫视','东南卫视')
     actual=next((name for name in sorted(known,key=len,reverse=True) if name in service),None)
     if actual and actual!=row['name']:mismatch=True
   if mismatch:ok=False
   errors=[re.sub(r'https?://\S+','<URL>',line).strip() for line in text.splitlines() if any(w in line.lower() for w in ['error','failed','invalid','timed out','not found','403','404','unreachable','refused','matches no streams'])]
   if mismatch:errors.append('channel service metadata mismatch')
   return dict(row,decoded=ok,service_names=service_names,frames=max(frames or [0]),audio_output=audio,seconds=round(time.monotonic()-begin,2),exit_code=p.returncode,errors=errors[-4:])
  except subprocess.TimeoutExpired:return dict(row,decoded=False,seconds=round(time.monotonic()-begin,2),errors=['decode timeout (25 seconds)'])
 def channel(task):
  key,rows=task;checks=[];good=[]
  for row in sorted(rows,key=preference):
   result=check(row)
   if not result['decoded'] and 'channel service metadata mismatch' not in result.get('errors',[]):
    from offline_media_check import check as offline_check
    fallback=offline_check(row,args.ffmpeg,base)
    fallback['direct_errors']=result.get('errors',[])
    result=fallback
   checks.append(result)
   if result['decoded']:good.append(row)
   if len(good)>=3:break
  return key,checks,good
 with concurrent.futures.ThreadPoolExecutor(4) as ex:
  futures=[ex.submit(channel,task) for task in groups.items()]
  for future in concurrent.futures.as_completed(futures):
   key,checks,good=future.result();results.extend(checks);retained.extend(good)
   (base/'decode-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
   (base/'decoded-passed-lines.json').write_text(json.dumps(retained,ensure_ascii=False,indent=2))
   print('解码检查:',key[0],key[1],'保留',len(good),'尝试',len(checks),flush=True)
 order={'央视':0,'卫视':1,'港澳台':2,'国际新闻':3,'原收藏':4}
 def sortkey(row):
  m=re.search(r'CCTV-?(\d+)(\+?)',row['name']);return(order[row['group']],int(m[1]) if m else 99,row['name'],preference(row))
 lines=['#EXTM3U']
 for row in sorted(retained,key=sortkey):
  lines.extend([f'#EXTINF:-1 tvg-name="{row["name"]}" group-title="{row["group"]}",{row["name"]}',row['url']])
 if not retained:raise RuntimeError('No decoded streams; retaining previously published playlist')
 (base/'live.m3u').rename(base/'speed-only-live.m3u')
 (base/'live.m3u').write_text('\n'.join(lines)+'\n')
 print('解码完成:',len({(x['group'],x['name']) for x in retained}),'频道',len(retained),'线路；耗时',round(time.monotonic()-start,1),'秒',flush=True)
if __name__=='__main__':main()
