import os
import re
import json
import time
import datetime
import urllib.request

from playwright.sync_api import sync_playwright

TICKERS = [
    "ACMELAB", "BATBC", "BEACONPHAR", "BRACBANK",
    "BSC", "BSCPLC", "BSRMLTD", "BSRMSTEEL",
    "BXPHARMA", "CITYBANK", "DELTALIFE", "EBL",
    "FINEFOODS", "GP", "IDLC", "JAMUNAOIL",
    "LHB", "LOVELLO", "MJLBD", "MPETROLEUM",
    "OLYMPIC", "PADMAOIL", "PRIMEBANK", "PUBALIBANK",
    "RENATA", "ROBI", "SQURPHARMA", "WALTONHIL"
]

BASE_URL = "https://stocknow.com.bd/stocks/{}"
NUMBER = r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
PERIOD_RE = re.compile(
    r"^(Q[1-3](?:\s*[-–]\s*(?:6mnth|9mnth))?|Ann)(?:\s*[-–]\s*(20\d{2}))?$",
    re.I
)
NUM_RE = re.compile(rf"^{NUMBER}%?$")
SOURCE_NA_RE = re.compile(r"^(?:N/?A|--)$", re.I)
VALUE_RE = re.compile(rf"^(?:{NUMBER}%?|N/?A|--)$", re.I)

def clean(line):
    return re.sub(r"\s+", " ", str(line)).strip()

def lines_of(text):
    return [clean(x) for x in text.splitlines() if clean(x)]

def first_labeled_value(lines, labels):
    """Read a value either after a label on the same line or on the next line."""
    blocked = {"buy/sell", "query", "news"}
    for i, line in enumerate(lines):
        for label in labels:
            m = re.match(rf"^{re.escape(label)}\s*:?\s*(.*?)\s*$", line, re.I)
            if not m:
                continue
            value = m.group(1).strip()
            if not value and i + 1 < len(lines):
                value = lines[i + 1].strip()
            if value and value.lower() not in blocked and (NUM_RE.fullmatch(value) or SOURCE_NA_RE.fullmatch(value)):
                return value[:180]
    return ""

def parse_period_rows(text):
    rows = []
    lines = lines_of(text)
    section = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.upper() in ("EPS", "NOCFPS"):
            section = line.upper()
            i += 1
            continue
        m = PERIOD_RE.match(line)
        if m and section:
            value = lines[i + 1] if i + 1 < len(lines) else ""
            change = lines[i + 2] if i + 2 < len(lines) else ""
            if VALUE_RE.fullmatch(value):
                basis = (
                    "ANNUAL" if m.group(1).lower() == "ann" else
                    "CUMULATIVE_6M" if "6mnth" in m.group(1).lower() else
                    "CUMULATIVE_9M" if "9mnth" in m.group(1).lower() else
                    "QUARTERLY"
                )
                rows.append({
                    "metric": section,
                    "period_label": line,
                    "period_code": re.sub(r"\s+", "", m.group(1)).upper(),
                    "fiscal_year": m.group(2) or "",
                    "value": value.replace(",", "") if NUM_RE.fullmatch(value) else value,
                    "change": change.replace(",", "") if NUM_RE.fullmatch(change) else (change if SOURCE_NA_RE.fullmatch(change) else ""),
                    "period_basis": basis,
                    "source": "StockNow"
                })
        i += 1
    return rows

def extract_dividend(lines):
    # StockNow's dividend card is "Div-YYYY", followed by "--" and e.g. "30% csh".
    for i, line in enumerate(lines):
        m = re.match(r"^Div\s*[-–]\s*(20\d{2})$", line, re.I)
        if m:
            detail = lines[i + 2] if i + 2 < len(lines) else ""
            if detail and detail != "--" and re.search(r"\d", detail):
                return f"{m.group(1)}: {detail}"[:180]
    return ""

def extract_dividend_yield(lines):
    for i, line in enumerate(lines):
        if re.match(r"^Div\s*Yield$", line, re.I):
            # The next lines are the year and then the percentage.
            for candidate in lines[i + 1:i + 4]:
                if re.fullmatch(r"20\d{2}", candidate):
                    continue
                if re.fullmatch(rf"{NUMBER}%", candidate):
                    return candidate
    return ""

def latest_annual(period_rows, metric):
    candidates = [
        row for row in period_rows
        if row["metric"] == metric and row["period_basis"] == "ANNUAL"
    ]
    if not candidates:
        return ""
    dated = [row for row in candidates if str(row.get("fiscal_year", "")).isdigit()]
    row = max(dated, key=lambda x: int(x["fiscal_year"])) if dated else candidates[-1]
    return row["value"]

