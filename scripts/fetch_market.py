#!/usr/bin/env python3
"""한국 주식 시황·수급 스냅샷 수집기 (표준 라이브러리만 사용).

네이버 금융/증권 공개 엔드포인트에서 아래 데이터를 수집해
``data/latest.json`` 과 ``data/history/YYYY-MM-DD.json`` 으로 저장한다.

- 코스피·코스닥 지수 (종가, 등락폭, 등락률, 시가/고가/저가, 거래대금)
- 원/달러 환율 (달러인덱스·유로·엔·위안 포함)
- 코스피·코스닥 투자자별 순매수 (외국인·기관계·개인 + 기관 세부)
- 시가총액 상위, 거래대금 상위, 배당수익률 상위, 저PBR 가치주, 반도체 대표주

KRX 로그인이나 API 키가 필요 없고, 실패 시 다른 공개 엔드포인트로
폴백한다. 개인정보·계좌·비밀키는 전혀 다루지 않는다.

사용법:
    python3 scripts/fetch_market.py                 # data/ 갱신 + 요약 출력
    python3 scripts/fetch_market.py --out-dir DIR   # 저장 폴더 지정
    python3 scripts/fetch_market.py --no-write      # 수집·검증만 (파일 안 씀)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = ROOT

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": "https://stock.naver.com/",
}

# ---------------------------------------------------------------- endpoints
URL_INDEX_POLL = "https://polling.finance.naver.com/api/realtime/domestic/index/{code}"
URL_INDEX_BASIC = "https://m.stock.naver.com/api/index/{code}/basic"
URL_FX_MAJORS = "https://stock.naver.com/api/securityService/marketindex/majors/exchange"
URL_TREND_DAILY = "https://stock.naver.com/api/domestic/market/trend/daily"
URL_RANKING = "https://stock.naver.com/api/domestic/market/stock/ranking"
URL_DIVIDENDS = "https://stock.naver.com/api/stockSecurity/dividends/v2/domestic"
URL_LOW_PBR = "https://stock.naver.com/api/stockSecurity/items/v2/domestic"
URL_STOCK_BASIC = "https://m.stock.naver.com/api/stock/{code}/basic"

# 투자자 코드 → 그룹 (네이버 증권 투자자별 매매동향 기준)
# 3100 은 3000(투신)에, 7000 은 6000(연기금등)에, 9001 은 9000(외국인)에 합산된다.
INVESTOR_CODE_GROUP = {
    "1000": "financial",        # 금융투자
    "2000": "insurance",        # 보험
    "3000": "private",          # 투신
    "3100": "private",          # 사모 (투신에 합산)
    "4000": "bank",             # 은행
    "5000": "otherFinancial",   # 기타금융기관
    "6000": "pensionFund",      # 연기금등
    "7000": "pensionFund",      # 연기금등 (합산)
    "7100": "otherCorporation", # 기타법인
    "8000": "individual",       # 개인
    "9000": "foreign",          # 외국인
    "9001": "foreign",          # 외국인 (합산)
}
INSTITUTION_KEYS = (
    "financial", "insurance", "private", "bank",
    "otherFinancial", "pensionFund", "otherCorporation",
)

# 반도체 대표주 (시가총액 상위 100위 안에서 이 목록에 해당하는 종목을 뽑는다)
SEMICONDUCTOR_CODES = [
    "005930",  # 삼성전자
    "000660",  # SK하이닉스
    "402340",  # SK스퀘어
    "042700",  # 한미반도체
    "009150",  # 삼성전기
    "058470",  # 리노공업
    "403870",  # HPSP
    "000990",  # DB하이텍
    "039030",  # 이오테크닉스
    "036930",  # 주성엔지니어링
    "240810",  # 원익IPS
    "319660",  # 피에스케이
    "031980",  # 피에스케이홀딩스
    "084370",  # 유진테크
    "064760",  # 티씨케이
    "357780",  # 솔브레인
    "005290",  # 동진쎄미켐
    "281820",  # 케이씨텍
    "095340",  # ISC
    "095610",  # 테스
    "080220",  # 제주반도체
    "222800",  # 심텍
    "131290",  # 티에스이
    "101160",  # 월덱스
]


class FetchError(RuntimeError):
    pass


# ---------------------------------------------------------------- helpers
def http_get_json(url: str, timeout: int = 20, retries: int = 3, params: dict | None = None):
    """GET JSON with a small retry/backoff. Raises FetchError on final failure."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(1.2 * (attempt + 1))
    raise FetchError(f"GET 실패: {url} ({last_err})")


