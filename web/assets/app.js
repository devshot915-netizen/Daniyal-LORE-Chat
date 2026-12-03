const state = {
  language: localStorage.getItem("lore-language") || "en",
  plots: [], chats: [], models: [], providers: [], activeChat: null,
  adminToken: sessionStorage.getItem("lore-admin-token") || null,
  adminConfigured: false,
  activePlot: null, overview: null, sections: {}, includeArchivedChats: false,
  selectedCharacter: null, selectedProfile: null, selectedSourcebook: null,
  selectedEntry: null, selectedEpisode: null,
  chatCharacters: [], chatRosterPlotId: null
};
const translations = {};
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

async function request(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.adminToken) headers.Authorization = "Bearer " + state.adminToken;
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch {}
    throw new Error(detail);
  }
  return response.status === 204 ? null : response.json();
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));
}

function feedback(message) {
  const node = $("#creator-feedback");
  if (node) node.textContent = message || "";
}

function applyLanguage() {
  document.documentElement.lang = state.language;
  document.documentElement.dir = state.language === "fa" ? "rtl" : "ltr";
  $$("[data-i18n]").forEach((node) => {
    const key = node.dataset.i18n;
    if (translations[state.language]?.[key]) node.textContent = translations[state.language][key];
  });
  $("#language-toggle").textContent = state.language === "fa" ? "English / فارسی" : "فارسی / English";
  localStorage.setItem("lore-language", state.language);
}

function showPage(name) {
  $$(".page").forEach((page) => page.classList.remove("active"));
  const page = $("#page-" + name);
  if (page) page.classList.add("active");
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.page === name));
  const titles = {
    home: "Your stories, in one place.",
    discover: "Explore your local worlds.",
    "my-page": "Your storyteller profile.",
    create: "Plot Creator.",
    chats: "Your conversations.",
    library: "Your world library.",
    settings: "Settings & runtime.",
    chat: "Continue your story."
  };
  $("#page-title").textContent = titles[name] || "LORE Chat";
  if (name === "chats") loadChats();
  if (name === "library") loadPlots("#library-grid");
  if (name === "discover") loadDiscover();
  if (name === "my-page") loadMyPage();
}

function renderPlots(target) {
  const container = $(target);
  if (!container) return;
  if (!state.plots.length) {
    container.innerHTML = '<div class="empty-state">Your library is empty. Create your first Plot to begin.</div>';
    return;
  }
  container.innerHTML = state.plots.map((plot) =>
    '<article class="plot-card" data-plot-id="' + escapeHtml(plot.id) + '" tabindex="0">' +
      '<div class="plot-icon">✧</div><h3>' + escapeHtml(plot.title) + '</h3>' +
      '<p>' + escapeHtml(plot.description || "A new world, waiting to unfold.") + '</p>' +
    '</article>'
  ).join("");
  container.querySelectorAll("[data-plot-id]").forEach((card) => {
    card.addEventListener("click", () => openCreator(card.dataset.plotId));
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") openCreator(card.dataset.plotId);
    });
  });
}

async function loadPlots(target = "#plot-grid") {
  try {
    state.plots = await request("/api/plots");
    renderPlots(target);
    if (target !== "#plot-grid") renderPlots("#plot-grid");
  } catch (error) {
    if ($(target)) $(target).innerHTML = '<div class="empty-state">' + escapeHtml(error.message) + '</div>';
  }
}

async function createPlot(event) {
  event.preventDefault();
  const feedbackNode = $("#form-feedback");
  feedbackNode.textContent = "";
  try {
    const plot = await request("/api/plots", {
      method: "POST",
      body: JSON.stringify({
        title: $("#plot-title").value.trim(),
        description: $("#plot-description").value.trim(),
        prompt: $("#plot-prompt").value
      })
    });
    $("#plot-form").reset();
    await loadPlots();
    await openCreator(plot.id);
  } catch (error) {
    feedbackNode.textContent = error.message;
  }
}

async function openCreator(plotId) {
  try {
    const [plot, overview] = await Promise.all([
      request("/api/plots/" + plotId),
      request("/api/plots/" + plotId + "/creator-overview")
    ]);
    state.activePlot = plot;
    state.overview = overview;
    state.sections = overview.sections || {};
    state.selectedCharacter = null;
    state.selectedProfile = null;
    state.selectedSourcebook = null;
    state.selectedEntry = null;
    state.selectedEpisode = null;
    $("#creator-empty").hidden = true;
    $("#creator-editor").hidden = false;
    $("#creator-title").textContent = plot.title;
    $("#creator-subtitle").textContent = "Private local world · " + (overview.characters?.length || 0) + " characters";
    fillPrompt();
    fillSectionForms();
    renderCreatorLists();
    selectCreatorTab("prompt");
    showPage("create");
  } catch (error) {
    alert("Could not open Plot Creator: " + error.message);
  }
}



async function loadDiscover() {
  try {
    const plots = await request("/api/discover");
    const container = $("#discover-grid");
    if (!plots.length) {
      container.innerHTML = '<div class="empty-state">Your local Discover space is empty. Create a Plot to see it here.</div>';
      return;
    }
    container.innerHTML = plots.map((plot) =>
      '<article class="plot-card" data-discover-id="' + escapeHtml(plot.id) + '" tabindex="0">' +
      '<div class="plot-icon">✦</div><h3>' + escapeHtml(plot.title) + '</h3>' +
      '<p>' + escapeHtml(plot.description || "A private fictional world.") + '</p>' +
      '<small class="muted-note">' + plot.chat_count + ' stories · ' + plot.message_count + ' messages</small></article>'
    ).join("");
    container.querySelectorAll("[data-discover-id]").forEach((card) => {
      card.addEventListener("click", () => openCreator(card.dataset.discoverId));
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter") openCreator(card.dataset.discoverId);
      });
    });
  } catch (error) {
    $("#discover-grid").innerHTML = '<div class="empty-state">' + escapeHtml(error.message) + '</div>';
  }
}

async function loadMyPage() {
  try {
    const [profile, stats] = await Promise.all([
      request("/api/profile"),
      request("/api/creator/stats")
    ]);
    $("#profile-name").value = profile.name || "Storyteller";
    $("#profile-bio").value = profile.bio || "";
    const labels = {
      plots: "Plots", characters: "Character Profiles", chat_profiles: "Chat Profiles",
      chats: "Conversations", messages: "Messages", memories: "Saved Memories"
    };
    $("#creator-statistics").innerHTML = Object.entries(labels).map(([key, label]) =>
      '<div class="stat-tile"><strong>' + Number(stats[key] || 0) +
      '</strong><small>' + label + '</small></div>'
    ).join("");
  } catch (error) {
    $("#creator-statistics").textContent = error.message;
  }
}

async function saveLocalProfile(event) {
  event.preventDefault();
  try {
    const profile = await request("/api/profile", {
      method: "PUT",
      body: JSON.stringify({
        name: $("#profile-name").value.trim(),
        bio: $("#profile-bio").value
      })
    });
    $("#profile-feedback").textContent = "Saved local profile: " + profile.name;
  } catch (error) {
    $("#profile-feedback").textContent = error.message;
  }
}

function selectCreatorTab(name) {
  $$(".creator-tab").forEach((button) => button.classList.toggle("active", button.dataset.creatorTab === name));
  $$(".creator-panel").forEach((panel) => panel.classList.toggle("active", panel.dataset.creatorPanel === name));
}

function fillPrompt() {
  const plot = state.activePlot;
  if (!plot) return;
  $("#edit-plot-title").value = plot.title || "";
  $("#edit-plot-description").value = plot.description || "";
  $("#edit-plot-prompt").value = plot.prompt || "";
  $("#prompt-counter").textContent = ($("#edit-plot-prompt").value.length) + " / 5,400";
  const config = state.sections.prompt || {};
  $("#narrator-mode").value = config.narrator || "third";
  $("#private-narrator").checked = Boolean(config.private_narrator);
}

function fillSectionForms() {
  const style = state.sections.style || {};
  const mapping = {
    "style-preset": "preset", "style-pov": "point_of_view", "style-tense": "tense",
    "style-length": "response_length", "style-balance": "balance", "style-speed": "speed",
    "style-difficulty": "difficulty", "style-density": "description_density",
    "style-emotion": "emotional_intensity", "style-initiative": "npc_initiative",
    "style-twists": "plot_twist_frequency", "style-relationships": "relationship_progression",
    "style-events": "event_frequency", "style-monologue": "internal_monologue"
  };
  Object.entries(mapping).forEach(([id, key]) => {
    if (style[key] !== undefined && $("#" + id)) $("#" + id).value = style[key];
  });
  $$("#atmosphere-options input").forEach((input) => {
    input.checked = (style.atmosphere || []).includes(input.value);
  });
  const plugins = state.sections.plugins || {};
  $$("[data-plugin]").forEach((input) => input.checked = Boolean(plugins[input.dataset.plugin]));
  const about = state.sections.about || {};
  $("#about-title").value = about.title || state.activePlot.title || "";
  $("#about-description").value = about.description || state.activePlot.description || "";
  $("#about-genre").value = about.genre || "";
  $("#about-tags").value = (about.tags || []).join(", ");
  $("#about-cover").value = about.cover_image || "";
  $("#about-credits").value = about.credits || "";
  $("#about-visibility").value = about.visibility || "private";
  const setup = state.sections.setup || {};
  $("#setup-model").value = setup.model || "";
  $("#setup-date").value = setup.start_date || "";
  $("#setup-time").value = setup.start_time || "";
  $("#setup-context").value = String(setup.context_length || 4096);
  $("#setup-startup").value = setup.startup_behavior || "episode";
  updateStylePreview();
}

function renderCreatorLists() {
  const overview = state.overview;
  $("#character-count").textContent = (overview.characters || []).length + " / 10";
  $("#profile-count").textContent = (overview.chat_profiles || []).length + " / 5";
  $("#episode-count").textContent = (overview.episodes || []).length + " / 5";
  $("#character-list").innerHTML = (overview.characters || []).map((item) =>
    '<button class="creator-list-item ' + (state.selectedCharacter?.id === item.id ? "active" : "") +
    '" data-character-id="' + escapeHtml(item.id) + '"><span><strong>' + escapeHtml(item.name) +
    '</strong><small>' + escapeHtml(item.personality || item.description || "Character Profile") +
    '</small></span><span class="count">EDIT</span></button>'
  ).join("") || '<div class="empty-state">No Character Profiles yet.</div>';
  $("#chat-profile-list").innerHTML = (overview.chat_profiles || []).map((item) =>
    '<button class="creator-list-item ' + (state.selectedProfile?.id === item.id ? "active" : "") +
    '" data-profile-id="' + escapeHtml(item.id) + '"><span><strong>' + escapeHtml(item.name) +
    '</strong><small>' + escapeHtml(item.role || item.description || "Player identity") +
    '</small></span><span class="count">EDIT</span></button>'
  ).join("") || '<div class="empty-state">No Chat Profiles yet.</div>';
  $("#sourcebook-list").innerHTML = (overview.sourcebooks || []).map((item) =>
    '<button class="creator-list-item ' + (state.selectedSourcebook?.id === item.id ? "active" : "") +
    '" data-sourcebook-id="' + escapeHtml(item.id) + '"><span><strong>' + escapeHtml(item.title) +
    '</strong><small>' + escapeHtml(item.description || "World knowledge collection") +
    '</small></span></button>'
  ).join("") || '<div class="empty-state">No Sourcebooks linked to this Plot.</div>';
  $("#episode-list").innerHTML = (overview.episodes || []).map((item) =>
    '<button class="creator-list-item ' + (state.selectedEpisode?.id === item.id ? "active" : "") +
    '" data-episode-id="' + escapeHtml(item.id) + '"><span><strong>' + escapeHtml(item.title) +
    '</strong><small>' + escapeHtml(item.description || "Opening scene") +
    '</small></span><span class="count">' + (item.is_default ? "DEFAULT" : "EPISODE") + '</span></button>'
  ).join("") || '<div class="empty-state">No Episodes yet. You can also start a Plot without an Episode.</div>';
  const entries = currentSourcebookEntries();
  $("#sourcebook-entry-list").innerHTML = entries.map((item) =>
    '<button class="creator-list-item compact-entry ' + (state.selectedEntry?.id === item.id ? "active" : "") +
    '" data-entry-id="' + escapeHtml(item.id) + '"><span><strong>' + escapeHtml(item.title) +
    '</strong><small>' + escapeHtml(item.keywords || "") + '</small></span></button>'
  ).join("");
  fillSetupDropdowns();
  bindCreatorListEvents();
}

function currentSourcebookEntries() {
  return (state.overview?.entries || []).filter((entry) =>
    state.selectedSourcebook && entry.sourcebook_id === state.selectedSourcebook.id
  );
}

