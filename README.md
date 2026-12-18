# 📈 한국 주식 시황·수급 리포트 (kr-stock-brief)

GitHub Actions + GitHub Pages 로 무료 운영하는 **한국 주식 자동 시황·수급 대시보드**입니다.
평일 장 마감 후(15:45 KST)에 자동으로 데이터를 수집해 `data/latest.json` 을 갱신하고,
정적 페이지가 이를 읽어 화면에 보여 줍니다. 서버비 0원, 빌드 도구 없음.

- **대시보드**: https://leedongx3-commits.github.io/kr-stock-brief/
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

- PC·모바일 반응형, 라이트/다크 모드 지원(우측 상단 버튼, OS 설정 자동 인식).

## 구조

```
index.html                 화면 골격
styles.css                 반응형 · 라이트/다크 테마
app.js                     data/latest.json 렌더링 (바닐라 JS)
.nojekyll                  Jekyll 처리 건너뛰기
scripts/fetch_market.py    데이터 수집 스크립트 (파이썬 표준 라이브러리만 사용)
.github/workflows/daily-market.yml   평일 15:45 KST 자동 실행 + 수동 실행
data/latest.json           최신 스냅샷 (대시보드가 읽는 파일)
data/history/YYYY-MM-DD.json  일자별 스냅샷
data/history/index.json    수집된 날짜 목록 (최신 30개)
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

## 면책

공개 데이터를 그대로 정리한 참고용 자료입니다. 데이터 지연·오류가 있을 수 있으며,
투자 판단의 근거로 삼기 전 원천 데이터를 확인하세요. 투자 권유가 아닙니다.
