const state = { language: localStorage.getItem("lore-language") || "en", plots: [], chats: [], models: [], activeChat: null };
const translations = {};
const $ = (selector) => document.querySelector(selector);

async function request(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

function applyLanguage() {
  document.documentElement.lang = state.language;
  document.documentElement.dir = state.language === "fa" ? "rtl" : "ltr";
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    const key = node.dataset.i18n;
    if (translations[state.language] && translations[state.language][key]) node.textContent = translations[state.language][key];
  });
  $("#language-toggle").textContent = state.language === "fa" ? "English / فارسی" : "فارسی / English";
  localStorage.setItem("lore-language", state.language);
}

function showPage(name) {
  document.querySelectorAll(".page").forEach((page) => page.classList.remove("active"));
  const page = $("#page-" + name);
  if (page) page.classList.add("active");
  document.querySelectorAll(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.page === name));
  const titles = { home: "Your stories, in one place.", create: "Create a new Plot.", chats: "Your conversations.", library: "Your world library.", settings: "Settings & runtime.", chat: "Continue your story." };
  $("#page-title").textContent = titles[name] || "LORE Chat";
  if (name === "chats") loadChats();
  if (name === "library") loadPlots("#library-grid");
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
}

function renderPlots(target) {
  const container = $(target);
  if (!state.plots.length) {
    container.innerHTML = '<div class="empty-state">Your library is empty. Create your first Plot to begin.</div>';
    return;
  }
  container.innerHTML = state.plots.map((plot) =>
    '<article class="plot-card" data-plot-id="' + escapeHtml(plot.id) + '" tabindex="0">' +
    '<div class="plot-icon">✧</div><h3>' + escapeHtml(plot.title) + '</h3>' +
    '<p>' + escapeHtml(plot.description || "A new world, waiting to unfold.") + '</p></article>'
  ).join("");
  container.querySelectorAll("[data-plot-id]").forEach((card) => {
    card.addEventListener("click", () => openPlot(card.dataset.plotId));
    card.addEventListener("keydown", (event) => { if (event.key === "Enter") openPlot(card.dataset.plotId); });
  });
}

async function loadPlots(target = "#plot-grid") {
  try {
    state.plots = await request("/api/plots");
    renderPlots(target);
    if (target !== "#plot-grid") renderPlots("#plot-grid");
  } catch (error) {
    $(target).innerHTML = '<div class="empty-state">' + escapeHtml(error.message) + '</div>';
  }
}

async function createPlot(event) {
  event.preventDefault();
  const feedback = $("#form-feedback");
  feedback.textContent = "";
  try {
    const plot = await request("/api/plots", {
      method: "POST",
      body: JSON.stringify({ title: $("#plot-title").value.trim(), description: $("#plot-description").value.trim(), prompt: $("#plot-prompt").value })
    });
    $("#plot-form").reset();
    await loadPlots();
    showPage("library");
    feedback.textContent = "Saved: " + plot.title;
  } catch (error) { feedback.textContent = error.message; }
}

async function openPlot(plotId) {
  const plot = state.plots.find((item) => item.id === plotId);
  if (!plot) return;
  try {
    const results = await Promise.all([
      request("/api/plots/" + plotId + "/episodes"),
      request("/api/plots/" + plotId + "/chat-profiles")
    ]);
    const episodes = results[0];
    const profiles = results[1];
    const defaultEpisode = episodes.find((episode) => episode.is_default) || episodes[0] || null;
    const profile = profiles[0] || null;
    const newChat = await request("/api/chats?plot_id=" + encodeURIComponent(plotId), {
      method: "POST",
      body: JSON.stringify({
        episode_id: defaultEpisode ? defaultEpisode.id : null,
        chat_profile_id: profile ? profile.id : null,
        title: plot.title
      })
    });
    state.activeChat = newChat;
    $("#active-chat-title").textContent = plot.title;
    await loadMessages(newChat.id);
    showPage("chat");
    await refreshRuntime();
  } catch (error) { alert(error.message); }
}

async function loadChats() {
  try {
    state.chats = await request("/api/chats");
    const list = $("#chat-list");
    if (!state.chats.length) {
      list.innerHTML = '<div class="empty-state">No conversations yet. Open a Plot from your library to start.</div>';
      return;
    }
    list.innerHTML = state.chats.map((chat) =>
      '<div class="chat-row"><div><strong>' + escapeHtml(chat.title) + '</strong><small>' +
      escapeHtml(chat.plot_title) + '</small></div><button class="text-button" data-chat-id="' +
      escapeHtml(chat.id) + '">Open →</button></div>'
    ).join("");
    list.querySelectorAll("[data-chat-id]").forEach((button) => button.addEventListener("click", async () => {
      state.activeChat = state.chats.find((chat) => chat.id === button.dataset.chatId);
      $("#active-chat-title").textContent = state.activeChat.title;
      await loadMessages(state.activeChat.id);
      showPage("chat");
    }));
  } catch (error) {
    $("#chat-list").innerHTML = '<div class="empty-state">' + escapeHtml(error.message) + '</div>';
  }
}

