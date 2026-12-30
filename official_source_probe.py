import asyncio, csv, json, os, re
from datetime import datetime, timezone
from playwright.async_api import async_playwright

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
BASE = "https://www.dse.com.bd"
OUT = "research_output"
os.makedirs(OUT, exist_ok=True)

async def txt(loc, limit=None):
    # Keep the complete rendered text. The former 60k slice silently truncated 25 companies.
    try:
        value = await loc.inner_text(timeout=30000)
        return value if limit is None else value[:limit]
    except Exception: return ""

async def html(loc, limit=100000):
    try: return (await loc.evaluate("(e)=>e.outerHTML", timeout=10000))[:limit]
    except Exception: return ""

async def all_links(page):
    try:
        return await page.locator("a[href]").evaluate_all("""els=>els.map(a=>({text:(a.innerText||a.getAttribute('aria-label')||'').trim().slice(0,250),href:a.href})).filter(x=>x.href)""")
    except Exception: return []

def parse_disclosures(ticker, text, source_url):
    # DSE disclosure feed is rendered as date, headline, category, narrative blocks.
    lines = [x.strip() for x in text.splitlines()]
    date_re = re.compile(r"^\d{1,2}\s+[A-Z]{3}\s+\d{4}$", re.I)
    out, current = [], None
    for line in lines:
        if date_re.match(line):
            if current and (current.get("headline") or current.get("content")): out.append(current)
            current = {"ticker":ticker,"date":line,"headline":"","category":"","content":"","source_url":source_url}
        elif current is not None:
            if not current["headline"]:
                current["headline"] = line
            elif not current["category"] and len(line) < 50 and line.isupper():
                current["category"] = line
            else:
                current["content"] += (("\n" if current["content"] else "") + line)
    if current and (current.get("headline") or current.get("content")): out.append(current)
    return out

def parse_financial_rows(ticker, text, source_url):
    # Preserve the DSE-rendered table rows verbatim; do not infer accounting fields from column position.
    rows=[]
    section=""
    for line in text.splitlines():
        s=line.strip()
        if not s: continue
        if re.search(r"Financial snapshot|Interim Financial Performance|Financial Performance as per Audited|P/E Ratio based on",s,re.I):
            section=s
        if "\t" in s or re.match(r"^20\d{2}\s",s):
            rows.append({"ticker":ticker,"section":section,"raw_row":s,"source_url":source_url})
    return rows

async def click_tab(page, term):
    loc = page.locator("button").filter(has_text=re.compile(r"^\s*"+re.escape(term)+r"\s*$",re.I)).first
    if await loc.count() == 0: return {"clicked":False,"url":page.url,"text":"","html":"","links":[]}
    await loc.scroll_into_view_if_needed(timeout=8000)
    await loc.click(timeout=12000, force=True)
    await page.wait_for_timeout(1800)
    return {"clicked":True,"url":page.url,"text":await txt(page.locator("main").first),
            "html":await html(page.locator("main").first),"links":await all_links(page)}

async def expand_disclosures(page, max_clicks=100):
    # Click visible Load more controls until exhausted; retain a high safety bound.
    clicks=0
    while clicks < max_clicks:
        candidates=page.get_by_text(re.compile(r"^\s*Load more\s*$",re.I))
        try:
            n=await candidates.count()
            if not n: break
            target=candidates.last
            if not await target.is_visible(): break
            await target.scroll_into_view_if_needed(timeout=5000)
            await target.click(timeout=8000)
            await page.wait_for_timeout(1200)
            clicks += 1
        except Exception: break
    return clicks