function bindCreatorListEvents() {
  $$("[data-character-id]").forEach((button) => button.addEventListener("click", () => {
    state.selectedCharacter = state.overview.characters.find((item) => item.id === button.dataset.characterId);
    renderCreatorLists();
    renderCharacterEditor();
  }));
  $$("[data-profile-id]").forEach((button) => button.addEventListener("click", () => {
    state.selectedProfile = state.overview.chat_profiles.find((item) => item.id === button.dataset.profileId);
    renderCreatorLists();
    renderChatProfileEditor();
  }));
  $$("[data-sourcebook-id]").forEach((button) => button.addEventListener("click", async () => {
    state.selectedSourcebook = state.overview.sourcebooks.find((item) => item.id === button.dataset.sourcebookId);
    state.selectedEntry = null;
    await loadSourcebookEntries();
    renderCreatorLists();
    renderSourcebookEditor();
  }));
  $$("[data-entry-id]").forEach((button) => button.addEventListener("click", () => {
    state.selectedEntry = (state.overview.entries || []).find((item) => item.id === button.dataset.entryId);
    renderCreatorLists();
    renderSourcebookEditor();
  }));
  $$("[data-episode-id]").forEach((button) => button.addEventListener("click", () => {
    state.selectedEpisode = state.overview.episodes.find((item) => item.id === button.dataset.episodeId);
    renderCreatorLists();
    renderEpisodeEditor();
  }));
}

function fillSetupDropdowns() {
  const profileSelect = $("#setup-profile");
  const episodeSelect = $("#setup-episode");
  const setup = state.sections.setup || {};
  profileSelect.innerHTML = '<option value="">No default</option>' +
    (state.overview.chat_profiles || []).map((item) =>
      '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.name) + '</option>'
    ).join("");
  episodeSelect.innerHTML = '<option value="">No default</option>' +
    (state.overview.episodes || []).map((item) =>
      '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.title) + '</option>'
    ).join("");
  profileSelect.value = setup.default_chat_profile_id || state.overview.chat_profiles?.[0]?.id || "";
  const preferredEpisode = setup.default_episode_id ||
    state.overview.episodes?.find((item) => item.is_default)?.id || "";
  episodeSelect.value = preferredEpisode;
  $("#setup-characters").value = (setup.default_characters || []).join(", ");
}

function renderCharacterEditor() {
  const item = state.selectedCharacter;
  const details = item?.details || {};
  const values = {
    name: item?.name || "", description: item?.description || "", appearance: item?.appearance || "",
    personality: item?.personality || "", speech_pattern: details.speech_pattern || "",
    behavior: details.behavior || "", background: details.background || "", backstory: details.backstory || "",
    motivations: details.motivations || "", goals: details.goals || "", fears: details.fears || "",
    secrets: details.secrets || "", skills: details.skills || "", weaknesses: details.weaknesses || "",
    relationships: details.relationships || "", instructions: item?.instructions || "", notes: details.notes || ""
  };
  $("#character-editor").innerHTML = '<h4>' + (item ? "Edit Character Profile" : "New Character Profile") +
    '</h4><div class="muted-note">Character profiles are NPC identities. Limit: 10 per Plot.</div>' +
    '<div class="creator-fields-grid">' +
    editorField("name", "Name", values.name, "input", 25) +
    editorField("description", "Description", values.description) +
    editorField("appearance", "Appearance", values.appearance) +
    editorField("personality", "Personality", values.personality) +
    editorField("speech_pattern", "Speech pattern", values.speech_pattern) +
    editorField("behavior", "Behavior", values.behavior) +
    editorField("background", "Background", values.background) +
    editorField("backstory", "Backstory", values.backstory) +
    editorField("motivations", "Motivations", values.motivations) +
    editorField("goals", "Goals", values.goals) +
    editorField("fears", "Fears", values.fears) +
    editorField("secrets", "Secrets", values.secrets) +
    editorField("skills", "Skills", values.skills) +
    editorField("weaknesses", "Weaknesses", values.weaknesses) +
    editorField("relationships", "Relationships", values.relationships) +
    editorField("instructions", "Character instructions", values.instructions) +
    editorField("notes", "Character notes", values.notes) + '</div>' +
    '<div id="mannerism-list" class="mannerism-list">' + (item?.mannerisms || []).map((example) =>
      '<div class="mannerism-item"><span><strong>' + escapeHtml(example.category) + '</strong><small>' +
      escapeHtml(example.content) + '</small></span><button class="danger-button" data-delete-mannerism="' +
      escapeHtml(example.id) + '">Remove</button></div>'
    ).join("") + '</div>' +
    '<label>Mannerism example category</label><select id="mannerism-category"><option>Greeting</option><option>Anger</option><option>Sadness</option><option>Happiness</option><option>Embarrassment</option><option>Romantic interaction</option><option>Conflict</option><option>Ordinary conversation</option><option>Actions</option><option>Dialogue formatting</option></select>' +
    '<label>Example dialogue / actions <small>4,500 characters total per character</small></label><textarea id="mannerism-content" rows="3" placeholder="@Mira:&#10;*She gives a small nod.*&#10;Good morning."></textarea>' +
    '<div class="image-manager"><label>Character images <small>Up to five images. First image can serve as the avatar.</small></label>' +
    '<input id="character-image-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif">' +
    '<button class="secondary-button" id="upload-character-image" type="button">Upload Image</button>' +
    '<div class="image-strip">' + (item?.images || []).map((image) =>
      '<div class="image-item"><img class="image-thumb" src="' + escapeHtml(image.url) + '" alt="Character artwork">' +
      '<button class="danger-button" data-remove-character-image="' + escapeHtml(image.id) + '">Remove</button></div>'
    ).join("") + '</div></div>' +
    '<div class="editor-form-actions"><button class="primary-button" id="save-character">Save Character</button>' +
    (item ? '<button class="danger-button" id="delete-character">Delete</button>' : '') + '</div>';
  $("#save-character").addEventListener("click", saveCharacter);
  $("[data-delete-mannerism]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/characters/" + item.id + "/mannerisms/" + button.dataset.deleteMannerism, { method: "DELETE" });
      await reloadCreator();
      state.selectedCharacter = state.overview.characters.find((entry) => entry.id === item.id);
      renderCreatorLists();
      renderCharacterEditor();
    } catch (error) { feedback(error.message); }
  }));
  if (item) $("#delete-character").addEventListener("click", deleteCharacter);
}

function editorField(key, label, value, type = "textarea", max = null) {
  if (type === "input") return '<label>' + label + '<input data-character-field="' + key + '" maxlength="' + max + '" value="' + escapeHtml(value) + '"></label>';
  return '<label>' + label + '<textarea data-character-field="' + key + '" rows="2">' + escapeHtml(value) + '</textarea></label>';
}

async function saveCharacter() {
  const button = $("#save-character");
  button.disabled = true;
  try {
    const data = Object.fromEntries($$("[data-character-field]").map((node) => [node.dataset.characterField, node.value]));
    const detailKeys = ["speech_pattern","behavior","background","backstory","motivations","goals","fears","secrets","skills","weaknesses","relationships","notes"];
    const details = Object.fromEntries(detailKeys.map((key) => [key, data[key] || ""]));
    const base = {
      name: data.name, description: data.description || "", appearance: data.appearance || "",
      personality: data.personality || "", instructions: data.instructions || ""
    };
    let item;
    if (state.selectedCharacter) {
      item = await request("/api/characters/" + state.selectedCharacter.id, { method: "PUT", body: JSON.stringify(base) });
    } else {
      item = await request("/api/plots/" + state.activePlot.id + "/characters", { method: "POST", body: JSON.stringify(base) });
    }
    await request("/api/characters/" + item.id + "/details", { method: "PUT", body: JSON.stringify(details) });
    const mannerism = $("#mannerism-content").value.trim();
    if (mannerism) {
      await request("/api/characters/" + item.id + "/mannerisms", {
        method: "POST",
        body: JSON.stringify({ category: $("#mannerism-category").value, content: mannerism })
      });
    }
    await reloadCreator();
    state.selectedCharacter = state.overview.characters.find((entry) => entry.id === item.id);
    renderCreatorLists();
    renderCharacterEditor();
    feedback("Character Profile saved.");
  } catch (error) { feedback(error.message); }
  finally { button.disabled = false; }
}

async function deleteCharacter() {
  if (!state.selectedCharacter || !confirm("Delete this Character Profile and its associated examples?")) return;
  try {
    await request("/api/characters/" + state.selectedCharacter.id, { method: "DELETE" });
    state.selectedCharacter = null;
    await reloadCreator();
    renderCreatorLists();
    $("#character-editor").innerHTML = '<div class="muted-note">Select a character or add a new one.</div>';
    feedback("Character deleted.");
  } catch (error) { feedback(error.message); }
}

function renderChatProfileEditor() {
  const item = state.selectedProfile;
  const values = {
    name: item?.name || "", description: item?.description || "", appearance: item?.appearance || "",
    personality: item?.personality || "", role: item?.role || "", instructions: item?.instructions || ""
  };
  $("#chat-profile-editor").innerHTML = '<h4>' + (item ? "Edit Chat Profile" : "New Chat Profile") +
    '</h4><div class="muted-note">This is the player-side identity, separate from NPC profiles. Limit: 5 per Plot.</div>' +
    editorField("profile-name", "Name", values.name, "input", 40) +
    editorField("profile-description", "Description", values.description) +
    editorField("profile-appearance", "Appearance", values.appearance) +
    editorField("profile-personality", "Personality", values.personality) +
    editorField("profile-role", "Role in the Plot", values.role) +
    editorField("profile-instructions", "Additional profile instructions", values.instructions) +
    '<div class="editor-form-actions"><button class="primary-button" id="save-profile">Save Chat Profile</button>' +
    (item ? '<button class="danger-button" id="delete-profile">Delete</button>' : '') + '</div>';
  $("#save-profile").addEventListener("click", saveChatProfile);
  if (item) $("#delete-profile").addEventListener("click", deleteChatProfile);
}

async function saveChatProfile() {
  try {
    const data = {
      name: $('[data-character-field="profile-name"]').value,
      description: $('[data-character-field="profile-description"]').value,
      appearance: $('[data-character-field="profile-appearance"]').value,
      personality: $('[data-character-field="profile-personality"]').value,
      role: $('[data-character-field="profile-role"]').value,
      instructions: $('[data-character-field="profile-instructions"]').value
    };
    let item;
    if (state.selectedProfile) {
      item = await request("/api/chat-profiles/" + state.selectedProfile.id, { method: "PUT", body: JSON.stringify(data) });
    } else {
      item = await request("/api/plots/" + state.activePlot.id + "/chat-profiles", { method: "POST", body: JSON.stringify(data) });
    }
    await reloadCreator();
    state.selectedProfile = state.overview.chat_profiles.find((entry) => entry.id === item.id);
    renderCreatorLists();
    renderChatProfileEditor();
    feedback("Chat Profile saved.");
  } catch (error) { feedback(error.message); }
}

async function deleteChatProfile() {
  if (!state.selectedProfile || !confirm("Delete this player Chat Profile?")) return;
  try {
    await request("/api/chat-profiles/" + state.selectedProfile.id, { method: "DELETE" });
    state.selectedProfile = null;
    await reloadCreator();
    renderCreatorLists();
    $("#chat-profile-editor").innerHTML = '<div class="muted-note">Select a Chat Profile or add a new one.</div>';
    feedback("Chat Profile deleted.");
  } catch (error) { feedback(error.message); }
}

async function loadSourcebookEntries() {
  state.overview.entries = await request("/api/plots/" + state.activePlot.id + "/sourcebook-entries");
}

async function renderSourcebookEditor() {
  const item = state.selectedSourcebook;
  if (!item) {
    $("#sourcebook-editor").innerHTML = '<div class="muted-note">Select a Sourcebook or create one to add world knowledge.</div>';
    return;
  }
  const entries = currentSourcebookEntries();
  const entry = state.selectedEntry;
  $("#sourcebook-editor").innerHTML =
    '<h4>Sourcebook Settings</h4><label>Sourcebook title</label><input id="sourcebook-title" value="' + escapeHtml(item.title) + '">' +
    '<label>Sourcebook description</label><textarea id="sourcebook-description" rows="2">' + escapeHtml(item.description || "") + '</textarea>' +
    '<div class="editor-form-actions"><button class="secondary-button" id="save-sourcebook">Save Sourcebook</button><button class="danger-button" id="delete-sourcebook">Delete Sourcebook</button></div>' +
    '<hr class="creator-rule"><h4>' + (entry ? "Edit Entry" : "New Sourcebook Entry") + '</h4>' +
    '<label>Entry title</label><input id="entry-title" value="' + escapeHtml(entry?.title || "") + '">' +
    '<label>Trigger keywords <small>Up to five, comma-separated</small></label><input id="entry-keywords" value="' + escapeHtml(entry ? JSON.parse(entry.keywords || "[]").join(", ") : "") + '">' +
    '<label>Category</label><select id="entry-category">' + ["World Rules","History","Locations","Nations","Kingdoms","Families","Factions","Species","Magic","Technologies","Relationships","Important Events","Secrets","Custom"].map((name) => '<option' + (entry?.category === name ? " selected" : "") + '>' + name + '</option>').join("") + '</select>' +
    '<label>Content</label><textarea id="entry-content" rows="6">' + escapeHtml(entry?.content || "") + '</textarea>' +
    '<label>Priority (0–100)</label><input type="number" id="entry-priority" min="0" max="100" value="' + (entry?.priority ?? 50) + '">' +
    '<label class="check-line"><input id="entry-enabled" type="checkbox" ' + (entry?.enabled === 0 ? "" : "checked") + '> Enabled</label>' +
    '<label class="check-line"><input id="entry-always" type="checkbox" ' + (entry?.always_active ? "checked" : "") + '> Always active</label>' +
    '<label class="check-line"><input id="entry-case" type="checkbox" ' + (entry?.case_sensitive ? "checked" : "") + '> Case sensitive</label>' +
    '<label class="check-line"><input id="entry-whole" type="checkbox" ' + (entry?.whole_word ? "checked" : "") + '> Whole-word matching</label>' +
    '<div class="editor-form-actions"><button class="primary-button" id="save-entry">Save Entry</button>' +
    (entry ? '<button class="secondary-button" id="new-entry">New Entry</button><button class="danger-button" id="delete-entry">Delete Entry</button>' : '') + '</div>';
  $("#save-sourcebook").addEventListener("click", saveSourcebook);
  $("#delete-sourcebook").addEventListener("click", deleteSourcebook);
  $("#save-entry").addEventListener("click", saveSourcebookEntry);
  if (entry) {
    $("#new-entry").addEventListener("click", () => { state.selectedEntry = null; renderCreatorLists(); renderSourcebookEditor(); });
    $("#delete-entry").addEventListener("click", deleteSourcebookEntry);
  }
}

