# 📈 한국 주식 시황·수급 리포트 (kr-stock-brief)

GitHub Actions + GitHub Pages 로 무료 운영하는 **한국 주식 자동 시황·수급 대시보드**입니다.
평일 장 마감 후(15:45 KST)에 장 마감 시황·수급을, 평일 아침 개장 전(07:20 KST)에는 미국 증시·매크로·국내 대장주 개장 전 브리프를 자동으로 데이터를 수집해 갱신하고,
정적 페이지가 이를 읽어 화면에 보여 줍니다. 서버비 0원, 빌드 도구 없음.

- **대시보드**: https://leedongx3-commits.github.io/kr-stock-brief/ (탭: 📊 장 마감 시황·수급 / 🌅 개장 전 미국·매크로 브리프)
- **저장소**: https://github.com/leedongx3-commits/kr-stock-brief

> ⚠️ 공개 저장소입니다. 개인정보·계좌·실명·비밀키는 이 저장소에 두지 않습니다.
> 공개 시장 데이터만 담으며, 모든 내용은 참고용 시황 요약입니다(투자 권유 아님).

## 화면에 보여 주는 것

| 구분 | 내용 |
|---|---|
| 지수 요약 | 코스피·코스닥 종가, 등락폭·등락률, 시가/고가/저가, 거래대금 |
| 환율 | 원/달러 환율(등락 포함), 엔·유로·위안/원, 달러인덱스 |
| 투자자별 수급 | 코스피·코스닥 각각 **외국인 · 기관계 · 개인 순매수** 막대 + 기관계 세부(금융투자·보험·투신(사모)·은행·기타금융기관·연기금등·기타법인) |
| 주요 종목 | 시가총액 상위(코스피/코스닥), 거래대금 상위, 배당수익률 상위, 저PBR 가치주, 반도체 대표주 |
| 추이 | 최근 영업일 5일 수급 추이 (외국인/기관계/개인) |
| 🌅 개장 전 브리프 | 미국 증시(다우·S&P 500·나스닥·필라델피아 반도체 SOX), 엔비디아·마이크론, 원/달러 환율, WTI 유가, 미 국채 10년물 금리, 한국 대장주 10종목 전일 종가, 자동 요약 |

- PC·모바일 반응형, 라이트/다크 모드 지원(우측 상단 버튼, OS 설정 자동 인식).
- 아침 00:00~08:59 KST에는 개장 전 브리프 탭이 먼저 열리고, 그 외에는 장 마감 탭이 먼저 열립니다. `#morning` / `#close` 해시로 바로 열 수 있습니다.

## 구조

```
index.html                 화면 골격 (장 마감 / 개장 전 브리프 두 탭)
styles.css                 반응형 · 라이트/다크 테마
app.js                     data/latest.json · data/morning.json 렌더링 (바닐라 JS)
.nojekyll                  Jekyll 처리 건너뛰기
scripts/fetch_market.py    장 마감 시황·수급 수집 스크립트 (파이썬 표준 라이브러리만 사용)
scripts/fetch_morning.py   개장 전 미국·매크로 브리프 수집 스크립트 (파이썬 표준 라이브러리만 사용)
.github/workflows/daily-market.yml    평일 15:45 KST 자동 실행 + 수동 실행
data/latest.json           최신 장 마감 스냅샷 (대시보드가 읽는 파일)
data/history/YYYY-MM-DD.json  일자별 스냅샷
data/history/index.json    수집된 날짜 목록 (최신 30개)
data/morning.json          최신 개장 전 브리프 스냅샷 (아침 탭이 읽는 파일)
```

## 데이터 수집 (`scripts/fetch_market.py`)

KRX 로그인·API 키 없이 네이버 금융/증권 공개 엔드포인트를 사용합니다.