async def main():
    stamp=datetime.now(timezone.utc).isoformat()
    companies=[]; financial_rows=[]; disclosure_rows=[]; pdf_rows=[]; errors=[]
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(viewport={"width":1440,"height":1100}, accept_downloads=False)
        for ticker in TICKERS:
            page=await context.new_page()
            events=[]
            async def on_response(response):
                try:
                    req=response.request; ct=response.headers.get("content-type","")
                    if req.resource_type not in ("xhr","fetch","document") and "json" not in ct.lower(): return
                    ev={"url":response.url,"status":response.status,"content_type":ct,"resource_type":req.resource_type,"method":req.method}
                    if req.post_data: ev["post_data"]=req.post_data[:3000]
                    if "json" in ct.lower():
                        try:
                            raw=await response.text(); ev["body_chars"]=len(raw); ev["body_preview"]=raw[:20000]
                        except Exception: pass
                    events.append(ev)
                except Exception: pass
            page.on("response",on_response)
            result={"ticker":ticker,"profile_url":f"{BASE}/company/{ticker}","status":"PENDING","tabs":{},"network_events":events}
            try:
                await page.goto(result["profile_url"],wait_until="domcontentloaded",timeout=60000)
                try: await page.wait_for_load_state("networkidle",timeout=12000)
                except Exception: pass
                await page.wait_for_timeout(1600)
                result["title"]=await page.title()
                result["overview_text"]=await txt(page.locator("main").first)
                result["overview_html"]=await html(page.locator("main").first)
                # Financials tab: capture full rendered financial history and any source links.
                fin=await click_tab(page,"Financials")
                result["tabs"]["Financials"]=fin
                financial_rows.extend(parse_financial_rows(ticker,fin["text"],fin["url"]))
                # Disclosures: expand the visible feed and retain announcement text + links.
                dis=await click_tab(page,"Disclosures")
                load_more=await expand_disclosures(page)
                dis["load_more_clicks"]=load_more
                dis["text"]=await txt(page.locator("main").first)
                dis["html"]=await html(page.locator("main").first)
                dis["links"]=await all_links(page)
                result["tabs"]["Disclosures"]=dis
                disclosure_rows.extend(parse_disclosures(ticker,dis["text"],dis["url"]))
                # Corporate actions: dividend history / year end / AGM evidence.
                ca=await click_tab(page,"Corporate actions")
                result["tabs"]["Corporate actions"]=ca
                # Collect PDF and issuer links from all three tabs and profile.
                seen=set()
                for tab_name,tab in result["tabs"].items():
                    for link in tab.get("links",[]):
                        u=link.get("href","")
                        if u and (".pdf" in u.lower() or "dsebd.org" in u.lower() or "dse.com.bd" in u.lower()):
                            key=(ticker,u)
                            if key not in seen:
                                seen.add(key); pdf_rows.append({"ticker":ticker,"tab":tab_name,"text":link.get("text",""),"url":u})
                result["status"]="OK"
                result["financial_text_chars"]=len(fin["text"])
                result["disclosure_text_chars"]=len(dis["text"])
                result["load_more_clicks"]=load_more
            except Exception as ex:
                result["status"]="FAILED"; result["error"]=type(ex).__name__+": "+str(ex)[:400]
                errors.append({"ticker":ticker,"error":result["error"]})
            companies.append(result)
            print(json.dumps({"ticker":ticker,"status":result["status"],
                "financial_chars":result.get("financial_text_chars",0),
                "disclosure_chars":result.get("disclosure_text_chars",0),
                "load_more":result.get("load_more_clicks",0)},ensure_ascii=False),flush=True)
            await page.close()
        await browser.close()

    with open(f"{OUT}/dse28_official_raw_evidence.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"companies":companies,"financial_data_modified":False},f,ensure_ascii=False,indent=2)
    def write_csv(name, rows, fields):
        with open(f"{OUT}/{name}","w",newline="",encoding="utf-8-sig") as f:
            w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    write_csv("dse28_financial_table_rows.csv",financial_rows,["ticker","section","raw_row","source_url"])
    write_csv("dse28_disclosures.csv",disclosure_rows,["ticker","date","headline","category","content","source_url"])
    write_csv("dse28_official_links.csv",pdf_rows,["ticker","tab","text","url"])
    summary={"result":"DSE28 BULK OFFICIAL DATA COLLECTION COMPLETED","companies":len(companies),
        "pages_ok":sum(x["status"]=="OK" for x in companies),
        "financial_tabs_captured":sum(x.get("tabs",{}).get("Financials",{}).get("clicked",False) for x in companies),
        "disclosure_tabs_captured":sum(x.get("tabs",{}).get("Disclosures",{}).get("clicked",False) for x in companies),
        "corporate_action_tabs_captured":sum(x.get("tabs",{}).get("Corporate actions",{}).get("clicked",False) for x in companies),
        "financial_table_rows":len(financial_rows),"disclosure_records":len(disclosure_rows),
        "official_links":len(pdf_rows),"errors":errors,"financial_data_modified":False,
        "note":"Rendered DSE evidence only. Values are not automatically verified or written to Master Data."}
    with open(f"{OUT}/dse28_collection_summary.json","w",encoding="utf-8") as f: json.dump(summary,f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__": asyncio.run(main())