async function saveSourcebook() {
  try {
    const saved = await request("/api/sourcebooks/" + state.selectedSourcebook.id, {
      method: "PUT",
      body: JSON.stringify({
        title: $("#sourcebook-title").value.trim(),
        description: $("#sourcebook-description").value
      })
    });
    await reloadCreator();
    state.selectedSourcebook = state.overview.sourcebooks.find((item) => item.id === saved.id);
    await loadSourcebookEntries();
    renderCreatorLists();
    renderSourcebookEditor();
    feedback("Sourcebook saved.");
  } catch (error) { feedback(error.message); }
}



async function deleteSourcebook() {
  if (!state.selectedSourcebook || !confirm("Delete this Sourcebook and its entries?")) return;
  try {
    await request("/api/sourcebooks/" + state.selectedSourcebook.id, { method: "DELETE" });
    state.selectedSourcebook = null;
    state.selectedEntry = null;
    await reloadCreator();
    state.overview.entries = [];
    renderCreatorLists();
    renderSourcebookEditor();
    feedback("Sourcebook deleted.");
  } catch (error) { feedback(error.message); }
}

async function saveSourcebookEntry() {
  try {
    const keywords = $("#entry-keywords").value.split(",").map((value) => value.trim()).filter(Boolean);
    if (keywords.length > 5) throw new Error("Please use no more than five trigger keywords.");
    const data = {
      title: $("#entry-title").value.trim(), keywords, category: $("#entry-category").value,
      content: $("#entry-content").value, priority: Number($("#entry-priority").value),
      enabled: $("#entry-enabled").checked, always_active: $("#entry-always").checked,
      case_sensitive: $("#entry-case").checked, whole_word: $("#entry-whole").checked
    };
    let saved;
    if (state.selectedEntry) {
      saved = await request("/api/sourcebook-entries/" + state.selectedEntry.id, { method: "PUT", body: JSON.stringify(data) });
    } else {
      saved = await request("/api/sourcebooks/" + state.selectedSourcebook.id + "/entries", { method: "POST", body: JSON.stringify(data) });
    }
    await reloadCreator();
    await loadSourcebookEntries();
    state.selectedEntry = state.overview.entries.find((entry) => entry.id === saved.id) || null;
    renderCreatorLists();
    await renderSourcebookEditor();
    feedback("Sourcebook entry saved.");
  } catch (error) { feedback(error.message); }
}

async function deleteSourcebookEntry() {
  if (!state.selectedEntry || !confirm("Delete this Sourcebook entry?")) return;
  try {
    await request("/api/sourcebook-entries/" + state.selectedEntry.id, { method: "DELETE" });
    state.selectedEntry = null;
    await reloadCreator();
    await loadSourcebookEntries();
    renderCreatorLists();
    renderSourcebookEditor();
    feedback("Sourcebook entry deleted.");
  } catch (error) { feedback(error.message); }
}

async function addSourcebook() {
  const title = prompt("Name this Sourcebook:");
  if (!title?.trim()) return;
  try {
    const item = await request("/api/plots/" + state.activePlot.id + "/sourcebooks", {
      method: "POST", body: JSON.stringify({ title: title.trim(), description: "" })
    });
    await reloadCreator();
    state.selectedSourcebook = state.overview.sourcebooks.find((entry) => entry.id === item.id);
    state.selectedEntry = null;
    await loadSourcebookEntries();
    renderCreatorLists();
    renderSourcebookEditor();
  } catch (error) { feedback(error.message); }
}

async 

async function uploadMedia(ownerType, ownerId, file) {
  if (!file) throw new Error("Choose an image file first.");
  const form = new FormData();
  form.append("file", file);
  const response = await fetch(
    "/api/plots/" + state.activePlot.id + "/media/" + ownerType + "/" + ownerId,
    { method: "POST", body: form }
  );
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  return response.json();
}

async function uploadCharacterImage() {
  const item = state.selectedCharacter;
  const file = $("#character-image-file").files[0];
  if (!item) return feedback("Save the Character Profile before adding images.");
  try {
    await uploadMedia("character", item.id, file);
    await reloadCreator();
    state.selectedCharacter = state.overview.characters.find((character) => character.id === item.id);
    renderCreatorLists();
    renderCharacterEditor();
    feedback("Character image uploaded.");
  } catch (error) { feedback(error.message); }
}

async function removeCharacterImage(imageId) {
  const item = state.selectedCharacter;
  if (!item) return;
  try {
    await request("/api/characters/" + item.id + "/images/" + imageId, { method: "DELETE" });
    await reloadCreator();
    state.selectedCharacter = state.overview.characters.find((character) => character.id === item.id);
    renderCreatorLists();
    renderCharacterEditor();
    feedback("Character image removed.");
  } catch (error) { feedback(error.message); }
}

async function uploadAboutCover() {
  const file = $("#about-cover-file").files[0];
  try {
    const media = await uploadMedia("plot", state.activePlot.id, file);
    $("#about-cover").value = media.url;
    feedback("Plot cover uploaded. Save About to keep the selected cover path.");
  } catch (error) { feedback(error.message); }
}

async function renderEpisodeEditor() {
  const item = state.selectedEpisode;
  const images = item ? await request("/api/episodes/" + item.id + "/images") : [];
  $("#episode-editor").innerHTML =
    '<h4>' + (item ? "Edit Episode" : "New Episode") + '</h4>' +
    '<label>Episode title</label><input id="episode-title" maxlength="80" value="' + escapeHtml(item?.title || "") + '">' +
    '<label>Short description</label><textarea id="episode-description" rows="2">' + escapeHtml(item?.description || "") + '</textarea>' +
    '<label>Opening Scene <small id="episode-counter">' + (item?.opening_scene?.length || 0) + ' / 3,300</small></label>' +
    '<textarea id="episode-opening" rows="8" maxlength="3300">' + escapeHtml(item?.opening_scene || "") + '</textarea>' +
    '<label class="check-line"><input id="episode-default" type="checkbox" ' + (item?.is_default ? "checked" : "") + '> Default Episode</label>' +
    (item ? '<div class="image-manager"><label>Episode image</label><input id="episode-image-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif"><button class="secondary-button" id="upload-episode-image" type="button">Upload Episode Image</button><div class="image-strip">' +
      images.map((image) => '<div class="image-item"><img class="image-thumb" src="' + escapeHtml(image.url) + '" alt="Episode illustration"><button class="danger-button" data-remove-episode-image="' + escapeHtml(image.id) + '">Remove</button></div>').join("") +
      '</div></div>' : '') +
    '<div class="editor-form-actions"><button class="primary-button" id="save-episode">Save Episode</button>' +
    (item ? '<button class="danger-button" id="delete-episode">Delete</button>' : '') + '</div>';
  $("#episode-opening").addEventListener("input", () => $("#episode-counter").textContent = $("#episode-opening").value.length + " / 3,300");
  $("#save-episode").addEventListener("click", saveEpisode);
  if (item) {
    $("#delete-episode").addEventListener("click", deleteEpisode);
    $("#upload-episode-image").addEventListener("click", uploadEpisodeImage);
    $("[data-remove-episode-image]").forEach((button) => button.addEventListener("click", () => removeEpisodeImage(button.dataset.removeEpisodeImage)));
  }
}



async function uploadEpisodeImage() {
  if (!state.selectedEpisode) return feedback("Save the Episode before adding an image.");
  try {
    const file = $("#episode-image-file").files[0];
    await uploadMedia("episode", state.selectedEpisode.id, file);
    await renderEpisodeEditor();
    feedback("Episode illustration uploaded.");
  } catch (error) { feedback(error.message); }
}

async function removeEpisodeImage(mediaId) {
  if (!state.selectedEpisode) return;
  try {
    await request("/api/episodes/" + state.selectedEpisode.id + "/images/" + mediaId, { method: "DELETE" });
    await renderEpisodeEditor();
    feedback("Episode illustration removed.");
  } catch (error) { feedback(error.message); }
}

async function saveEpisode() {
  try {
    const data = {
      title: $("#episode-title").value.trim(),
      description: $("#episode-description").value,
      opening_scene: $("#episode-opening").value,
      is_default: $("#episode-default").checked
    };
    const saved = state.selectedEpisode
      ? await request("/api/episodes/" + state.selectedEpisode.id, { method: "PUT", body: JSON.stringify(data) })
      : await request("/api/plots/" + state.activePlot.id + "/episodes", { method: "POST", body: JSON.stringify(data) });
    await reloadCreator();
    state.selectedEpisode = state.overview.episodes.find((entry) => entry.id === saved.id);
    renderCreatorLists();
    renderEpisodeEditor();
    feedback("Episode saved.");
  } catch (error) { feedback(error.message); }
}

async function deleteEpisode() {
  if (!state.selectedEpisode || !confirm("Delete this Episode? Existing chats will keep their messages.")) return;
  try {
    await request("/api/episodes/" + state.selectedEpisode.id, { method: "DELETE" });
    state.selectedEpisode = null;
    await reloadCreator();
    renderCreatorLists();
    renderEpisodeEditor();
    feedback("Episode deleted.");
  } catch (error) { feedback(error.message); }
}

async function savePlotPrompt() {
  try {
    const data = {
      title: $("#edit-plot-title").value.trim(),
      description: $("#edit-plot-description").value,
      prompt: $("#edit-plot-prompt").value
    };
    const plot = await request("/api/plots/" + state.activePlot.id, { method: "PUT", body: JSON.stringify(data) });
    state.activePlot = plot;
    await saveSection("prompt", { narrator: $("#narrator-mode").value, private_narrator: $("#private-narrator").checked });
    $("#creator-title").textContent = plot.title;
    await loadPlots();
    feedback("Prompt and default narration settings saved.");
  } catch (error) { feedback(error.message); }
}

async function saveSection(name, data) {
  const result = await request("/api/plots/" + state.activePlot.id + "/sections/" + name, {
    method: "PUT", body: JSON.stringify(data)
  });
  state.sections[name] = result.data;
  return result.data;
}

function readStyle() {
  const get = (id) => $("#" + id).value;
  return {
    preset: get("style-preset"), point_of_view: get("style-pov"), tense: get("style-tense"),
    response_length: get("style-length"), balance: get("style-balance"), speed: get("style-speed"),
    difficulty: get("style-difficulty"), description_density: Number(get("style-density")),
    emotional_intensity: Number(get("style-emotion")), npc_initiative: Number(get("style-initiative")),
    plot_twist_frequency: Number(get("style-twists")), relationship_progression: Number(get("style-relationships")),
    event_frequency: Number(get("style-events")), internal_monologue: Number(get("style-monologue")),
    atmosphere: $$("#atmosphere-options input:checked").map((input) => input.value)
  };
}

function updateStylePreview() {
  const style = readStyle();
  const text = style.response_length + " response, " + style.speed + " pacing, " +
    style.balance + " presentation, " + style.point_of_view + " point of view. " +
    (style.atmosphere.length ? "Atmosphere: " + style.atmosphere.join(" and ") + ". " : "") +
    "Emotional intensity " + style.emotional_intensity + "/5; NPC initiative " + style.npc_initiative + "/5.";
  $("#style-preview").textContent = text;
}

async function saveStyle() {
  try {
    const style = readStyle();
    if (style.atmosphere.length > 2) throw new Error("Choose no more than two atmosphere tags.");
    await saveSection("style", style);
    feedback("Story Style saved. Prompt injection will use this configuration.");
  } catch (error) { feedback(error.message); }
}

