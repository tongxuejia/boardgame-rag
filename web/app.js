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
let selectedFile = null;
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

async function updateSelectedGame() {
  const game = selectedGame();
  el.uploadButton.disabled = !(game && selectedFile) || polling;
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
  documents.forEach((document) => {
    const item = document.createElement("li");
    item.className = "document";

    const info = document.createElement("div");
    info.className = "document__info";
    const name = document.createElement("strong");
    name.textContent = document.original_name;
    const meta = document.createElement("div");
    meta.className = "muted";
    const created = document.created_at ? new Date(document.created_at).toLocaleString() : "";
    meta.textContent = `${document.chunk_count} 个切块 · 校验和 ${document.checksum.slice(0, 12)}…${created ? ` · ${created}` : ""}`;
    info.appendChild(name);
    info.appendChild(meta);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button--danger button--small";
    remove.textContent = "删除";
    remove.addEventListener("click", () => deleteDocument(game, document));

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

async function createGame() {
  const name = el.newGameName.value.trim();
  if (!name) {
    showGameError("请填写游戏名称。");
    return;
  }
  el.createGameButton.disabled = true;
  try {
    const body = await fetchJson("/api/games", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, aliases: parseAliases(el.newGameAliases.value) }),
    });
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

function pickFile(file) {
  if (!file) return;
  const allowed = [".pdf", ".png", ".jpg", ".jpeg"];
  const suffix = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  if (!allowed.includes(suffix)) {
    showUploadError("仅支持 PDF、PNG、JPG 文件。", "INVALID_FILE_TYPE");
    return;
  }
  selectedFile = file;
  el.selectedFile.textContent = `${file.name} · ${(file.size / 1024 / 1024).toFixed(2)} MB`;
  el.uploadButton.disabled = !selectedGame();
  hide(el.uploadError);
  hide(el.uploadSuccess);
}

function showUploadError(message, code) {
  el.uploadError.textContent = code ? `${message}（${code}）` : message;
  show(el.uploadError);
}

async function upload() {
  const game = selectedGame();
  if (!selectedFile || !game || polling) return;
  hide(el.uploadError);
  hide(el.uploadSuccess);
  show(el.progressBox);
  el.progressFill.style.width = "0%";
  el.taskStatus.textContent = "上传中…";
  el.taskProgress.textContent = "0%";
  el.uploadButton.disabled = true;
  el.uploadButton.textContent = "上传中…";

  const form = new FormData();
  form.append("file", selectedFile, selectedFile.name);
  form.append("game_id", game.game_id);

  try {
    const body = await fetchJson("/api/uploads", { method: "POST", body: form });
    el.taskStatus.textContent = "任务已受理，等待处理";
    await pollTask(body.task_id, game);
  } catch (error) {
    showUploadError(error.message || "上传失败，请重试。", error.code);
    el.taskStatus.textContent = "上传失败";
  } finally {
    el.uploadButton.disabled = !selectedFile;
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
        el.uploadSuccess.textContent = `《${game.name}》的规则已入库（校验和 ${String(task.checksum).slice(0, 12)}…）。现在可以在下方提问。`;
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
  pickFile(event.dataTransfer.files[0]);
});
el.fileInput.addEventListener("change", () => pickFile(el.fileInput.files[0]));
el.uploadButton.addEventListener("click", upload);

el.queryForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const question = el.questionInput.value.trim();
  if (!question) return;
  askQuestion(question);
});

loadGames().catch((error) => showUploadError(error.message || "游戏列表加载失败。"));
