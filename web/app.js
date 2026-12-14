const el = {
  gameSelect: document.getElementById("gameSelect"),
  toggleNewGame: document.getElementById("toggleNewGame"),
  newGameBox: document.getElementById("newGameBox"),
  newGameName: document.getElementById("newGameName"),
  newGameAliases: document.getElementById("newGameAliases"),
  createGameButton: document.getElementById("createGameButton"),
  gameError: document.getElementById("gameError"),
  aliasPanel: document.getElementById("aliasPanel"),
  aliasList: document.getElementById("aliasList"),
  aliasInput: document.getElementById("aliasInput"),
  addAliasButton: document.getElementById("addAliasButton"),
  dropzone: document.getElementById("dropzone"),
  fileInput: document.getElementById("fileInput"),
  selectedFile: document.getElementById("selectedFile"),
  uploadButton: document.getElementById("uploadButton"),
  orderPanel: document.getElementById("orderPanel"),
  orderMessage: document.getElementById("orderMessage"),
  cancelOrderButton: document.getElementById("cancelOrderButton"),
  continueOrderButton: document.getElementById("continueOrderButton"),
  orderInfo: document.getElementById("orderInfo"),
  progressBox: document.getElementById("progressBox"),
  progressFill: document.getElementById("progressFill"),
  taskStatus: document.getElementById("taskStatus"),
  taskProgress: document.getElementById("taskProgress"),
  uploadError: document.getElementById("uploadError"),
  uploadSuccess: document.getElementById("uploadSuccess"),
  documentPanel: document.getElementById("documentPanel"),
  documentList: document.getElementById("documentList"),
  queryForm: document.getElementById("queryForm"),
  questionInput: document.getElementById("questionInput"),
  askButton: document.getElementById("askButton"),
  gameChoices: document.getElementById("gameChoices"),
  answerBox: document.getElementById("answerBox"),
  answerGame: document.getElementById("answerGame"),
  answerBody: document.getElementById("answerBody"),
  sourceBox: document.getElementById("sourceBox"),
  sourceList: document.getElementById("sourceList"),
  refusalBox: document.getElementById("refusalBox"),
  queryError: document.getElementById("queryError"),
};

const STATUS_TEXT = {
  pending: "排队中",
  processing: "处理中",
  success: "处理完成",
  failed: "处理失败",
};

let games = [];
let selectedFiles = [];
let pendingToken = null;
let polling = false;
let currentQuestion = "";

function show(node) { node.classList.remove("hidden"); }
function hide(node) { node.classList.add("hidden"); }

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(body.message || `请求失败（HTTP ${response.status}）`);
    error.code = body.code;
    error.body = body;
    error.status = response.status;
    throw error;
  }
  return body;
}

function selectedGame() {
  return games.find((game) => game.game_id === el.gameSelect.value) || null;
}

function parseAliases(raw) {
  return raw
    .split(/[,，]/)
    .map((part) => part.trim())
    .filter(Boolean);
}

async function loadGames(preferredId) {
  const body = await fetchJson("/api/games");
  games = body.games || [];
  el.gameSelect.innerHTML = "";

  if (!games.length) {
    el.gameSelect.add(new Option("（还没有游戏，请先新建）", ""));
    el.gameSelect.disabled = true;
    el.uploadButton.disabled = true;
    hide(el.aliasPanel);
    hide(el.documentPanel);
    return;
  }

  el.gameSelect.disabled = false;
  games.forEach((game) => {
    el.gameSelect.add(new Option(`${game.name}（${game.document_count} 份资料）`, game.game_id));
  });
  const keep = preferredId || el.gameSelect.value;
  if (games.some((game) => game.game_id === keep)) {
    el.gameSelect.value = keep;
  }
  await updateSelectedGame();
}

function refreshUploadButton() {
  const hasTarget = Boolean(selectedGame() || el.newGameName.value.trim());
  el.uploadButton.disabled = !(hasTarget && selectedFiles.length) || polling;
}

async function updateSelectedGame() {
  const game = selectedGame();
  refreshUploadButton();
  if (!game) {
    hide(el.aliasPanel);
    hide(el.documentPanel);
    return;
  }
  renderAliases(game);
  await loadDocuments(game);
}

function renderAliases(game) {
  el.aliasList.innerHTML = "";
  if (!game.aliases.length) {
    const empty = document.createElement("span");
    empty.className = "muted";
    empty.textContent = "还没有别名，可添加常用叫法提升识别率。";
    el.aliasList.appendChild(empty);
  }
  game.aliases.forEach((alias) => {
    const tag = document.createElement("span");
    tag.className = "tag";
    tag.appendChild(document.createTextNode(alias));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "tag__remove";
    remove.textContent = "×";
    remove.title = `删除别名 ${alias}`;
    remove.addEventListener("click", () => deleteAlias(game, alias));
    tag.appendChild(remove);
    el.aliasList.appendChild(tag);
  });
  show(el.aliasPanel);
}