async function savePlugins() {
  try {
    const plugins = Object.fromEntries($$("[data-plugin]").map((input) => [input.dataset.plugin, input.checked]));
    await saveSection("plugins", plugins);
    feedback("Plugin configuration saved for this Plot.");
  } catch (error) { feedback(error.message); }
}

async function saveAbout() {
  try {
    const data = {
      title: $("#about-title").value, description: $("#about-description").value,
      genre: $("#about-genre").value,
      tags: $("#about-tags").value.split(",").map((value) => value.trim()).filter(Boolean),
      cover_image: $("#about-cover").value, credits: $("#about-credits").value,
      visibility: $("#about-visibility").value
    };
    await saveSection("about", data);
    feedback("Plot About settings saved.");
  } catch (error) { feedback(error.message); }
}

async function saveSetup() {
  try {
    const data = {
      model: $("#setup-model").value.trim(),
      default_chat_profile_id: $("#setup-profile").value || null,
      default_episode_id: $("#setup-episode").value || null,
      default_characters: $("#setup-characters").value.split(",").map((value) => value.trim()).filter(Boolean),
      start_date: $("#setup-date").value, start_time: $("#setup-time").value,
      context_length: Number($("#setup-context").value),
      startup_behavior: $("#setup-startup").value
    };
    await saveSection("setup", data);
    feedback("Plot startup settings saved.");
  } catch (error) { feedback(error.message); }
}

async function reloadCreator() {
  const overview = await request("/api/plots/" + state.activePlot.id + "/creator-overview");
  state.overview = overview;
  state.sections = overview.sections || {};
}

async function startStory() {
  if (!state.activePlot) return;
  try {
    const setup = state.sections.setup || {};
    const defaultEpisode = state.overview.episodes?.find((item) => item.is_default)?.id || null;
    const episodeId = setup.startup_behavior === "blank" ? null : (setup.default_episode_id || defaultEpisode);
    const profileId = setup.default_chat_profile_id || state.overview.chat_profiles?.[0]?.id || null;
    const chat = await request("/api/chats?plot_id=" + encodeURIComponent(state.activePlot.id), {
      method: "POST",
      body: JSON.stringify({
        episode_id: episodeId, chat_profile_id: profileId,
        title: state.activePlot.title, model: setup.model || state.modelConfig?.primary_model || ""
      })
    });
    state.activeChat = chat;
    $("#active-chat-title").textContent = state.activePlot.title;
    await loadMessages(chat.id);
    await refreshRuntime();
    if (setup.model && state.models.some((model) => model.name === setup.model)) $("#chat-model").value = setup.model;
    showPage("chat");
    if (episodeId) {
      const episode = state.overview.episodes.find((item) => item.id === episodeId);
      if (episode?.opening_scene) {
        $("#sourcebook-status").textContent = "Episode opening is available. The AI will use it as scene context on your first message.";
      }
    }
  } catch (error) { feedback(error.message); }
}

async function loadChats() {
  try {
    state.chats = await request("/api/chats?include_archived=" + String(state.includeArchivedChats));
    const list = $("#chat-list");
    $("#chat-list-mode").textContent = state.includeArchivedChats ? "Active and archived conversations" : "Active conversations";
    $("#toggle-archived-chats").textContent = state.includeArchivedChats ? "Show active only" : "Show archived";
    if (!state.chats.length) {
      list.innerHTML = '<div class="empty-state">' +
        (state.includeArchivedChats ? "No conversations are archived." : "No active conversations. Create a Plot to begin.") +
        '</div>';
      return;
    }
    list.innerHTML = state.chats.map((chat) =>
      '<div class="chat-row"><div><strong>' + escapeHtml(chat.title) + '</strong><small>' +
      escapeHtml(chat.plot_title) + (chat.archived ? ' · Archived' : ' · Active') +
      '</small></div><div class="chat-row-actions">' +
      '<button class="text-button" data-chat-id="' + escapeHtml(chat.id) + '">Open →</button>' +
      (chat.archived
        ? '<button class="text-button" data-restore-chat="' + escapeHtml(chat.id) + '">Restore</button>'
        : '<button class="text-button" data-archive-chat="' + escapeHtml(chat.id) + '">Archive</button>') +
      '</div></div>'
    ).join("");
    list.querySelectorAll("[data-chat-id]").forEach((button) => button.addEventListener("click", async () => {
      state.activeChat = state.chats.find((chat) => chat.id === button.dataset.chatId);
      $("#active-chat-title").textContent = state.activeChat.title;
      await loadMessages(state.activeChat.id);
      showPage("chat");
    }));
    $$("[data-archive-chat]").forEach((button) => button.addEventListener("click", async () => {
      try {
        await request("/api/chats/" + button.dataset.archiveChat, {
          method: "PATCH", body: JSON.stringify({ archived: true })
        });
        await loadChats();
      } catch (error) { feedback(error.message); }
    }));
    $$("[data-restore-chat]").forEach((button) => button.addEventListener("click", async () => {
      try {
        await request("/api/chats/" + button.dataset.restoreChat, {
          method: "PATCH", body: JSON.stringify({ archived: false })
        });
        await loadChats();
      } catch (error) { feedback(error.message); }
    }));
  } catch (error) {
    $("#chat-list").innerHTML = '<div class="empty-state">' + escapeHtml(error.message) + '</div>';
  }
}

function splitNarrativeBlocks(content) {
  const blocks = [];
  let speaker = "Narrator";
  let lines = [];
  let hasSpeakerHeader = false;
  const push = () => {
    const value = lines.join("\n").trim();
    if (value) blocks.push({ speaker, content: value });
    lines = [];
  };

  for (const line of String(content || "").split("\n")) {
    const header = line.match(/^\s*@([^:]*):\s*(.*)$/);
    if (header) {
      push();
      hasSpeakerHeader = true;
      speaker = header[1].trim() || "Narrator";
      if (header[2]) lines.push(header[2]);
    } else {
      lines.push(line);
    }
  }
  push();
  if (!blocks.length && String(content || "").trim()) {
    return [{ speaker: "Narrator", content: String(content).trim() }];
  }
  if (!hasSpeakerHeader && blocks.length === 1) blocks[0].speaker = "Narrator";
  return blocks;
}

function narrativeTextHtml(value) {
  return escapeHtml(value).replace(/\*([^*\n]+)\*/g, "<em>$1</em>");
}

function renderSpeakerProfile(speaker) {
  const profile = state.chatCharacters.find((item) =>
    String(item.name || "").trim().toLocaleLowerCase() === speaker.trim().toLocaleLowerCase()
  );
  if (!profile) {
    const initial = speaker.trim().slice(0, 1).toUpperCase() || "N";
    return {
      profile: null,
      avatar: '<span class="speaker-avatar speaker-avatar-fallback">' + escapeHtml(initial) + '</span>',
      profileHtml: ""
    };
  }

  const image = profile.images?.[0]?.url;
  const avatar = image
    ? '<img class="speaker-avatar" src="' + escapeHtml(image) + '" alt="' + escapeHtml(profile.name) + '">'
    : '<span class="speaker-avatar speaker-avatar-fallback">' + escapeHtml(profile.name.slice(0, 1).toUpperCase()) + '</span>';
  const details = profile.details || {};
  const facts = [
    ["Description", profile.description],
    ["Appearance", profile.appearance],
    ["Personality", profile.personality],
    ["Background", details.background || details.backstory],
    ["Speech pattern", details.speech_pattern]
  ].filter((entry) => String(entry[1] || "").trim());
  const profileHtml = facts.length
    ? '<details class="speaker-profile-details"><summary>Character profile</summary><div class="speaker-profile-facts">' +
      facts.map(([label, value]) => '<div><strong>' + label + '</strong><p>' + escapeHtml(value) + '</p></div>').join("") +
      '</div></details>'
    : "";
  return { profile, avatar, profileHtml };
}

function renderAssistantNarrative(content) {
  return '<div class="narrative-sequence">' + splitNarrativeBlocks(content).map((block) => {
    const name = block.speaker || "Narrator";
    const speaker = renderSpeakerProfile(name);
    const narrator = name === "Narrator";
    return '<section class="narrative-speaker-block' + (narrator ? ' narrator-block' : '') + '">' +
      '<header class="speaker-card">' + speaker.avatar +
      '<div class="speaker-card-heading"><strong>' + escapeHtml(name) + '</strong>' +
      '<span>' + (narrator ? "Scene narration" : "Character") + '</span></div>' +
      speaker.profileHtml + '</header>' +
      '<div class="speaker-narrative">' + narrativeTextHtml(block.content) + '</div>' +
      '</section>';
  }).join("") + '</div>';
}

async function loadChatCharacters(chat) {
  if (!chat?.plot_id) {
    state.chatCharacters = [];
    state.chatRosterPlotId = null;
    return;
  }
  if (state.chatRosterPlotId === chat.plot_id) return;
  try {
    const overview = await request("/api/plots/" + chat.plot_id + "/creator-overview");
    state.chatCharacters = overview.characters || [];
    state.chatRosterPlotId = chat.plot_id;
  } catch {
    state.chatCharacters = [];
    state.chatRosterPlotId = chat.plot_id;
  }
}

async function loadMessages(chatId) {
  await loadChatCharacters(state.activeChat);
  const messages = await request("/api/chats/" + chatId + "/messages");
  const latestUserId = [...messages].reverse().find((message) => message.role === "user")?.id;
  const latestAssistantId = [...messages].reverse().find((message) => message.role === "assistant")?.id;
  $("#message-list").innerHTML = messages.map((message) => {
    const actions = [
      '<button data-message-copy="' + escapeHtml(message.id) + '">Copy</button>',
      '<button data-message-bookmark="' + escapeHtml(message.id) + '">' + (message.bookmarked ? "Unbookmark" : "Bookmark") + '</button>',
      '<button data-message-edit="' + escapeHtml(message.id) + '">Edit</button>',
      '<button data-message-branch="' + escapeHtml(message.id) + '">Branch</button>',
      '<button class="danger-button" data-message-delete="' + escapeHtml(message.id) + '">Delete</button>'
    ];
    if (message.role === "assistant" && message.id === latestAssistantId) actions.push('<button data-message-regenerate>Regenerate</button>');
    if (message.role === "user" && message.id === latestUserId) actions.push('<button data-message-regenerate>Regenerate response</button>');
    return '<article class="message ' + escapeHtml(message.role) + '" data-message-id="' + escapeHtml(message.id) + '">' +
      '<div class="message-body">' + (message.role === "assistant" ? renderAssistantNarrative(message.content) : escapeHtml(message.content)) + '</div>' +
      '<div class="message-actions">' + actions.join("") + '</div></article>';
  }).join("");
  $("#message-list").scrollTop = $("#message-list").scrollHeight;
  bindMessageActions(messages);
  state.lastAssistantMessage = [...messages].reverse().find((item) => item.role === "assistant")?.content || "";
  if (!$("#visual-novel-panel").hidden) renderVisualNovelDialogue(state.lastAssistantMessage);
}

function bindMessageActions(messages) {
  $$("[data-message-copy]").forEach((button) => button.addEventListener("click", async () => {
    const item = messages.find((message) => message.id === button.dataset.messageCopy);
    if (!item) return;
    try {
      await navigator.clipboard.writeText(item.content);
      $("#sourcebook-status").textContent = "Message copied.";
    } catch { $("#sourcebook-status").textContent = "Clipboard access was denied by the browser."; }
  }));
  $$("[data-message-bookmark]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/chats/" + state.activeChat.id + "/messages/" + button.dataset.messageBookmark + "/bookmark", { method: "POST" });
      await loadMessages(state.activeChat.id);
    } catch (error) { $("#sourcebook-status").textContent = error.message; }
  }));
  $$("[data-message-edit]").forEach((button) => button.addEventListener("click", async () => {
    const item = messages.find((message) => message.id === button.dataset.messageEdit);
    if (!item) return;
    const updated = prompt("Edit message:", item.content);
    if (updated === null || !updated.trim()) return;
    try {
      await request("/api/messages/" + item.id, {
        method: "PUT",
        body: JSON.stringify({ content: updated.trim(), truncate_after: item.role === "user" })
      });
      if (item.role === "user") await regenerateCurrentChat();
      else await loadMessages(state.activeChat.id);
    } catch (error) { $("#sourcebook-status").textContent = error.message; }
  }));
  $$("[data-message-delete]").forEach((button) => button.addEventListener("click", async () => {
    if (!confirm("Delete this message?")) return;
    try {
      await request("/api/messages/" + button.dataset.messageDelete, { method: "DELETE" });
      await loadMessages(state.activeChat.id);
    } catch (error) { $("#sourcebook-status").textContent = error.message; }
  }));
  $$("[data-message-branch]").forEach((button) => button.addEventListener("click", async () => {
    try {
      const result = await request("/api/chats/" + state.activeChat.id + "/branch", {
        method: "POST", body: JSON.stringify({ message_id: button.dataset.messageBranch })
      });
      state.activeChat = result;
      $("#active-chat-title").textContent = result.title;
      await loadMessages(result.id);
      $("#sourcebook-status").textContent = "A new independent story branch has been created.";
    } catch (error) { $("#sourcebook-status").textContent = error.message; }
  }));
  $$("[data-message-regenerate]").forEach((button) => button.addEventListener("click", regenerateCurrentChat));
}

