import asyncio, csv, json, os, re
from datetime import datetime, timezone
from playwright.async_api import async_playwright

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
BASE = "https://www.dse.com.bd"
OUT = "research_output"
os.makedirs(OUT, exist_ok=True)

async def safe_text(locator, limit=30000):
    try:
        return (await locator.inner_text(timeout=8000))[:limit]
    except Exception:
        return ""

async def main():
    stamp = datetime.now(timezone.utc).isoformat()
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width":1440,"height":1100})
        for ticker in TICKERS:
            page = await context.new_page()
            events, tab_details = [], {}
            async def on_response(response):
                try:
                    req = response.request
                    typ = req.resource_type
                    ct = response.headers.get("content-type", "")
                    if typ not in ("xhr","fetch","document","script") and "json" not in ct.lower():
                        return
                    item = {"url":response.url,"status":response.status,"content_type":ct,
                            "resource_type":typ,"method":req.method}
                    if req.post_data:
                        item["post_data"] = req.post_data[:3000]
                    if "json" in ct.lower() or "text" in ct.lower():
                        try:
                            raw = await response.text()
                            item["body_chars"] = len(raw)
                            item["body_preview"] = raw[:12000]
                        except Exception as ex:
                            item["body_error"] = type(ex).__name__
                    events.append(item)
                except Exception as ex:
                    events.append({"url":response.url,"capture_error":type(ex).__name__})
            page.on("response", on_response)
            try:
                await page.goto(f"{BASE}/company/{ticker}", wait_until="domcontentloaded", timeout=60000)
                try: await page.wait_for_load_state("networkidle", timeout=15000)
                except Exception: pass
                await page.wait_for_timeout(2500)
                initial_url = page.url
                title = await page.title()
                body = await safe_text(page.locator("body"), 30000)
                main_text = await safe_text(page.locator("main").first, 30000)
                main_html = ""
                try: main_html = (await page.locator("main").first.evaluate("(e)=>e.outerHTML"))[:50000]
                except Exception: pass
                controls = await page.locator("button,[role=tab],a").evaluate_all("""els=>els.map((e,i)=>({
                    i,tag:e.tagName,role:e.getAttribute('role'),text:(e.innerText||e.getAttribute('aria-label')||'').trim().slice(0,180),
                    href:e.href||'',ariaSelected:e.getAttribute('aria-selected'),dataState:e.getAttribute('data-state'),
                    cls:String(e.className||'').slice(0,250),outer:e.outerHTML.slice(0,1200)
                })).filter(x=>x.text && /financial|disclos|overview|corporate|announcement/i.test(x.text)).slice(0,60)""")
                links = await page.locator("a[href]").evaluate_all("""els=>els.map(a=>({text:(a.innerText||a.getAttribute('aria-label')||'').trim().slice(0,180),href:a.href})).filter(x=>x.href)""")
                # Click actual button/tab controls, then capture main region and resulting requests.
                for term in ("Financials","Disclosures","Corporate actions"):
                    before = len(events)
                    detail = {"clicked":False,"before_url":page.url}
                    try:
                        loc = page.locator("button").filter(has_text=re.compile(r"^\\s*"+re.escape(term)+r"\\s*$",re.I)).first
                        if await loc.count():
                            await loc.scroll_into_view_if_needed(timeout=5000)
                            await loc.click(timeout=10000, force=True)
                            detail["clicked"] = True
                            await page.wait_for_timeout(2500)
                            detail["after_url"] = page.url
                            detail["body"] = await safe_text(page.locator("body"),30000)
                            detail["main_text"] = await safe_text(page.locator("main").first,30000)
                            try: detail["main_html"] = (await page.locator("main").first.evaluate("(e)=>e.outerHTML"))[:50000]
                            except Exception: pass
                            detail["new_events"] = events[before:]
                    except Exception as ex:
                        detail["error"] = type(ex).__name__+": "+str(ex)[:250]
                    tab_details[term] = detail
                results.append({"ticker":ticker,"initial_url":initial_url,"title":title,
                    "body_chars":len(body),"body_preview":body[:12000],"main_text":main_text,
                    "main_html":main_html,"ticker_in_body":ticker.lower() in body.lower(),
                    "controls":controls,"links":links[:400],"tab_details":tab_details,
                    "network_events":events[:250],"error":""})
            except Exception as ex:
                results.append({"ticker":ticker,"initial_url":page.url,"title":"","body_chars":0,
                    "body_preview":"","main_text":"","main_html":"","ticker_in_body":False,
                    "controls":[],"links":[],"tab_details":tab_details,"network_events":events[:250],
                    "error":type(ex).__name__+": "+str(ex)[:350]})
            print(json.dumps({"ticker":ticker,"status":"OK" if not results[-1]["error"] else "FAILED",
                "network_events":len(events),"financial_click":tab_details.get("Financials",{}).get("clicked",False),
                "disclosure_click":tab_details.get("Disclosures",{}).get("clicked",False)},ensure_ascii=False),flush=True)
            await page.close()
        await browser.close()

    with open(f"{OUT}/dse_browser_render_inventory.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"companies":results,"financial_data_modified":False},f,ensure_ascii=False,indent=2)
    with open(f"{OUT}/dse_browser_render_inventory.csv","w",newline="",encoding="utf-8-sig") as f:
        fields=["ticker","initial_url","body_chars","main_text_chars","ticker_in_body","network_event_count",
                "financial_clicked","financial_main_chars","disclosure_clicked","disclosure_main_chars","company_specific_json_events","error"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for x in results:
            ft=x["tab_details"].get("Financials",{}); dt=x["tab_details"].get("Disclosures",{})
            company_json=sum(1 for e in x["network_events"] if "json" in e.get("content_type","").lower()
                and ticker_in_url_or_payload(x["ticker"],e))
            w.writerow({"ticker":x["ticker"],"initial_url":x["initial_url"],"body_chars":x["body_chars"],
                "main_text_chars":len(x["main_text"]),"ticker_in_body":x["ticker_in_body"],
                "network_event_count":len(x["network_events"]),"financial_clicked":ft.get("clicked",False),
                "financial_main_chars":len(ft.get("main_text","")),"disclosure_clicked":dt.get("clicked",False),
                "disclosure_main_chars":len(dt.get("main_text","")),"company_specific_json_events":company_json,
                "error":x["error"]})
    summary={"result":"DSE28 DEEP TAB AND NETWORK INSPECTION COMPLETED","companies_tested":len(results),
        "pages_loaded":sum(1 for x in results if not x["error"]),
        "financial_clicks":sum(1 for x in results if x["tab_details"].get("Financials",{}).get("clicked")),
        "disclosure_clicks":sum(1 for x in results if x["tab_details"].get("Disclosures",{}).get("clicked")),
        "corporate_action_clicks":sum(1 for x in results if x["tab_details"].get("Corporate actions",{}).get("clicked")),
        "json_network_events":sum(1 for x in results for e in x["network_events"] if "json" in e.get("content_type","").lower()),
        "company_specific_json_events":sum(1 for x in results for e in x["network_events"] if "json" in e.get("content_type","").lower() and ticker_in_url_or_payload(x["ticker"],e)),
        "financial_data_modified":False,
        "note":"Discovery only. No financial values extracted or written; inspect actual tab content and JSON fields before any verification."}
    print(json.dumps(summary,indent=2),flush=True)

def ticker_in_url_or_payload(ticker,event):
    hay=(event.get("url","")+" "+event.get("body_preview","")+" "+event.get("post_data","")).lower()
    return ticker.lower() in hay

if __name__=="__main__":
    asyncio.run(main())
