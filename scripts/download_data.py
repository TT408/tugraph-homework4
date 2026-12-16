"""Download the 11 resources linked by the official DATA.GOV.HK MTR dataset."""
import concurrent.futures
import csv
import hashlib
import io
import json
from pathlib import Path
from datetime import datetime,timezone
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
FILES=['mtr_lines_and_stations.csv','mtr_lines_fares.csv','airport_express_fares.csv',
       'light_rail_fares.csv','mtr_bus_fares.csv','intercity_passenger_services.csv',
       'barrier_free_facility_category.csv','barrier_free_facilities.csv',
       'light_rail_routes_and_stops.csv','mtr_bus_routes.csv','mtr_bus_stops.csv']


def fetch(name):
    url=('https://opendata.mtr.com.hk/doc/' if name.endswith('.zip') else 'https://opendata.mtr.com.hk/data/')+name
    path=ROOT/'data/raw'/name
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if not path.exists():
        with opener.open(url,timeout=40) as response:data=response.read()
        if not data:raise ValueError('Empty download: '+name)
        path.write_bytes(data)
    data=path.read_bytes()
    entry=dict(file=name,url=url,downloaded_utc=datetime.now(timezone.utc).isoformat(),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    if name.endswith('.csv'):
        for encoding in ('utf-8-sig','utf-16','big5','cp950'):
            try:text=data.decode(encoding);break
            except UnicodeDecodeError:continue
        else:raise ValueError('Unknown encoding: '+name)
        if text.lstrip().lower().startswith(('<html','<!doctype')):raise ValueError('HTML returned instead of CSV: '+name)
        rows=list(csv.reader(io.StringIO(text),strict=True))
        assert rows,'No CSV rows'
        header=rows[0];body=[row for row in rows[1:] if any(c.strip() for c in row)]
        widths={len(row) for row in body}
        counts={field:sum(i>=len(row) or not row[i].strip() for row in body) for i,field in enumerate(header)}
        entry.update(encoding=encoding,columns=header,records=len(body),row_widths=sorted(widths),
                     missing=counts,exact_duplicate_rows=len(body)-len(set(map(tuple,body))),preview=body[:2])
    return entry


def main():
    results=[];errors=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures={pool.submit(fetch,name):name for name in FILES+['DataDictionary.zip']}
        for future in concurrent.futures.as_completed(futures):
            name=futures[future]
            try:
                entry=future.result();results.append(entry)
                print(json.dumps(entry,ensure_ascii=False),flush=True)
            except Exception as exc:
                errors.append(dict(file=name,error_type=type(exc).__name__,message=str(exc)))
                print(json.dumps(errors[-1],ensure_ascii=False),flush=True)
    output=dict(official_dataset='https://data.gov.hk/sc-data/dataset/mtr-data-routes-fares-barrier-free-facilities',files=sorted(results,key=lambda x:x['file']),errors=errors,
                total_csv_records=sum(r.get('records',0) for r in results),csv_files_downloaded=sum(r['file'].endswith('.csv') for r in results))
    (ROOT/'results/download_manifest.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    if errors:raise SystemExit(1)


if __name__=='__main__':main()
