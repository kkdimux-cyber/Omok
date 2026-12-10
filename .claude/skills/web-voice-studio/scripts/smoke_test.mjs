// 광포 보이스 화면 점검 (Playwright). 가짜 엔진 서버를 띄우고 실제 브라우저로 전 과정을 눌러 본다.
//   node smoke_test.mjs <서버 프로젝트 폴더> [스크린샷 폴더] [python 경로]
// 필요: node + playwright(크로미움), 서버 프로젝트의 파이썬 의존성. 실제 GPU·목소리는 쓰지 않는다(GWANGPO_ENGINE=dummy).
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const proj = resolve(process.argv[2] || ".");
const shots = resolve(process.argv[3] || join(proj, "smoke-shots"));
const py = process.argv[4] || process.env.PYTHON || "python3";
mkdirSync(shots, { recursive: true });
const data = mkdtempSync(join(tmpdir(), "gwangpo-smoke-"));
mkdirSync(join(data, "voices", "dummy"), { recursive: true });
writeFileSync(join(data, "voices", "dummy", "voice.json"), JSON.stringify({ id: "dummy", name: "테스트 목소리", engine: "dummy" }));
writeFileSync(join(data, "recording-script-ko.md"), "1. 안녕하세요, 광포입니다.\n2. (밝게) 오늘도 신나게 시작해 볼까요!\n");
const PORT = 7790 + Math.floor(Math.random() * 100), TOKEN = "smoke-token";
const srv = spawn(py, ["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", String(PORT)], {
  cwd: join(proj, "server"), env: { ...process.env, GWANGPO_DATA: data, GWANGPO_TOKEN: TOKEN, GWANGPO_ENGINE: "dummy", GWANGPO_STUDIO: join(proj, "studio") },
  stdio: ["ignore", "inherit", "inherit"],
});
const base = `http://127.0.0.1:${PORT}`;
const ok = (c, m) => { if (!c) throw new Error("실패: " + m); console.log("✓ " + m); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
let browser;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(base + "/api/health")).ok) break; } catch {} await sleep(250); }
  browser = await chromium.launch({ args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, deviceScaleFactor: 1, permissions: ["microphone"] });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(String(e)));
  await page.goto(base + "/");
  await page.waitForSelector("#login:not([hidden])");
  await page.fill("#token", "wrong"); await page.click("#loginForm button");
  await page.waitForFunction(() => document.querySelector("#loginErr").textContent.length > 0);
  ok(true, "틀린 토큰 거부");
  await page.fill("#token", TOKEN); await page.click("#loginForm button");
  await page.waitForSelector("#login", { state: "hidden" });
  ok(await page.$eval("#voice", s => s.value) === "dummy", "로그인 + 목소리 목록");
  const script = "# 광포 보이스 시험\n\n안녕하세요, 광포입니다. 오늘은 2026년 6월 10일이에요.\n사과 3개를 15,000원에 샀습니다.\n\n// 메모는 읽지 않음\n두 번째 문단입니다. [쉼 1]\n\n---\n\n# 마무리\n\n끝까지 들어 주셔서 감사합니다!";
  await page.fill("#script", script);
  await page.waitForFunction(() => +document.querySelector("#nchunks").textContent > 0);
  await page.click("#planBtn");
  await page.waitForSelector("#planList .ch");
  ok((await page.textContent("#planList")).includes("유월"), "읽는 법 미리보기(6월 → 유월)");
  await page.screenshot({ path: join(shots, "1-editor.png"), fullPage: false });
  await page.click("#goBtn");
  await page.waitForSelector("#jobCard:not([hidden])");
  await page.waitForSelector("#finalBox:not([hidden])", { timeout: 30000 });
  ok((await page.$$("#chunkList .ch")).length >= 5, "생성 완료 + 조각 목록");
  const links = await page.$$eval("#downloads a", as => as.map(a => a.textContent));
  ok(links.includes("MP3") && links.includes("자막 SRT") && links.includes("유튜브 챕터"), "내려받기 버튼: " + links.join(", "));
  const mp3 = await page.$eval("#downloads a", a => a.href);
  ok((await page.request.get(mp3)).ok(), "MP3 내려받기");
  await page.screenshot({ path: join(shots, "2-job-done.png") });
  // 한 조각 고치기
  page.once("dialog", d => d.accept("고쳐 쓴 문장입니다."));
  await page.hover('#chunkList .ch[data-i="2"]');
  await page.click('#chunkList .ch[data-i="2"] button[data-act="edit"]');
  await page.waitForFunction(() => document.querySelector('#chunkList .ch[data-i="2"]')?.textContent.includes("고쳐 쓴 문장입니다."), null, { timeout: 30000 });
  await page.waitForSelector("#finalBox:not([hidden])", { timeout: 30000 });
  ok(true, "한 조각 고쳐서 다시 만들기");
  // 기록
  await page.click('nav button[data-tab="history"]');
  await page.waitForSelector("#histList .item");
  ok(true, "기록 목록");
  await page.screenshot({ path: join(shots, "3-history.png") });
  // 발음 사전
  await page.click('nav button[data-tab="lexicon"]');
  await page.waitForSelector("#lexBody tr");
  await page.fill("#lexBody tr:first-child td:nth-child(1) input", "Q&A");
  await page.fill("#lexBody tr:first-child td:nth-child(2) input", "큐앤에이");
  await page.click("#lexSave");
  await page.fill("#normIn", "Q&A는 3시"); await page.click("#normBtn");
  await page.waitForFunction(() => document.querySelector("#normOut").textContent.includes("큐앤에이"));
  ok(true, "발음 사전 저장 + 변환 시험");
  // 녹음 (가짜 마이크)
  await page.click('nav button[data-tab="record"]');
  await page.waitForFunction(() => document.querySelector("#recSent").textContent.includes("광포"));
  await page.click("#recBtn"); await sleep(1200); await page.click("#recBtn");
  await page.waitForSelector("#recSave:not([disabled])");
  await page.click("#recSave");
  await page.waitForFunction(() => document.querySelector("#recCount").textContent.includes("저장 1"), null, { timeout: 10000 });
  ok((await page.textContent(".rec-dir")) === "밝게", "녹음 저장 + 다음 문장(괄호 지시 분리)");
  await page.screenshot({ path: join(shots, "4-record.png") });
  // 휴대폰 화면
  const m = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const mp = await m.newPage();
  await mp.goto(base + "/"); await mp.fill("#token", TOKEN); await mp.click("#loginForm button"); await mp.waitForSelector("#login", { state: "hidden" });
  await mp.screenshot({ path: join(shots, "5-mobile.png") });
  ok(errors.length === 0, "페이지 스크립트 오류 없음" + (errors.length ? ": " + errors.join(" | ") : ""));
  console.log("모두 통과. 스크린샷: " + shots);
} catch (e) {
  console.error(e.message); process.exitCode = 1;
} finally {
  await browser?.close(); srv.kill();
}
