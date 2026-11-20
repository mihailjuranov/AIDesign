const ALLOWED = new Set(["image/jpeg", "image/png", "image/webp", "image/gif"]);
const MAX_FILES = 4;
const MAX_BYTES = 10 * 1024 * 1024;
const SESSION_KEY = "landscapeSessionId";
const TOKEN_KEY = "landscapeServerToken";

const thread = document.querySelector("#thread");
const empty = document.querySelector("#empty");
const form = document.querySelector("#composer");
const message = document.querySelector("#message");
const filesInput = document.querySelector("#files");
const previews = document.querySelector("#previews");
const status = document.querySelector("#status");
const send = document.querySelector("#send");
const tokenRow = document.querySelector("#token-row");
const tokenInput = document.querySelector("#token");
const newChat = document.querySelector("#new-chat");

let sessionId = sessionStorage.getItem(SESSION_KEY) || "";
let files = [];

tokenInput.value = sessionStorage.getItem(TOKEN_KEY) || "";
tokenInput.addEventListener("change", () => {
  sessionStorage.setItem(TOKEN_KEY, tokenInput.value.trim());
});

filesInput.addEventListener("change", () => {
  addFiles(filesInput.files);
  filesInput.value = "";
});

message.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  submitChat();
});

newChat.addEventListener("click", startNewChat);

load();

async function load() {
  try {
    const health = await fetch("/api/health").then((response) => response.json());
    tokenRow.hidden = !health.authRequired;
    if (sessionId) await restoreSession(sessionId);
  } catch {
    setStatus("Сервер не отвечает.");
  }
}

async function restoreSession(id) {
  const response = await fetch(`/api/sessions/${id}`, { headers: authHeaders() });
  if (!response.ok) {
    clearSession();
    return;
  }
  const body = await response.json();
  for (const item of body.messages || []) {
    appendMessage(item.role, item.text || "", item.images || []);
  }
}

async function submitChat() {
  const text = message.value.trim();
  if (!text && files.length === 0) {
    setStatus("Напишите сообщение или приложите фотографию.");
    return;
  }
  setStatus("Запрос отправлен. Если нужен план, рисунок может занять минуту.", false);
  send.disabled = true;
  const outgoing = files.slice();
  const formData = new FormData();
  formData.set("message", text);
  if (sessionId) formData.set("sessionId", sessionId);
  for (const file of outgoing) formData.append("images", file, file.name);

  try {
    const response = await fetch("/api/chat", { method: "POST", headers: authHeaders(), body: formData });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      setStatus(body.error || "Не удалось получить ответ.");
      if (response.status === 401) tokenRow.hidden = false;
      return;
    }
    rememberSession(body.sessionId);
    appendMessage("user", text, outgoing.map((file) => ({ file })));
    appendMessage("assistant", body.reply || "", body.images || [], body.model);
    message.value = "";
    clearFiles();
    setStatus(body.warning || "", true);
  } catch {
    setStatus("Не удалось связаться с сервером.");
  } finally {
    send.disabled = false;
    message.focus();
  }
}

async function startNewChat() {
  const previous = sessionId;
  clearSession();
  thread.querySelectorAll(".message").forEach((node) => node.remove());
  empty.hidden = false;
  clearFiles();
  message.value = "";
  setStatus("");
  if (previous) {
    await fetch(`/api/sessions/${previous}`, { method: "DELETE", headers: authHeaders() }).catch(() => {});
  }
}

function addFiles(list) {
  for (const file of list) {
    const mime = file.type === "image/jpg" ? "image/jpeg" : file.type;
    if (!ALLOWED.has(mime)) {
      setStatus("Поддерживаются только JPEG, PNG, WEBP и GIF.");
      continue;
    }
    if (file.size > MAX_BYTES) {
      setStatus("Изображение слишком большое.");
      continue;
    }
    if (files.length >= MAX_FILES) {
      setStatus("Можно приложить не больше 4 изображений.");
      break;
    }
    files.push(file);
  }
  renderPreviews();
}

