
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

LABELS = {
    "pe_ttm": ["P/E (TTM)", "P/E Ratio", "P/E"],
    "eps_ttm": ["EPS (TTM)", "EPS"],
    "navps": ["NAVPS", "NAV per Share", "NAV"],
    "annual_eps": ["Annual EPS"],
    "annual_nocfps": ["Annual NOCFPS", "NOCFPS"],
    "dividend": ["Dividend"],
    "dividend_yield": ["Dividend Yield"],
    "total_shares": ["Total Shares"],
    "paid_up_capital": ["Paid-up Capital", "Paid Up Capital"],
    "market_cap": ["Market Cap"],
    "long_term_loan": ["Long-term Loan", "Long Term Loan"],
    "short_term_loan": ["Short-term Loan", "Short Term Loan"],
    "reserve_surplus": ["Reserve & Surplus"],
    "year_end": ["Year End", "Year-end"],
    "operational_status": ["Operational Status"]
}


def extract_value(text, labels):
    for label in labels:
        pattern = re.compile(
            rf"(?:^|\n)\s*{re.escape(label)}\s*[:\-]?\s*([^\n]+)",
            re.I
        )
        match = pattern.search(text)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip()[:180]
    return ""


def main():
    endpoint = os.environ["APPS_SCRIPT_URL"]
    token = os.environ["EXPORT_TOKEN"]

    batch_id = datetime.datetime.now(
        datetime.timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")

    records = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(
            viewport={"width": 1440, "height": 1000}
        )

        for ticker in TICKERS:
            url = BASE_URL.format(ticker)

            record = {
                "ticker": ticker,
                "source_url": url,
                "collected_at": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
                "status": "FAILED",
                "fields": {},
                "raw_text": "",
                "error": ""
            }

            try:
                page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=60000
                )
                page.wait_for_timeout(2500)

                clicked = False

                for locator in [
                    page.get_by_role(
                        "tab",
                        name=re.compile("fundamental", re.I)
                    ),
                    page.get_by_text(
                        "Fundamental",
                        exact=True
                    )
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
                record["raw_text"] = raw[:30000]

                record["fields"] = {
                    key: extract_value(raw, labels)
                    for key, labels in LABELS.items()
                }

                record["fields_found"] = sum(
                    bool(v) for v in record["fields"].values()
                )

                record["fundamental_tab_clicked"] = clicked
                record["status"] = (
                    "PAGE_READ" if len(raw) > 300 else "SHORT_PAGE"
                )

            except Exception as error:
                record["error"] = str(error)[:500]

            records.append(record)

            print(json.dumps({
                "ticker": ticker,
                "status": record["status"],
                "fields_found": record.get("fields_found", 0)
            }))

            time.sleep(1.2)

        browser.close()

    payload = {
        "token": token,
        "batch_id": batch_id,
        "records": records
    }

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
