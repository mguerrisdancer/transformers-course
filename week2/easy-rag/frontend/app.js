const $ = (selector) => document.querySelector(selector);
const chatLog = $("#chatLog");
const chatForm = $("#chatForm");
const messageInput = $("#messageInput");
const sendButton = $("#sendButton");
const clearButton = $("#clearButton");
const contextView = $("#contextView");
const usageSummary = $("#usageSummary");
const assistantSelect = $("#assistantSelect");
const assistantForm = $("#assistantForm");
const assistantName = $("#assistantName");
const systemPrompt = $("#systemPrompt");
const promptTemplate = $("#promptTemplate");
const newTopK = $("#newTopK");
const newThreshold = $("#newThreshold");
const deleteAssistantButton = $("#deleteAssistantButton");
const retrievalForm = $("#retrievalForm");
const topKInput = $("#topKInput");
const thresholdInput = $("#thresholdInput");
const saveRetrievalButton = $("#saveRetrievalButton");
const documentForm = $("#documentForm");
const strategySelect = $("#strategySelect");
const sizeInput = $("#sizeInput");
const overlapInput = $("#overlapInput");
const levelInput = $("#levelInput");
const documentInput = $("#documentInput");
const documentStatus = $("#documentStatus");
const documentList = $("#documentList");
const assistantError = $("#assistantError");

// Defaults come from the backend (.env): nothing about K, threshold or chunking is hard-coded here.
let config = { top_k: 4, threshold: 0.6, chunk_strategy: "chars", chunk_size: 800, chunk_overlap: 100, chunk_level: 2, system_prompt: "", prompt_template: "" };
let assistants = [];
let selectedAssistantId = localStorage.getItem("easy-rag:selectedAssistantId") || "";
let messages = [];          // bare history sent to the backend: user/assistant text only
let visibleMessages = [];   // what the chat log shows (assistant messages also carry sources + usage)
let turns = [];             // transparency panel
let ingesting = false;
let busy = false;

function escapeHtml(value) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function renderInlineMarkdown(value) {
  return escapeHtml(value)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
}

