import csv, json, os
from datetime import datetime, timezone
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
BASES = ["https://www.dse.com.bd/","https://www.dse.com.bd/company-listing","https://www.dse.com.bd/company/listing","https://www.dse.com.bd/companies","https://www.dse.com.bd/company-information","https://www.dse.com.bd/psi","https://www.dse.com.bd/disclosures","https://www.dse.com.bd/auditor-opinion","https://www.dsebd.org/company_listing.php"]
S = requests.Session()
S.headers.update({"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Accept":"text/html,application/xhtml+xml"})
os.makedirs("research_output", exist_ok=True)

def fetch(url):
    try:
        r=S.get(url,timeout=25,allow_redirects=True)
        ct=r.headers.get("content-type","")
        if r.status_code==200 and ("html" in ct or "<html" in r.text[:500].lower()):
            soup=BeautifulSoup(r.text,"html.parser")
            title=soup.title.get_text(" ",strip=True) if soup.title else ""
            links=[]
            for a in soup.select("a[href]"):
                href=urljoin(r.url,a.get("href",""))
                label=" ".join(a.get_text(" ",strip=True).split())
                if href.startswith("http"): links.append({"label":label[:180],"url":href})
            text=" ".join(soup.stripped_strings)
            return {"requested_url":url,"final_url":r.url,"http_status":r.status_code,"content_type":ct,"title":title[:250],"page_chars":len(r.text),"text_sample":text[:1200],"links":links,"error":""}
        return {"requested_url":url,"final_url":r.url,"http_status":r.status_code,"content_type":ct,"title":"","page_chars":len(r.content),"text_sample":r.text[:300] if "text" in ct else "","links":[],"error":""}
    except Exception as e:
        return {"requested_url":url,"final_url":"","http_status":0,"content_type":"","title":"","page_chars":0,"text_sample":"","links":[],"error":type(e).__name__+": "+str(e)[:180]}

def main():
    stamp=datetime.now(timezone.utc).isoformat()
    pages=[fetch(u) for u in BASES]
    all_links=[]
    for p in pages:
        for x in p["links"]: all_links.append(dict(x,discovered_on=p["final_url"] or p["requested_url"]))
    ticker_hits=[]
    for ticker in TICKERS:
        hits=[x for x in all_links if ticker.lower() in (x["label"]+" "+x["url"]).lower()]
        ticker_hits.append({"ticker":ticker,"dse_link_hits":len(hits),"links":hits[:12]})
    legacy=[fetch("https://www.dsebd.org/displayCompany.php?name="+ticker) for ticker in TICKERS]
    def compact(p):
        q={k:v for k,v in p.items() if k!="links"}
        q["links"]=p["links"][:250]
        return q
    with open("research_output/dse_official_page_probe.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"pages":[compact(p) for p in pages],"ticker_link_hits":ticker_hits,"legacy_company_profiles":[compact(p) for p in legacy]},f,ensure_ascii=False,indent=2)
    with open("research_output/dse_official_page_probe.csv","w",newline="",encoding="utf-8-sig") as f:
        fields=["requested_url","final_url","http_status","content_type","title","page_chars","link_count","ticker_matches","pdf_links","error"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for p in pages+legacy:
            links=p["links"]
            w.writerow({"requested_url":p["requested_url"],"final_url":p["final_url"],"http_status":p["http_status"],"content_type":p["content_type"],"title":p["title"],"page_chars":p["page_chars"],"link_count":len(links),"ticker_matches":sum(1 for t in TICKERS if any(t.lower() in (x["label"]+" "+x["url"]).lower() for x in links)),"pdf_links":sum(1 for x in links if ".pdf" in x["url"].lower()),"error":p["error"]})
    summary={"result":"DSE28 DIRECT OFFICIAL SOURCE PROBE COMPLETED","dse_pages_tested":len(pages),"legacy_profiles_tested":len(legacy),"http_200_pages":sum(1 for p in pages+legacy if p["http_status"]==200),"ticker_links_found":sum(1 for x in ticker_hits if x["dse_link_hits"]),"pdf_links_found":sum(1 for p in pages+legacy for x in p["links"] if ".pdf" in x["url"].lower()),"financial_data_modified":False,"note":"Discovery diagnostics only; no candidate values extracted or workbook data changed."}
    print(json.dumps(summary,indent=2),flush=True)

if __name__=="__main__": main()
