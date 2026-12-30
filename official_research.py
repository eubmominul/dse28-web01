import csv, io, json, os, re, time
from datetime import datetime, timezone
from urllib.parse import urlparse, quote
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
FIELDS = ["Annual EPS", "Annual NOCFPS"]
EXISTING = {("RENATA","Annual EPS"),("RENATA","Annual NOCFPS"),("DELTALIFE","Annual EPS"),("DELTALIFE","Annual NOCFPS"),("JAMUNAOIL","Annual NOCFPS")}
S = requests.Session()
S.headers.update({"User-Agent":"Mozilla/5.0 (compatible; DSE28Research/1.0)"})

def search_web(query, limit=8):
    """Collect actual result links; ignore search-engine feedback/challenge pages."""
    out=[]
    seen=set()
    providers=[
        ("https://www.google.com/search?q=", "google"),
        ("https://html.duckduckgo.com/html/?q=", "duckduckgo"),
        ("https://www.bing.com/search?q=", "bing"),
    ]
    blocked=("google.com","duckduckgo.com","bing.com","microsoft.com")
    for base,provider in providers:
        try:
            r=S.get(base+quote(query),timeout=25)
            if r.status_code != 200:
                continue
            soup=BeautifulSoup(r.text,"html.parser")
            if provider=="google":
                anchors=soup.select("div.MjjYud a[href], a[href]")
            elif provider=="duckduckgo":
                anchors=soup.select("a.result__a[href]")
            else:
                anchors=soup.select("li.b_algo h2 a[href]")
            for a in anchors:
                u=a.get("href","").strip()
                title=" ".join(a.get_text(" ",strip=True).split())
                host=(urlparse(u).hostname or "").lower()
                if not u.startswith("http") or not title or not host:
                    continue
                if any(host==d or host.endswith("."+d) for d in blocked):
                    continue
                if "feedback" in u.lower() or "support.google" in host:
                    continue
                if u in seen:
                    continue
                seen.add(u)
                out.append({"title":title[:250],"url":u})
                if len(out)>=limit:
                    return out[:limit]
        except Exception as exc:
            print("Search provider issue",provider,type(exc).__name__,flush=True)
    return out[:limit]
def domain_class(url):
    host=(urlparse(url).hostname or "").lower()
    if host.endswith("dsebd.org"): return "DSE_OFFICIAL_DOMAIN"
    if host.endswith("sec.gov.bd"): return "REGULATOR_DOMAIN"
    return "UNCONFIRMED_COMPANY_DOMAIN"

def pdf_pages(url):
    try:
        r=S.get(url,timeout=45)
        if r.status_code!=200 or (not r.content.startswith(b"%PDF") and "pdf" not in r.headers.get("Content-Type","").lower()) or len(r.content)>35000000: return None
        reader=PdfReader(io.BytesIO(r.content))
        return [(i+1,p.extract_text() or "") for i,p in enumerate(reader.pages[:250])]
    except Exception: return None

def candidates(pages, field):
    pats = [r"earnings\s+per\s+share\s*\(?eps\)?",r"\beps\b.{0,40}(?:basic|annual|year)",r"basic\s+earnings\s+per\s+share"] if field=="Annual EPS" else [r"net\s+operating\s+cash\s+flow\s+per\s+share",r"\bnocfps\b",r"net\s+cash\s+flows?\s+from\s+operating\s+activities\s+per\s+share"]
    hits=[]
    for pn,txt in pages:
        for pat in pats:
            for m in re.finditer(pat,txt,re.I):
                snip=txt[max(0,m.start()-180):min(len(txt),m.end()+240)]
                nums=re.findall(r"(?<![A-Za-z])[-(]?\s*\d[\d,]*(?:\.\d+)?\s*\)?",snip)
                vals=[]
                for n in nums:
                    try:
                        v=float(n.replace(",","").replace(" ","").replace("(","-").replace(")",""))
                        if abs(v)<1000000: vals.append(v)
                    except ValueError: pass
                if vals: hits.append({"page":pn,"value":vals[-1],"evidence":snip[:500]})
    return hits[:8]

def main():
    os.makedirs("research_output",exist_ok=True)
    stamp=datetime.now(timezone.utc).isoformat()
    tasks=[]; inventory=[]; counts={}
    for ticker in TICKERS:
        print("Searching",ticker,flush=True)
        links=search_web(f'"{ticker}" Bangladesh annual report 2025 2026 pdf',8)+search_web(f'site:dsebd.org "{ticker}" annual report pdf',8)
        uniq=[]; seen=set()
        for x in links:
            if x["url"] not in seen: uniq.append(x); seen.add(x["url"])
        pdfs=[]
        for x in [z for z in uniq if ".pdf" in z["url"].lower()][:5]:
            pages=pdf_pages(x["url"])
            if pages is not None: pdfs.append({"title":x["title"],"url":x["url"],"class":domain_class(x["url"]),"pages":pages})
            time.sleep(.4)
        for x in uniq:
            inventory.append({"ticker":ticker,"title":x["title"],"url":x["url"],"source_domain_class":domain_class(x["url"]),"pdf_downloaded":any(p["url"]==x["url"] for p in pdfs)})
        for field in FIELDS:
            if (ticker,field) in EXISTING: continue
            hits=[]
            for src in pdfs:
                for h in candidates(src["pages"],field):
                    hits.append({"value":h["value"],"page":h["page"],"evidence":h["evidence"],"url":src["url"],"title":src["title"],"class":src["class"]})
            status="CANDIDATE_NEEDS_HUMAN_REVIEW" if hits else ("PDF_FOUND_NO_CLEAR_VALUE" if pdfs else "SOURCE_NOT_LOCATED")
            tasks.append({"ticker":ticker,"field":field,"candidate_value":hits[0]["value"] if hits else "","period":"","basis":"UNCONFIRMED","source_type":"PDF_CANDIDATE" if pdfs else "","source_url":hits[0]["url"] if hits else (pdfs[0]["url"] if pdfs else ""),"source_domain_class":hits[0]["class"] if hits else "","page_reference":hits[0]["page"] if hits else "","evidence":hits[0]["evidence"] if hits else "","verification_status":status,"checked_at_utc":stamp,"notes":"Automated candidate only. Confirm report period, consolidated/standalone basis and exact statement before marking verified."})
        time.sleep(.8)
    with open("research_output/official_verification_candidates.csv","w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(tasks[0].keys())); w.writeheader(); w.writerows(tasks)
    with open("research_output/source_inventory.csv","w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=["ticker","title","url","source_domain_class","pdf_downloaded"]); w.writeheader(); w.writerows(inventory)
    with open("research_output/official_verification_candidates.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"expected_checks":51,"processed_checks":len(tasks),"verified_records":0,"results":tasks},f,ensure_ascii=False,indent=2)
    summary={"result":"DSE28 OFFICIAL RESEARCH DISCOVERY COMPLETED","tickers_processed":len(TICKERS),"expected_checks":51,"checks_processed":len(tasks),"candidate_needs_review":sum(x["verification_status"]=="CANDIDATE_NEEDS_HUMAN_REVIEW" for x in tasks),"pdf_found_no_clear_value":sum(x["verification_status"]=="PDF_FOUND_NO_CLEAR_VALUE" for x in tasks),"source_not_located":sum(x["verification_status"]=="SOURCE_NOT_LOCATED" for x in tasks),"verified_records":0,"note":"No candidate is automatically marked VERIFIED."}
    print(json.dumps(summary,indent=2),flush=True)

if __name__=="__main__": main()