async function streamResponse(response, placeholder) {
  if (!response.ok) {
    let detail = response.statusText;
    try { detail = (await response.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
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
      if (packet.reset) {
        answer = "";
        placeholder.textContent = "";
      }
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
  return answer;
}

async function regenerateCurrentChat() {
  if (!state.activeChat) return;
  const model = $("#chat-model").value || state.activeChat.model;
  if (!model) {
    $("#sourcebook-status").textContent = "Select an installed local AI model before regenerating.";
    return;
  }
  const last = $("#message-list").lastElementChild;
  if (last?.classList.contains("assistant")) last.remove();
  const placeholder = document.createElement("article");
  placeholder.className = "message assistant";
  placeholder.textContent = "Regenerating…";
  $("#message-list").append(placeholder);
  try {
    const response = await fetch("/api/chats/" + state.activeChat.id + "/regenerate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model })
    });
    const answer = await streamResponse(response, placeholder);
    if (!answer) placeholder.remove();
    await loadMessages(state.activeChat.id);
    if (!$("#memory-panel").hidden) await loadMemoryPanel();
  } catch (error) { placeholder.textContent = "Regeneration error: " + error.message; }
}

async function manageActiveChat(action) {
  if (!state.activeChat) return;
  const chatId = state.activeChat.id;
  try {
    if (action === "rename") {
      const title = prompt("Conversation name:", state.activeChat.title);
      if (!title?.trim()) return;
      const result = await request("/api/chats/" + chatId, { method: "PATCH", body: JSON.stringify({ title: title.trim() }) });
      state.activeChat = result;
      $("#active-chat-title").textContent = result.title;
    } else if (action === "archive") {
      if (!confirm("Archive this conversation?")) return;
      await request("/api/chats/" + chatId, { method: "PATCH", body: JSON.stringify({ archived: true }) });
      state.activeChat = null;
      showPage("chats");
    } else if (action === "delete") {
      if (!confirm("Permanently delete this conversation and its private chat memories?")) return;
      await request("/api/chats/" + chatId, { method: "DELETE" });
      state.activeChat = null;
      showPage("chats");
    } else if (action === "export") {
      const format = (prompt("Export format: txt, markdown, or json", "markdown") || "").trim().toLowerCase();
      if (!["txt", "markdown", "json"].includes(format)) return;
      window.location.href = "/api/chats/" + chatId + "/export?format=" + encodeURIComponent(format);
    }
  } catch (error) { $("#sourcebook-status").textContent = error.message; }
}

async function refreshAdminAccess() {
  try {
    const status = await request("/api/admin/status");
    state.adminConfigured = Boolean(status.configured);
    const authenticated = Boolean(status.authenticated && state.adminToken);
    $("#admin-panel").hidden = !authenticated;
    $("#admin-logout").hidden = !authenticated;
    $("#admin-auth-action").hidden = authenticated;
    $("#admin-password").hidden = authenticated;
    $("#admin-auth-help").textContent = authenticated
      ? "Administrator session active. Restricted model and engine settings are unlocked."
      : state.adminConfigured
        ? "Enter the administrator password to unlock model imports, engine connections and default settings."
        : "First run: create your private administrator password. Use at least 12 characters.";
    $("#admin-auth-action").textContent = state.adminConfigured ? "Unlock admin panel" : "Create admin password";
    if (!authenticated && state.adminToken) {
      state.adminToken = null;
      sessionStorage.removeItem("lore-admin-token");
    }
  } catch (error) {
    $("#admin-auth-feedback").textContent = error.message;
  }
}

async function unlockAdminPanel() {
  const password = $("#admin-password").value;
  if (!password) {
    $("#admin-auth-feedback").textContent = "Enter the administrator password.";
    return;
  }
  const button = $("#admin-auth-action");
  button.disabled = true;
  try {
    const status = await request("/api/admin/status");
    state.adminConfigured = Boolean(status.configured);
    if (!state.adminConfigured) {
      await request("/api/admin/setup", {
        method: "POST",
        body: JSON.stringify({ password })
      });
      state.adminConfigured = true;
    }
    const session = await request("/api/admin/login", {
      method: "POST",
      body: JSON.stringify({ password })
    });
    state.adminToken = session.token;
    sessionStorage.setItem("lore-admin-token", session.token);
    $("#admin-password").value = "";
    $("#admin-auth-feedback").textContent = "Administrator panel unlocked for this browser session.";
    await refreshAdminAccess();
    await loadModels();
    await refreshRuntime();
  } catch (error) {
    $("#admin-auth-feedback").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function lockAdminPanel() {
  try {
    if (state.adminToken) {
      await request("/api/admin/logout", { method: "POST" });
    }
  } catch {}
  state.adminToken = null;
  sessionStorage.removeItem("lore-admin-token");
  $("#admin-panel").hidden = true;
  $("#admin-logout").hidden = true;
  $("#admin-auth-action").hidden = false;
  $("#admin-password").hidden = false;
  $("#admin-auth-help").textContent = "Enter the administrator password to unlock model imports, engine connections and default settings.";
  $("#admin-auth-action").textContent = "Unlock admin panel";
  $("#admin-auth-feedback").textContent = "Administrator panel locked.";
}

async function loadModels() {
  try {
    const previous = $("#chat-model").value;
    const response = await request("/api/local-ai/status");
    state.models = response.models || [];
    state.providers = response.providers || [];
    const makeOptions = (placeholder) =>
      '<option value="">' + placeholder + '</option>' + state.models.map((model) =>
        '<option value="' + escapeHtml(model.name) + '">' + escapeHtml(model.label || model.name) + '</option>'
      ).join("");
    $("#chat-model").innerHTML = makeOptions("Select local model");
    $("#primary-model-setting").innerHTML = makeOptions("Choose primary model");
    $("#utility-model").innerHTML = makeOptions("Use primary model");
    if (state.models.some((model) => model.name === previous)) $("#chat-model").value = previous;

    const config = await request("/api/models/config");
    state.modelConfig = config;
    const findReference = (value) => {
      const match = state.models.find((model) => model.name === value || model.model_id === value);
      return match?.name || "";
    };
    $("#primary-model-setting").value = findReference(config.primary_model);
    $("#utility-model").value = findReference(config.utility_model);
    $("#default-context-setting").value = String(config.default_context_length || 4096);
    if (!$("#chat-model").value) {
      $("#chat-model").value = findReference(config.primary_model);
    }

    const online = state.providers.filter((provider) => provider.connected);
    $("#runtime-dot").classList.toggle("online", online.length > 0);
    $("#runtime-label").textContent = online.length ? "Local AI connected" : "No local AI engine connected";
    $("#runtime-detail").textContent = online.length + " of " + state.providers.length + " engine(s) online · " + state.models.length + " model(s)";
    $("#ollama-details").textContent = state.providers.length
      ? state.providers.map((provider) =>
          provider.name + " · " + (provider.connected
            ? provider.model_count + " model(s)"
            : "Offline — " + (provider.error || "not responding"))
        ).join("\n")
      : "No local AI engine is configured.";
    renderLocalProviderList();
  } catch (error) {
    $("#runtime-label").textContent = "Backend unavailable";
    $("#runtime-detail").textContent = error.message;
    $("#ollama-details").textContent = error.message;
  }
}

function renderLocalProviderList(selectedId = $("#local-provider-list").value) {
  const select = $("#local-provider-list");
  if (!select) return;
  select.innerHTML = '<option value="">Select an engine</option>' + state.providers.map((provider) =>
    '<option value="' + escapeHtml(provider.id) + '">' +
    escapeHtml(provider.name) + " · " + (provider.connected ? "Online" : "Offline") +
    '</option>'
  ).join("");
  if (state.providers.some((provider) => provider.id === selectedId)) {
    select.value = selectedId;
    loadProviderIntoForm(selectedId);
  }
}

function loadProviderIntoForm(providerId) {
  const provider = state.providers.find((item) => item.id === providerId);
  if (!provider) return;
  $("#provider-name").value = provider.name || "";
  $("#provider-type").value = provider.provider_type || "openai_compatible";
  $("#provider-base-url").value = provider.base_url || "";
  $("#provider-api-key").value = "";
  $("#provider-api-key").placeholder = provider.has_api_key
    ? "Saved locally — leave blank to keep"
    : "Optional local token";
  $("#provider-feedback").textContent = provider.is_default
    ? "Built-in provider. You can edit or disable it, but it cannot be removed."
    : "Edit this local engine connection.";
}

function resetLocalProviderForm() {
  $("#local-provider-list").value = "";
  $("#provider-name").value = "";
  $("#provider-type").value = "openai_compatible";
  $("#provider-base-url").value = "http://127.0.0.1:1234/v1";
  $("#provider-api-key").value = "";
  $("#provider-api-key").placeholder = "Optional local token";
  $("#provider-preset").value = "custom";
  $("#provider-feedback").textContent = "Enter the address of a local model server.";
}

function applyProviderPreset() {
  const presets = {
    ollama: { name: "Ollama", type: "ollama", url: "http://127.0.0.1:11434" },
    lmstudio: { name: "LM Studio", type: "openai_compatible", url: "http://127.0.0.1:1234/v1" },
    jan: { name: "Jan", type: "openai_compatible", url: "http://127.0.0.1:1337/v1" },
    llamacpp: { name: "llama.cpp server", type: "openai_compatible", url: "http://127.0.0.1:8080/v1" },
    custom: { name: "Local AI Server", type: "openai_compatible", url: "http://127.0.0.1:1234/v1" }
  };
  const preset = presets[$("#provider-preset").value];
  if (!preset) return;
  $("#provider-name").value = preset.name;
  $("#provider-type").value = preset.type;
  $("#provider-base-url").value = preset.url;
}

async function saveLocalProvider() {
  const id = $("#local-provider-list").value;
  const payload = {
    name: $("#provider-name").value.trim(),
    provider_type: $("#provider-type").value,
    base_url: $("#provider-base-url").value.trim(),
    api_key: $("#provider-api-key").value,
    enabled: true
  };
  try {
    const saved = await request(id ? "/api/local-ai/providers/" + id : "/api/local-ai/providers", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(payload)
    });
    $("#provider-feedback").textContent = "Saved. Checking the local server…";
    await loadModels();
    $("#local-provider-list").value = saved.id;
    loadProviderIntoForm(saved.id);
    await testLocalProvider();
  } catch (error) {
    $("#provider-feedback").textContent = error.message;
  }
}

async function testLocalProvider() {
  const id = $("#local-provider-list").value;
  if (!id) {
    $("#provider-feedback").textContent = "Save the engine before testing it.";
    return;
  }
  const button = $("#test-local-provider");
  button.disabled = true;
  try {
    const result = await request("/api/local-ai/providers/" + id + "/test", { method: "POST" });
    if (!result.success) throw new Error(result.error || "The local server did not respond.");
    $("#provider-feedback").textContent = "Connected successfully · " + result.model_count + " model(s) available.";
    await loadModels();
  } catch (error) {
    $("#provider-feedback").textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function deleteLocalProvider() {
  const id = $("#local-provider-list").value;
  if (!id) return;
  const provider = state.providers.find((item) => item.id === id);
  if (!provider || provider.is_default) {
    $("#provider-feedback").textContent = "The built-in Ollama entry cannot be removed. You can edit its address.";
    return;
  }
  if (!confirm("Remove this local AI connection? Model files in the other application will not be deleted.")) return;
  try {
    await request("/api/local-ai/providers/" + id, { method: "DELETE" });
    resetLocalProviderForm();
    await loadModels();
    $("#provider-feedback").textContent = "Local AI connection removed.";
  } catch (error) {
    $("#provider-feedback").textContent = error.message;
  }
}

async function saveModelConfig() {
  try {
    const config = await request("/api/models/config", {
      method: "PUT",
      body: JSON.stringify({
        primary_model: $("#primary-model-setting").value,
        utility_model: $("#utility-model").value,
        default_context_length: Number($("#default-context-setting").value)
      })
    });
    state.modelConfig = config;
    if (config.primary_model && state.models.some((model) => model.name === config.primary_model)) {
      $("#chat-model").value = config.primary_model;
    }
    $("#model-config-feedback").textContent = "Model slots saved.";
  } catch (error) {
    $("#model-config-feedback").textContent = error.message;
  }
}

function selectedUtilityModel() {
  return $("#utility-model").value || $("#chat-model").value ||
    state.modelConfig?.utility_model || state.modelConfig?.primary_model || "";
}

async function refreshRuntime() { await loadModels(); }

async function importLocalModel() {
  const button = $("#import-model");
  const status = $("#import-feedback");
  const ggufPath = $("#gguf-path").value.trim();
  const file = $("#gguf-file").files[0];
  const modelTag = $("#gguf-tag").value.trim();
  if ((!ggufPath && !file) || !modelTag) {
    status.textContent = "Choose a model file or enter its local path, and provide a model tag.";
    return;
  }
  if (!state.adminToken) {
    status.textContent = "Unlock the Administrator panel before importing a model.";
    return;
  }
  button.disabled = true;
  status.textContent = file
    ? "Uploading the selected model to the local backend, then importing it into Ollama…"
    : "Importing through Ollama. Large model files may take a little while…";
  try {
    let result;
    if (file) {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("model_tag", modelTag);
      const response = await fetch("/api/admin/models/import-upload", {
        method: "POST",
        headers: { Authorization: "Bearer " + state.adminToken },
        body: formData
      });
      if (!response.ok) {
        let detail = response.statusText;
        try { detail = (await response.json()).detail || detail; } catch {}
        throw new Error(detail);
      }
      result = await response.json();
      $("#gguf-file").value = "";
    } else {
      result = await request("/api/ollama/import", {
        method: "POST",
        body: JSON.stringify({ gguf_path: ggufPath, model_tag: modelTag })
      });
    }
    status.textContent = "Model imported: " + result.model;
    await loadModels();
    await refreshRuntime();
  } catch (error) {
    status.textContent = "Import failed: " + error.message;
  } finally {
    button.disabled = false;
  }
}

async function sendMessage(event) {
  event.preventDefault();
  if (!state.activeChat) return;
  const input = $("#message-input");
  const text = input.value.trim();
  if (!text) return;
  const model = $("#chat-model").value;
  if (!model) {
    $("#sourcebook-status").textContent = "Select an installed local AI model in the chat header first.";
    return;
  }
  input.value = "";
  const userPlaceholder = document.createElement("article");
  userPlaceholder.className = "message user";
  userPlaceholder.textContent = text;
  $("#message-list").append(userPlaceholder);
  const placeholder = document.createElement("article");
  placeholder.className = "message assistant";
  placeholder.textContent = "…";
  $("#message-list").append(placeholder);
  $("#sourcebook-status").textContent = "Generating locally…";
  try {
    const response = await fetch("/api/chats/" + state.activeChat.id + "/messages/stream", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: text, model })
    });
    const answer = await streamResponse(response, placeholder);
    if (!answer) placeholder.remove();
    await loadMessages(state.activeChat.id);
    if (!$("#memory-panel").hidden) await loadMemoryPanel();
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



async function loadMemoryPanel() {
  if (!state.activeChat) return;
  const chatId = state.activeChat.id;
  try {
    const [memories, candidates, summary, timeline] = await Promise.all([
      request("/api/chats/" + chatId + "/memories"),
      request("/api/chats/" + chatId + "/memory-candidates"),
      request("/api/chats/" + chatId + "/summary"),
      request("/api/chats/" + chatId + "/timeline")
    ]);
    $("#memory-list").innerHTML = memories.length ? memories.map((item) =>
      '<article class="memory-item"><div><strong>' + escapeHtml(item.memory_type) +
      (item.pinned ? ' · PINNED' : '') + (item.verified ? ' · VERIFIED' : '') +
      '</strong><p>' + escapeHtml(item.content) + '</p><small>Priority ' + item.priority +
      ' · Confidence ' + Math.round(item.confidence * 100) + '%</small></div>' +
      '<div class="memory-item-actions"><button data-pin-memory="' + item.id + '">' + (item.pinned ? "Unpin" : "Pin") +
      '</button><button data-edit-memory="' + item.id + '">Edit</button><button class="danger-button" data-delete-memory="' + item.id + '">Delete</button></div></article>'
    ).join("") : '<div class="memory-empty">No saved memories for this Chat yet.</div>';
    $("#memory-candidates").innerHTML = candidates.length ? candidates.map((item) =>
      '<article class="memory-item"><div><strong>' + escapeHtml(item.memory_type) +
      ' · ' + Math.round(item.confidence * 100) + '% confidence</strong><p>' +
      escapeHtml(item.content) + '</p><small>AI suggestion · Not saved yet</small></div>' +
      '<div class="memory-item-actions"><button data-approve-memory="' + item.id + '">Approve</button>' +
      '<button class="danger-button" data-discard-memory="' + item.id + '">Discard</button></div></article>'
    ).join("") : '<div class="memory-empty">No pending suggestions. You stay in control of what becomes a memory.</div>';
    $("#chat-summary").value = summary.content || "";
    $("#timeline-list").innerHTML = timeline.length ? timeline.map((item) =>
      '<article class="memory-item"><div><strong>' + escapeHtml(item.title) + '</strong><p>' +
      escapeHtml(item.description || "") + '</p><small>' + escapeHtml(item.event_type) + '</small></div></article>'
    ).join("") : '<div class="memory-empty">No timeline events have been recorded.</div>';
    bindMemoryItemEvents(memories);
  } catch (error) {
    $("#memory-list").innerHTML = '<div class="memory-empty">' + escapeHtml(error.message) + '</div>';
  }
}

function bindMemoryItemEvents(memories) {
  $("[data-pin-memory]").forEach((button) => button.addEventListener("click", async () => {
    const item = memories.find((memory) => memory.id === button.dataset.pinMemory);
    if (!item) return;
    try {
      await request("/api/memories/" + item.id, {
        method: "PUT",
        body: JSON.stringify({ content: item.content, pinned: !item.pinned })
      });
      await loadMemoryPanel();
    } catch (error) { feedback(error.message); }
  }));
  $("[data-edit-memory]").forEach((button) => button.addEventListener("click", async () => {
    const item = memories.find((memory) => memory.id === button.dataset.editMemory);
    if (!item) return;
    const updated = prompt("Edit this memory:", item.content);
    if (updated === null || !updated.trim()) return;
    try {
      await request("/api/memories/" + item.id, {
        method: "PUT",
        body: JSON.stringify({ content: updated.trim(), verified: true })
      });
      await loadMemoryPanel();
    } catch (error) { feedback(error.message); }
  }));
  $("[data-delete-memory]").forEach((button) => button.addEventListener("click", async () => {
    if (!confirm("Delete this saved memory?")) return;
    try {
      await request("/api/memories/" + button.dataset.deleteMemory, { method: "DELETE" });
      await loadMemoryPanel();
    } catch (error) { feedback(error.message); }
  }));
  $("[data-approve-memory]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/memory-candidates/" + button.dataset.approveMemory + "/approve", { method: "POST" });
      await loadMemoryPanel();
    } catch (error) { feedback(error.message); }
  }));
  $("[data-discard-memory]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/memory-candidates/" + button.dataset.discardMemory, { method: "DELETE" });
      await loadMemoryPanel();
    } catch (error) { feedback(error.message); }
  }));
}