async function loadDocuments(game) {
  try {
    const body = await fetchJson(`/api/games/${encodeURIComponent(game.game_id)}/documents`);
    renderDocuments(game, body.documents || []);
  } catch (error) {
    showUploadError(error.message || "资料列表加载失败。", error.code);
  }
}

function renderDocuments(game, documents) {
  el.documentList.innerHTML = "";
  if (!documents.length) {
    const item = document.createElement("li");
    item.className = "muted";
    item.textContent = "还没有入库的资料。";
    el.documentList.appendChild(item);
  }
  documents.forEach((doc) => {
    const item = document.createElement("li");
    item.className = "document";

    const info = document.createElement("div");
    info.className = "document__info";
    const name = document.createElement("strong");
    name.textContent = doc.original_name;
    const meta = document.createElement("div");
    meta.className = "muted";
    const created = doc.created_at ? new Date(doc.created_at).toLocaleString() : "";
    meta.textContent = `${doc.chunk_count} 个切块 · 校验和 ${doc.checksum.slice(0, 12)}…${created ? ` · ${created}` : ""}`;
    info.appendChild(name);
    info.appendChild(meta);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button--danger button--small";
    remove.textContent = "删除";
    remove.addEventListener("click", () => deleteDocument(game, doc));

    item.appendChild(info);
    item.appendChild(remove);
    el.documentList.appendChild(item);
  });
  show(el.documentPanel);
}

async function deleteDocument(game, document) {
  const confirmed = window.confirm(
    `确定删除《${game.name}》的资料「${document.original_name}」吗？删除后检索将不再使用它。`
  );
  if (!confirmed) return;
  try {
    await fetchJson(`/api/documents/${encodeURIComponent(document.document_id)}`, {
      method: "DELETE",
    });
    el.uploadSuccess.textContent = "资料已删除，后续检索不再使用它。";
    show(el.uploadSuccess);
    await loadGames(game.game_id);
  } catch (error) {
    showUploadError(error.message || "删除资料失败。", error.code);
  }
}

async function deleteAlias(game, alias) {
  const confirmed = window.confirm(`确定删除别名「${alias}」吗？`);
  if (!confirmed) return;
  try {
    await fetchJson(
      `/api/games/${encodeURIComponent(game.game_id)}/aliases/${encodeURIComponent(alias)}`,
      { method: "DELETE" }
    );
    await loadGames(game.game_id);
  } catch (error) {
    showUploadError(error.message || "删除别名失败。", error.code);
  }
}

function postCreateGame(name, aliases) {
  return fetchJson("/api/games", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, aliases }),
  });
}

async function createGame() {
  const name = el.newGameName.value.trim();
  if (!name) {
    showGameError("请填写游戏名称。");
    return;
  }
  el.createGameButton.disabled = true;
  try {
    const body = await postCreateGame(name, parseAliases(el.newGameAliases.value));
    hide(el.newGameBox);
    hide(el.gameError);
    el.newGameName.value = "";
    el.newGameAliases.value = "";
    await loadGames(body.game_id);
    el.uploadSuccess.textContent = body.created
      ? `游戏《${body.name}》已创建，现在可以上传资料。`
      : `已有游戏《${body.name}》，已关联到它。`;
    show(el.uploadSuccess);
  } catch (error) {
    showGameError(
      error.code === "ALIAS_CONFLICT"
        ? `${error.message}，请换一个别名。`
        : error.message || "创建游戏失败。"
    );
  } finally {
    el.createGameButton.disabled = false;
  }
}

async function addAlias() {
  const game = selectedGame();
  const alias = el.aliasInput.value.trim();
  if (!game || !alias) return;
  el.addAliasButton.disabled = true;
  try {
    await fetchJson(`/api/games/${encodeURIComponent(game.game_id)}/aliases`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ alias }),
    });
    el.aliasInput.value = "";
    await loadGames(game.game_id);
  } catch (error) {
    showUploadError(
      error.code === "ALIAS_CONFLICT"
        ? `${error.message}，请换一个别名。`
        : error.message || "添加别名失败。",
      error.code
    );
  } finally {
    el.addAliasButton.disabled = false;
  }
}

function showGameError(message) {
  el.gameError.textContent = message;
  show(el.gameError);
}

function pickFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  const allowed = [".pdf", ".png", ".jpg", ".jpeg"];
  for (const file of files) {
    const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!allowed.includes(suffix)) {
      showUploadError("仅支持 PDF、PNG、JPG 文件。", "INVALID_FILE_TYPE");
      return;
    }
  }
  selectedFiles = files;
  hideOrderPanel();
  const label = files.length === 1
    ? `${files[0].name} · ${(files[0].size / 1024 / 1024).toFixed(2)} MB`
    : files.map((file, index) => `${index + 1}. ${file.name}`).join("　");
  el.selectedFile.textContent = label;
  refreshUploadButton();
  hide(el.uploadError);
  hide(el.uploadSuccess);
  hide(el.orderInfo);
}

function hideOrderPanel() {
  pendingToken = null;
  hide(el.orderPanel);
}

function showUploadError(message, code) {
  el.uploadError.textContent = code ? `${message}（${code}）` : message;
  show(el.uploadError);
}

function renderOrderInfo(body) {
  if (!body || body.order_source === "single") {
    hide(el.orderInfo);
    return;
  }
  const parts = [];
  if (body.image_count) parts.push(`共 ${body.image_count} 张图片`);
  const sourceText = {
    content: "按内容页码排序",
    filename: "按文件名排序",
    forced: "按确认页序合并",
  }[body.order_source];
  if (sourceText) parts.push(sourceText);
  if (Array.isArray(body.order) && body.order.length) {
    parts.push(
      "页序：" + body.order.map((item) => `${item.index + 1}·${item.name}`).join(" → ")
    );
  }
  if (body.precheck_incomplete) parts.push("部分页面未读到页码，页序可能不准确");
  else if (body.precheck_status && !["ok", "forced"].includes(body.precheck_status)) {
    parts.push(`页序预检未完成（${body.precheck_status}）`);
  }
  if (body.content_conflict) parts.push("内容页码冲突，已按文件名排序");
  if (body.filename_conflict) parts.push("文件名顺序与内容页码不一致，以内容页码为准");
  el.orderInfo.textContent = parts.join("；");
  if (parts.length) show(el.orderInfo);
  else hide(el.orderInfo);
}

function showOrderAmbiguous(body) {
  pendingToken = body.upload_token;
  const suggested = (body.suggested_order || [])
    .map((item) => `${item.index + 1}·${item.name}`)
    .join(" → ");
  const anchors = (body.anchors || [])
    .map((item) => `${item.name}=第 ${item.page} 页`)
    .join("，");
  el.orderMessage.textContent =
    `无法确定页序。建议顺序：${suggested || "按选择顺序"}。` +
    (anchors ? `已识别页码：${anchors}。` : "") +
    " 可以按顺序重命名后重新选择，或仍然继续（页序可能不准确）。";
  show(el.orderPanel);
  hide(el.progressBox);
}

function handleUploadError(error, fallback) {
  if (error.code === "ORDER_AMBIGUOUS") {
    showOrderAmbiguous(error.body || {});
    return;
  }
  if (error.code === "PENDING_UPLOAD_NOT_FOUND") {
    hideOrderPanel();
    showUploadError("暂存已过期或不存在，请重新选择文件。", error.code);
    return;
  }
  if (error.code === "GAME_NOT_FOUND") {
    showUploadError("原游戏已不存在，请取消后重新选择游戏。", error.code);
    return;
  }
  showUploadError(error.message || fallback, error.code);
}

async function continuePending() {
  if (!pendingToken || polling) return;
  el.continueOrderButton.disabled = true;
  try {
    const body = await fetchJson(
      `/api/uploads/${encodeURIComponent(pendingToken)}/continue`,
      { method: "POST" }
    );
    if (body.game_id) await loadGames(body.game_id);
    if (el.newGameName.value.trim()) {
      hide(el.newGameBox);
      el.newGameName.value = "";
      el.newGameAliases.value = "";
    }
    const game = selectedGame();
    hideOrderPanel();
    renderOrderInfo(body);
    show(el.progressBox);
    el.taskStatus.textContent = "任务已受理，等待处理";
    await pollTask(body.task_id, game || { name: "当前游戏" });
  } catch (error) {
    handleUploadError(error, "继续上传失败，请重试。");
  } finally {
    el.continueOrderButton.disabled = false;
  }
}

