const el = {
  badge: document.getElementById("gameBadge"),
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
  queryForm: document.getElementById("queryForm"),
  questionInput: document.getElementById("questionInput"),
  askButton: document.getElementById("askButton"),
  answerBox: document.getElementById("answerBox"),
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

let selectedFile = null;
let polling = false;

function show(node) { node.classList.remove("hidden"); }
function hide(node) { node.classList.add("hidden"); }

async function loadGameBadge() {
  try {
    const response = await fetch("/health/ready");
    if (!response.ok) throw new Error("readiness failed");
    const body = await response.json();
    el.badge.textContent = `游戏：${body.checks.game_id || "未配置"}`;
  } catch {
    el.badge.textContent = "游戏：未知";
  }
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
  el.uploadButton.disabled = false;
  hide(el.uploadError);
  hide(el.uploadSuccess);
}

function showUploadError(message, code) {
  el.uploadError.textContent = code ? `${message}（${code}）` : message;
  show(el.uploadError);
}

async function upload() {
  if (!selectedFile || polling) return;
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

  try {
    const response = await fetch("/api/uploads", { method: "POST", body: form });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(body.message || `上传失败（HTTP ${response.status}）`);
    }
    el.taskStatus.textContent = "任务已受理，等待处理";
    await pollTask(body.task_id);
  } catch (error) {
    showUploadError(error.message || "上传失败，请重试。");
    el.taskStatus.textContent = "上传失败";
  } finally {
    el.uploadButton.disabled = false;
    el.uploadButton.textContent = "上传并处理";
  }
}

async function pollTask(taskId) {
  polling = true;
  try {
    while (true) {
      const response = await fetch(`/api/tasks/${taskId}`);
      const task = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(task.message || `查询任务失败（HTTP ${response.status}）`);
      }
      const progress = Math.max(0, Math.min(100, task.progress || 0));
      el.progressFill.style.width = `${progress}%`;
      el.taskProgress.textContent = `${progress}%`;
      el.taskStatus.textContent = STATUS_TEXT[task.status] || task.status;

      if (task.status === "success") {
        el.uploadSuccess.textContent = `规则已入库（校验和 ${String(task.checksum).slice(0, 12)}…）。现在可以在下方提问。`;
        show(el.uploadSuccess);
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
  el.sourceList.textContent = "";
  el.answerBody.textContent = "";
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

function handleEvent(name, data, state) {
  if (name === "delta" && data.text) {
    el.answerBody.textContent += data.text;
    state.gotDelta = true;
  } else if (name === "source") {
    renderSources(data.sources);
    state.gotSource = true;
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

async function askQuestion(question) {
  resetQuery();
  el.askButton.disabled = true;
  el.askButton.textContent = "生成中…";

  const state = { gotDelta: false, gotSource: false, refused: false, failed: false };
  try {
    const response = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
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

    if (!state.gotDelta && !state.refused && !state.failed) {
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

loadGameBadge();
