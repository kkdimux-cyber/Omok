# 밖에서(휴대폰·노트북) 광포 보이스 쓰기

서버는 기본으로 `127.0.0.1` 에만 열린다. 내 PC 밖에서는 아무도 접속할 수 없다. 이게 가장 안전한 기본값이다.
밖에서 쓰고 싶을 때만 아래 둘 중 하나를 고른다. **공유기 포트포워딩으로 직접 여는 방법은 쓰지 않는다.**
(토큰이 있어도, 인터넷 전체에 내 GPU와 목소리 모델을 노출할 이유가 없다.)

**토큰은 절대 끄지 않는다.** Tailscale Serve·cloudflared 같은 프록시 뒤에서는 모든 요청이 127.0.0.1 에서 온 것처럼 보이므로,
토큰 없이 띄우면 "내 PC에서만 허용" 규칙이 아무것도 막지 못한다. run.sh / run.ps1 은 항상 토큰을 켠다.

## A. Tailscale Serve — 내 기기끼리만 (가장 간단, 추천)

내 PC와 휴대폰을 같은 Tailscale 계정(tailnet)에 넣고, PC에서 로컬 포트를 tailnet 에만 공유한다. 인터넷에는 열리지 않는다.

1. PC와 휴대폰에 Tailscale 설치, 같은 계정으로 로그인.
2. PC에서 서버를 평소처럼 실행(`./run.sh`, 주소 127.0.0.1:7788 그대로).
3. PC에서 `tailscale serve --bg 7788` → 출력된 `https://<pc이름>.<tailnet>.ts.net` 주소를 휴대폰에서 연다.
   HTTPS 인증서가 꺼져 있으면 명령이 켜는 링크를 알려 준다. 끌 때는 `tailscale serve off`.
4. HTTPS 로 접속하므로 서버를 `GWANGPO_HTTPS=1` 로 실행하면 로그인 쿠키에 Secure 가 붙는다.
5. **`tailscale funnel` 은 쓰지 않는다**(인터넷 공개).

명령은 버전에 따라 바뀔 수 있으니 https://tailscale.com/kb/1242/tailscale-serve 에서 확인한다.
휴대폰 브라우저 녹음은 HTTPS 에서만 되므로, 휴대폰으로 녹음하려면 이 방법이 맞다.

## B. Cloudflare Tunnel + Access — 도메인 주소로, 내 이메일만 통과

이미 Cloudflare 를 쓰고 있고(이 저장소의 사이트도 Cloudflare Pages), 고정 주소(예: `voice.내도메인`)가 필요할 때.

1. Cloudflare Zero Trust 에서 이름 있는 터널(named tunnel)을 만들고 PC 에 `cloudflared` 를 설치해 연결한다.
   터널의 공개 호스트 이름 → `http://127.0.0.1:7788`.
2. Access 에서 그 호스트 이름에 **Self-hosted 애플리케이션**을 만들고, 정책은 **Allow · Emails · 내 이메일 하나**.
   로그인 방법으로 One-time PIN 을 켠다(켜지 않으면 PIN 메일이 오지 않는다).
3. 광포 보이스 토큰 로그인은 그대로 둔다(이중 잠금). `GWANGPO_HTTPS=1` 로 실행.
4. 터널 주소를 Omok 사이트 `_redirects` 나 페이지에 링크하지 않는다. 검색 엔진에 걸리지 않게 서버가 `X-Robots-Tag: noindex` 를 보낸다.

잠깐만 쓰는 임시 주소가 필요하면, cloudflared 2026.9.3 부터 Quick Tunnel 에 이메일 인증을 거는 `--allowed-mail` 옵션이 생겼다
(Cloudflare 변경 기록 2026-10-02 "Protected Quick Tunnels"). 옵션 이름과 동작은 쓰기 전에 공식 문서로 확인한다.

문서: https://developers.cloudflare.com/cloudflare-one/ (Tunnel, Access policies, One-time PIN)

## 무엇을 고르나

| | Tailscale Serve | Cloudflare Tunnel + Access |
|---|---|---|
| 준비 | 앱 설치·로그인 | 도메인 + Zero Trust 설정 |
| 누가 들어오나 | 내 tailnet 기기만 | 정책에 적은 이메일만 (PIN 인증 후) |
| 주소 | `*.ts.net` | 내 도메인 |
| 휴대폰에서 | Tailscale 앱이 켜져 있어야 함 | 아무 브라우저 |
