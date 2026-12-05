# PPT 양식 명세서 추출기

회사 양식 `.pptx` 를 올리면 슬라이드 크기, 테마 색·글꼴, 마스터/레이아웃의 자리표시자(이름·위치·크기·글자 크기), 그림(로고), 꼬리말·쪽 번호,
샘플 슬라이드의 반복 요소를 정리한 마크다운 명세서를 내려받는 웹 도구입니다. LLM 을 쓰지 않는 순수 Python(표준 라이브러리) 입니다.

- `public/index.html` : 업로드 화면
- `api/spec.py` : Vercel Python 함수 (`POST /api/spec`, 본문=pptx 바이트, 4.5MB 제한)
- `api/_extract.py`, `api/_render.py` : 추출 / 마크다운 생성
- `dev.py` : 로컬 실행 (`python dev.py` → http://localhost:3000)