async function cancelPending() {
  if (!pendingToken) {
    hideOrderPanel();
    return;
  }
  try {
    await fetchJson(`/api/uploads/${encodeURIComponent(pendingToken)}`, {
      method: "DELETE",
    });
  } catch (error) {
    if (error.code !== "PENDING_UPLOAD_NOT_FOUND") {
      showUploadError(error.message || "取消暂存失败。", error.code);
      return;
    }
  }
  hideOrderPanel();
  el.uploadSuccess.textContent = "已放弃本次暂存上传，可以重新选择文件。";
  show(el.uploadSuccess);
}

async function upload() {
  if (!selectedFiles.length || polling) return;
  let game = selectedGame();
  let gameName = null;
  const newName = el.newGameName.value.trim();
  if (newName) {
    const aliases = parseAliases(el.newGameAliases.value);
    if (aliases.length) {
      try {
        const created = await postCreateGame(newName, aliases);
        hide(el.newGameBox);
        hide(el.gameError);
        el.newGameName.value = "";
        el.newGameAliases.value = "";
        await loadGames(created.game_id);
        game = selectedGame();
      } catch (error) {
        showGameError(error.message || "创建游戏失败。");
        return;
      }
    } else {
      game = null;
      gameName = newName;
    }
  }
  if (!game && !gameName) {
    showGameError("请选择已有游戏，或填写新游戏名称。");
    return;
  }

  hide(el.uploadError);
  hide(el.uploadSuccess);
  hide(el.orderInfo);
  show(el.progressBox);
  el.progressFill.style.width = "0%";
  el.taskStatus.textContent = gameName ? "正在创建游戏并上传…" : "上传中…";
  el.taskProgress.textContent = "0%";
  el.uploadButton.disabled = true;
  el.uploadButton.textContent = "上传中…";

  const form = new FormData();
  selectedFiles.forEach((file) => form.append("file", file, file.name));
  if (gameName) form.append("game_name", gameName);
  else form.append("game_id", game.game_id);

  try {
    const body = await fetchJson("/api/uploads", { method: "POST", body: form });
    if (body.game_id) {
      await loadGames(body.game_id);
      game = selectedGame() || game;
      if (gameName) {
        hide(el.newGameBox);
        el.newGameName.value = "";
        el.newGameAliases.value = "";
      }
    }
    if (body.duplicate) {
      hide(el.progressBox);
      el.taskStatus.textContent = "已存在相同资料";
      el.uploadSuccess.textContent = `已存在相同资料，未重复入库（校验和 ${String(
        body.checksum || ""
      ).slice(0, 12)}…）。`;
      show(el.uploadSuccess);
      await loadGames(body.game_id);
      return;
    }
    renderOrderInfo(body);
    el.taskStatus.textContent = "任务已受理，等待处理";
    await pollTask(body.task_id, game || { name: gameName || "当前游戏" });
  } catch (error) {
    handleUploadError(error, "上传失败，请重试。");
    if (error.code !== "ORDER_AMBIGUOUS") {
      el.taskStatus.textContent = "上传失败";
      hide(el.progressBox);
    }
  } finally {
    refreshUploadButton();
    el.uploadButton.textContent = "上传并处理";
  }
}

async function pollTask(taskId, game) {
  polling = true;
  try {
    while (true) {
      const task = await fetchJson(`/api/tasks/${taskId}`);
      const progress = Math.max(0, Math.min(100, task.progress || 0));
      el.progressFill.style.width = `${progress}%`;
      el.taskProgress.textContent = `${progress}%`;
      el.taskStatus.textContent = STATUS_TEXT[task.status] || task.status;

      if (task.status === "success") {
        el.uploadSuccess.textContent = task.duplicate
          ? `《${game.name}》已存在相同资料，未重复入库。`
          : `《${game.name}》的规则已入库（校验和 ${String(task.checksum).slice(0, 12)}…）。现在可以在下方提问。`;
        show(el.uploadSuccess);
        await loadGames(game.game_id);
        return;
      }
      if (task.status === "failed") {
        showUploadError(
          task.error_message || "资料处理失败，请检查文件后重试。",
          task.error_code || "EXTRACT_FAILED"
        );
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 800));
    }
  } finally {
    polling = false;
  }
}

function resetQuery() {
  hide(el.refusalBox);
  hide(el.queryError);
  hide(el.sourceBox);
  hide(el.gameChoices);
  hide(el.answerGame);
  el.sourceList.textContent = "";
  el.answerBody.textContent = "";
  el.gameChoices.innerHTML = "";
  el.answerGame.textContent = "";
  show(el.answerBox);
}