def resolve_company_page(page, ticker):
    """Resolve StockNow search result to the actual company detail route."""
    search_url = "https://stocknow.com.bd/search?symbol=" + ticker
    page.goto(search_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4000)
    links = page.locator("a").evaluate_all("""els => els.map(a => ({
        text: (a.innerText || a.textContent || "").trim(),
        href: a.href || ""
    })).filter(x => x.href && /\\/stocks\\//i.test(x.href))""")
    exact = [x for x in links if re.search(rf"\\b{re.escape(ticker)}\\b", x["text"], re.I)
             or re.search(rf"/stocks/{re.escape(ticker)}(?:[/?#]|$)", x["href"], re.I)]
    if not exact:
        exact = [x for x in links if ticker.lower() in x["href"].lower()]
    if not exact:
        return {"resolved": False, "search_url": search_url, "links": links[:40]}
    target = exact[0]["href"]
    page.goto(target, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3000)
    body = page.locator("body").inner_text(timeout=15000)
    return {
        "resolved": True,
        "search_url": search_url,
        "selected_text": exact[0]["text"][:300],
        "selected_href": target,
        "final_url": page.url,
        "title": page.title()[:300],
        "body_length": len(body),
        "body_preview": body[:2500]
    }


def write_artifacts(records, batch_id):
    """Create portable JSON and XLSX snapshots for each successful collection run."""
    os.makedirs("artifacts", exist_ok=True)
    stamp = batch_id.replace(":", "-")
    json_path = os.path.join("artifacts", f"DSE28_{stamp}.json")
    xlsx_path = os.path.join("artifacts", f"DSE28_{stamp}.xlsx")

    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump({"batch_id": batch_id, "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "records": records}, handle, ensure_ascii=False, indent=2)

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Collection Summary"
    ws.append(["Ticker", "Status", "Fields Found", "Period Rows", "Missing Required", "Collected At", "Source URL", "Error"])
    for rec in records:
        ws.append([rec.get("ticker",""), rec.get("status",""), rec.get("fields_found",0), rec.get("period_rows_found",0), ", ".join(rec.get("missing_required_fields",[])), rec.get("collected_at",""), rec.get("source_url",""), rec.get("error","")])

    wf = wb.create_sheet("Fundamentals")
    field_names = ["pe_ttm","eps_ttm","navps","annual_eps","annual_nocfps","dividend","dividend_yield","total_shares","paid_up_capital","market_cap","long_term_loan","short_term_loan","reserve_surplus","year_end","operational_status"]
    wf.append(["Ticker"] + field_names + ["Status","Collected At","Source URL"])
    for rec in records:
        fields = rec.get("fields",{})
        wf.append([rec.get("ticker","")] + [fields.get(k,"") for k in field_names] + [rec.get("status",""),rec.get("collected_at",""),rec.get("source_url","")])

    wp = wb.create_sheet("Period History")
    wp.append(["Ticker","Metric","Period Label","Period Code","Fiscal Year","Value","Change","Period Basis","Source"])
    for rec in records:
        for row in rec.get("period_rows",[]):
            wp.append([rec.get("ticker",""),row.get("metric",""),row.get("period_label",""),row.get("period_code",""),row.get("fiscal_year",""),row.get("value",""),row.get("change",""),row.get("period_basis",""),row.get("source","")])

    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="17365D")
            cell.alignment = Alignment(wrap_text=True)
        for col in sheet.columns:
            values = [len(str(c.value or "")) for c in list(col)[:150]]
            width = min(max(max(values, default=10) + 2, 12), 42)
            sheet.column_dimensions[get_column_letter(col[0].column)].width = width
    wb.save(xlsx_path)
    print("ARTIFACTS CREATED:", json.dumps({"json": json_path, "xlsx": xlsx_path, "records": len(records)}), flush=True)

def main():
    endpoint = os.environ["APPS_SCRIPT_URL"]
    token = os.environ["EXPORT_TOKEN"]
    batch_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    records = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        failed_requests = []
        page.on("requestfailed", lambda req: failed_requests.append({"url": req.url[:300], "failure": str(req.failure)[:200]}))

        for ticker in TICKERS:
            url = BASE_URL.format(ticker)
            record = {
                "ticker": ticker,
                "source_url": url,
                "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "status": "FAILED",
                "fields": {},
                "period_rows": [],
                "raw_text": "",
                "error": ""
            }
            try:
                response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
                record["http_status"] = response.status if response else None
                page.wait_for_timeout(2500)
                # ACMELAB direct route currently resolves to the generic stock board.
                # Resolve its exact company link through StockNow's own search page.
                if ticker == "ACMELAB":
                    record["status"] = "DEFERRED"
                    record["error"] = "ACMELAB deferred for separate route review; excluded from this collection pass."
                    records.append(record)
                    print(json.dumps({
                        "ticker": ticker,
                        "status": "DEFERRED",
                        "fields_found": 0,
                        "period_rows_found": 0,
                        "missing_required_fields": ["route_review_deferred"]
                    }), flush=True)
                    time.sleep(1.2)
                    continue
                if ticker == "ACMELAB":
                    record["diagnostics"] = {
                        "initial_url": page.url,
                        "title": page.title()[:300],
                        "body_text_before_tab": page.locator("body").inner_text(timeout=15000)[:5000],
                        "segment_buttons": page.locator("ion-segment-button").all_inner_texts()[:30],
                        "failed_requests_before_tab": failed_requests[-30:]
                    }

                # Financial metrics are loaded by the Ionic "Fundamental" segment.
                try:
                    segment = page.locator("ion-segment-button").filter(
                        has_text=re.compile(r"^\s*Fundamental\s*$", re.I)
                    ).first
                    if segment.count() and segment.is_visible():
                        segment.click(timeout=10000)
                        page.wait_for_timeout(1500)
                        record["fundamental_tab_clicked"] = True
                    else:
                        exact_text = page.get_by_text("Fundamental", exact=True).last
                        if exact_text.is_visible():
                            exact_text.click(timeout=10000)
                            page.wait_for_timeout(1500)
                            record["fundamental_tab_clicked"] = True
                except Exception as tab_error:
                    record["tab_error"] = str(tab_error)[:300]

                raw = ""
                # Retry transient/blank page loads (e.g. ACMELAB) before marking data incomplete.
                for attempt in range(3):
                    try:
                        raw = page.locator("body").inner_text(timeout=15000)
                    except Exception:
                        raw = ""
                    if len(raw.strip()) > 300:
                        break
                    page.wait_for_timeout(2500)
                    try:
                        page.reload(wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(3000)
                    except Exception:
                        pass
                record["raw_text"] = raw[:60000]
                if ticker == "ACMELAB":
                    record.setdefault("diagnostics", {}).update({
                        "final_url": page.url,
                        "final_title": page.title()[:300],
                        "body_text_length": len(raw),
                        "body_text_preview": raw[:12000],
                        "fundamental_tab_clicked": record.get("fundamental_tab_clicked", False),
                        "tab_error": record.get("tab_error", ""),
                        "failed_requests_after_tab": failed_requests[-50:]
                    })
                lines = lines_of(raw)

                fields = {
                    "pe_ttm": first_labeled_value(lines, ["P/E (TTM)"]),
                    "eps_ttm": first_labeled_value(lines, ["EPS (TTM)"]),
                    "navps": first_labeled_value(lines, ["NAVPS", "NAV"]),
                    "annual_eps": "",
                    "annual_nocfps": "",
                    "dividend": extract_dividend(lines),
                    "dividend_yield": extract_dividend_yield(lines),
                    "total_shares": first_labeled_value(lines, ["Ttl Share", "Total Shares"]),
                    "paid_up_capital": "",
                    "market_cap": "",
                    "long_term_loan": "",
                    "short_term_loan": "",
                    "reserve_surplus": "",
                    "year_end": first_labeled_value(lines, ["Yr end", "Year End", "Year-end"]),
                    "operational_status": ""
                }

                period_rows = parse_period_rows(raw)
                fields["annual_eps"] = latest_annual(period_rows, "EPS")
                fields["annual_nocfps"] = latest_annual(period_rows, "NOCFPS")

                record["fields"] = fields
                record["period_rows"] = period_rows
                record["fields_found"] = sum(bool(v) for v in fields.values())
                record["period_rows_found"] = len(period_rows)

                # PAGE_READ is not a validation pass. Mark only structurally usable pages.
                required = ["pe_ttm", "eps_ttm", "navps", "annual_eps", "annual_nocfps"]
                missing = [key for key in required if fields.get(key) == ""]
                record["missing_required_fields"] = missing
                record["source_na_fields"] = [
                    key for key in required if SOURCE_NA_RE.fullmatch(str(fields.get(key, "")))
                ]
                record["status"] = (
                    "DATA_VALIDATED" if len(raw) > 300 and not missing and period_rows
                    else "DATA_INCOMPLETE"
                )
            except Exception as error:
                record["error"] = str(error)[:500]

            records.append(record)
            if ticker == "ACMELAB":
                print("ACMELAB_DIAGNOSTICS:", json.dumps(record.get("diagnostics", {}), ensure_ascii=False), flush=True)
            print(json.dumps({
                "ticker": ticker,
                "status": record["status"],
                "fields_found": record.get("fields_found", 0),
                "period_rows_found": record.get("period_rows_found", 0),
                "missing_required_fields": record.get("missing_required_fields", [])
            }), flush=True)
            time.sleep(1.2)

        browser.close()

    write_artifacts(records, batch_id)\n\n    payload = {"token": token, "batch_id": batch_id, "records": records}
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        print("SHEET EXPORT:", response.read().decode("utf-8"))

if __name__ == "__main__":
    main()
