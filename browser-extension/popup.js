const DEFAULT_PORT = 17345;
const urlBox = document.getElementById("url");
const statusBox = document.getElementById("status");
const sendButton = document.getElementById("send");
const portInput = document.getElementById("port");
const autoInput = document.getElementById("auto");
const saveButton = document.getElementById("save");
let currentUrl = "";

function setStatus(text, kind) {
  statusBox.textContent = text;
  statusBox.className = kind || "";
}

async function loadSettings() {
  const data = await chrome.storage.local.get({ port: DEFAULT_PORT, autoSend: true });
  portInput.value = data.port;
  autoInput.checked = data.autoSend !== false;
}

async function loadCurrentTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  currentUrl = (tab && tab.url) || "";
  urlBox.textContent = currentUrl || "(URL を取得できません)";
  const response = await chrome.runtime.sendMessage({
    type: "check-url",
    url: currentUrl,
  }).catch(() => null);
  const supported = Boolean(response && response.supported);
  sendButton.disabled = !supported;
  if (!supported && currentUrl) {
    setStatus("AtCoder / Codeforces の問題ページではありません", "");
  }
}

sendButton.addEventListener("click", async () => {
  setStatus("送信中...", "");
  sendButton.disabled = true;
  try {
    const result = await chrome.runtime.sendMessage({ type: "send-current" });
    if (result && result.ok) {
      setStatus(`送信しました: ${result.url || currentUrl}`, "ok");
    } else {
      setStatus((result && result.error) || "送信に失敗しました", "error");
    }
  } catch (error) {
    setStatus(`送信に失敗しました: ${error}`, "error");
  } finally {
    sendButton.disabled = false;
  }
});

saveButton.addEventListener("click", async () => {
  const port = Number(portInput.value);
  if (!Number.isFinite(port) || port < 1024 || port > 65535) {
    setStatus("ポートは 1024〜65535 で指定してください", "error");
    return;
  }
  await chrome.storage.local.set({ port, autoSend: autoInput.checked });
  setStatus("設定を保存しました", "ok");
});

loadSettings();
loadCurrentTab();
