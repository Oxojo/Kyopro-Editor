const DEFAULT_PORT = 17345;
const DEDUPE_MS = 3000;
const lastSent = new Map();

function isProblemUrl(url) {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.toLowerCase();
    if (host === "atcoder.jp" || host.endsWith(".atcoder.jp")) {
      return /^\/contests\/[^/]+\/tasks\/[^/]+\/?$/.test(parsed.pathname);
    }
    if (
      host === "codeforces.com" ||
      host.endsWith(".codeforces.com") ||
      host === "codeforces.russia.ru"
    ) {
      return /^\/(?:problemset\/problem|contest)\/\d+\/(?:problem\/)?[A-Za-z][A-Za-z0-9]*\/?$/.test(
        parsed.pathname
      );
    }
  } catch (error) {
    return false;
  }
  return false;
}

async function getSettings() {
  const data = await chrome.storage.local.get({ port: DEFAULT_PORT, autoSend: true });
  const port = Number(data.port);
  return {
    port: Number.isFinite(port) && port >= 1024 && port <= 65535 ? port : DEFAULT_PORT,
    autoSend: data.autoSend !== false,
  };
}

async function sendProblem(tabId, url) {
  if (!isProblemUrl(url)) {
    return { ok: false, error: "AtCoder / Codeforces の問題ページではありません" };
  }
  const now = Date.now();
  const dedupeKey = `${tabId}:${url}`;
  if (now - (lastSent.get(dedupeKey) || 0) < DEDUPE_MS) {
    return { ok: true, deduped: true };
  }
  lastSent.set(dedupeKey, now);
  const { port } = await getSettings();
  try {
    const response = await fetch(`http://127.0.0.1:${port}/problem`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Kyopro-Editor": "1",
      },
      body: JSON.stringify({ url }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return {
        ok: false,
        error: data.error || `Kyopro Editor が応答しません (HTTP ${response.status})`,
      };
    }
    return { ok: true, url: data.url || url };
  } catch (error) {
    return {
      ok: false,
      error: `Kyopro Editor に接続できません (127.0.0.1:${port})。アプリが起動しているか確認してください`,
    };
  }
}

async function maybeAutoSend(tabId, url) {
  const { autoSend } = await getSettings();
  if (!autoSend) return;
  await sendProblem(tabId, url);
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  const url = changeInfo.url || (changeInfo.status === "complete" ? tab.url : undefined);
  if (url) {
    maybeAutoSend(tabId, url);
  }
});

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await chrome.tabs.get(tabId);
    if (tab && tab.url) {
      maybeAutoSend(tabId, tab.url);
    }
  } catch (error) {
    // Tab may have been closed before we could read it.
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message && message.type === "send-current") {
    chrome.tabs.query({ active: true, currentWindow: true }, async (tabs) => {
      const tab = tabs && tabs[0];
      if (!tab || !tab.id || !tab.url) {
        sendResponse({ ok: false, error: "アクティブなタブを取得できませんでした" });
        return;
      }
      sendResponse(await sendProblem(tab.id, tab.url));
    });
    return true;
  }
  if (message && message.type === "check-url") {
    sendResponse({ ok: true, supported: isProblemUrl(message.url) });
    return false;
  }
  return false;
});