function renderMarkdown(markdown) {
  const blocks = [];
  const codePattern = /```([\w-]*)\n?([\s\S]*?)```/g;
  let cursor = 0;
  let match;

  while ((match = codePattern.exec(markdown)) !== null) {
    blocks.push({ type: "text", value: markdown.slice(cursor, match.index) });
    blocks.push({ type: "code", value: match[2] });
    cursor = match.index + match[0].length;
  }

  const remaining = markdown.slice(cursor);
  const openFence = remaining.match(/```([\w-]*)\n?/);
  if (openFence) {
    blocks.push({ type: "text", value: remaining.slice(0, openFence.index) });
    blocks.push({ type: "code", value: remaining.slice(openFence.index + openFence[0].length) });
  } else {
    blocks.push({ type: "text", value: remaining });
  }

  return blocks
    .map((block) => {
      if (block.type === "code") return `<pre><code>${escapeHtml(block.value.trim())}</code></pre>`;

      const lines = block.value.split("\n");
      const html = [];
      let listItems = [];
      let listType = "ul";

      function flushList() {
        if (listItems.length > 0) {
          html.push(`<${listType}>${listItems.map((item) => `<li>${item}</li>`).join("")}</${listType}>`);
          listItems = [];
        }
      }

      function addListItem(type, item) {
        if (listItems.length > 0 && listType !== type) flushList();
        listType = type;
        listItems.push(item);
      }

      for (let index = 0; index < lines.length; index += 1) {
        const trimmed = lines[index].trim();
        if (!trimmed) {
          const nextLine = lines.slice(index + 1).find((item) => item.trim());
          const nextListType = nextLine?.trim().match(/^[-*]\s+/) ? "ul" : nextLine?.trim().match(/^\d+\.\s+/) ? "ol" : null;
          if (listItems.length > 0 && listType === nextListType) continue;
          flushList();
          continue;
        }

        const heading = trimmed.match(/^(#{1,3})\s+(.+)$/);
        if (heading) {
          flushList();
          html.push(`<h${heading[1].length}>${renderInlineMarkdown(heading[2])}</h${heading[1].length}>`);
          continue;
        }

        const list = trimmed.match(/^[-*]\s+(.+)$/);
        if (list) {
          addListItem("ul", renderInlineMarkdown(list[1]));
          continue;
        }

        const orderedList = trimmed.match(/^\d+\.\s+(.+)$/);
        if (orderedList) {
          addListItem("ol", renderInlineMarkdown(orderedList[1]));
          continue;
        }

        flushList();
        html.push(`<p>${renderInlineMarkdown(trimmed)}</p>`);
      }

      flushList();
      return html.join("");
    })
    .join("");
}

function safeUrl(url) {
  return typeof url === "string" && url.startsWith("/static/") ? url : "#";
}

function selectedAssistant() {
  return assistants.find((assistant) => assistant.id === selectedAssistantId) || null;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function showAssistantError(message) {
  assistantError.textContent = message;
}

function errorMessage(error) {
  try {
    const parsed = JSON.parse(error.message);
    if (typeof parsed.detail === "string") return parsed.detail;
    if (Array.isArray(parsed.detail)) return parsed.detail.map((item) => item.msg).join("; ");
  } catch (_) { /* not JSON */ }
  return error.message;
}

function updateStrategyFields() {
  const sections = strategySelect.value === "sections";
  document.querySelectorAll(".chars-field").forEach((el) => (el.hidden = sections));
  document.querySelectorAll(".sections-field").forEach((el) => (el.hidden = !sections));
}

function updateControls() {
  const assistant = selectedAssistant();
  const disabled = !assistant || busy || ingesting;
  sendButton.disabled = disabled;
  messageInput.disabled = disabled;
  assistantSelect.disabled = busy || ingesting;
  deleteAssistantButton.disabled = disabled;
  documentInput.disabled = disabled;
  saveRetrievalButton.disabled = disabled;
  topKInput.disabled = disabled;
  thresholdInput.disabled = disabled;
  sendButton.textContent = busy ? "Sending..." : "Send";
}

function renderDocuments(assistant) {
  if (!assistant) {
    documentStatus.textContent = "No assistant selected.";
    documentList.innerHTML = "";
    return;
  }
  const documents = assistant.documents || [];
  documentStatus.textContent = documents.length
    ? `${documents.length} document(s), ${assistant.chunk_count} chunks in this assistant's collection.`
    : "No documents yet. Choose the chunking, then upload one.";
  documentList.innerHTML = documents
    .map(
      (doc) => `
        <li>
          <a href="${safeUrl(doc.doc_url)}" target="_blank" rel="noreferrer">${escapeHtml(doc.title || doc.filename)}</a>
          <a class="md-link" href="${safeUrl(doc.md_url)}" target="_blank" rel="noreferrer">markdown</a>
          <span class="hint">${doc.inserted}/${doc.chunks} chunks &middot; ${escapeHtml(doc.strategy)} &middot; ${escapeHtml(doc.ingested_at)} &middot; ${formatBytes(doc.size)}</span>
        </li>`,
    )
    .join("");
}

function renderAssistants() {
  assistantSelect.innerHTML = assistants.length
    ? assistants.map((assistant) => `<option value="${escapeHtml(assistant.id)}">${escapeHtml(assistant.name)}</option>`).join("")
    : '<option value="">No assistants yet</option>';

  if (!assistants.some((assistant) => assistant.id === selectedAssistantId)) {
    selectedAssistantId = assistants[0]?.id || "";
  }
  assistantSelect.value = selectedAssistantId;
  localStorage.setItem("easy-rag:selectedAssistantId", selectedAssistantId);

  const assistant = selectedAssistant();
  if (assistant) {
    topKInput.value = assistant.top_k;
    thresholdInput.value = assistant.threshold;
  } else {
    topKInput.value = "";
    thresholdInput.value = "";
  }
  renderDocuments(assistant);
  updateControls();
}

function renderSources(message) {
  const retrieval = message.retrieval;
  if (!retrieval) return "";
  const rows = retrieval.chunks
    .map(
      (chunk) => `
        <details class="source ${chunk.injected ? "used" : "dropped"}">
          <summary>
            <span class="badge">${chunk.injected ? "used" : "below threshold"}</span>
            <a href="${safeUrl(chunk.doc_url)}" target="_blank" rel="noreferrer">${escapeHtml(chunk.title || "")}</a>
            <a class="md-link" href="${safeUrl(chunk.md_url)}" target="_blank" rel="noreferrer">md</a>
            &middot; chunk ${chunk.chunk_number} &middot; similarity <strong>${chunk.similarity.toFixed(3)}</strong>
          </summary>
          <pre>${escapeHtml(chunk.text)}</pre>
        </details>`,
    )
    .join("");
  const head = `Sources &middot; top-${retrieval.top_k} &middot; threshold ${retrieval.threshold} &middot; ${retrieval.used} of ${retrieval.chunks.length} used &middot; collection holds ${retrieval.collection_size} chunks`;
  let usage;
  if (message.refused) {
    usage = "No model call: nothing passed the threshold &middot; 0 tokens";
  } else if (message.usage) {
    usage = `prompt_tokens ${message.usage.prompt_tokens ?? "?"} &middot; completion_tokens ${message.usage.completion_tokens ?? "?"} &middot; total ${message.usage.total_tokens ?? "?"}`;
  } else {
    usage = "usage: pending...";
  }
  return `<div class="sources"><div class="sources-head">${head}</div>${rows}<div class="usage-line">${usage}</div></div>`;
}

function renderChat() {
  if (visibleMessages.length === 0) {
    chatLog.innerHTML = '<div class="empty-state">Create or select an assistant, upload documents, then ask a question.</div>';
    return;
  }

  chatLog.innerHTML = visibleMessages
    .map(
      (message) => `
        <article class="message ${message.role}${message.refused ? " refused" : ""}">
          <div class="message-label">${message.role}</div>
          <div class="bubble">${renderMarkdown(message.content || "")}</div>
          ${message.role === "assistant" ? renderSources(message) : ""}
        </article>
      `,
    )
    .join("");
  chatLog.scrollTop = chatLog.scrollHeight;
}

function renderContext() {
  contextView.textContent = JSON.stringify(
    turns.map((turn) => ({
      query: turn.query,
      refused: turn.refused,
      chunks: turn.retrieval.chunks.map((c) => ({ id: c.id, similarity: c.similarity, injected: c.injected })),
      filled_prompt: turn.filled_prompt,
      messages_sent: turn.messages_sent,
      usage: turn.usage,
    })),
    null,
    2,
  );
  if (turns.length === 0) {
    usageSummary.textContent = "No requests yet.";
    return;
  }
  const prompts = turns.map((turn) => (turn.refused ? "0 (refused)" : turn.usage?.prompt_tokens ?? "?"));
  const sum = turns.reduce((total, turn) => total + (turn.usage?.prompt_tokens || 0), 0);
  usageSummary.innerHTML = [
    `Turns: ${turns.length}`,
    `prompt_tokens per turn: ${escapeHtml(prompts.join(", "))}`,
    `prompt_tokens in the whole conversation: <strong>${sum}</strong>`,
  ].join("<br>");
}

function clearChat() {
  messages = [];
  visibleMessages = [];
  turns = [];
  renderChat();
  renderContext();
}

function parseSseFrame(frame) {
  const lines = frame.split("\n");
  const event = lines.find((line) => line.startsWith("event: "))?.slice(7) || "message";
  const data = lines
    .filter((line) => line.startsWith("data: "))
    .map((line) => line.slice(6))
    .join("\n");
  return { event, data: data ? JSON.parse(data) : {} };
}

async function apiJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  return response.json();
}