async function loadMessages(chatId) {
  const messages = await request("/api/chats/" + chatId + "/messages");
  $("#message-list").innerHTML = messages.map((message) =>
    '<div class="message ' + escapeHtml(message.role) + '">' + escapeHtml(message.content) + '</div>'
  ).join("");
  $("#message-list").scrollTop = $("#message-list").scrollHeight;
}

async function loadModels() {
  try {
    const response = await request("/api/ollama/status");
    state.models = response.models || [];
    const select = $("#chat-model");
    select.innerHTML = '<option value="">Select local model</option>' + state.models.map((model) =>
      '<option value="' + escapeHtml(model.name) + '">' + escapeHtml(model.name) + '</option>'
    ).join("");
    $("#runtime-dot").classList.toggle("online", response.connected);
    $("#runtime-label").textContent = response.connected ? "Ollama connected" : "Ollama unavailable";
    $("#runtime-detail").textContent = response.connected ? state.models.length + " local model(s)" : "Start Ollama to chat";
    $("#ollama-details").textContent = response.connected
      ? state.models.map((model) => model.name + " · " + (model.size ? Math.round(model.size / 1e9 * 10) / 10 + " GB" : "local model")).join("\n") || "Connected, but no model is installed."
      : response.error || "Cannot connect to http://127.0.0.1:11434";
  } catch (error) {
    $("#runtime-label").textContent = "Backend unavailable";
    $("#runtime-detail").textContent = error.message;
    $("#ollama-details").textContent = error.message;
  }
}

async function refreshRuntime() { await loadModels(); }

async function sendMessage(event) {
  event.preventDefault();
  if (!state.activeChat) return;
  const input = $("#message-input");
  const content = input.value.trim();
  if (!content) return;
  const model = $("#chat-model").value;
  if (!model) {
    $("#sourcebook-status").textContent = "Select an installed Ollama model in the chat header first.";
    return;
  }
  input.value = "";
  appendMessage("user", content);
  const placeholder = document.createElement("div");
  placeholder.className = "message assistant";
  placeholder.textContent = "…";
  $("#message-list").append(placeholder);
  $("#sourcebook-status").textContent = "Generating locally…";
  try {
    const response = await fetch("/api/chats/" + state.activeChat.id + "/messages/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: content, model: model })
    });
    if (!response.ok) throw new Error((await response.json()).detail || response.statusText);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let answer = "";
    while (true) {
      const result = await reader.read();
      if (result.done) break;
      buffer += decoder.decode(result.value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";
      for (const frame of frames) {
        const line = frame.split("\n").find((part) => part.startsWith("data: "));
        if (!line) continue;
        const packet = JSON.parse(line.slice(6));
        if (packet.token) {
          answer += packet.token;
          placeholder.textContent = answer;
          $("#message-list").scrollTop = $("#message-list").scrollHeight;
        }
        if (packet.error) throw new Error(packet.error);
        if (packet.done) {
          const names = packet.activated_sourcebook_entries || [];
          $("#sourcebook-status").textContent = names.length ? "Sourcebook: " + names.join(", ") : "";
        }
      }
    }
    if (!answer) placeholder.remove();
  } catch (error) {
    placeholder.textContent = "Generation error: " + error.message;
    $("#sourcebook-status").textContent = "No response was generated. Check Ollama and model status.";
  }
}

function appendMessage(role, content) {
  const node = document.createElement("div");
  node.className = "message " + role;
  node.textContent = content;
  $("#message-list").append(node);
  $("#message-list").scrollTop = $("#message-list").scrollHeight;
}

async function init() {
  for (const language of ["en", "fa"]) {
    try { translations[language] = await (await fetch("/assets/locales/" + language + ".json")).json(); } catch {}
  }
  applyLanguage();
  document.querySelectorAll("[data-page]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.page)));
  document.querySelectorAll("[data-go]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.go)));
  $("#language-toggle").addEventListener("click", () => {
    state.language = state.language === "en" ? "fa" : "en";
    applyLanguage();
  });
  $("#plot-form").addEventListener("submit", createPlot);
  $("#message-form").addEventListener("submit", sendMessage);
  $("#refresh-runtime").addEventListener("click", refreshRuntime);
  await Promise.all([loadPlots(), refreshRuntime()]);
}

init();
