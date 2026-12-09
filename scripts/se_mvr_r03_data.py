"""Scope-qualified measurements for the existing MVR acquisition."""
from datetime import date, datetime, timezone
from decimal import Decimal
import json

from se_mvr_r03_collect import FUND, POCKET, POOL, QUEUE, USDC


def enrich(sources, load, body, add, identities, parses, number, token_units):
    def parsed(source, label):
        parses[source] = label

    def utc(epoch, scale=1):
        return datetime.fromtimestamp(epoch / scale, timezone.utc).isoformat()

    if "r03-holders" not in sources:
        return
    if "HYPE" in identities:
        holders = load("r03-holders")
        top = load("r03-holder-top")
        if isinstance(holders, dict) and isinstance(top, dict) and holders.get("token") == top.get("token") == "HYPE":
            count = holders["holdersCount"]
            balances = json.loads(body("r03-holders"), parse_float=Decimal)["holders"]
            if count == len(balances) == top.get("holdersCount") and holders["lastUpdate"] == top.get("lastUpdate"):
                observed = utc(holders["lastUpdate"])
                positive = [amount for amount in balances.values() if amount > 0]
                limit = "Single secondary provider index; one snapshot. Includes system and custodial addresses. Address counts do not measure people or beneficiaries. Seven-day method parity is unverified."
                add("HYPE-M04", "indexed_positive_addresses", len(positive), len(positive), "r03-holders",
                    "Positive balances in the HypurrScan indexed native HYPE holder set",
                    "HYPURR-NATIVE-HYPE-INDEX", limit, observed, ("r03-holder-top", "hyper-spot"))
                concentration = sum(sorted(positive, reverse=True)[:10]) / sum(positive)
                add("HYPE-M04", "indexed_top10_share", str(concentration), concentration, "r03-holders",
                    "Sum of ten largest positive indexed balances divided by summed positive balances",
                    "HYPURR-NATIVE-HYPE-INDEX", limit, observed, ("r03-holder-top", "hyper-spot"))
                parsed("r03-holders","INDEXED_ADDRESSES_AND_AGGREGATE_CONCENTRATION")
        request = sources["r03-fills"]["request"]
        if isinstance(request, dict) and request.get("user") == FUND and FUND in body("r03-hyper-fees").lower():
            fills = load("r03-fills")
            if isinstance(fills, list):
                pair = identities["HYPE"]["spot_market"]
                buys = [fill for fill in fills if fill.get("coin") == pair and fill.get("side") == "B"
                        and fill.get("dir") == "Buy" and number(fill["sz"]) > 0 and number(fill["px"]) > 0]
                if buys and len({fill["tid"] for fill in buys}) == len(buys):
                    start, end = (utc(fn(fill["time"] for fill in buys), 1000) for fn in (min, max))
                    amount = sum(number(fill["sz"]) for fill in buys)
                    spend = sum(number(fill["sz"]) * number(fill["px"]) for fill in buys)
                    limit = (f"{len(buys):,} purchases in {len(fills):,} returned fills, {start} to {end}. "
                             "Endpoint-capped sample. Positive matched quantities and price × size before fees. "
                             "Window completeness, lifetime flows and revenue attribution are unverified.")
                    for measure, value in (("fund_sample_hype", amount), ("fund_sample_usdc", spend)):
                        add("HYPE-M03", measure, str(value), value, "r03-fills",
                            "Gross native spot purchases in the response-limited Assistance Fund sample",
                            "AF-HYPE-USDC-BOUNDED-FILLS", limit, end, ("r03-hyper-fees", "hyper-spot"))
                    parsed("r03-fills", "BOUNDED_EXECUTED_NATIVE_SPOT_PURCHASES")
        markets = load("r03-hip3-xyz")
        if isinstance(markets, list) and len(markets) == 2 and "trade.xyz" in body("r03-xyz-doc").lower():
            for market, context in zip(markets[0]["universe"], markets[1], strict=True):
                if market["name"] == "xyz:SP500":
                    value = context["dayNtlVlm"]
                    add("HYPE-M06","xyz_sp500_turnover",value,value,"r03-hip3-xyz",
                        "Trade XYZ SP500 perpetual market dayNtlVlm", "XYZ-SP500",
                        "Single named HIP-3 market. Effective time and aggregate HIP-3 totals remain unverified.",
                        deps=("r03-xyz-doc","r03-sp-release")
                        if "Trade XYZ" in body("r03-sp-release") else ("r03-xyz-doc",))
                    parsed("r03-hip3-xyz","PARSED_NAMED_TRADE_XYZ_MARKET")
    market = load("r03-eth-market")
    if isinstance(market, list):
        results = {row["id"]:row["result"] for row in market if row.get("result")}
        pins = {req["params"][1] for req in sources["r03-eth-market"]["request"]}
        chain = {row["id"]:row["result"] for row in load("eth-block")}
        block = chain["final"]
        if chain["chain"] != "0x1" or pins != {block["number"]}:
            raise ValueError("R03 market observations must use the acquired finalized Ethereum block")
        at = utc(int(block["timestamp"],16))
        if int(results.get("asset-decimals","0"),16) == 6:
            def chain_row(metric, measure, key, definition, scope, limit, docs, decimals=6):
                if key in results:
                    raw = results[key]
                    add(metric,measure,raw,token_units(raw,decimals), "r03-eth-market", definition, scope,
                        f"Finalized Ethereum block {int(block['number'],16)}. {limit}", at,
                        ("eth-block",docs), "VERIFIED_CHAIN_READ")

            if POCKET.lower() in body("r03-sky-instances").lower():
                chain_row("SKY-M06","litepsm_pocket_cash","sky-pocket","USDC balance of documented Sky LitePSM Pocket",
                          "SKY-LITEPSM-POCKET","Scoped custody proxy. Executable redemption, fees, limits and system-wide cash remain unverified.",
                          "r03-sky-instances")
            docs = body("r03-maple-pool-doc").lower()
            if (POOL.lower() in docs and QUEUE.lower() in docs and
                    int(results.get("asset","0"),16) == int(USDC,16) and int(results.get("maple-share-decimals","0"),16) == 6):
                chain_row("SYRUP-M01","syrupusdc_book_assets","maple-assets","ERC-4626 totalAssets: syrupUSDC vault",
                          "MAPLE-SYRUPUSDC-VAULT","Booked vault assets only. Neither protocol AUM nor redeemable cash.",
                          "r03-maple-pool-doc")
                chain_row("SYRUP-M06","syrupusdc_direct_cash","maple-pool","USDC balance held directly by syrupUSDC vault",
                          "MAPLE-SYRUPUSDC-VAULT","The zero is specific to direct vault custody. Other contracts, executable liquidity and solvency remain unverified.",
                          "r03-maple-pool-doc")
                chain_row("SYRUP-M06","syrupusdc_queued_shares","maple-queue","syrupUSDC withdrawal manager totalShares",
                          "MAPLE-SYRUPUSDC-QUEUE","Queue snapshot at one contract. Zero shares does not establish redemptions for any other facility or time.",
                          "r03-maple-pool-doc")
            parsed("r03-eth-market","PARSED_FINALIZED_CONTRACT_VALUES")
    if "r03-sky-financial-api" in sources:
        enrich_sky(load, add, parsed, sources, number)
    if "852,840 SYRUP" in body("r03-maple-memo") and "136,768 USDT" in body("r03-maple-memo"):
        add("SYRUP-M03","memo_historical_purchase","852,840 SYRUP",852840,"r03-maple-memo",
            "Maple memo completed purchases: August 2026 publication", "MAPLE-MEMO-AUG-2026",
            "Publisher reported 136,768 USDT spent. Exact trade date, completeness, current period and transaction-level reconciliation remain unknown.",
            mark="STALE_HISTORICAL_REFERENCE")
        parsed("r03-maple-memo","PARSED_ATTRIBUTED_HISTORICAL_EXECUTION")


