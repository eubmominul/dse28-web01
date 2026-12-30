import csv, json, os, re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
BASES = ["https://www.dse.com.bd/","https://www.dse.com.bd/company-listing","https://www.dse.com.bd/company/listing","https://www.dse.com.bd/companies","https://www.dse.com.bd/company-information","https://www.dse.com.bd/psi","https://www.dse.com.bd/disclosures","https://www.dse.com.bd/auditor-opinion"]
S = requests.Session()
S.headers.update({"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36","Accept":"text/html,application/xhtml+xml"})
os.makedirs("research_output", exist_ok=True)

def get_page(url):
    try:
        r=S.get(url,timeout=30,allow_redirects=True)
        ct=r.headers.get("content-type","")
        if r.status_code!=200 or ("html" not in ct and "<html" not in r.text[:500].lower()):
            return {"requested_url":url,"final_url":r.url,"http_status":r.status_code,"content_type":ct,"title":"","page_chars":len(r.content),"text":"","links":[],"error":""}
        soup=BeautifulSoup(r.text,"html.parser")
        title=soup.title.get_text(" ",strip=True) if soup.title else ""
        links=[]
        for a in soup.select("a[href]"):
            href=urljoin(r.url,a.get("href",""))
            label=" ".join(a.get_text(" ",strip=True).split())
            if href.startswith("http"):
                links.append({"label":label[:200],"url":href,"host":(urlparse(href).hostname or "").lower()})
        text=" ".join(soup.stripped_strings)
        return {"requested_url":url,"final_url":r.url,"http_status":r.status_code,"content_type":ct,"title":title[:250],"page_chars":len(r.text),"text":text,"links":links,"error":""}
    except Exception as e:
        return {"requested_url":url,"final_url":"","http_status":0,"content_type":"","title":"","page_chars":0,"text":"","links":[],"error":type(e).__name__+": "+str(e)[:180]}

def main():
    stamp=datetime.now(timezone.utc).isoformat()
    landing=[get_page(u) for u in BASES]
    profiles=[]
    all_links=[]
    for ticker in TICKERS:
        p=get_page("https://www.dse.com.bd/company/"+ticker)
        text=p["text"]
        relevant=[]
        for x in p["links"]:
            host=x["host"]
            label=x["label"].lower()
            url=x["url"].lower()
            if host.endswith("dse.com.bd") or any(k in label+" "+url for k in ["financial","report","annual","statement","disclosure","psi","investor","download","auditor"]):
                relevant.append(x)
        pdfs=[x for x in p["links"] if ".pdf" in x["url"].lower()]
        record={"ticker":ticker,"profile_url":p["final_url"],"http_status":p["http_status"],"page_chars":p["page_chars"],"title":p["title"],"company_name_match":ticker.lower() in text.lower(),"financial_tab_present":"Financials" in text,"disclosures_tab_present":"Disclosures" in text,"financial_statement_link_count":sum(1 for x in p["links"] if "financial" in x["label"].lower() or "statement" in x["label"].lower()),"pdf_link_count":len(pdfs),"pdf_links":pdfs[:20],"relevant_links":relevant[:35],"error":p["error"]}
        profiles.append(record)
        for x in relevant:
            all_links.append({"ticker":ticker,"label":x["label"],"url":x["url"],"host":x["host"]})
    with open("research_output/dse_company_profile_inventory.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"profiles":profiles,"official_issuer_links":all_links,"financial_data_modified":False},f,ensure_ascii=False,indent=2)
    with open("research_output/dse_company_profile_inventory.csv","w",newline="",encoding="utf-8-sig") as f:
        fields=["ticker","profile_url","http_status","page_chars","title","company_name_match","financial_tab_present","disclosures_tab_present","financial_statement_link_count","pdf_link_count","error"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for p in profiles: w.writerow({k:p.get(k,"") for k in fields})
    with open("research_output/dse_official_page_probe.csv","w",newline="",encoding="utf-8-sig") as f:
        fields=["requested_url","final_url","http_status","content_type","title","page_chars","link_count","pdf_links","error"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for p in landing:
            w.writerow({"requested_url":p["requested_url"],"final_url":p["final_url"],"http_status":p["http_status"],"content_type":p["content_type"],"title":p["title"],"page_chars":p["page_chars"],"link_count":len(p["links"]),"pdf_links":sum(1 for x in p["links"] if ".pdf" in x["url"].lower()),"error":p["error"]})
    summary={"result":"DSE28 OFFICIAL PROFILE & ISSUER LINK DISCOVERY COMPLETED","dse_landing_pages_tested":len(landing),"company_profiles_tested":len(profiles),"company_profiles_http_200":sum(1 for p in profiles if p["http_status"]==200),"financial_tabs_found":sum(1 for p in profiles if p["financial_tab_present"]),"disclosure_tabs_found":sum(1 for p in profiles if p["disclosures_tab_present"]),"issuer_financial_statement_links":sum(1 for x in all_links if "financial" in x["label"].lower() or "statement" in x["label"].lower()),"company_profile_pdf_links":sum(p["pdf_link_count"] for p in profiles),"financial_data_modified":False,"note":"Official DSE company profiles and issuer links inventoried only; no financial values written or verified."}
    print(json.dumps(summary,indent=2),flush=True)

if __name__=="__main__": main()