function replaceAssistant(updated) {
  assistants = assistants.map((item) => (item.id === updated.id ? updated : item));
}

async function loadAll() {
  try {
    config = { ...config, ...(await apiJson("/api/config")) };
  } catch (error) {
    showAssistantError(errorMessage(error));
  }
  systemPrompt.value = config.system_prompt;
  promptTemplate.value = config.prompt_template;
  newTopK.value = config.top_k;
  newThreshold.value = config.threshold;
  strategySelect.value = config.chunk_strategy;
  sizeInput.value = config.chunk_size;
  overlapInput.value = config.chunk_overlap;
  levelInput.value = config.chunk_level;
  updateStrategyFields();
  const data = await apiJson("/api/assistants");
  assistants = data.assistants;
  renderAssistants();
}

assistantForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  showAssistantError("");
  try {
    const assistant = await apiJson("/api/assistants", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: assistantName.value,
        system_prompt: systemPrompt.value,
        prompt_template: promptTemplate.value,
        top_k: Number(newTopK.value),
        threshold: Number(newThreshold.value),
      }),
    });
    assistants.push(assistant);
    selectedAssistantId = assistant.id;
    assistantName.value = "";
    clearChat();
    renderAssistants();
  } catch (error) {
    showAssistantError(errorMessage(error));
  }
});

assistantSelect.addEventListener("change", () => {
  selectedAssistantId = assistantSelect.value;
  localStorage.setItem("easy-rag:selectedAssistantId", selectedAssistantId);
  clearChat();
  renderAssistants();
  messageInput.focus();
});