- 지수: `polling.finance.naver.com/api/realtime/domestic/index/{KOSPI|KOSDAQ}` (실패 시 `m.stock.naver.com/api/index/{code}/basic`)
- 환율: `stock.naver.com/api/securityService/marketindex/majors/exchange`
- 투자자별 매매동향: `stock.naver.com/api/domestic/market/trend/daily`
  - 장중(15:40 이전)이거나 휴장일이면 가장 최근 마감된 영업일 데이터를 자동 선택
- 종목 순위: `stock.naver.com/api/domestic/market/stock/ranking`
- 배당: `stock.naver.com/api/stockSecurity/dividends/v2/domestic`
- 저PBR: `stock.naver.com/api/stockSecurity/items/v2/domestic`

### 로컬 실행

```bash
python3 scripts/fetch_market.py                # data/ 갱신 + 요약 출력
python3 scripts/fetch_market.py --no-write     # 수집 결과만 확인
python3 scripts/fetch_market.py --out-dir DIR  # 저장 위치 지정
```

종료 코드: 지수 등 핵심 데이터 수집 성공 시 0, 실패 시 1. 일부 항목 실패는 `warnings` 에 남습니다.

## 자동 갱신 (GitHub Actions)

`.github/workflows/daily-market.yml`

- `schedule`: `45 6 * * 1-5` (UTC) = **평일 15:45 KST** (장 마감 15:30 이후)
- `workflow_dispatch`: Actions 탭에서 수동 실행 가능
- 수집 → `data/` 변경분 있으면 `github-actions[bot]` 이름으로 자동 커밋·푸시
- GitHub Pages(`main` 브랜치 루트 `/`)가 푸시를 받아 다시 배포

수동 실행:

```bash
gh workflow run daily-market.yml -R leedongx3-commits/kr-stock-brief
gh run list -R leedongx3-commits/kr-stock-brief --workflow daily-market.yml --limit 5
```

## 개장 전 브리프 데이터 수집 (`scripts/fetch_morning.py`)

인증 없이 쓸 수 있는 무료 공개 데이터만 사용합니다.

- 미국 지수·반도체주: Yahoo Finance chart API — `^DJI`(다우), `^GSPC`(S&P 500), `^IXIC`(나스닥), `^SOX`(필라델피아 반도체), `NVDA`(엔비디아), `MU`(마이크론)
- 매크로: 원/달러 환율(네이버 금융 공개 환율 → 실패 시 Yahoo `KRW=X`), WTI 유가(`CL=F`), 미 국채 10년물 금리(`^TNX`)
- 국내 대장주 10종목: `polling.finance.naver.com/api/realtime/domestic/stock/{코드}` (실패 시 `m.stock.naver.com/api/stock/{코드}/basic`)
- 자동 요약: 미 증시 방향(3대 지수 평균), 반도체 강약(SOX·NVDA·MU), 원/달러 수준, 금리·유가, 국내 대장주 상승·하락 종목 수

```bash
python3 scripts/fetch_morning.py               # data/morning.json 갱신 + 요약 출력
python3 scripts/fetch_morning.py --no-write    # 수집 결과만 확인
python3 scripts/fetch_morning.py --json        # JSON 전체 출력
```

### 아침 자동 갱신 (GitHub Actions)

`.github/workflows/morning-brief.yml`

- `schedule`: `20 22 * * 0-4` (UTC) = **평일 07:20 KST** (일~목 22:20 UTC)
- `workflow_dispatch`: Actions 탭에서 수동 실행 가능
- 수집 → `data/morning.json` 변경분이 있으면 `github-actions[bot]` 이름으로 자동 커밋·푸시

수동 실행:

```bash
gh workflow run morning-brief.yml -R leedongx3-commits/kr-stock-brief
gh run list -R leedongx3-commits/kr-stock-brief --workflow morning-brief.yml --limit 5
```

## 면책

공개 데이터를 그대로 정리한 참고용 자료입니다. 데이터 지연·오류가 있을 수 있으며,
투자 판단의 근거로 삼기 전 원천 데이터를 확인하세요. 투자 권유가 아닙니다.
