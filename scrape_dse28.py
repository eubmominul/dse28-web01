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

# Exact labels only. Avoid matching a generic EPS/NAV line to the wrong period.
LABELS = {
    "pe_ttm": ["P/E (TTM)"],
    "eps_ttm": ["EPS (TTM)"],
    "navps": ["NAVPS", "NAV"],
    "annual_eps": ["Annual EPS"],
    "annual_nocfps": ["Annual NOCFPS"],
    "dividend": ["Dividend"],
    "dividend_yield": ["Dividend Yield", "Div Yield"],
    "total_shares": ["Ttl Share", "Total Shares"],
    "paid_up_capital": ["Paid-up", "Paid-up Capital", "Paid Up Capital"],
    "market_cap": ["Market Cap"],
    "long_term_loan": ["Long term loan", "Long-term Loan", "Long Term Loan"],
    "short_term_loan": ["Short term loan", "Short-term Loan", "Short Term Loan"],
    "reserve_surplus": ["Reserve & Surp", "Reserve & Surplus"],
    "year_end": ["Yr end", "Year End", "Year-end"],
    "operational_status": ["Operational Status"]
}

PERIOD_RE = re.compile(r"^(Q[1-3](?:\s*[-–]\s*(?:6mnth|9mnth))?|Ann)\s*[-–]\s*(20\d{2})$", re.I)
NUMBER_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?%?$")

def clean_value(value):
    return re.sub(r"\s+", " ", value).strip().strip(":").strip()

def extract_value(text, labels):
    lines = [clean_value(x) for x in text.splitlines() if clean_value(x)]
    for label in labels:
        pattern = re.compile(rf"^{re.escape(label)}\s*[:\-]?\s*(.+)$", re.I)
        for i, line in enumerate(lines):
            m = pattern.match(line)
            if m and m.group(1).strip():
                return m.group(1).strip()[:180]
            if line.lower() == label.lower() and i + 1 < len(lines):
                return lines[i + 1][:180]
    return ""

def parse_period_rows(text):
    """Preserve StockNow EPS/NOCFPS period rows with their own period labels."""
    lines = [clean_value(x) for x in text.splitlines()]
    rows = []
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
            value = ""
            change = ""
            if i + 1 < len(lines) and NUMBER_RE.match(lines[i + 1]):
                value = lines[i + 1]
                if i + 2 < len(lines) and NUMBER_RE.match(lines[i + 2]):
                    change = lines[i + 2]
            if value:
                rows.append({
                    "metric": section,
                    "period_label": line,
                    "period_code": m.group(1).upper().replace(" ", ""),
                    "fiscal_year": m.group(2),
                    "value": value,
                    "change": change,
                    "period_basis": (
                        "ANNUAL" if m.group(1).lower() == "ann" else
                        "CUMULATIVE_6M" if "6mnth" in m.group(1).lower() else
                        "CUMULATIVE_9M" if "9mnth" in m.group(1).lower() else
                        "QUARTERLY"
                    ),
                    "source": "StockNow"
                })
        i += 1
    return rows

def main():
    endpoint = os.environ["APPS_SCRIPT_URL"]
    token = os.environ["EXPORT_TOKEN"]
    batch_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    records = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})

        for ticker in TICKERS:
            url = BASE_URL.format(ticker)
            record = {
                "ticker": ticker, "source_url": url,
                "collected_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "status": "FAILED", "fields": {}, "period_rows": [],
                "raw_text": "", "error": ""
            }
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2200)

                clicked = False
                for locator in [
                    page.get_by_role("tab", name=re.compile("fundamental", re.I)),
                    page.get_by_text("Fundamental", exact=True)
                ]:
                    try:
                        if locator.count() and locator.first.is_visible():
                            locator.first.click(timeout=5000)
                            clicked = True
                            break
                    except Exception:
                        pass

                page.wait_for_timeout(1800)
                raw = page.locator("body").inner_text()
                record["raw_text"] = raw[:60000]

                record["fields"] = {
                    key: extract_value(raw, labels)
                    for key, labels in LABELS.items()
                }
                record["period_rows"] = parse_period_rows(raw)
                record["fields_found"] = sum(bool(v) for v in record["fields"].values())
                record["period_rows_found"] = len(record["period_rows"])
                record["fundamental_tab_clicked"] = clicked
                record["status"] = "PAGE_READ" if len(raw) > 300 else "SHORT_PAGE"
            except Exception as error:
                record["error"] = str(error)[:500]

            records.append(record)
            print(json.dumps({
                "ticker": ticker, "status": record["status"],
                "fields_found": record.get("fields_found", 0),
                "period_rows_found": record.get("period_rows_found", 0)
            }), flush=True)
            time.sleep(1.2)

        browser.close()

    payload = {"token": token, "batch_id": batch_id, "records": records}
    request = urllib.request.Request(
        endpoint, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        print("SHEET EXPORT:", response.read().decode("utf-8"))

if __name__ == "__main__":
    main()