function renderSources(sources) {
  el.sourceList.textContent = "";
  (sources || []).forEach((source) => {
    const item = document.createElement("li");
    const page = document.createElement("strong");
    page.textContent = source.page_start === source.page_end
      ? `第 ${source.page_start} 页`
      : `第 ${source.page_start}–${source.page_end} 页`;
    item.appendChild(page);
    item.appendChild(document.createTextNode(` · ${source.section_path}`));
    const file = document.createElement("div");
    file.className = "muted";
    file.textContent = source.source_file;
    item.appendChild(file);
    el.sourceList.appendChild(item);
  });
  show(el.sourceBox);
}

function renderGameChoices(candidates) {
  el.gameChoices.innerHTML = "";
  if (!candidates.length) {
    el.refusalBox.textContent = "还没有上传任何规则资料，请先在上方新建游戏并上传。";
    show(el.refusalBox);
    return;
  }
  const hint = document.createElement("p");
  hint.className = "muted";
  hint.textContent = "无法确定要查哪款游戏，请选择一次：";
  el.gameChoices.appendChild(hint);
  candidates.forEach((candidate) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button button--ghost";
    button.textContent = candidate.name;
    button.addEventListener("click", () => {
      hide(el.gameChoices);
      askQuestion(currentQuestion, candidate.game_id);
    });
    el.gameChoices.appendChild(button);
  });
  show(el.gameChoices);
}

function handleEvent(name, data, state) {
  if (name === "game") {
    el.answerGame.textContent = `本次游戏：${data.name}`;
    show(el.answerGame);
  } else if (name === "delta" && data.text) {
    el.answerBody.textContent += data.text;
    state.gotDelta = true;
  } else if (name === "source") {
    renderSources(data.sources);
    state.gotSource = true;
  } else if (name === "game_selection_required") {
    renderGameChoices(data.candidates || []);
    state.needsGame = true;
  } else if (name === "refusal") {
    hide(el.answerBox);
    el.refusalBox.textContent = data.message || "资料库中没有找到相关规则，无法回答这个问题。";
    show(el.refusalBox);
    state.refused = true;
  } else if (name === "error") {
    hide(el.sourceBox);
    el.queryError.textContent = data.message || "请求失败，请稍后重试。";
    show(el.queryError);
    state.failed = true;
  }
}

async function askQuestion(question, gameId) {
  currentQuestion = question;
  resetQuery();
  el.askButton.disabled = true;
  el.askButton.textContent = "生成中…";

  const state = { gotDelta: false, gotSource: false, refused: false, failed: false, needsGame: false };
  try {
    const payload = { question };
    if (gameId) payload.game_id = gameId;
    const response = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok || !response.body) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.message || `请求失败（HTTP ${response.status}）`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        let eventName = "message";
        const dataLines = [];
        block.split("\n").forEach((line) => {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
        });
        if (dataLines.length) {
          try {
            handleEvent(eventName, JSON.parse(dataLines.join("\n")), state);
          } catch (error) {
            console.error("无法解析 SSE 事件", error, block);
          }
        }
        boundary = buffer.indexOf("\n\n");
      }
    }

    if (!state.gotDelta && !state.refused && !state.failed && !state.needsGame) {
      throw new Error("没有收到有效回答，请重试。");
    }
  } catch (error) {
    hide(el.sourceBox);
    el.queryError.textContent = error.message || "请求失败，请稍后重试。";
    show(el.queryError);
  } finally {
    el.askButton.disabled = false;
    el.askButton.textContent = "发送问题";
  }
}

el.gameSelect.addEventListener("change", updateSelectedGame);
el.toggleNewGame.addEventListener("click", () => {
  el.newGameBox.classList.toggle("hidden");
  hide(el.gameError);
});
el.createGameButton.addEventListener("click", createGame);
el.addAliasButton.addEventListener("click", addAlias);
el.aliasInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    addAlias();
  }
});

el.dropzone.addEventListener("click", () => el.fileInput.click());
el.dropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    el.fileInput.click();
  }
});
el.dropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  el.dropzone.classList.add("is-dragover");
});
el.dropzone.addEventListener("dragleave", () => el.dropzone.classList.remove("is-dragover"));
el.dropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  el.dropzone.classList.remove("is-dragover");
  pickFiles(event.dataTransfer.files);
});
el.fileInput.addEventListener("change", () => pickFiles(el.fileInput.files));
el.newGameName.addEventListener("input", refreshUploadButton);
el.uploadButton.addEventListener("click", upload);
el.continueOrderButton.addEventListener("click", continuePending);
el.cancelOrderButton.addEventListener("click", cancelPending);

el.queryForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = el.questionInput.value.trim();
  if (!question) return;
  askQuestion(question);
});

loadGames().catch((error) => showUploadError(error.message || "游戏列表加载失败。"));
