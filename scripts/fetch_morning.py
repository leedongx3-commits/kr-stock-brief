#!/usr/bin/env python3
"""아침 개장 전 미국·매크로 브리프 수집기 (파이썬 표준 라이브러리만 사용).

무료 공개 데이터(Yahoo Finance chart API, 네이버 금융 공개 엔드포인트)를 인증 없이
조회해 아래 지표를 모아 ``data/morning.json`` 으로 저장한다.

- 미국 증시: 다우지수(^DJI), S&P 500(^GSPC), 나스닥(^IXIC), 필라델피아 반도체(^SOX)
- 미국 대표 반도체주: 엔비디아(NVDA), 마이크론(MU) — 종가 및 전일 대비 등락률
- 매크로: 원/달러 환율(USD/KRW), WTI 유가(CL=F), 미국 국채 10년물 금리(^TNX)
- 한국 대장주 10종목 전일 종가/등락률 (네이버 증권 공개 시세)
- 생성 시각(KST) 및 간단한 자동 요약(미 증시 방향·반도체 강약·환율 수준)

조세·계좌·비밀키 등 개인정보는 전혀 다루지 않는다.

사용법:
    python3 scripts/fetch_morning.py                 # data/morning.json 갱신 + 요약 출력
    python3 scripts/fetch_morning.py --out-dir DIR   # 저장 폴더 지정
    python3 scripts/fetch_morning.py --no-write      # 수집·검증만 (파일 안 씀)
    python3 scripts/fetch_morning.py --json          # JSON 전체를 stdout 으로 출력
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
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
}

# ---------------------------------------------------------------- endpoints
YAHOO_HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
URL_YAHOO_CHART = "https://{host}/v8/finance/chart/{symbol}?interval=1d&range={range}"
URL_NAVER_FX = "https://stock.naver.com/api/securityService/marketindex/majors/exchange"
URL_NAVER_STOCK_POLL = "https://polling.finance.naver.com/api/realtime/domestic/stock/{code}"
URL_NAVER_STOCK_BASIC = "https://m.stock.naver.com/api/stock/{code}/basic"

# ---------------------------------------------------------------- targets
# (Yahoo symbol, 짧은 코드, 화면 표시 이름)
US_INDICES = [
    ("^DJI", "DJI", "다우지수"),
    ("^GSPC", "SPX", "S&P 500"),
    ("^IXIC", "IXIC", "나스닥"),
    ("^SOX", "SOX", "필라델피아 반도체"),
]
US_STOCKS = [
    ("NVDA", "NVDA", "엔비디아"),
    ("MU", "MU", "마이크론"),
]
MACRO_YAHOO = [
    ("CL=F", "WTI", "WTI 유가", "usd"),
    ("^TNX", "US10Y", "미 국채 10년물", "pct"),
]
# 한국 대장주 10종목 (네이버 종목코드)
KR_STOCKS = [
    ("005930", "삼성전자"),
    ("000660", "SK하이닉스"),
    ("005380", "현대차"),
    ("000270", "기아"),
    ("012450", "한화에어로스페이스"),
    ("329180", "HD현대중공업"),
    ("035420", "NAVER"),
    ("105560", "KB금융"),
    ("373220", "LG에너지솔루션"),
    ("034020", "두산에너빌리티"),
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
    s = str(value).strip().replace(",", "").replace("원", "").replace("%", "").replace("$", "")
    if s in ("", "-", "N/A", "null", "None"):
        return default
    try:
        return float(s)
    except ValueError:
        return default


def rnd(v, digits: int):
    return None if v is None else round(v, digits)


def fmt_kst(now: datetime) -> str:
    return now.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- Yahoo Finance
def fetch_yahoo_series(symbol: str, tz_name: str = "America/New_York", range_: str = "10d") -> dict:
    """Yahoo Finance chart API 일봉 시리즈에서 마지막 종가와 전일 종가를 뽑는다."""
    last_err: Exception | None = None
    data = None
    for host in YAHOO_HOSTS:
        url = URL_YAHOO_CHART.format(host=host, symbol=urllib.parse.quote(symbol), range=range_)
        try:
            data = http_get_json(url)
            if data and data.get("chart", {}).get("result"):
                break
        except FetchError as exc:
            last_err = exc
    if not data or not data.get("chart", {}).get("result"):
        raise FetchError(f"Yahoo 시세 없음: {symbol} ({last_err or 'empty'})")

    result = data["chart"]["result"][0]
    meta = result.get("meta") or {}
    timestamps = result.get("timestamp") or []
    quotes = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quotes.get("close") or []

    points = [(t, c) for t, c in zip(timestamps, closes) if isinstance(c, (int, float))]
    if len(points) >= 2:
        last_ts, last_close = points[-1]
        prev_close = points[-2][1]
    elif len(points) == 1:
        last_ts, last_close = points[0]
        prev_close = num(meta.get("chartPreviousClose"), num(meta.get("previousClose")))
    else:
        last_close = num(meta.get("regularMarketPrice"))
        prev_close = num(meta.get("chartPreviousClose"), num(meta.get("previousClose")))
        last_ts = meta.get("regularMarketTime")
        if last_close is None or prev_close is None:
            raise FetchError(f"Yahoo 종가 데이터 없음: {symbol}")

    try:
        session_date = datetime.fromtimestamp(int(last_ts), tz=ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:
        session_date = None

    change = last_close - prev_close
    change_rate = (change / prev_close * 100.0) if prev_close else None
    return {
        "symbol": symbol,
        "name": meta.get("shortName") or meta.get("longName") or symbol,
        "close": last_close,
        "prevClose": prev_close,
        "change": change,
        "changeRate": change_rate,
        "sessionDate": session_date,
        "currency": meta.get("currency"),
        "exchangeTimezone": meta.get("exchangeTimezoneName") or tz_name,
        "source": "query1.finance.yahoo.com /v8/finance/chart",
    }


def yahoo_asset(symbol: str, code: str, name: str, kind: str, tz_name: str = "America/New_York") -> dict:
    s = fetch_yahoo_series(symbol, tz_name=tz_name)
    out = {
        "code": code,
        "name": name,
        "symbol": symbol,
        "kind": kind,
        "close": rnd(s["close"], 4),
        "prevClose": rnd(s["prevClose"], 4),
        "change": rnd(s["change"], 4),
        "changeRate": rnd(s["changeRate"], 2),
        "sessionDate": s["sessionDate"],
        "source": s["source"],
    }
    if kind == "pct":  # 금리: %p 변동과 bp 병기
        out["changeBp"] = rnd(s["change"] * 100.0, 1)
    return out


# ---------------------------------------------------------------- FX (USD/KRW)
def fetch_usdkrw() -> dict:
    """원/달러: 1차 네이버 금융 공개 환율, 2차 Yahoo KRW=X."""
    try:
        rows = http_get_json(URL_NAVER_FX)
        for r in rows or []:
            if (r.get("reutersCode") or r.get("symbolCode")) == "FX_USDKRW":
                value = num(r.get("closePrice"))
                if value is not None:
                    return {
                        "code": "USDKRW",
                        "name": "원/달러 환율",
                        "symbol": "USD/KRW",
                        "kind": "krw",
                        "close": value,
                        "change": num(r.get("fluctuations")),
                        "changeRate": num(r.get("fluctuationsRatio")),
                        "tradedAt": r.get("localTradedAt"),
                        "marketStatus": r.get("marketStatus"),
                        "sessionDate": (r.get("localTradedAt") or "")[:10] or None,
                        "source": "stock.naver.com /api/securityService/marketindex/majors/exchange",
                    }
    except FetchError:
        pass

    s = fetch_yahoo_series("KRW=X", tz_name="Asia/Seoul")
    return {
        "code": "USDKRW",
        "name": "원/달러 환율",
        "symbol": "KRW=X",
        "kind": "krw",
        "close": rnd(s["close"], 2),
        "change": rnd(s["change"], 2),
        "changeRate": rnd(s["changeRate"], 2),
        "tradedAt": None,
        "marketStatus": None,
        "sessionDate": s["sessionDate"],
        "source": "query1.finance.yahoo.com /v8/finance/chart (KRW=X)",
    }


# ---------------------------------------------------------------- Korean stocks
def fetch_kr_stock(code: str, fallback_name: str) -> dict:
    """국내 종목 1개: 1차 polling(실시간), 2차 m.stock basic."""
    try:
        d = http_get_json(URL_NAVER_STOCK_POLL.format(code=code))
        row = (d.get("datas") or [{}])[0]
        close = num(row.get("closePrice"))
        if close is not None:
            ext = row.get("stockExchangeType") or {}
            return {
                "code": code,
                "name": row.get("stockName") or fallback_name,
                "market": ext.get("name") or ext.get("nameKor"),
                "close": int(round(close)),
                "change": int(round(num(row.get("compareToPreviousClosePrice"), 0) or 0)),
                "changeRate": num(row.get("fluctuationsRatio")),
                "marketStatus": row.get("marketStatus"),
                "tradedAt": row.get("localTradedAt"),
                "source": "polling.finance.naver.com /api/realtime/domestic/stock",
            }
    except FetchError:
        pass

    d = http_get_json(URL_NAVER_STOCK_BASIC.format(code=code))
    close = num(d.get("closePrice"))
    if close is None:
        raise FetchError(f"국내 종목 시세 없음: {code}")
    ext = d.get("stockExchangeType") or {}
    return {
        "code": code,
        "name": d.get("stockName") or fallback_name,
        "market": ext.get("name") or ext.get("nameKor"),
        "close": int(round(close)),
        "change": int(round(num(d.get("compareToPreviousClosePrice"), 0) or 0)),
        "changeRate": num(d.get("fluctuationsRatio")),
        "marketStatus": d.get("marketStatus"),
        "tradedAt": d.get("localTradedAt"),
        "source": "m.stock.naver.com /api/stock/{code}/basic",
    }


# ---------------------------------------------------------------- summary
def _pct(v) -> str:
    if v is None:
        return "-"
    return f"{v:+.2f}%"


def _fx_level_text(v: float) -> str:
    if v >= 1500:
        return "1,500원 이상 고환율 구간"
    if v >= 1400:
        return "1,400원대"
    if v >= 1350:
        return "1,350원선 부근"
    if v >= 1300:
        return "1,300원대"
    return "1,300원 아래"


def build_summary(data: dict) -> dict:
    us_idx = {x["code"]: x for x in data.get("us", {}).get("indices", [])}
    us_stk = {x["code"]: x for x in data.get("us", {}).get("stocks", [])}
    macro = data.get("macro", {})
    lines: list[str] = []

    # 1) 미국 증시 방향
    core = [us_idx.get(c) for c in ("DJI", "SPX", "IXIC")]
    core = [x for x in core if x and x.get("changeRate") is not None]
    avg = sum(x["changeRate"] for x in core) / len(core) if core else None
    if avg is None:
        us_dir = "unknown"
    elif avg >= 0.3:
        us_dir = "up"
    elif avg <= -0.3:
        us_dir = "down"
    else:
        us_dir = "mixed"
    dir_kr = {"up": "상승", "down": "하락", "mixed": "혼조", "unknown": "확인 불가"}[us_dir]
    parts = [f"{x['name']} {_pct(x.get('changeRate'))}" for x in (us_idx.get(c) for c in ("DJI", "SPX", "IXIC")) if x]
    if parts:
        lines.append(f"미 증시 {dir_kr} — " + " · ".join(parts))

    # 2) 반도체 강약
    semi = [us_idx.get("SOX"), us_stk.get("NVDA"), us_stk.get("MU")]
    semi = [x for x in semi if x and x.get("changeRate") is not None]
    if semi:
        s_avg = sum(x["changeRate"] for x in semi) / len(semi)
        tone = "strong" if s_avg >= 0.5 else ("weak" if s_avg <= -0.5 else "mixed")
        tone_kr = {"strong": "강세", "weak": "약세", "mixed": "혼조"}[tone]
        lines.append(
            f"반도체 {tone_kr} — "
            + " · ".join(f"{x['name']} {_pct(x.get('changeRate'))}" for x in semi)
        )
    else:
        tone = "unknown"

    # 3) 환율
    fx = macro.get("usdkrw") or {}
    if fx.get("close") is not None:
        chg = fx.get("change")
        chg_txt = f", 전일 대비 {chg:+,.2f}원" if chg is not None else ""
        lines.append(
            f"원/달러 {fx['close']:,.2f}원 ({_pct(fx.get('changeRate'))}{chg_txt}) — {_fx_level_text(fx['close'])}"
        )

    # 4) 금리·유가
    rate_parts = []
    u10 = macro.get("us10y") or {}
    if u10.get("close") is not None:
        bp = u10.get("changeBp")
        bp_txt = f" ({bp:+.1f}bp)" if bp is not None else ""
        rate_parts.append(f"미 10년물 {u10['close']:.2f}%{bp_txt}")
    wti = macro.get("wti") or {}
    if wti.get("close") is not None:
        rate_parts.append(f"WTI ${wti['close']:,.2f} ({_pct(wti.get('changeRate'))})")
    if rate_parts:
        lines.append(" · ".join(rate_parts))

    # 5) 국내 대장주 전일 흐름
    kr = [x for x in data.get("krStocks", []) if x.get("changeRate") is not None]
    if kr:
        up = [x for x in kr if x["changeRate"] > 0]
        down = [x for x in kr if x["changeRate"] < 0]
        top = max(kr, key=lambda x: x["changeRate"])
        low = min(kr, key=lambda x: x["changeRate"])
        lines.append(
            f"국내 대장주 {len(kr)}종목 중 {len(up)}종목 상승·{len(down)}종목 하락 — "
            f"최고 {top['name']} {_pct(top['changeRate'])}, 최저 {low['name']} {_pct(low['changeRate'])}"
        )

    headline = lines[0] if lines else "요약을 만들 수 있는 데이터가 없습니다."
    return {
        "headline": headline,
        "lines": lines,
        "usDirection": us_dir,
        "usDirectionText": dir_kr,
        "semiconductorTone": tone,
        "usAvgChangeRate": rnd(avg, 2),
    }


# ---------------------------------------------------------------- collect
def collect(now: datetime | None = None) -> dict:
    now = now or datetime.now(KST)
    warnings: list[str] = []

    us_indices: list[dict] = []
    for symbol, code, name in US_INDICES:
        try:
            us_indices.append(yahoo_asset(symbol, code, name, "index"))
        except FetchError as exc:
            warnings.append(f"{name} 수집 실패: {exc}")

    us_stocks: list[dict] = []
    for symbol, code, name in US_STOCKS:
        try:
            us_stocks.append(yahoo_asset(symbol, code, name, "stock"))
        except FetchError as exc:
            warnings.append(f"{name} 수집 실패: {exc}")

    macro: dict = {}
    try:
        macro["usdkrw"] = fetch_usdkrw()
    except FetchError as exc:
        warnings.append(f"원/달러 환율 수집 실패: {exc}")

    for symbol, code, name, kind in MACRO_YAHOO:
        try:
            key = code.lower()
            macro[key] = yahoo_asset(symbol, code, name, kind, tz_name="America/New_York")
        except FetchError as exc:
            warnings.append(f"{name} 수집 실패: {exc}")

    kr_stocks: list[dict] = []
    for code, name in KR_STOCKS:
        try:
            kr_stocks.append(fetch_kr_stock(code, name))
        except FetchError as exc:
            warnings.append(f"{name}({code}) 수집 실패: {exc}")

    if not us_indices and not us_stocks and not macro and not kr_stocks:
        raise FetchError("모든 아침 브리프 데이터 수집 실패 — 네트워크 또는 소스 확인 필요")

    # 미국 세션 날짜: 지수 > 종목 순으로 첫 값
    us_session_date = None
    for x in us_indices + us_stocks:
        if x.get("sessionDate"):
            us_session_date = x["sessionDate"]
            break

    # 국내 기준일: 대장주 tradedAt 날짜
    kr_date = None
    for x in kr_stocks:
        ta = x.get("tradedAt") or ""
        if len(ta) >= 10 and ta[:4].isdigit():
            kr_date = ta[:10]
            break

    data = {
        "schemaVersion": 1,
        "generatedAt": now.astimezone(KST).isoformat(timespec="seconds"),
        "generatedAtText": fmt_kst(now),
        "usSessionDate": us_session_date,
        "krDate": kr_date,
        "us": {"indices": us_indices, "stocks": us_stocks},
        "macro": macro,
        "krStocks": kr_stocks,
        "warnings": warnings,
        "sources": [
            "query1.finance.yahoo.com /v8/finance/chart (미국 지수·반도체주·WTI·미 10년물)",
            "stock.naver.com /api/securityService/marketindex/majors/exchange (원/달러 환율)",
            "polling.finance.naver.com /api/realtime/domestic/stock (국내 대장주)",
        ],
        "disclaimer": "공개 데이터 기반 참고용 개장 전 브리프입니다. 투자 판단의 근거로 삼기 전 원천 데이터를 확인하세요. 투자 권유가 아닙니다.",
    }
    data["summary"] = build_summary(data)
    return data


def summarize(data: dict) -> str:
    lines = [f"[개장 전 아침 브리프] 생성 {data['generatedAtText']} KST · 미국 세션 {data.get('usSessionDate') or '-'} · 국내 기준일 {data.get('krDate') or '-'}"]
    lines.append("■ 요약")
    for line in (data.get("summary") or {}).get("lines", []):
        lines.append(f"- {line}")
    lines.append("■ 미국 증시")
    for x in data.get("us", {}).get("indices", []) + data.get("us", {}).get("stocks", []):
        lines.append(f"- {x['name']}({x['code']}) {x['close']:,.2f} ({x.get('change') or 0:+,.2f}, {_pct(x.get('changeRate'))})")
    macro = data.get("macro") or {}
    lines.append("■ 매크로")
    fx = macro.get("usdkrw")
    if fx:
        lines.append(f"- 원/달러 {fx['close']:,.2f}원 ({_pct(fx.get('changeRate'))})")
    for key in ("wti", "us10y"):
        x = macro.get(key)
        if x:
            suffix = "%" if x.get("kind") == "pct" else ""
            lines.append(f"- {x['name']} {x['close']:,.2f}{suffix} ({_pct(x.get('changeRate'))})")
    lines.append("■ 국내 대장주 전일 종가")
    for x in data.get("krStocks", []):
        lines.append(f"- {x['name']}({x['code']}) {x['close']:,.0f}원 ({x.get('change') or 0:+,.0f}, {_pct(x.get('changeRate'))})")
    if data.get("warnings"):
        lines.append("※ 경고: " + " | ".join(data["warnings"]))
    return "\n".join(lines)


def write_outputs(data: dict, out_dir: Path) -> list[Path]:
    data_dir = Path(out_dir) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "morning.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return [path]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="아침 개장 전 미국·매크로 브리프 수집기")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="data/ 를 저장할 루트 폴더")
    ap.add_argument("--no-write", action="store_true", help="수집·요약만 하고 파일을 쓰지 않음")
    ap.add_argument("--json", action="store_true", help="요약 대신 JSON 전체를 stdout 으로 출력")
    args = ap.parse_args(argv)

    try:
        data = collect()
    except FetchError as exc:
        print(f"[fetch_morning] 치명적 오류: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(summarize(data))

    if not args.no_write:
        paths = write_outputs(data, Path(args.out_dir))
        print("[fetch_morning] 저장: " + ", ".join(str(p) for p in paths), file=sys.stderr)

    # 핵심(미국 지수 3대 지수)이 모두 있으면 성공으로 본다. 나머지 경고는 출력에 남는다.
    idx_codes = {x["code"] for x in data.get("us", {}).get("indices", [])}
    return 0 if {"DJI", "SPX", "IXIC"} <= idx_codes else 1


if __name__ == "__main__":
    raise SystemExit(main())
