import csv, json, os, re, hashlib
from datetime import datetime, timezone
from urllib.parse import urlparse

ROOT="research_output"
RAW=os.path.join(ROOT,"dse28_official_raw_evidence.json")
if not os.path.exists(RAW):
    raise SystemExit("Missing raw evidence JSON")
data=json.load(open(RAW,encoding="utf-8"))
companies=data.get("companies",[])
def write_csv(name, rows, fields):
    with open(os.path.join(ROOT,name),"w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(rows)
def clean_url(u):
    return (u or "").strip()
def parse_disclosures(ticker, text, url):
    out=[]; cur=None
    for line in (text or "").splitlines():
        s=line.strip()
        if re.fullmatch(r"\d{1,2}\s+[A-Z]{3}\s+\d{4}",s,re.I):
            if cur and cur["headline"]: out.append(cur)
            cur={"ticker":ticker,"date":s,"headline":"","category":"","content":"","source_url":url}
        elif cur:
            if not cur["headline"]: cur["headline"]=s
            elif not cur["category"] and len(s)<50 and re.fullmatch(r"[A-Z][A-Z &()/\-]*",s): cur["category"]=s
            elif s: cur["content"] += ("\n" if cur["content"] else "")+s
    if cur and cur["headline"]: out.append(cur)
    return out
financial=[]; interim=[]; disclosures=[]; links=[]; quality=[]
for c in companies:
    ticker=c.get("ticker","")
    tabs=c.get("tabs",{})
    ft=tabs.get("Financials",{}).get("text","")
    dt=tabs.get("Disclosures",{}).get("text","")
    fu=tabs.get("Financials",{}).get("url","")
    du=tabs.get("Disclosures",{}).get("url","")
    # Capture the audited statement table only; keep exact cells and do not map ambiguous columns.
    in_audited=False
    for rawline in ft.splitlines():
        s=rawline.strip()
        if "Financial Performance as per Audited Financial Statements" in s: in_audited=True; continue
        if in_audited and ("PCO* =" in s or "Financial Performance... (Continued)" in s): in_audited=False
        if in_audited and re.match(r"^20\d{2}\s",s):
            cells=[x.strip() for x in re.split(r"\t+",s)]
            financial.append({"ticker":ticker,"year":cells[0],"raw_cells_json":json.dumps(cells,ensure_ascii=False),"raw_row":s,"source_url":fu,"status":"DSE RENDERED — PENDING OFFICIAL REPORT CROSS-CHECK"})
    # Interim section: preserve metric labels and raw cells, no inferred period mapping.
    in_interim=False
    for rawline in ft.splitlines():
        s=rawline.strip()
        if s=="Interim Financial Performance": in_interim=True; continue
        if in_interim and "Financial Performance as per Audited Financial Statements" in s: in_interim=False
        if in_interim and "\t" in s:
            cells=[x.strip() for x in re.split(r"\t+",s)]
            if len(cells)>=2: interim.append({"ticker":ticker,"metric":cells[0],"raw_values_json":json.dumps(cells[1:],ensure_ascii=False),"raw_row":s,"source_url":fu,"status":"DSE RENDERED — PENDING OFFICIAL REPORT CROSS-CHECK"})
    disclosures.extend(parse_disclosures(ticker,dt,du))
    # Retain only links that look like issuer-specific financial evidence.
    # Generic DSE footer/navigation links are not company evidence.
    seen=set()
    evidence_terms=("annual report","financial statement","audited","quarterly","half yearly","half-yearly","q1","q2","q3","q4","eps","nav","nocfps","dividend","psi","price sensitive","investor relations","annualreport","financialreport")
    for tabname,tab in tabs.items():
        for item in tab.get("links",[]):
            u=clean_url(item.get("href")); p=urlparse(u)
            if not u or p.scheme not in ("http","https"): continue
            host=(p.netloc or "").lower()
            path=(p.path or "").lower()
            label=(item.get("text","") or "").lower()
            combined=label+" "+path+" "+u.lower()
            if any(x in host for x in ("facebook.com","youtube.com","linkedin.com","twitter.com","x.com","instagram.com")): continue
            is_dse_document=("dse.com.bd" in host or "dsebd.org" in host) and any(x in combined for x in evidence_terms)
            is_issuer_document=("dse.com.bd" not in host and "dsebd.org" not in host) and any(x in combined for x in evidence_terms) and (path.endswith(".pdf") or "download" in path or "report" in path or "financial" in path)
            if not (is_dse_document or is_issuer_document): continue
            key=(ticker,u)
            if key in seen: continue
            seen.add(key)
            links.append({"ticker":ticker,"tab":tabname,"text":item.get("text",""),"url":u,"type":"ISSUER FINANCIAL EVIDENCE CANDIDATE","status":"PENDING SOURCE REVIEW"})
    # Disclosure deduplication within ticker; keep all unique content.
    # Quality and capture-limit diagnostics.
    cap=(c.get("load_more_clicks",0)>=100)
    disc_count=sum(1 for x in disclosures if x["ticker"]==ticker)
    fin_count=sum(1 for x in financial if x["ticker"]==ticker)
    int_count=sum(1 for x in interim if x["ticker"]==ticker)
    ca=tabs.get("Corporate actions",{})
    disc_norm=re.sub(r"\s+"," ",tabs.get("Disclosures",{}).get("text","")).strip()
    ca_norm=re.sub(r"\s+"," ",ca.get("text","")).strip()
    quality.append({"ticker":ticker,"page_status":c.get("status",""),"financial_tab_clicked":tabs.get("Financials",{}).get("clicked",False),"disclosure_tab_clicked":tabs.get("Disclosures",{}).get("clicked",False),"corporate_actions_clicked":ca.get("clicked",False),"corporate_actions_distinct_content":bool(ca_norm and ca_norm!=disc_norm),"financial_chars":len(ft),"audited_annual_rows":fin_count,"interim_rows":int_count,"disclosures_parsed":disc_count,"disclosure_chars":len(dt),"disclosure_may_be_truncated":cap,"large_disclosure_review_required":len(dt)>=60000,"truncation_reason":"PAGINATION_SAFETY_LIMIT" if c.get("load_more_clicks",0)>=100 else "NONE_DETECTED","load_more_clicks":c.get("load_more_clicks",0),"status":"REVIEW — DSE rendered data is not issuer-report verified"})
# Deduplicate disclosures by stable content hash.
dedup={}; 
for d in disclosures:
    key=(d["ticker"],d["date"],d["headline"],hashlib.sha1(d["content"].encode()).hexdigest())
    dedup[key]=d
disclosures=list(dedup.values())
write_csv("dse28_financial_records.csv",financial,["ticker","year","raw_cells_json","raw_row","source_url","status"])
write_csv("dse28_interim_financial_records.csv",interim,["ticker","metric","raw_values_json","raw_row","source_url","status"])
write_csv("dse28_disclosure_records_clean.csv",disclosures,["ticker","date","headline","category","content","source_url"])
write_csv("dse28_company_source_links.csv",links,["ticker","tab","text","url","type","status"])
write_csv("dse28_data_quality_report.csv",quality,list(quality[0].keys()) if quality else [])
summary={"result":"DSE28 EVIDENCE NORMALIZATION COMPLETED","companies":len(companies),"audited_annual_rows":len(financial),"interim_rows":len(interim),"unique_disclosures":len(disclosures),"candidate_source_links":len(links),"disclosure_maybe_truncated":sum(bool(x["disclosure_may_be_truncated"]) for x in quality),"corporate_actions_distinct":sum(bool(x["corporate_actions_distinct_content"]) for x in quality),"master_data_modified":False,"verification_policy":"No DSE-rendered value is marked verified; issuer report cross-check remains required."}
json.dump(summary,open(os.path.join(ROOT,"dse28_normalization_summary.json"),"w",encoding="utf-8"),indent=2)
print(json.dumps(summary))