deleteAssistantButton.addEventListener("click", async () => {
  const assistant = selectedAssistant();
  if (!assistant) return;
  showAssistantError("");
  try {
    await apiJson(`/api/assistants/${assistant.id}`, { method: "DELETE" });
    assistants = assistants.filter((item) => item.id !== assistant.id);
    selectedAssistantId = assistants[0]?.id || "";
    clearChat();
    renderAssistants();
  } catch (error) {
    showAssistantError(errorMessage(error));
  }
});

retrievalForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const assistant = selectedAssistant();
  if (!assistant) return;
  showAssistantError("");
  try {
    const updated = await apiJson(`/api/assistants/${assistant.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ top_k: Number(topKInput.value), threshold: Number(thresholdInput.value) }),
    });
    replaceAssistant(updated);
    renderAssistants();
  } catch (error) {
    showAssistantError(errorMessage(error));
  }
});

strategySelect.addEventListener("change", updateStrategyFields);

documentInput.addEventListener("change", async () => {
  const assistant = selectedAssistant();
  const file = documentInput.files[0];
  if (!assistant || !file) return;
  showAssistantError("");

  const formData = new FormData();
  formData.append("file", file);
  formData.append("strategy", strategySelect.value);
  formData.append("size", sizeInput.value);
  formData.append("overlap", overlapInput.value);
  formData.append("level", levelInput.value);

  ingesting = true;
  updateControls();
  documentStatus.textContent = `Ingesting ${file.name}: convert, store, chunk, embed... (a big PDF can take a minute)`;
  try {
    const result = await apiJson(`/api/assistants/${assistant.id}/documents`, { method: "POST", body: formData });
    replaceAssistant(result.assistant);
    renderAssistants();
    const report = result.ingestion;
    documentStatus.textContent = `Ingested "${report.title}": ${report.inserted}/${report.chunks} chunks (${report.strategy}).${report.warning ? " WARNING: " + report.warning : ""}`;
  } catch (error) {
    showAssistantError(errorMessage(error));
    renderDocuments(selectedAssistant());
  } finally {
    ingesting = false;
    documentInput.value = "";
    updateControls();
  }
});

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  showAssistantError("");

  const assistant = selectedAssistant();
  const content = messageInput.value.trim();
  if (!assistant || !content) return;

  const userMessage = { role: "user", content };
  messages.push(userMessage);
  visibleMessages.push(userMessage);
  messageInput.value = "";
  renderChat();
  busy = true;
  updateControls();

  let assistantMessage;

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ assistant_id: assistant.id, messages }),
    });

    if (!response.ok) {
      const responseText = await response.text();
      throw new Error(errorMessage(new Error(responseText || response.statusText)));
    }

    assistantMessage = { role: "assistant", content: "", retrieval: null, usage: null, refused: false };
    visibleMessages.push(assistantMessage);
    renderChat();

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let donePayload = null;

    while (true) {
      const { value, done } = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop();

      for (const frame of frames) {
        if (!frame.trim()) continue;
        const streamEvent = parseSseFrame(frame);

        if (streamEvent.event === "retrieval") {
          assistantMessage.retrieval = streamEvent.data;     // sources show up before the answer
          renderChat();
        } else if (streamEvent.event === "token") {
          assistantMessage.content += streamEvent.data.content || "";
          renderChat();
        } else if (streamEvent.event === "usage") {
          assistantMessage.usage = streamEvent.data;
          renderChat();
        } else if (streamEvent.event === "done") {
          donePayload = streamEvent.data;
        } else if (streamEvent.event === "error") {
          throw new Error(streamEvent.data.detail || "Streaming request failed");
        }
      }

      if (done) break;
    }

    if (!donePayload) throw new Error("Stream ended before completion.");

    assistantMessage.refused = Boolean(donePayload.refused);
    messages.push({ role: "assistant", content: assistantMessage.content });
    turns.push({
      query: content,
      refused: assistantMessage.refused,
      retrieval: assistantMessage.retrieval,
      filled_prompt: donePayload.filled_prompt,
      messages_sent: donePayload.messages_sent,
      usage: assistantMessage.usage,
    });
    renderChat();
    renderContext();
  } catch (error) {
    messages = messages.filter((message) => message !== userMessage);
    if (assistantMessage) {
      visibleMessages = visibleMessages.filter((message) => message !== assistantMessage);
    }
    visibleMessages.push({ role: "error", content: error.message });
    renderChat();
  } finally {
    busy = false;
    updateControls();
    messageInput.focus();
  }
});

messageInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    chatForm.requestSubmit();
  }
});

clearButton.addEventListener("click", () => {
  clearChat();
  messageInput.focus();
});

loadAll().catch((error) => showAssistantError(errorMessage(error)));
renderChat();
renderContext();