def enrich_sky(load, add, parsed, sources, number):
    def data(key):
        payload = load(key)
        return payload.get("data") if isinstance(payload,dict) else None

    def day(value):
        try:
            return date.fromisoformat(value).isoformat()
        except (ValueError, TypeError):
            return None

    for key,kind,field,metric,measure,definition in (
        ("r03-sky-financial-api","r03-sky-revenue","net_income","SKY-M02","operating_net_income",
         "Provider accounting-day net income: revenue less expense"),
        ("r03-sky-risk-api","r03-sky-capital","surplus_buffer","SKY-M05","reported_surplus_buffer",
         "Provider surplus_buffer accounting field"),
    ):
        row = data(key)
        if not isinstance(row,dict) or row.get(field) is None or not day(row.get("date")):
            continue
        literal = row[field]
        if field == "net_income" and abs(number(row["revenue"])-number(row["expense"])-number(literal)) > Decimal("0.000001"):
            continue
        add(metric,measure,literal,literal,key,definition,"SKY-DASH-"+measure.upper(),
            "Reporting date "+row["date"]+". Dashboard publisher methodology; intraday or incomplete accounting and not audited. Effective timestamp unspecified.",
            deps=(kind,),mark="ATTRIBUTED_PUBLISHER")
        parsed(key,"PARSED_SIGNED_PROVIDER_ACCOUNTING")
    key = "r03-sky-buybacks-api"
    items = data(key)
    acquired = sources[key]["acquired_at"]
    if isinstance(items,list) and acquired:
        days = [row for row in items if day(row.get("date")) and row["date"]<acquired[:10] and row.get("swap_count",0)>0]
        if days:
            row = max(days,key=lambda item:item["date"])
            if number(row["sky_amount"])>0 and number(row["usds_amount"])>0:
                for measure,field in (("daily_reported_sky_purchases","sky_amount"),("daily_reported_usds_spend","usds_amount")):
                    literal = row[field]
                    add("SKY-M03",measure,literal,literal,key,
                        "Sky dashboard daily executed buyback swap aggregate (UTC day)",
                        "SKY-BUYBACK-AGGREGATE-ENDED-UTC-DAY",
                        f"{row['date']} UTC, {row['swap_count']} provider-reported swaps. Purchases and spend exclude the separate burn and custody fields. Individual trades and threshold comparability remain unreconciled.",
                        deps=("r03-sky-buybacks",),mark="ATTRIBUTED_PUBLISHER")
                parsed(key,"PARSED_REPORTED_EXECUTED_SKY_AND_USDS")
    key = "r03-sky-credit-api"
    items = data(key)
    if isinstance(items,list):
        grove = [row for row in items if row.get("agent")=="grove" and row.get("date") and row.get("exposure") is not None]
        if grove:
            row = max(grove,key=lambda item:datetime.fromisoformat(item["date"]))
            add("SKY-M05","grove_exposure",row["exposure"],row["exposure"],key,
                "Sky dashboard RRC reporting: exposure for named Prime Grove", "SKY-RRC-GROVE",
                "Named aggregate publisher exposure. Borrower-level terms, risk-weighted attribution, defaults and encumbrance remain separate.",
                row["date"],("r03-sky-capital",),"ATTRIBUTED_PUBLISHER")
            parsed(key,"PARSED_NAMED_GROVE_AGGREGATE_EXPOSURE")
