저장 데이터 구조

한국장 데이터

1분봉

경로:

/mnt/backup_data/stock_price_korea_1580_1min.parquet
/mnt/backup_data/stock_price_korea_1580_1min_append/

설명:

한국 주식 약 1,580종목의 1분봉 데이터
기존 장기 데이터는 메인 parquet에 저장
신규 수집 데이터는 날짜별 append parquet로 저장

스키마:

datetime : 거래일시
open     : 시가
high     : 고가
low      : 저가
close    : 종가
volume   : 거래량
symbol   : 종목코드

5분봉

경로:

/mnt/backup_data/stock_price_korea_1580_5min.parquet
/mnt/backup_data/stock_price_korea_1580_5min_append/

설명:

1분봉 5개를 집계해서 생성한 5분봉 데이터
09:00 단독봉은 제외하고 09:05부터 시작
신규 날짜만 생성하고 이미 존재하는 날짜 파일은 skip

집계 방식:

open   = 첫 번째 1분봉 시가
high   = 5분 구간 최고가
low    = 5분 구간 최저가
close  = 마지막 1분봉 종가
volume = 5분 구간 거래량 합계

## 실패와 상태 날짜

- 종목이 하나라도 실패하면 받은 데이터는 저장하되 상태 날짜(`*.state.json`)를 올리지 않고 종료코드 1 로 끝난다.
  `run_daily_update.sh` 는 그 날짜에서 멈추고(5분봉 생성도 하지 않음), 다음 실행이 같은 날짜부터 다시 받는다.
- 한 종목이 계속 실패하면 수집 전체가 그 날짜에 머문다. 로그의 `codes failed` 줄에 종목 코드가 남는다.
- 테스트: `python -m unittest discover -s tests`
