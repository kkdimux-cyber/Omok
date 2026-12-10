---
name: web-voice-studio
description: "[웹] 광포 보이스 스튜디오 화면 만들기·고치기. 나만 쓰는 TTS 웹의 프론트엔드(빌드 없는 단일 HTML): 대본 편집기(자동 저장, 글자 수·예상 길이, 읽는 법 미리보기), 목소리·음량·자막·쉼 설정, 생성 진행률 실시간 표시, 조각별 듣기·다시 만들기·문장 고치기, 완성 음성 재생과 문장 하이라이트, MP3·WAV·SRT·VTT·챕터 내려받기, 기록, 발음 사전, 문장별 목소리 녹음(브라우저 마이크), 휴대폰 화면, 다크 모드. TTS 웹 UI, 보이스 스튜디오 화면, 녹음 페이지, 화면 디자인 수정, 브라우저 점검(Playwright)이 필요하면 반드시 이 스킬을 쓴다."
---

# 광포 보이스 · 스튜디오 화면 (웹 제작용)

**분류: 웹 제작용.** 화면 코드를 만들고 고친다. 목소리·음성 같은 콘텐츠 원본은 만들지 않는다(그건 `content-` 스킬).

파이프라인: `content-voice-dataset` → `content-voice-model` → `content-tts-longform` → `web-tts-server`(API) → **이 스킬(화면)**

## 구조와 이유

- **파일 하나(`template/studio/index.html`), 빌드 없음, 외부 CDN 없음.** 사용자 PC에서 서버가 그대로 내보내므로 설치할 것이 없고,
  인터넷이 끊겨도 동작하며, 어떤 요청도 외부로 나가지 않는다(나만 쓰는 도구라는 전제와 맞다). Omok 사이트와 같은 방식이다.
- **서버와 같은 주소(origin)에서만 쓴다.** 로그인은 HttpOnly·SameSite=Strict 쿠키라서, 화면을 다른 도메인(예: Cloudflare Pages)에 따로 올리면
  인증이 안 된다. 화면을 공개 사이트에 올리지 않는다. 밖에서 쓰려면 `web-tts-server/references/remote-access.md`.
- `noindex` 메타 태그, `no-referrer`, 다크 모드(`prefers-color-scheme`), 휴대폰 너비(390px)에서 한 줄 배치.

## 화면

| 탭 | 하는 일 | 쓰는 API |
|---|---|---|
| 만들기 | 제목·대본(로컬 자동 저장), 글자 수·조각 수·예상 길이, "읽는 법 보기"(숫자 변환 미리보기), "처음 부분만 미리 듣기", 설정(목소리·음량 -14/-16/-18 LUFS·자막 줄 길이·품질 검사·쉼 길이·파일 형식), `Ctrl+Enter` 생성 | `/api/plan`, `/api/jobs` |
| (작업 카드) | 진행 막대·남은 시간, 조각별 상태(대기·생성 중·완료·캐시·주의 + 들린 말), ▶ 조각 듣기, ↻ 다른 버전, ✎ 문장 고쳐서 다시, 완성 플레이어(재생 위치의 문장 하이라이트, 문장 클릭 → 그 위치로), 내려받기, "대본 다시 열기"(고쳐서 다시 만들면 바뀐 문장만 새로) | `/events`(SSE), `/chunks/{i}/regen`, `/api/cache/{key}.wav`, `/files/...` |
| 기록 | 작업 목록, 열기·삭제 | `/api/jobs` |
| 발음 사전 | 단어 → 읽는 법 표 편집, 변환 시험 | `/api/lexicon`, `/api/normalize` |
| 녹음 | 녹음 대본을 한 문장씩, 녹음·정지(Space)·저장 후 다음(Enter)·다시(R), 음량 막대와 "너무 큼" 경고, 마이크 선택, 세션 이름, 위치 기억 | `/api/recording-script`, `/api/recordings` |
| 설정 | 장치(CPU 스레드·GPU)·큐·인증 상태, 로그아웃, 편집 중 대본 지우기 | `/api/health`, `/api/logout` |

녹음은 브라우저의 잡음 제거·에코 제거·자동 음량을 **끄고** 받는다(`echoCancellation/noiseSuppression/autoGainControl: false`).
이 처리가 켜져 있으면 목소리가 뭉개져 모델이 그 뭉개진 소리를 배운다. 문장마다 파일 + 같은 이름 `.txt` 로 저장되어
`content-voice-dataset` 이 받아쓰기 없이도 정확한 문장으로 데이터셋을 만든다. 휴대폰 브라우저 녹음은 HTTPS(또는 localhost)에서만 된다.

## 넣기

서버 프로젝트(`web-tts-server` 의 scaffold.py 로 만든 폴더)에 화면을 복사한다. 기존 파일과 다르면 `.bak` 으로 남긴다.

```bash
python "$SKILL/scripts/install_studio.py" --dest ~/gwangpo-voice
```

## 고칠 때

- 화면 코드는 `template/studio/index.html` 이 원본이다. 여기서 고치고 `install_studio.py` 로 다시 넣는다(프로젝트 쪽만 고치면 다음 설치 때 덮인다).
- 새 기능이 서버 API를 필요로 하면 `web-tts-server` 를 먼저 고친다. 생성 방식 자체(읽는 법, 조각, 검사)는 `content-tts-longform`.
- 사용자에게 보이는 글은 한국어, 짧게. 버튼 이름은 동작(“음성 만들기”, “저장하고 다음 문장”).
- 사용자 입력과 서버 문자열은 항상 `esc()` 를 거쳐 넣는다(innerHTML).
- 길이 제한이 없는 화면이라 큰 목록은 잘라서 그린다(읽는 법 미리보기 400개까지).

## 점검 (바꾼 뒤 반드시)

가짜 엔진 서버를 띄우고 실제 크로미움으로 로그인 → 읽는 법 → 생성 → 내려받기 → 조각 고치기 → 기록 → 사전 → 녹음(가짜 마이크) → 휴대폰 화면까지 눌러 본다.

```bash
node "$SKILL/scripts/smoke_test.mjs" ~/gwangpo-voice ./smoke-shots [python 경로]
```

필요: node + playwright(크로미움), 서버 의존성이 설치된 python. 스크린샷(`1-editor.png` … `5-mobile.png`)을 열어 화면이 깨지지 않았는지 직접 확인하고,
특히 `hidden` 속성이 CSS에 덮여 버튼이 잘못 보이지 않는지(`[hidden]{display:none!important}` 유지) 본다.

## 배포·공유

화면은 서버와 함께 사용자 PC에서만 돈다. Omok 사이트(Cloudflare Pages·GitHub Pages)에 넣지 않는다.
이 저장소에서 화면 코드를 고쳤다면 저장소 규칙(CLAUDE.md)대로 작업 브랜치 커밋·푸시와 PR 초안까지만 하고, `main` 합치기는 사용자가 "배포해"라고 할 때만.

## 검증 상태

`smoke_test.mjs` 11개 항목 통과(가짜 엔진, 크로미움, 1280px·390px). 실제 마이크·실제 엔진은 사용자 PC에서 확인한다.
