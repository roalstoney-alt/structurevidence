#!/usr/bin/env python3
"""Manual read-only scope extension for the existing MVR collector."""
import argparse
from pathlib import Path

from se_mvr_collect import ROOT, HYPER, ETH, collect, rpc

POCKET="0x37305B1cD40574E4C5Ce33f8e8306Be057fD7341"
USDC="0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
POOL="0x80ac24aA929eaF5013f6436cdA2a7ba190f5Cc0b"
QUEUE="0x1bc47a0Dd0FdaB96E9eF982fdf1F34DC6207cfE3"
FUND="0xfefefefefefefefefefefefefefefefefefefefe"
LITE_REPO="https://raw.githubusercontent.com/sky-ecosystem/dss-lite-psm/main/"
SKY_DATA="https://sky.data.blockanalitica.com/internal"
SOURCES={
 "r03-holder-schema":("HYPE","HypurrScan","API definition and scope","https://api.hypurrscan.io/openapi.json"),
 "r03-holders":("HYPE","HypurrScan","Indexed HyperCore spot address counts and balances","https://api.hypurrscan.io/holders/HYPE"),
 "r03-holder-top":("HYPE","HypurrScan","Bounded index comparison","https://api.hypurrscan.io/holdersWithLimit/HYPE/10"),
 "r03-retained":("HYPE","DefiLlama","Secondary protocol revenue provenance check","https://api.llama.fi/summary/fees/hyperliquid?dataType=dailyProtocolRevenue"),
 "r03-hyper-fees":("HYPE","Hyperliquid","Fee distribution and Assistance Fund semantics","https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees"),
 "r03-fund":("HYPE","Hyperliquid","Assistance Fund native spot balances",HYPER),
 "r03-fills":("HYPE","Hyperliquid","Bounded public system address fill check",HYPER),
 "r03-hip3-xyz":("HYPE","Hyperliquid","Trade XYZ dex per-market contexts",HYPER),
 "r03-xyz-doc":("HYPE","Trade XYZ","HIP-3 traditional reference market identity","https://docs.trade.xyz/"),
 "r03-sp-license":("HYPE","S&P Dow Jones Indices","Named index market provenance","https://www.spglobal.com/spdji/en/documents/index-news-and-announcements/20260318-spdji-licenses-sp-500-tokenized-perpetual-contracts.pdf"),
 "r03-sky-buybacks":("SKY","Sky","Official executed buyback dashboard, daily granularity","https://financial.skyeco.com/buybacks"),
 "r03-sky-revenue":("SKY","Sky","Official reporting-period income and surplus","https://financial.skyeco.com/financials/revenue"),
 "r03-sky-settlement":("SKY","Sky","Official reporting and onchain settlement distinction","https://financial.skyeco.com/financials/settlement-cycle"),
 "r03-sky-capital":("SKY","Sky","Canonical capital buffer balance sheet","https://financial.skyeco.com/financials/balance-sheet"),
 "r03-sky-psm-doc":("SKY","Sky","Verified LitePSM deployment and cash scope","https://developers.skyeco.com/guides/psm/litepsm/"),
 "r03-sky-license":("SKY","Sky","AGPL notice for source code witness",LITE_REPO+"LICENSE"),
 "r03-sky-psm-code":("SKY","Sky","AGPL LitePSM contract source",LITE_REPO+"src/DssLitePsm.sol"),
 "r03-sky-instances":("SKY","Sky","Authoritative public Pocket/USDC relationship",LITE_REPO+"README.md"),
 "r03-maple-pool-doc":("SYRUP","Maple","Official deployment addresses and queue interface","https://raw.githubusercontent.com/maple-labs/maple-docs/master/integrate/ethereum-mainnet/frontend-integration.md"),
 "r03-maple-memo":("SYRUP","Maple","Reported completed historical buyback","https://maple.finance/insights/maple-memo-august-2026"),
 "r03-maple-policy":("SYRUP","Maple Governance","Buyback policy versus execution","https://community.maple.finance/t/mip-021-a-rules-based-buyback-that-scales-with-revenue/1153"),
 "r03-maple-architecture":("SYRUP","Maple","Pool, LoanManager and withdrawal scopes","https://docs.maple.finance/technical-resources/protocol-overview/smart-contract-architecture"),
 "r03-sky-financial-api":("SKY","Sky dashboard / Block Analitica","Publisher accounting-day operating figures",SKY_DATA+"/accounting/financials/"),
 "r03-sky-buybacks-api":("SKY","Sky dashboard / Block Analitica","Publisher daily swaps, proceeds and burns in separate fields",SKY_DATA+"/buyback/historic/?days_ago=7"),
 "r03-sky-risk-api":("SKY","Sky dashboard / Block Analitica","Publisher surplus buffer accounting and capital layers",SKY_DATA+"/risk/info/"),
 "r03-sky-credit-api":("SKY","Sky dashboard / Block Analitica","Reporting scope for named Prime credit exposure",SKY_DATA+"/rrc/historic/?days_ago=1"),
 "r03-sky-msc-api":("SKY","Sky dashboard / Block Analitica","Settlement reporting and event calendar",SKY_DATA+"/msc/"),
 "r03-sp-release":("HYPE","S&P Dow Jones Indices","Named SP500 licensing announcement", "https://press.spglobal.com/2026-03-18-S-P-Dow-Jones-Indices-Licenses-S-P-500-R-to-Trade-XYZ-for-Perpetual-Contracts-on-Hyperliquid"),
 "r03-eth-market":("SHARED","Ethereum via PublicNode","Block-pinned cash, booked assets and queue; no transaction submission",ETH),
}
REQUESTS={
 "r03-fund":{"type":"spotClearinghouseState","user":FUND},
 "r03-fills":{"type":"userFills","user":FUND},
 "r03-hip3-xyz":{"type":"metaAndAssetCtxs","dex":"xyz"},
}
def market_calls(block):
    def call(name, to, data):
        return rpc("eth_call",[{"to":to,"data":"0x"+data},block],name)
    def balance(name,account):
        return call(name,USDC,"70a08231"+account[2:].lower().zfill(64))
    return [
        call("asset",POOL,"38d52e0f"),call("asset-decimals",USDC,"313ce567"),
        balance("sky-pocket",POCKET),balance("maple-pool",POOL),
        call("maple-assets",POOL,"01e1d114"),call("maple-share-decimals",POOL,"313ce567"),
        call("maple-queue",QUEUE,"3a98ef39"),
    ]
def run(destination):
    return collect(destination,extra_sources=SOURCES,extra_requests=REQUESTS,extra_pinned={"r03-eth-market":market_calls})
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_capture_directory",type=Path)
    destination=parser.parse_args().private_capture_directory.resolve()
    if destination.is_relative_to(ROOT):
        raise SystemExit("Capture outside the repository")
    run(destination)
