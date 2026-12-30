import asyncio, csv, json, os, re
from datetime import datetime, timezone
from playwright.async_api import async_playwright

TICKERS = ["ACMELAB","BATBC","BEACONPHAR","BRACBANK","BSC","BSCPLC","BSRMLTD","BSRMSTEEL","BXPHARMA","CITYBANK","DELTALIFE","EBL","FINEFOODS","GP","IDLC","JAMUNAOIL","LHB","LOVELLO","MJLBD","MPETROLEUM","OLYMPIC","PADMAOIL","PRIMEBANK","PUBALIBANK","RENATA","ROBI","SQURPHARMA","WALTONHIL"]
BASE = "https://www.dse.com.bd"
os.makedirs("research_output",exist_ok=True)

async def main():
    stamp=datetime.now(timezone.utc).isoformat()
    results=[]
    async with async_playwright() as p:
        browser=await p.chromium.launch(headless=True)
        context=await browser.new_context(viewport={"width":1440,"height":1100})
        for ticker in TICKERS:
            page=await context.new_page()
            api_events=[]
            async def on_response(response):
                u=response.url
                if any(k in u.lower() for k in ["/api","graphql","financial","disclosure","company"]):
                    item={"url":u,"status":response.status,"content_type":response.headers.get("content-type","")}
                    if "json" in item["content_type"].lower():
                        try:
                            body=await response.text()
                            item["body_chars"]=len(body)
                            item["body_preview"]=body[:1800]
                        except Exception:
                            pass
                    api_events.append(item)
            page.on("response",on_response)
            try:
                await page.goto(f"{BASE}/company/{ticker}",wait_until="domcontentloaded",timeout=60000)
                try: await page.wait_for_load_state("networkidle",timeout=15000)
                except Exception: pass
                await page.wait_for_timeout(5000)
                body=await page.locator("body").inner_text(timeout=15000)
                title=await page.title()
                links=await page.locator("a[href]").evaluate_all("(els)=>els.map(a=>({text:(a.innerText||a.getAttribute('aria-label')||'').trim().slice(0,180),href:a.href})).filter(x=>x.href)")
                buttons=await page.locator("button,[role=tab]").evaluate_all("(els)=>els.map(e=>({text:(e.innerText||e.getAttribute('aria-label')||'').trim().slice(0,120),role:e.getAttribute('role')})).filter(x=>x.text)")
                tab_snapshots={}
                for term in ["Financials","Disclosures"]:
                    try:
                        loc=page.get_by_text(re.compile(term,re.I)).first
                        if await loc.count() and await loc.is_visible():
                            await loc.click(timeout=5000)
                            await page.wait_for_timeout(1800)
                            tab_snapshots[term]=(await page.locator("body").inner_text())[:14000]
                    except Exception:
                        pass
                results.append({"ticker":ticker,"url":page.url,"http_status":"BROWSER_RENDERED","title":title,"body_chars":len(body),"ticker_in_body":ticker.lower() in body.lower(),"body_preview":body[:10000],"links":links[:250],"controls":buttons[:100],"tab_snapshots":tab_snapshots,"api_events":api_events[:150],"error":""})
            except Exception as e:
                results.append({"ticker":ticker,"url":page.url,"http_status":"FAILED","title":"","body_chars":0,"ticker_in_body":False,"body_preview":"","links":[],"controls":[],"tab_snapshots":{},"api_events":api_events[:150],"error":type(e).__name__+": "+str(e)[:300]})
            print(json.dumps({"ticker":ticker,"status":results[-1]["http_status"],"body_chars":results[-1]["body_chars"],"api_events":len(api_events)},ensure_ascii=False),flush=True)
            await page.close()
        await browser.close()
    with open("research_output/dse_browser_render_inventory.json","w",encoding="utf-8") as f:
        json.dump({"run_at_utc":stamp,"companies":results,"financial_data_modified":False},f,ensure_ascii=False,indent=2)
    with open("research_output/dse_browser_render_inventory.csv","w",newline="",encoding="utf-8-sig") as f:
        fields=["ticker","url","http_status","body_chars","ticker_in_body","link_count","control_count","api_event_count","financial_tab_body_chars","disclosure_tab_body_chars","error"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for x in results:
            w.writerow({"ticker":x["ticker"],"url":x["url"],"http_status":x["http_status"],"body_chars":x["body_chars"],"ticker_in_body":x["ticker_in_body"],"link_count":len(x["links"]),"control_count":len(x["controls"]),"api_event_count":len(x["api_events"]),"financial_tab_body_chars":len(x["tab_snapshots"].get("Financials","")),"disclosure_tab_body_chars":len(x["tab_snapshots"].get("Disclosures","")),"error":x["error"]})
    summary={"result":"DSE28 BROWSER-RENDERED SOURCE INSPECTION COMPLETED","companies_tested":len(results),"browser_rendered":sum(1 for x in results if x["http_status"]=="BROWSER_RENDERED"),"ticker_visible_in_body":sum(1 for x in results if x["ticker_in_body"]),"companies_with_api_events":sum(1 for x in results if x["api_events"]),"companies_with_financial_tab_content":sum(1 for x in results if len(x["tab_snapshots"].get("Financials",""))>500),"companies_with_disclosure_tab_content":sum(1 for x in results if len(x["tab_snapshots"].get("Disclosures",""))>500),"financial_data_modified":False,"note":"Browser-rendered diagnostics only; API payloads and tab content require field/period validation before extraction."}
    print(json.dumps(summary,indent=2),flush=True)

if __name__=="__main__":
    asyncio.run(main())
