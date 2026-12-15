// 浏览器验收：驱动 headless Edge，按四步截取证据图到 change 的 evidence 目录。
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const PORT = 9223;
const BASE = 'http://127.0.0.1:8000/';
const OUT = 'E:\\AI\\RAG-learn\\boardgame-rag\\openspec\\changes\\chunk-quality-improvement\\evidence';
const QUESTION = '如果有4个玩家，每个玩家的起始资源是什么';
const REFUSAL_QUESTION = '這遊戲的擴充版有什麼新規則？';

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'bg-edge-'));
fs.mkdirSync(OUT, { recursive: true });

const child = spawn(
  EDGE,
  [
    '--headless=new',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${profile}`,
    '--window-size=1440,1400',
    '--hide-scrollbars',
    '--no-first-run',
    '--no-default-browser-check',
    'about:blank',
  ],
  { stdio: 'ignore' },
);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getJson(url, options) {
  const response = await fetch(url, options);
  return response.json();
}

async function waitForDebugger() {
  for (let i = 0; i < 60; i += 1) {
    try {
      const list = await getJson(`http://127.0.0.1:${PORT}/json/list`);
      const page = list.find((item) => item.type === 'page');
      if (page) return page.webSocketDebuggerUrl;
    } catch {
      // 浏览器还没起好
    }
    await sleep(500);
  }
  throw new Error('Edge 调试端口未就绪');
}

function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  const pending = new Map();
  let nextId = 1;
  ws.addEventListener('message', (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      const { resolve, reject } = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) reject(new Error(JSON.stringify(message.error)));
      else resolve(message.result);
    }
  });
  const ready = new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve);
    ws.addEventListener('error', reject);
  });
  const call = (method, params = {}) =>
    new Promise((resolve, reject) => {
      const id = nextId;
      nextId += 1;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params }));
    });
  return { ws, ready, call };
}

async function main() {
  const wsUrl = await waitForDebugger();
  const { ws, ready, call } = connect(wsUrl);
  await ready;
  await call('Page.enable');
  await call('Runtime.enable');
  await call('Page.navigate', { url: BASE });
  await sleep(1500);

  const evaluate = async (expression) => {
    const result = await call('Runtime.evaluate', {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  };

  const waitFor = async (expression, timeoutMs, label) => {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (await evaluate(expression)) return true;
      await sleep(500);
    }
    throw new Error(`等待超时：${label}`);
  };

  const shot = async (name) => {
    const { data } = await call('Page.captureScreenshot', {
      format: 'png',
      captureBeyondViewport: true,
    });
    const file = path.join(OUT, name);
    fs.writeFileSync(file, Buffer.from(data, 'base64'));
    console.log(`截图 ${file}`);
  };

  const pickGame = (name) => `
    (() => {
      const select = document.getElementById('gameSelect');
      const option = [...select.options].find((item) => item.textContent.includes(${JSON.stringify(name)}));
      if (!option) return false;
      select.value = option.value;
      select.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    })()`;

  const ask = (question) => `
    (() => {
      const input = document.getElementById('questionInput');
      input.value = ${JSON.stringify(question)};
      input.dispatchEvent(new Event('input', { bubbles: true }));
      document.getElementById('askButton').click();
      return document.getElementById('askButton').disabled;
    })()`;

  const clickChoice = (name) => `
    (() => {
      const box = document.getElementById('gameChoices');
      const button = [...box.querySelectorAll('button')].find((item) => item.textContent.includes(${JSON.stringify(name)}));
      if (!button) return false;
      button.click();
      return true;
    })()`;

  const snapshot = () => `
    (() => {
      const text = (id) => document.getElementById(id).textContent.trim();
      const shown = (id) => !document.getElementById(id).classList.contains('hidden');
      return {
        game: document.getElementById('gameSelect').selectedOptions[0]?.textContent || '',
        documents: [...document.querySelectorAll('#documentList li')].map((item) => item.textContent.trim()),
        answerGame: shown('answerGame') ? text('answerGame') : '',
        answer: shown('answerBox') ? text('answerBody').slice(0, 200) : '',
        sources: [...document.querySelectorAll('#sourceList li')].map((item) => item.textContent.trim()),
        refused: shown('refusalBox'),
        refusal: shown('refusalBox') ? text('refusalBox') : '',
        choices: shown('gameChoices')
          ? [...document.querySelectorAll('#gameChoices button')].map((item) => item.textContent.trim())
          : [],
        busy: document.getElementById('askButton').disabled,
      };
    })()`;

  const idle = "(document.getElementById('askButton').disabled === false)";

  // 1. 资料列表：活在当下 的切块数
  await waitFor("document.querySelectorAll('#gameSelect option').length > 0", 20000, '游戏列表');
  await evaluate(pickGame('活在当下'));
  await waitFor("/个切块/.test(document.getElementById('documentList').textContent)", 20000, '资料列表');
  await sleep(500);
  console.log('状态1', JSON.stringify(await evaluate(snapshot()), null, 2));
  await shot('01-document-39-chunks.png');

  // 2. 4 人问法：多游戏时先选游戏，再等回答完成
  await evaluate(ask(QUESTION));
  await sleep(1500);
  const choicePicked = await evaluate(clickChoice('活在当下'));
  if (!choicePicked) console.log('未出现游戏候选，直接等待回答');
  await waitFor(idle, 180000, '回答完成');
  await sleep(800);
  console.log('状态2', JSON.stringify(await evaluate(snapshot()), null, 2));
  await shot('02-answer-4-players.png');

  // 3. 资料外问法：应拒答
  await evaluate(ask(REFUSAL_QUESTION));
  await sleep(1500);
  const refusalChoice = await evaluate(clickChoice('活在当下'));
  if (!refusalChoice) console.log('拒答问法未出现游戏候选');
  await waitFor(idle, 180000, '拒答完成');
  await sleep(800);
  console.log('状态3', JSON.stringify(await evaluate(snapshot()), null, 2));
  await shot('03-refusal-out-of-scope.png');

  // 4. 切到卡卡颂再问同一问法：验证不串游戏
  await evaluate(pickGame('卡卡颂'));
  await sleep(1200);
  await evaluate(ask(QUESTION));
  await sleep(1500);
  const crossChoice = await evaluate(clickChoice('卡卡颂'));
  if (!crossChoice) console.log('卡卡颂未出现游戏候选');
  await waitFor(idle, 180000, '跨游戏回答完成');
  await sleep(800);
  console.log('状态4', JSON.stringify(await evaluate(snapshot()), null, 2));
  await shot('04-game-isolation.png');

  ws.close();
}

main()
  .catch((error) => {
    console.error('FAILED', error.message);
    process.exitCode = 1;
  })
  .finally(async () => {
    try {
      child.kill();
    } catch {
      // ignore
    }
    await sleep(1000);
    fs.rmSync(profile, { recursive: true, force: true });
  });
