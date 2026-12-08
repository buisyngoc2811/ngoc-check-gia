import json, datetime, time, re
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlparse, urljoin
import requests
from bs4 import BeautifulSoup

BASE = 'https://fptshop.com.vn'
BRANDS = {'samsung':'Samsung','oppo':'OPPO','xiaomi':'Xiaomi'}
session = requests.Session()
session.headers.update({'User-Agent':'NgocCheckGia/1.1','Accept':'text/html,application/xhtml+xml','Accept-Language':'vi-VN,vi;q=0.9'})
blocked = set()

def fetch(url):
    time.sleep(3)
    r = session.get(url, timeout=45)
    r.raise_for_status()
    return BeautifulSoup(r.text, 'html.parser')

def walk(x):
    if isinstance(x, dict):
        yield x
        for v in x.values(): yield from walk(v)
    elif isinstance(x, list):
        for v in x: yield from walk(v)

def objects(s):
    for script in s.select('script[type="application/ld+json"], script#__NEXT_DATA__'):
        try: yield from walk(json.loads(script.get_text()))
        except (ValueError, TypeError): continue

def product_url(raw):
    u = urlparse(urljoin(BASE, raw)); p = u.path.rstrip('/'); slug = p.split('/')[-1].lower()
    if u.hostname != 'fptshop.com.vn' or not p.startswith('/dien-thoai/') or p.count('/') != 2: return None
    for key, b in BRANDS.items():
        if slug.startswith(key+'-') or (key=='xiaomi' and slug.startswith(('redmi-','poco-'))): return BASE+p,b
    return None

def record_error(errors, url, brand, e):
    errors.append({'url':url,'error':str(e)})
    if isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code in (403,429):
        blocked.add(brand)

def discover():
    found = {}; errors = []
    for key,b in BRANDS.items():
        for page in range(1,21):
            url = f'{BASE}/dien-thoai/{key}' + (f'?page={page}' if page>1 else '')
            try:
                s = fetch(url)
                candidates = [a.get('href','') for a in s.select('a[href]')]
                candidates += [v for obj in objects(s) for k,v in obj.items() if k in ('url','href') and isinstance(v,str)]
                batch = dict(x for raw in candidates if (x:=product_url(raw)) and x[1]==b)
                new = set(batch)-set(found); found.update(batch)
                if not new:
                    if page==1: errors.append({'url':url,'error':'Không tìm thấy mã sản phẩm trong trang danh mục'})
                    break
            except Exception as e:
                record_error(errors,url,b,e); break
    return found,errors

def amount(x):
    try:
        n=int(float(x)); return n if n>0 else None
    except (ValueError,TypeError,OverflowError): return None

def scrape(url,brand):
    s=fetch(url); rows={}; variants={}
    for a in s.select('a[href]'):
        x=product_url(a.get('href',''))
        if x and x[1]==brand and re.search(r'\b\d+\s*(GB|TB)\b',a.get_text(' ',strip=True),re.I): variants[x[0]]=brand
    for p in objects(s):
        t=p.get('@type',[]); t=[t] if isinstance(t,str) else t
        if not isinstance(t,list) or 'Product' not in t: continue
        offers=p.get('offers',[]); offers=[offers] if isinstance(offers,dict) else offers
        if not isinstance(offers,list): continue
        for o in offers:
            if not isinstance(o,dict): continue
            price=amount(o.get('price')); currency=o.get('priceCurrency','VND')
            if not price or currency!='VND': continue
            sku=str(o.get('sku') or p.get('sku') or ''); name=p.get('name') or url.split('/')[-1]
            key=url+('#'+sku if sku else '')
            if key in rows and rows[key]['price']!=price: raise ValueError('Nhiều giá không phân biệt được mã SKU')
            original=amount(o.get('listPrice') or p.get('listPrice'))
            promo=o.get('promotion') or p.get('promotion'); promo=promo if isinstance(promo,str) else None
            rows[key]={'name':name,'brand':brand,'price':price,'url':key,'source':url,'sku':sku,'list':original,'promo':promo,'checked_at':datetime.datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).isoformat()}
    if not rows: raise ValueError('Không tìm thấy giá bán VND theo Product/Offer')
    return rows,variants

def load(path, default):
    p=Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default

def save(path,obj):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(p)

def main():
    day=datetime.datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date().isoformat()
    history=load('data/history.json',{}); previous=load('products.json',[])
    found,errors=discover(); discovered=len(found); queue=dict(found)
    for p in previous: queue.setdefault(p['url'].split('#')[0],p['brand'])
    rows={}; visited=set()
    while queue and len(visited)<600:
        url,brand=queue.popitem()
        if url in visited or brand in blocked: continue
        visited.add(url)
        try:
            result,variants=scrape(url,brand); rows.update(result)
            queue.update({u:b for u,b in variants.items() if u not in visited})
        except Exception as e: record_error(errors,url,brand,e)
    if queue: errors.append({'url':BASE,'error':'Chạm giới hạn 600 trang; danh sách chưa đầy đủ'})
    catalog={p['url']:p for p in previous}
    catalog.update({k:{'url':k,'brand':r['brand']} for k,r in rows.items()})
    today=history.get(day,{})
    today.update(rows); history[day]=today
    save('products.json',list(catalog.values())); save('data/history.json',history)
    save('data/status.json',{'day':day,'count':len(today),'fresh_count':len(rows),'discovered':discovered,'errors':errors,'blocked_brands':sorted(blocked),'complete':False})
    print(f'{day}: {len(rows)} giá mới, {len(today)} giá trong ngày, {len(errors)} lỗi')

if __name__=='__main__': main()