async function addManualMemory() {
  if (!state.activeChat) return;
  const value = prompt("Write a durable story fact to remember:");
  if (!value?.trim()) return;
  try {
    await request("/api/chats/" + state.activeChat.id + "/memories", {
      method: "POST",
      body: JSON.stringify({
        memory_type: "story_fact",
        content: value.trim(),
        priority: 75,
        confidence: 1,
        pinned: false,
        verified: true
      })
    });
    await loadMemoryPanel();
  } catch (error) { feedback(error.message); }
}

async function extractMemories() {
  if (!state.activeChat) return;
  const button = $("#extract-memories");
  button.disabled = true;
  button.textContent = "Analyzing…";
  try {
    const result = await request("/api/chats/" + state.activeChat.id + "/memories/extract", {
      method: "POST",
      body: JSON.stringify({ model: selectedUtilityModel() })
    });
    $("#sourcebook-status").textContent = result.count
      ? result.count + " memory suggestion(s) ready for review."
      : "No durable facts were identified in recent messages.";
    await loadMemoryPanel();
  } catch (error) {
    $("#sourcebook-status").textContent = "Memory extraction failed: " + error.message;
  } finally {
    button.disabled = false;
    button.textContent = "Suggest from Story";
  }
}

async function saveChatSummary() {
  if (!state.activeChat) return;
  try {
    await request("/api/chats/" + state.activeChat.id + "/summary", {
      method: "PUT",
      body: JSON.stringify({ content: $("#chat-summary").value })
    });
    $("#sourcebook-status").textContent = "Rolling summary saved.";
  } catch (error) { $("#sourcebook-status").textContent = error.message; }
}

async function addTimelineEvent() {
  if (!state.activeChat) return;
  const title = prompt("Timeline event title:");
  if (!title?.trim()) return;
  const description = prompt("Short event description:") || "";
  try {
    await request("/api/chats/" + state.activeChat.id + "/timeline", {
      method: "POST",
      body: JSON.stringify({ title: title.trim(), description, importance: 60, verified: true })
    });
    await loadMemoryPanel();
  } catch (error) { feedback(error.message); }
}



async function loadRuntimePlugins() {
  if (!state.activeChat) return;
  const panel = $("#plugin-runtime-panel");
  panel.hidden = false;
  const plotId = state.activeChat.plot_id;
  try {
    const section = await request("/api/plots/" + plotId + "/sections/plugins");
    state.runtimePluginConfig = section.data || {};
    $("[data-runtime-plugin]").forEach((card) => {
      card.hidden = !state.runtimePluginConfig[card.dataset.runtimePlugin];
    });
    $("#plugin-runtime-status").textContent =
      Object.values(state.runtimePluginConfig).filter(Boolean).length + " enabled Plugin(s) for this Plot";
    const jobs = [];
    if (state.runtimePluginConfig.info_box) jobs.push(loadInfoBox());
    if (state.runtimePluginConfig.quest) jobs.push(loadQuestBoard());
    if (state.runtimePluginConfig.calendar) jobs.push(loadWorldClock());
    if (state.runtimePluginConfig.dice) jobs.push(loadDiceHistory());
    if (state.runtimePluginConfig.texting) jobs.push(loadTextMessages());
    if (state.runtimePluginConfig.diary) jobs.push(loadDiaryEntries());
    if (state.runtimePluginConfig.tier_list) jobs.push(loadTierList());
    if (state.runtimePluginConfig.event_cuts) jobs.push(loadEventCuts());
    if (state.runtimePluginConfig.endings) jobs.push(loadStoryEndings());
    await Promise.all(jobs);
  } catch (error) {
    $("#plugin-runtime-status").textContent = error.message;
  }
}

async function loadInfoBox() {
  const plotId = state.activeChat.plot_id;
  const [settings, scene] = await Promise.all([
    request("/api/plots/" + plotId + "/info-box-settings"),
    request("/api/chats/" + state.activeChat.id + "/scene-state")
  ]);
  state.infoBoxFields = settings.fields || {};
  state.sceneState = scene.state || {};
  const labels = {
    date: "Date", time: "Time", location: "Location", weather: "Weather",
    current_scene: "Current Scene", mood: "Mood", condition: "Condition",
    outfit: "Outfit", pose: "Pose", current_goal: "Current Goal",
    relationship: "Relationship", inner_thoughts: "Inner Thoughts", inventory: "Inventory"
  };
  $("#info-box-fields").innerHTML = Object.entries(labels).filter(([key]) => state.infoBoxFields[key]).map(([key, label]) =>
    '<label>' + label + '<input data-info-field="' + key + '" value="' +
    escapeHtml(state.sceneState[key] || "") + '"></label>'
  ).join("");
  if (!$("#info-box-fields").children.length) {
    $("#info-box-fields").innerHTML = '<div class="runtime-empty">No Info Box fields are enabled. Configure field visibility in the Plot Creator.</div>';
  }
}