def num(value, default=None):
    """'5,150.48' / '-3.18' / 178400 → float. 값이 없으면 default."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", "").replace("원", "").replace("%", "")
    if s in ("", "-", "N/A", "null", "None"):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def won(value) -> int | None:
    """정수 원 단위 값 변환."""
    v = num(value)
    return int(round(v)) if v is not None else None


def as_int(value):
    v = num(value)
    return int(v) if v is not None else None


def fmt_kst(now: datetime) -> str:
    return now.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- indices
def fetch_index(code: str) -> dict:
    """지수 1개. 1차: polling(시가/고가/저가/거래대금 포함), 2차: m.stock basic."""
    try:
        d = http_get_json(URL_INDEX_POLL.format(code=code))
        row = (d.get("datas") or [{}])[0]
        close = num(row.get("closePriceRaw"), num(row.get("closePrice")))
        if close is not None:
            return {
                "code": code,
                "name": row.get("stockName") or code,
                "close": close,
                "change": num(row.get("compareToPreviousClosePriceRaw"), num(row.get("compareToPreviousClosePrice"))),
                "changeRate": num(row.get("fluctuationsRatioRaw"), num(row.get("fluctuationsRatio"))),
                "open": num(row.get("openPriceRaw")),
                "high": num(row.get("highPriceRaw")),
                "low": num(row.get("lowPriceRaw")),
                "volume": won(row.get("accumulatedTradingVolumeRaw")),
                "tradingValue": won(row.get("accumulatedTradingValueRaw")),
                "marketStatus": row.get("marketStatus"),
                "tradedAt": row.get("localTradedAt"),
                "source": "polling.finance.naver.com",
            }
    except FetchError:
        pass

    # fallback: m.stock basic
    d = http_get_json(URL_INDEX_BASIC.format(code=code))
    close = num(d.get("closePrice"))
    if close is None:
        raise FetchError(f"지수 데이터 없음: {code}")
    return {
        "code": code,
        "name": d.get("stockName") or code,
        "close": close,
        "change": num(d.get("compareToPreviousClosePrice")),
        "changeRate": num(d.get("fluctuationsRatio")),
        "open": None,
        "high": None,
        "low": None,
        "volume": None,
        "tradingValue": None,
        "marketStatus": d.get("marketStatus"),
        "tradedAt": d.get("localTradedAt"),
        "source": "m.stock.naver.com",
    }


# ---------------------------------------------------------------- FX
def fetch_fx() -> dict:
    rows = http_get_json(URL_FX_MAJORS)
    out = {}
    for r in rows or []:
        code = r.get("reutersCode") or r.get("symbolCode")
        if code not in ("FX_USDKRW", "FX_JPYKRW", "FX_EURKRW", "FX_CNYKRW", ".DXY"):
            continue
        key = {"FX_USDKRW": "USDKRW", "FX_JPYKRW": "JPYKRW",
               "FX_EURKRW": "EURKRW", "FX_CNYKRW": "CNYKRW", ".DXY": "DXY"}[code]
        out[key] = {
            "code": code,
            "name": r.get("name"),
            "value": num(r.get("closePrice")),
            "change": num(r.get("fluctuations")),
            "changeRate": num(r.get("fluctuationsRatio")),
            "direction": (r.get("fluctuationsType") or {}).get("text"),
            "tradedAt": r.get("localTradedAt"),
            "marketStatus": r.get("marketStatus"),
        }
    if "USDKRW" not in out or out["USDKRW"]["value"] is None:
        raise FetchError("원/달러 환율 데이터 없음")
    return out


# ---------------------------------------------------------------- investor flows
def aggregate_flows(net_amounts: list[dict]) -> dict:
    groups = {k: 0 for k in set(INVESTOR_CODE_GROUP.values())}
    for row in net_amounts or []:
        g = INVESTOR_CODE_GROUP.get(str(row.get("investorGubun")))
        if g:
            groups[g] += int(num(row.get("diffValue"), 0) or 0)
    institution = sum(groups[k] for k in INSTITUTION_KEYS)
    total_abs = sum(abs(groups[k]) for k in ("individual", "foreign")) + abs(institution)
    return {
        "individual": groups["individual"],
        "foreign": groups["foreign"],
        "institution": institution,
        "financial": groups["financial"],
        "insurance": groups["insurance"],
        "private": groups["private"],
        "bank": groups["bank"],
        "otherFinancial": groups["otherFinancial"],
        "pensionFund": groups["pensionFund"],
        "otherCorporation": groups["otherCorporation"],
        "_totalAbs": total_abs,
    }


def fetch_flows(market: str, now: datetime) -> dict:
    """가장 최근 '마감된' 영업일의 투자자별 순매수.

    장 시작 전(아침 7시)이나 휴장일에는 API 가 직전 영업일 데이터를 준다.
    장중(15:40 이전)에 오늘 날짜가 오면 아직 집계 중이므로 건너뛴다.
    """
    today = now.astimezone(KST).date()
    before_close = now.astimezone(KST).time() < datetime.strptime("15:40", "%H:%M").time()

    for back in range(0, 12):
        bizdate = today - timedelta(days=back)
        if back == 0 or True:
            # bizdate 를 오늘로 주면 API 가 그 날짜 이전 최근 영업일부터 내려준다.
            q = {
                "tradeType": "KRX",
                "marketType": market,
                "bizdate": bizdate.strftime("%Y%m%d"),
                "startIdx": "0",
                "pageSize": "8",
            }
            try:
                d = http_get_json(URL_TREND_DAILY, params=q)
            except FetchError:
                continue
            content = d.get("content") or []
            for row in content:
                bd = str(row.get("bizdate") or "")
                if len(bd) != 8:
                    continue
                bd_date = datetime.strptime(bd, "%Y%m%d").date()
                if bd_date > today:
                    continue
                if bd_date == today and before_close:
                    continue
                agg = aggregate_flows(row.get("netAmounts"))
                if agg.pop("_totalAbs") == 0:
                    continue
                return {
                    "market": market,
                    "date": f"{bd[:4]}-{bd[4:6]}-{bd[6:]}",
                    "individual": agg["individual"],
                    "foreign": agg["foreign"],
                    "institution": agg["institution"],
                    "breakdown": {
                        "financial": agg["financial"],
                        "insurance": agg["insurance"],
                        "private": agg["private"],
                        "bank": agg["bank"],
                        "otherFinancial": agg["otherFinancial"],
                        "pensionFund": agg["pensionFund"],
                        "otherCorporation": agg["otherCorporation"],
                    },
                    "unit": "KRW",
                    "source": "stock.naver.com /api/domestic/market/trend/daily",
                }
            if content:
                # 데이터가 있지만 유효한 날짜가 없으면 다음 날짜로 넘어간다.
                continue
    raise FetchError(f"투자자별 수급 데이터 없음: {market}")


# ---------------------------------------------------------------- stocks
def normalize_ranking_item(x: dict, section_hint: str | None = None) -> dict:
    krx = x.get("krx") or {}
    return {
        "code": x.get("itemCode"),
        "name": x.get("itemName"),
        "market": x.get("marketType"),
        "price": won(krx.get("currentPrice")),
        "change": won(krx.get("changePrice")),
        "changeRate": num(krx.get("changeRate")),
        "marketCap": won(krx.get("marketCap")),
        "tradingValue": won(krx.get("tradingValue")),
        "volume": won(krx.get("tradingVolume")),
        "per": num(x.get("per")),
        "pbr": num(x.get("pbr")),
        "dividendRate": num(x.get("dividendRate")),
        "foreignHoldRatio": num(x.get("foreignHoldRatio")),
    }


def fetch_ranking(market: str, listing_type: str, size: int = 10) -> list[dict]:
    q = {
        "exchangeType": "krx",
        "index": "0",
        "size": str(size),
        "listingType": listing_type,
        "marketType": market,
    }
    d = http_get_json(URL_RANKING, params=q)
    return [normalize_ranking_item(x) for x in (d.get("items") or [])]


def fetch_dividends(market: str, size: int = 10) -> list[dict]:
    q = {
        "sortType": "dividendDesc",
        "exchangeType": "KRX",
        "index": "0",
        "size": str(size),
        "marketType": market,
    }
    d = http_get_json(URL_DIVIDENDS, params=q)
    out = []
    for x in d.get("items") or []:
        out.append({
            "code": x.get("itemCode"),
            "name": x.get("itemName"),
            "market": x.get("marketType"),
            "price": won(x.get("currentPrice")),
            "change": won(x.get("changePrice")),
            "changeRate": num(x.get("changeRate")),
            "marketCap": won(x.get("marketCap")),
            "per": num(x.get("per")),
            "pbr": num(x.get("pbr")),
            "dividendRate": num(x.get("dividendRate")),
            "dividendAmount": num(x.get("dividendAmount")),
            "payoutRatio": num(x.get("payoutRatio")),
        })
    return out


def fetch_low_pbr(market: str, size: int = 30) -> list[dict]:
    q = {
        "listingType": "lowPbrListing",
        "listingExchangeType": "krx",
        "index": "0",
        "size": str(size),
        "marketType": market.lower(),  # 소문자만 허용
    }
    d = http_get_json(URL_LOW_PBR, params=q)
    out = []
    for x in d.get("items") or []:
        krx = x.get("krx") or {}
        out.append({
            "code": x.get("itemCode"),
            "name": x.get("itemName"),
            "market": x.get("marketType"),
            "price": won(krx.get("currentPrice")),
            "change": won(krx.get("changePrice")),
            "changeRate": num(krx.get("changeRate")),
            "marketCap": won(krx.get("marketCap")),
            "per": num(x.get("per")),
            "pbr": num(x.get("pbr")),
            "dividendRate": num(x.get("dividendRate")),
        })
    return out


# ---------------------------------------------------------------- collect
def collect(now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    warnings: list[str] = []

    indices = {}
    for code in ("KOSPI", "KOSDAQ"):
        try:
            indices[code] = fetch_index(code)
        except FetchError as exc:
            warnings.append(f"{code} 지수 수집 실패: {exc}")
            indices[code] = None

    try:
        fx = fetch_fx()
    except FetchError as exc:
        warnings.append(f"환율 수집 실패: {exc}")
        fx = {}

    flows = {}
    for market in ("KOSPI", "KOSDAQ"):
        try:
            flows[market] = fetch_flows(market, now)
        except FetchError as exc:
            warnings.append(f"{market} 수급 수집 실패: {exc}")
            flows[market] = None

    # 시가총액 상위 (KOSPI/KOSDAQ 각 5)
    market_cap_top: dict[str, list[dict]] = {}
    trading_value_pool: list[dict] = []
    top100_pool: list[dict] = []
    for market in ("KOSPI", "KOSDAQ"):
        try:
            top = fetch_ranking(market, "marketCapDesc", 100)
            top100_pool.extend(top)
            market_cap_top[market] = top[:5]
            tv = fetch_ranking(market, "tradingValueDesc", 10)
            trading_value_pool.extend(tv)
        except FetchError as exc:
            warnings.append(f"{market} 순위 수집 실패: {exc}")
            market_cap_top[market] = []

    trading_value_top = sorted(
        [x for x in trading_value_pool if x.get("tradingValue")],
        key=lambda x: x["tradingValue"], reverse=True,
    )[:10]

    # 배당수익률 상위 (KOSPI/KOSDAQ 합산 상위 8)
    dividend_pool: list[dict] = []
    for market in ("KOSPI", "KOSDAQ"):
        try:
            dividend_pool.extend(fetch_dividends(market, 10))
        except FetchError as exc:
            warnings.append(f"{market} 배당 순위 수집 실패: {exc}")
    dividend_top = sorted(
        [x for x in dividend_pool if x.get("dividendRate") is not None and (x.get("marketCap") or 0) >= 3e11],
        key=lambda x: x["dividendRate"], reverse=True,
    )[:8]

    # 저PBR 가치주 (시총 3,000억 이상)
    pbr_pool: list[dict] = []
    for market in ("KOSPI", "KOSDAQ"):
        try:
            pbr_pool.extend(fetch_low_pbr(market, 30))
        except FetchError as exc:
            warnings.append(f"{market} 저PBR 순위 수집 실패: {exc}")
    value_top = sorted(
        [x for x in pbr_pool if x.get("pbr") is not None and (x.get("marketCap") or 0) >= 3e11],
        key=lambda x: x["pbr"],
    )[:8]

    # 반도체 대표주 (시총 상위 100위 풀에서 선별, 시총 순)
    semiconductor_top = sorted(
        [x for x in top100_pool if x.get("code") in SEMICONDUCTOR_CODES],
        key=lambda x: x.get("marketCap") or 0, reverse=True,
    )[:10]

    if not any(indices.values()):
        raise FetchError("모든 지수 수집 실패 — 네트워크 또는 소스 확인 필요")

    # 기준일: 수급 데이터 날짜 우선, 없으면 지수 거래일
    market_date = None
    for market in ("KOSPI", "KOSDAQ"):
        if flows.get(market):
            market_date = flows[market]["date"]
            break
    if not market_date:
        traded = (indices.get("KOSPI") or {}).get("tradedAt") or ""
        market_date = traded[:10] if len(traded) >= 10 else now.astimezone(KST).strftime("%Y-%m-%d")

    data = {
        "schemaVersion": 1,
        "generatedAt": now.astimezone(KST).isoformat(timespec="seconds"),
        "generatedAtText": fmt_kst(now),
        "marketDate": market_date,
        "indices": indices,
        "fx": fx,
        "flows": flows,
        "stocks": {
            "marketCapTop": market_cap_top,
            "tradingValueTop": trading_value_top,
            "dividendTop": dividend_top,
            "valueTop": value_top,
            "semiconductorTop": semiconductor_top,
        },
        "warnings": warnings,
        "sources": [
            "polling.finance.naver.com (국내 지수)",
            "stock.naver.com /api/securityService/marketindex/majors/exchange (환율)",
            "stock.naver.com /api/domestic/market/trend/daily (투자자별 매매동향)",
            "stock.naver.com /api/domestic/market/stock/ranking (시가총액·거래대금 순위)",
            "stock.naver.com /api/stockSecurity/dividends/v2/domestic (배당)",
            "stock.naver.com /api/stockSecurity/items/v2/domestic (저PBR)",
        ],
        "disclaimer": "공개 데이터 기반 참고용 시황 요약입니다. 투자 판단의 근거로 삼기 전 원천 데이터를 확인하세요. 투자 권유가 아닙니다.",
    }
    return data


# ---------------------------------------------------------------- output
def eok(v) -> str:
    """원 단위 → '억원' 문자열 (부호 포함)."""
    if v is None:
        return "-"
    sign = "+" if v > 0 else ("-" if v < 0 else "")
    return f"{sign}{abs(v) / 1e8:,.0f}억"


def summarize(data: dict) -> str:
    lines = []
    lines.append(f"[한국 주식 스냅샷] 기준일 {data['marketDate']} · 수집 {data['generatedAtText']} KST")
    lines.append("■ 지수")
    for key in ("KOSPI", "KOSDAQ"):
        idx = (data.get("indices") or {}).get(key)
        if not idx:
            lines.append(f"- {key}: 수집 실패")
            continue
        chg = idx.get("change") or 0
        rate = idx.get("changeRate") or 0
        lines.append(
            f"- {idx['name']} {idx['close']:,.2f} ({chg:+,.2f}, {rate:+.2f}%) "
            f"[{idx.get('marketStatus') or '-'}]"
        )
    fx = (data.get("fx") or {}).get("USDKRW")
    if fx:
        lines.append("■ 환율")
        lines.append(f"- 원/달러 {fx['value']:,.2f} ({fx.get('change') or 0:+,.2f}, {fx.get('changeRate') or 0:+.2f}%)")
    lines.append("■ 투자자별 순매수 (당일, 억원)")
    for key in ("KOSPI", "KOSDAQ"):
        f = (data.get("flows") or {}).get(key)
        if not f:
            lines.append(f"- {key}: 수집 실패")
            continue
        b = f["breakdown"]
        lines.append(
            f"- {key}: 외국인 {eok(f['foreign'])} / 기관계 {eok(f['institution'])} / 개인 {eok(f['individual'])}"
        )
        lines.append(
            "  · 기관 세부: 금융투자 {a} / 보험 {b} / 투신(사모) {c} / 은행 {d} / 기타금융 {e} / 연기금등 {f} / 기타법인 {g}".format(
                a=eok(b["financial"]), b=eok(b["insurance"]), c=eok(b["private"]), d=eok(b["bank"]),
                e=eok(b["otherFinancial"]), f=eok(b["pensionFund"]), g=eok(b["otherCorporation"]),
            )
        )
    st = data.get("stocks") or {}

    def stock_line(x):
        per = f"PER {x['per']:.1f}" if x.get("per") is not None else "PER -"
        return f"{x['name']}({x['code']}·{x['market']}) {x.get('price') or 0:,.0f}원 {(x.get('changeRate') or 0):+.2f}% {per}"

    if st.get("marketCapTop"):
        lines.append("■ 시가총액 상위")
        for mt in ("KOSPI", "KOSDAQ"):
            for x in st["marketCapTop"].get(mt) or []:
                lines.append(f"- {stock_line(x)} 시총 {x['marketCap']/1e12:,.1f}조")
    if st.get("tradingValueTop"):
        lines.append("■ 거래대금 상위")
        for x in st["tradingValueTop"][:5]:
            lines.append(f"- {stock_line(x)} 거래대금 {x['tradingValue']/1e8:,.0f}억")
    if st.get("dividendTop"):
        lines.append("■ 배당수익률 상위")
        for x in st["dividendTop"][:5]:
            lines.append(f"- {x['name']}({x['code']}) 배당수익률 {x['dividendRate']:.2f}% {stock_line(x)}")
    if st.get("valueTop"):
        lines.append("■ 저PBR 가치주")
        for x in st["valueTop"][:5]:
            lines.append(f"- {x['name']}({x['code']}) PBR {x['pbr']:.2f} {stock_line(x)}")
    if st.get("semiconductorTop"):
        lines.append("■ 반도체 대표주")
        for x in st["semiconductorTop"][:5]:
            lines.append(f"- {stock_line(x)} 시총 {x['marketCap']/1e12:,.1f}조")
    if data.get("warnings"):
        lines.append("※ 경고: " + " | ".join(data["warnings"]))
    return "\n".join(lines)


def write_outputs(data: dict, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    data_dir = out_dir / "data"
    hist_dir = data_dir / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)

    latest = data_dir / "latest.json"
    latest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    hist = hist_dir / f"{data['marketDate']}.json"
    hist.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # history/index.json: 최신 30개 날짜 목록 (프런트의 추이 표용)
    dates = sorted(
        [p.stem for p in hist_dir.glob("*.json") if p.stem != "index" and len(p.stem) == 10],
        reverse=True,
    )[:30]
    index_path = hist_dir / "index.json"
    index_path.write_text(json.dumps({"dates": dates}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [latest, hist, index_path]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="한국 주식 시황·수급 스냅샷 수집기")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="data/ 를 저장할 루트 폴더")
    ap.add_argument("--no-write", action="store_true", help="수집·요약만 하고 파일을 쓰지 않음")
    ap.add_argument("--json", action="store_true", help="요약 대신 JSON 전체를 stdout 으로 출력")
    args = ap.parse_args(argv)

    try:
        data = collect()
    except FetchError as exc:
        print(f"[fetch_market] 치명적 오류: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(summarize(data))

    if not args.no_write:
        paths = write_outputs(data, Path(args.out_dir))
        print("[fetch_market] 저장: " + ", ".join(str(p) for p in paths), file=sys.stderr)

    # 지수(핵심) 조회가 하나라도 비면 실패로 알린다. 나머지 경고는 출력에 남는다.
    return 0 if all((data.get("indices") or {}).values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