function renderPreviews() {
  for (const image of previews.querySelectorAll("img")) URL.revokeObjectURL(image.src);
  previews.replaceChildren();
  files.forEach((file, index) => {
    const item = document.createElement("li");
    const image = document.createElement("img");
    image.alt = file.name;
    image.src = URL.createObjectURL(file);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Убрать ${file.name}`);
    remove.addEventListener("click", () => {
      files.splice(index, 1);
      renderPreviews();
    });
    item.append(image, remove);
    previews.append(item);
  });
}

function clearFiles() {
  files = [];
  renderPreviews();
}

function appendMessage(role, text, images, model) {
  empty.hidden = true;
  const article = document.createElement("article");
  article.className = `message ${role === "user" ? "user" : "assistant"}`;
  const who = document.createElement("p");
  who.className = "who";
  who.textContent = role === "user" ? "Вы" : "Ответ";
  article.append(who);
  if (text) {
    if (role === "assistant") {
      const body = document.createElement("div");
      body.className = "answer";
      formatReply(body, text);
      article.append(body);
    } else {
      const body = document.createElement("p");
      body.className = "text";
      body.textContent = text;
      article.append(body);
    }
  }
  if (images.length) {
    const list = document.createElement("ul");
    list.className = images.some((image) => image.generated) ? "plans" : "thumbs";
    for (const image of images) {
      const item = document.createElement("li");
      if (image.file) {
        const picture = document.createElement("img");
        picture.alt = image.file.name;
        picture.src = URL.createObjectURL(image.file);
        item.append(picture);
      } else if (image.url) {
        const picture = document.createElement("img");
        picture.alt = image.generated ? "План участка" : "Фотография";
        item.append(picture);
        loadRemoteImage(picture, image.url);
      } else {
        item.textContent = "Фотография";
      }
      list.append(item);
    }
    article.append(list);
  }
  if (model) {
    const meta = document.createElement("p");
    meta.className = "meta";
    meta.textContent = model;
    article.append(meta);
  }
  thread.append(article);
  article.scrollIntoView({ block: "nearest" });
}

function formatReply(container, text) {
  let list = null;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) {
      list = null;
      continue;
    }
    const heading = /^(#{1,3})\s+(.*)$/.exec(line);
    if (heading) {
      list = null;
      const title = document.createElement("h3");
      appendInline(title, heading[2]);
      container.append(title);
      continue;
    }
    const item = /^(?:[-*]|\d+\.)\s+(.*)$/.exec(line);
    if (item) {
      if (!list) {
        list = document.createElement("ul");
        container.append(list);
      }
      const entry = document.createElement("li");
      appendInline(entry, item[1]);
      list.append(entry);
      continue;
    }
    list = null;
    const paragraph = document.createElement("p");
    appendInline(paragraph, line);
    container.append(paragraph);
  }
}

function appendInline(parent, value) {
  for (const part of value.split(/(\*\*[^*]+\*\*)/g)) {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      const strong = document.createElement("strong");
      strong.textContent = part.slice(2, -2);
      parent.append(strong);
    } else if (part) {
      parent.append(document.createTextNode(part));
    }
  }
}

function rememberSession(id) {
  if (!id) return;
  sessionId = id;
  sessionStorage.setItem(SESSION_KEY, id);
}

function clearSession() {
  sessionId = "";
  sessionStorage.removeItem(SESSION_KEY);
}

function authHeaders() {
  const token = tokenInput.value.trim();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function loadRemoteImage(picture, url) {
  try {
    const response = await fetch(url, { headers: authHeaders() });
    if (!response.ok) throw new Error(String(response.status));
    picture.src = URL.createObjectURL(await response.blob());
  } catch {
    picture.replaceWith(document.createTextNode("Изображение недоступно"));
  }
}

function setStatus(text, isError = true) {
  status.textContent = text;
  status.classList.toggle("error", Boolean(text) && isError);
}