async function saveInfoBox() {
  const stateData = { ...(state.sceneState || {}) };
  $("[data-info-field]").forEach((input) => { stateData[input.dataset.infoField] = input.value; });
  try {
    await request("/api/chats/" + state.activeChat.id + "/scene-state", {
      method: "PUT", body: JSON.stringify(stateData)
    });
    state.sceneState = stateData;
    $("#plugin-runtime-status").textContent = "Info Box state saved.";
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function loadQuestBoard() {
  const [quests, suggestions] = await Promise.all([
    request("/api/chats/" + state.activeChat.id + "/quests"),
    request("/api/chats/" + state.activeChat.id + "/quest-suggestions")
  ]);
  $("#quest-list").innerHTML = quests.length ? quests.map((quest) =>
    '<article class="runtime-item"><strong>' + escapeHtml(quest.title) + '</strong><p>' +
    escapeHtml(quest.objective || quest.description) + '</p><small>' + escapeHtml(quest.status) +
    ' · ' + quest.progress + '/' + quest.progress_max + '</small><div class="runtime-item-actions">' +
    '<button data-quest-status="' + quest.id + '" data-status="Active">Activate</button>' +
    '<button data-quest-status="' + quest.id + '" data-status="Completed">Complete</button>' +
    '<button class="danger-button" data-quest-delete="' + quest.id + '">Delete</button></div></article>'
  ).join("") : '<div class="runtime-empty">No quests have been added to this story.</div>';
  $("#quest-suggestions").innerHTML = suggestions.length ? suggestions.map((item) =>
    '<article class="runtime-item"><strong>AI Suggestion · ' + escapeHtml(item.candidate.title || "Quest") +
    '</strong><p>' + escapeHtml(item.candidate.objective || item.candidate.description || "") +
    '</p><div class="runtime-item-actions"><button data-quest-approve="' + item.id + '">Approve Quest</button>' +
    '<button class="danger-button" data-quest-reject="' + item.id + '">Dismiss</button></div></article>'
  ).join("") : "";
  $("[data-quest-status]").forEach((button) => button.addEventListener("click", async () => {
    const quest = quests.find((item) => item.id === button.dataset.questStatus);
    if (!quest) return;
    try {
      await request("/api/quests/" + quest.id, {
        method: "PUT",
        body: JSON.stringify({ status: button.dataset.status, progress: quest.progress })
      });
      await loadQuestBoard();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
  $("[data-quest-delete]").forEach((button) => button.addEventListener("click", async () => {
    if (!confirm("Delete this quest?")) return;
    try {
      await request("/api/quests/" + button.dataset.questDelete, { method: "DELETE" });
      await loadQuestBoard();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
  $("[data-quest-approve]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/quest-suggestions/" + button.dataset.questApprove + "/approve", { method: "POST" });
      await loadQuestBoard();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
  $("[data-quest-reject]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/quest-suggestions/" + button.dataset.questReject, { method: "DELETE" });
      await loadQuestBoard();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
}

async function addQuestManually() {
  const title = prompt("Quest title:");
  if (!title?.trim()) return;
  const objective = prompt("Quest objective:") || "";
  try {
    await request("/api/chats/" + state.activeChat.id + "/quests", {
      method: "POST",
      body: JSON.stringify({ title: title.trim(), objective, status: "Available", progress: 0, progress_max: 1 })
    });
    await loadQuestBoard();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function suggestQuestWithAI() {
  const button = $("#suggest-quest");
  button.disabled = true;
  try {
    const result = await request("/api/chats/" + state.activeChat.id + "/quests/suggest", {
      method: "POST", body: JSON.stringify({ model: selectedUtilityModel() })
    });
    if (result.suggestion === null) {
      $("#plugin-runtime-status").textContent = result.message;
    } else {
      await loadQuestBoard();
    }
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  finally { button.disabled = false; }
}

async function loadWorldClock() {
  const result = await request("/api/chats/" + state.activeChat.id + "/world-clock");
  const clock = result.clock || {};
  $("#clock-year").value = clock.year || 1;
  $("#clock-month").value = clock.month || 1;
  $("#clock-day").value = clock.day || 1;
  $("#clock-weekday").value = clock.weekday || "Monday";
  $("#clock-time").value = clock.time || "09:00";
  $("#clock-name").value = clock.calendar_name || "World Calendar";
}

async function saveWorldClock() {
  try {
    const clock = {
      year: Number($("#clock-year").value), month: Number($("#clock-month").value),
      day: Number($("#clock-day").value), weekday: $("#clock-weekday").value,
      time: $("#clock-time").value, calendar_name: $("#clock-name").value
    };
    await request("/api/chats/" + state.activeChat.id + "/world-clock", {
      method: "PUT", body: JSON.stringify(clock)
    });
    $("#clock-feedback").textContent = "In-world date and time saved.";
  } catch (error) { $("#clock-feedback").textContent = error.message; }
}

async function advanceWorldClock() {
  const minutes = Number($("#clock-advance-minutes").value);
  const reason = prompt("Why does in-world time advance? (Required)");
  if (!reason?.trim()) return;
  try {
    await request("/api/chats/" + state.activeChat.id + "/world-clock/advance", {
      method: "POST", body: JSON.stringify({ minutes, reason: reason.trim() })
    });
    await loadWorldClock();
    $("#clock-feedback").textContent = "Time advanced because: " + reason.trim();
  } catch (error) { $("#clock-feedback").textContent = error.message; }
}

async function loadDiceHistory() {
  const history = await request("/api/chats/" + state.activeChat.id + "/dice/history");
  $("#dice-history").innerHTML = history.map((roll) =>
    '<article class="runtime-item"><strong>D20: ' + roll.natural_roll + ' + ' + roll.bonus +
    ' = ' + roll.total + ' · ' + escapeHtml(roll.outcome) + '</strong><small>Target ' +
    roll.threshold + ' · ' + escapeHtml(roll.reason || "Story check") + '</small></article>'
  ).join("") || '<div class="runtime-empty">No dice rolls yet.</div>';
}

async function rollD20() {
  const button = $("#roll-d20");
  button.disabled = true;
  try {
    const result = await request("/api/chats/" + state.activeChat.id + "/dice/d20", {
      method: "POST",
      body: JSON.stringify({
        bonus: Number($("#dice-bonus").value),
        threshold: Number($("#dice-threshold").value),
        reason: $("#dice-reason").value
      })
    });
    $("#dice-result").innerHTML = '<strong>' + result.natural_roll + '</strong>' +
      escapeHtml(result.outcome) + ' · Total ' + result.total;
    await loadDiceHistory();
  } catch (error) { $("#dice-result").textContent = error.message; }
  finally { button.disabled = false; }
}

async function loadPluginCharacters() {
  const characters = await request("/api/plots/" + state.activeChat.plot_id + "/characters");
  const options = characters.map((item) =>
    '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.name) + '</option>'
  ).join("");
  ["text-from", "text-to", "diary-character", "tier-character"].forEach((id) => {
    $("#" + id).innerHTML = options || '<option value="">No characters</option>';
  });
  $("#text-from").insertAdjacentHTML("afterbegin", '<option value="">Select character</option>');
  $("#text-to").insertAdjacentHTML("afterbegin", '<option value="">Select recipient</option>');
  $("#diary-character").insertAdjacentHTML("afterbegin", '<option value="">Select character</option>');
  $("#tier-character").insertAdjacentHTML("afterbegin", '<option value="">Select character</option>');
}

async function loadTextMessages() {
  const items = await request("/api/chats/" + state.activeChat.id + "/texts");
  $("#text-message-list").innerHTML = items.map((item) =>
    '<article class="runtime-item"><strong>' +
    escapeHtml(item.sender_type === "player" ? "You" : (item.from_character_name || "Character")) +
    ' → ' + escapeHtml(item.to_character_name || "Character") +
    '</strong><p>' + escapeHtml(item.content) + '</p><small>' +
    (item.is_read ? "Read" : "Unread") + '</small></article>'
  ).join("") || '<div class="runtime-empty">No fictional messages yet.</div>';
}

async function sendInWorldText() {
  const senderType = $("#text-sender-type").value;
  const from = $("#text-from").value || null;
  const to = $("#text-to").value;
  const text = $("#text-content").value.trim();
  if (!to || !text) return $("#plugin-runtime-status").textContent = "Choose a recipient and enter a message.";
  try {
    await request("/api/chats/" + state.activeChat.id + "/texts", {
      method: "POST",
      body: JSON.stringify({
        sender_type: senderType, from_character_id: senderType === "character" ? from : null,
        to_character_id: to, content: text
      })
    });
    $("#text-content").value = "";
    await loadTextMessages();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function loadDiaryEntries() {
  const items = await request("/api/chats/" + state.activeChat.id + "/diary");
  $("#diary-list").innerHTML = items.map((entry) =>
    '<article class="runtime-item"><strong>' + escapeHtml(entry.character_name) + ': ' +
    escapeHtml(entry.title) + '</strong><p>' + escapeHtml(entry.content) + '</p><small>' +
    escapeHtml(entry.status) + ' · Private</small>' +
    (entry.status === "draft" ? '<div class="runtime-item-actions"><button data-diary-approve="' + entry.id + '">Approve</button><button class="danger-button" data-diary-reject="' + entry.id + '">Discard</button></div>' : '') +
    '</article>'
  ).join("") || '<div class="runtime-empty">No diary entries yet.</div>';
  $("[data-diary-approve]").forEach((button) => button.addEventListener("click", () => updateDiaryStatus(button.dataset.diaryApprove, "approved")));
  $("[data-diary-reject]").forEach((button) => button.addEventListener("click", () => updateDiaryStatus(button.dataset.diaryReject, "rejected")));
}

async function updateDiaryStatus(id, status) {
  try {
    await request("/api/diary/" + id, { method: "PUT", body: JSON.stringify({ status }) });
    await loadDiaryEntries();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function generateDiary() {
  const characterId = $("#diary-character").value;
  if (!characterId) return $("#plugin-runtime-status").textContent = "Choose a character first.";
  try {
    await request("/api/chats/" + state.activeChat.id + "/diary/generate", {
      method: "POST",
      body: JSON.stringify({ character_id: characterId, model: selectedUtilityModel() })
    });
    await loadDiaryEntries();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function loadTierList() {
  const tier = await request("/api/plots/" + state.activeChat.plot_id + "/tier-list");
  state.tierList = tier;
  $("#tier-title").value = tier.title || "Character Rankings";
  $("#tier-levels").value = (tier.levels || ["S", "A", "B", "C", "D"]).join(", ");
  $("#tier-promotion").value = tier.promotion_rules || "";
  $("#tier-demotion").value = tier.demotion_rules || "";
  $("#tier-assignment").innerHTML = (tier.levels || []).map((name) =>
    '<option>' + escapeHtml(name) + '</option>'
  ).join("");
  $("#tier-list-display").innerHTML = (tier.assignments || []).map((item) =>
    '<article class="runtime-item"><strong>' + escapeHtml(item.tier_name) + ' · ' +
    escapeHtml(item.character_name) + '</strong><small>' + escapeHtml(item.reason || "Manual assignment") + '</small></article>'
  ).join("") || '<div class="runtime-empty">No characters are ranked yet.</div>';
}

async function saveTierList() {
  try {
    const levels = $("#tier-levels").value.split(",").map((value) => value.trim()).filter(Boolean);
    if (levels.length > 5) throw new Error("A Tier List supports up to five tiers.");
    await request("/api/plots/" + state.activeChat.plot_id + "/tier-list", {
      method: "PUT",
      body: JSON.stringify({
        title: $("#tier-title").value, levels,
        promotion_rules: $("#tier-promotion").value, demotion_rules: $("#tier-demotion").value
      })
    });
    await loadTierList();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function assignCharacterTier() {
  const character = $("#tier-character").value;
  if (!character) return;
  try {
    await request("/api/plots/" + state.activeChat.plot_id + "/tier-list/assignments/" + character, {
      method: "PUT",
      body: JSON.stringify({ tier_name: $("#tier-assignment").value, reason: "Manual ranking" })
    });
    await loadTierList();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function loadEventCuts() {
  const items = await request("/api/plots/" + state.activeChat.plot_id + "/event-cuts");
  $("#event-cut-gallery").innerHTML = items.map((item) =>
    '<article class="runtime-item event-cut-item"><img src="' + escapeHtml(item.image_url) +
    '" alt="' + escapeHtml(item.title) + '"><strong>' + escapeHtml(item.title) +
    '</strong><p>' + escapeHtml(item.trigger_text) + '</p><small>' +
    (item.unlocked ? "Unlocked" : "Locked") + '</small>' +
    (!item.unlocked ? '<button data-event-cut-unlock="' + item.id + '">Unlock</button>' : '') +
    '</article>'
  ).join("") || '<div class="runtime-empty">No Event Cuts have been registered.</div>';
  $("[data-event-cut-unlock]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/event-cuts/" + button.dataset.eventCutUnlock + "/unlock", { method: "POST" });
      await loadEventCuts();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
}

async function createEventCut() {
  const title = $("#event-cut-title").value.trim();
  const trigger = $("#event-cut-trigger").value.trim();
  const file = $("#event-cut-image").files[0];
  if (!title || !trigger || !file) return $("#plugin-runtime-status").textContent = "Enter a title, trigger and select an image.";
  try {
    const media = await uploadMedia("plot", state.activeChat.plot_id, file);
    await request("/api/plots/" + state.activeChat.plot_id + "/event-cuts", {
      method: "POST",
      body: JSON.stringify({
        title, trigger, description: $("#event-cut-description").value,
        media_id: media.id
      })
    });
    $("#event-cut-title").value = "";
    $("#event-cut-trigger").value = "";
    $("#event-cut-description").value = "";
    $("#event-cut-image").value = "";
    await loadEventCuts();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
}

async function loadStoryEndings() {
  const items = await request("/api/chats/" + state.activeChat.id + "/endings");
  $("#ending-list").innerHTML = items.map((ending) =>
    '<article class="runtime-item"><strong>' + escapeHtml(ending.title) + ' · ' +
    escapeHtml(ending.status) + '</strong><p>' + escapeHtml(ending.content) + '</p>' +
    (ending.epilogue ? '<small>Epilogue: ' + escapeHtml(ending.epilogue) + '</small>' : '') +
    (ending.status === "suggested" ? '<div class="runtime-item-actions"><button data-ending-decision="accept" data-ending-id="' + ending.id + '">Accept</button><button data-ending-decision="continue" data-ending-id="' + ending.id + '">Continue Story</button><button class="danger-button" data-ending-decision="reject" data-ending-id="' + ending.id + '">Reject</button></div>' : '') +
    '</article>'
  ).join("") || '<div class="runtime-empty">No ending suggestions.</div>';
  $("[data-ending-id]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/endings/" + button.dataset.endingId + "/review", {
        method: "POST", body: JSON.stringify({ decision: button.dataset.endingDecision })
      });
      await loadStoryEndings();
    } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  }));
}

async function suggestEnding() {
  const button = $("#suggest-ending");
  button.disabled = true;
  try {
    await request("/api/chats/" + state.activeChat.id + "/endings/suggest", {
      method: "POST", body: JSON.stringify({ model: selectedUtilityModel() })
    });
    await loadStoryEndings();
  } catch (error) { $("#plugin-runtime-status").textContent = error.message; }
  finally { button.disabled = false; }
}



async function loadVisualNovel() {
  if (!state.activeChat) return;
  try {
    const [overview, media] = await Promise.all([
      request("/api/plots/" + state.activeChat.plot_id + "/creator-overview"),
      request("/api/plots/" + state.activeChat.plot_id + "/media")
    ]);
    state.vnOverview = overview;
    state.vnMedia = media;
    state.vnCharacters = state.vnCharacters || [];
    $("#vn-background").innerHTML = '<option value="">No background</option>' +
      media.map((item) => '<option value="' + escapeHtml(item.url) + '">' +
        escapeHtml(item.original_name) + ' · ' + escapeHtml(item.owner_type) + '</option>').join("");
    $("#vn-character").innerHTML = '<option value="">Select character</option>' +
      (overview.characters || []).map((item) =>
        '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.name) + '</option>'
      ).join("");
    renderVisualNovelCharacters();
    renderVisualNovelDialogue(state.lastAssistantMessage || "");
  } catch (error) {
    $("#vn-scene-caption").textContent = error.message;
  }
}

function renderVisualNovelDialogue(content) {
  const text = String(content || "");
  const line = text.split("\n").find((item) => /^@[^:]*:/.test(item.trim()));
  if (!line) {
    $("#vn-speaker").textContent = "Narrator";
    $("#vn-dialogue").textContent = text || "The scene will appear here after the story begins.";
    return;
  }
  const header = line.trim().match(/^@([^:]*):/);
  const name = header?.[1] || "Narrator";
  $("#vn-speaker").textContent = name || "Narrator";
  $("#vn-dialogue").textContent = text.replace(line, line.replace(/^@[^:]*:\s*/, "")).trim();
}

function renderVisualNovelCharacters() {
  const characters = state.vnCharacters || [];
  const selected = characters.map((item) => {
    const image = item.images?.[0]?.url;
    if (image) return '<img class="vn-character-sprite" src="' + escapeHtml(image) + '" alt="' + escapeHtml(item.name) + '">';
    return '<div class="vn-character-sprite vn-character-placeholder">' + escapeHtml(item.name) + '</div>';
  }).join("");
  $("#vn-character-layer").innerHTML = selected;
}

function addVisualNovelCharacter() {
  const id = $("#vn-character").value;
  if (!id) return;
  const item = (state.vnOverview?.characters || []).find((character) => character.id === id);
  if (!item) return;
  state.vnCharacters = state.vnCharacters || [];
  if (!state.vnCharacters.some((character) => character.id === item.id)) {
    if (state.vnCharacters.length >= 3) {
      $("#vn-scene-caption").textContent = "The stage supports up to three visible character portraits at once.";
      return;
    }
    state.vnCharacters.push(item);
  }
  renderVisualNovelCharacters();
}

function setVisualNovelBackground() {
  const url = $("#vn-background").value;
  $("#vn-background-layer").style.backgroundImage = url ? 'url("' + url.replace(/"/g, "") + '")' : "";
}

function toggleVisualNovel() {
  const page = $("#page-chat");
  const panel = $("#visual-novel-panel");
  panel.hidden = !panel.hidden;
  page.classList.toggle("vn-active", !panel.hidden);
  if (!panel.hidden) loadVisualNovel();
}



async function generateStorySuggestions(kind) {
  if (!state.activeChat) return;
  const button = kind === "smart_reply" ? $("#smart-replies") : $("#story-choices");
  const original = button.textContent;
  button.disabled = true;
  button.textContent = "Thinking…";
  $("#story-suggestions").hidden = false;
  $("#story-suggestions").textContent = "Creating suggestions from the current scene…";
  try {
    const endpoint = kind === "smart_reply" ? "smart-replies" : "story-choices";
    const payload = {
      model: selectedUtilityModel(),
      mode: $("#story-choice-mode").value
    };
    const result = await request("/api/chats/" + state.activeChat.id + "/suggestions/" + endpoint, {
      method: "POST",
      body: JSON.stringify(payload)
    });
    renderStorySuggestions(result.suggestions || []);
  } catch (error) {
    $("#story-suggestions").textContent = "Could not create suggestions: " + error.message;
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function renderStorySuggestions(items) {
  const panel = $("#story-suggestions");
  if (!items.length) {
    panel.hidden = true;
    panel.innerHTML = "";
    return;
  }
  panel.hidden = false;
  panel.innerHTML = '<div class="suggestion-heading"><span>Suggestions · choose one to edit</span><button class="text-button" id="hide-suggestions" type="button">Hide</button></div>' +
    '<div class="suggestion-list">' + items.map((item) =>
      '<article class="suggestion-card"><div><strong>' + escapeHtml(item.label || (item.suggestion_type === "smart_reply" ? "Smart Reply" : "Story Choice")) +
      '</strong><p>' + escapeHtml(item.preview || item.content) + '</p></div>' +
      '<div class="suggestion-actions"><button type="button" data-insert-suggestion="' + escapeHtml(item.id) + '">Use in message</button>' +
      '<button type="button" data-dismiss-suggestion="' + escapeHtml(item.id) + '">Dismiss</button></div></article>'
    ).join("") + '</div>';
  $("#hide-suggestions").addEventListener("click", () => { panel.hidden = true; });
  $("[data-insert-suggestion]").forEach((button) => button.addEventListener("click", () => {
    const item = items.find((entry) => entry.id === button.dataset.insertSuggestion);
    if (!item) return;
    $("#message-input").value = item.content;
    $("#message-input").focus();
    $("#sourcebook-status").textContent = "Suggestion inserted into the composer. Edit it before sending.";
  }));
  $("[data-dismiss-suggestion]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await request("/api/suggestions/" + button.dataset.dismissSuggestion, { method: "DELETE" });
      const remaining = items.filter((entry) => entry.id !== button.dataset.dismissSuggestion);
      renderStorySuggestions(remaining);
    } catch (error) {
      $("#sourcebook-status").textContent = error.message;
    }
  }));
}

function bindEvents() {
  $$("[data-page]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.page)));
  $$("[data-go]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.go)));
  $("#language-toggle").addEventListener("click", () => {
    state.language = state.language === "en" ? "fa" : "en";
    applyLanguage();
  });
  $("#plot-form").addEventListener("submit", createPlot);
  $("#profile-form").addEventListener("submit", saveLocalProfile);
  $("#message-form").addEventListener("submit", sendMessage);
  $("#toggle-archived-chats").addEventListener("click", async () => {
    state.includeArchivedChats = !state.includeArchivedChats;
    await loadChats();
  });
  $("#smart-replies").addEventListener("click", () => generateStorySuggestions("smart_reply"));
  $("#story-choices").addEventListener("click", () => generateStorySuggestions("story_choice"));
  $("#rename-chat").addEventListener("click", () => manageActiveChat("rename"));
  $("#export-chat").addEventListener("click", () => manageActiveChat("export"));
  $("#archive-chat").addEventListener("click", () => manageActiveChat("archive"));
  $("#delete-chat").addEventListener("click", () => manageActiveChat("delete"));
  $("#toggle-memory").addEventListener("click", async () => {
    $("#memory-panel").hidden = !$("#memory-panel").hidden;
    if (!$("#memory-panel").hidden) await loadMemoryPanel();
  });
  $("#toggle-plugins").addEventListener("click", async () => {
    $("#plugin-runtime-panel").hidden = !$("#plugin-runtime-panel").hidden;
    if (!$("#plugin-runtime-panel").hidden) {
      await loadRuntimePlugins();
      await loadPluginCharacters();
    }
  });
  $("#toggle-visual-novel").addEventListener("click", toggleVisualNovel);
  $("#vn-back-to-chat").addEventListener("click", toggleVisualNovel);
  $("#vn-background").addEventListener("change", setVisualNovelBackground);
  $("#vn-add-character").addEventListener("click", addVisualNovelCharacter);
  $("#vn-remove-character").addEventListener("click", () => {
    state.vnCharacters = [];
    renderVisualNovelCharacters();
  });
  $("#save-info-box").addEventListener("click", saveInfoBox);
  $("#add-quest").addEventListener("click", addQuestManually);
  $("#suggest-quest").addEventListener("click", suggestQuestWithAI);
  $("#save-clock").addEventListener("click", saveWorldClock);
  $("#advance-clock").addEventListener("click", advanceWorldClock);
  $("#roll-d20").addEventListener("click", rollD20);
  $("#send-text-message").addEventListener("click", sendInWorldText);
  $("#text-sender-type").addEventListener("change", () => {
    $("#text-from").disabled = $("#text-sender-type").value === "player";
  });
  $("#generate-diary").addEventListener("click", generateDiary);
  $("#save-tier-list").addEventListener("click", saveTierList);
  $("#assign-tier").addEventListener("click", assignCharacterTier);
  $("#create-event-cut").addEventListener("click", createEventCut);
  $("#suggest-ending").addEventListener("click", suggestEnding);
  $("#add-memory").addEventListener("click", addManualMemory);
  $("#extract-memories").addEventListener("click", extractMemories);
  $("#save-chat-summary").addEventListener("click", saveChatSummary);
  $("#add-timeline-event").addEventListener("click", addTimelineEvent);
  $("#refresh-runtime").addEventListener("click", refreshRuntime);
  $("#save-model-config").addEventListener("click", saveModelConfig);
  $("#admin-auth-action").addEventListener("click", unlockAdminPanel);
  $("#admin-logout").addEventListener("click", lockAdminPanel);
  $("#local-provider-list").addEventListener("change", () => loadProviderIntoForm($("#local-provider-list").value));
  $("#provider-preset").addEventListener("change", applyProviderPreset);
  $("#new-local-provider").addEventListener("click", resetLocalProviderForm);
  $("#save-local-provider").addEventListener("click", saveLocalProvider);
  $("#test-local-provider").addEventListener("click", testLocalProvider);
  $("#delete-local-provider").addEventListener("click", deleteLocalProvider);
  $("#import-model").addEventListener("click", importLocalModel);
  $("#creator-back").addEventListener("click", () => showPage("library"));
  $("#creator-start-chat").addEventListener("click", startStory);
  $$(".creator-tab").forEach((button) => button.addEventListener("click", () => selectCreatorTab(button.dataset.creatorTab)));
  $("#save-prompt").addEventListener("click", savePlotPrompt);
  $("#add-character").addEventListener("click", () => {
    if ((state.overview.characters || []).length >= 10) return feedback("This Plot already has ten Character Profiles.");
    state.selectedCharacter = null;
    renderCreatorLists();
    renderCharacterEditor();
  });
  $("#add-chat-profile").addEventListener("click", () => {
    if ((state.overview.chat_profiles || []).length >= 5) return feedback("This Plot already has five Chat Profiles.");
    state.selectedProfile = null;
    renderCreatorLists();
    renderChatProfileEditor();
  });
  $("#add-sourcebook").addEventListener("click", addSourcebook);
  $("#add-episode").addEventListener("click", () => {
    if ((state.overview.episodes || []).length >= 5) return feedback("This Plot already has five Episodes.");
    state.selectedEpisode = null;
    renderCreatorLists();
    renderEpisodeEditor();
  });
  $("#save-style").addEventListener("click", saveStyle);
  $("#save-plugins").addEventListener("click", savePlugins);
  $("#save-about").addEventListener("click", saveAbout);
  $("#save-setup").addEventListener("click", saveSetup);
  $("#upload-about-cover").addEventListener("click", uploadAboutCover);
  $("#edit-plot-prompt").addEventListener("input", () => $("#prompt-counter").textContent = $("#edit-plot-prompt").value.length + " / 5,400");
  $("#style-preset").addEventListener("change", updateStylePreview);
  $$("[id^=style-]").forEach((node) => node.addEventListener("input", updateStylePreview));
  $$("#atmosphere-options input").forEach((node) => node.addEventListener("change", () => {
    const selected = $$("#atmosphere-options input:checked");
    if (selected.length > 2) node.checked = false;
    updateStylePreview();
  }));
}

async function init() {
  for (const language of ["en", "fa"]) {
    try {
      translations[language] = await (await fetch("/assets/locales/" + language + ".json")).json();
    } catch {}
  }
  applyLanguage();
  bindEvents();
  await Promise.all([loadPlots(), refreshRuntime(), refreshAdminAccess()]);
}

init();
