const chatLog = document.querySelector("#chatLog");
const chatForm = document.querySelector("#chatForm");
const messageInput = document.querySelector("#messageInput");
const sendButton = document.querySelector("#sendButton");
const clearButton = document.querySelector("#clearButton");
const contextView = document.querySelector("#contextView");
const usageSummary = document.querySelector("#usageSummary");
const assistantSelect = document.querySelector("#assistantSelect");
const assistantForm = document.querySelector("#assistantForm");
const assistantName = document.querySelector("#assistantName");
const systemPrompt = document.querySelector("#systemPrompt");
const promptTemplate = document.querySelector("#promptTemplate");
const deleteAssistantButton = document.querySelector("#deleteAssistantButton");
const documentInput = document.querySelector("#documentInput");
const documentStatus = document.querySelector("#documentStatus");
const assistantError = document.querySelector("#assistantError");

let assistants = [];
let selectedAssistantId = localStorage.getItem("easy-assistant:selectedAssistantId") || "";
let messages = [];
let visibleMessages = [];
let turns = [];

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

function selectedAssistant() {
  return assistants.find((assistant) => assistant.id === selectedAssistantId) || null;
}

function formatBytes(bytes) {
  return bytes < 1024 ? `${bytes} B` : `${Math.round(bytes / 1024)} KB`;
}

function showAssistantError(message) {
  assistantError.textContent = message;
}

function renderAssistants() {
  assistantSelect.innerHTML = assistants.length
    ? assistants.map((assistant) => `<option value="${escapeHtml(assistant.id)}">${escapeHtml(assistant.name)}</option>`).join("")
    : '<option value="">No assistants yet</option>';

  if (!assistants.some((assistant) => assistant.id === selectedAssistantId)) {
    selectedAssistantId = assistants[0]?.id || "";
  }
  assistantSelect.value = selectedAssistantId;
  localStorage.setItem("easy-assistant:selectedAssistantId", selectedAssistantId);

  const assistant = selectedAssistant();
  deleteAssistantButton.disabled = !assistant;
  documentInput.disabled = !assistant;
  sendButton.disabled = !assistant;
  messageInput.disabled = !assistant;

  if (!assistant) {
    documentStatus.textContent = "No assistant selected.";
  } else if (assistant.document) {
    documentStatus.textContent = `Document: ${assistant.document.filename} (${formatBytes(assistant.document.size)})`;
  } else {
    documentStatus.textContent = "No document uploaded. Empty context will be used.";
  }
}

function renderChat() {
  if (visibleMessages.length === 0) {
    chatLog.innerHTML = '<div class="empty-state">Create or select an assistant, then ask a question.</div>';
    return;
  }

  chatLog.innerHTML = visibleMessages
    .map(
      (message) => `
        <article class="message ${message.role}">
          <div class="message-label">${message.role}</div>
          <div class="bubble">${renderMarkdown(message.content || "")}</div>
        </article>
      `,
    )
    .join("");
  chatLog.scrollTop = chatLog.scrollHeight;
}

function renderContext() {
  contextView.textContent = JSON.stringify(turns, null, 2);
  const latestUsage = turns.at(-1)?.usage;
  if (!latestUsage) {
    usageSummary.textContent = turns.length === 0 ? "No requests yet." : "No token usage returned.";
    return;
  }

  usageSummary.textContent = [
    `Prompt: ${latestUsage.prompt_tokens ?? "?"}`,
    `Completion: ${latestUsage.completion_tokens ?? "?"}`,
    `Total: ${latestUsage.total_tokens ?? "?"}`,
  ].join(" | ");
}

function setLoading(isLoading) {
  sendButton.disabled = isLoading || !selectedAssistant();
  messageInput.disabled = isLoading || !selectedAssistant();
  assistantSelect.disabled = isLoading;
  deleteAssistantButton.disabled = isLoading || !selectedAssistant();
  documentInput.disabled = isLoading || !selectedAssistant();
  sendButton.textContent = isLoading ? "Sending..." : "Send";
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

async function loadAssistants() {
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
      }),
    });
    assistants.push(assistant);
    selectedAssistantId = assistant.id;
    assistantForm.reset();
    promptTemplate.value = "Use this context:\n{context}\n\nAnswer this question:\n{user_input}";
    clearChat();
    renderAssistants();
  } catch (error) {
    showAssistantError(error.message);
  }
});

assistantSelect.addEventListener("change", () => {
  selectedAssistantId = assistantSelect.value;
  localStorage.setItem("easy-assistant:selectedAssistantId", selectedAssistantId);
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
    showAssistantError(error.message);
  }
});

documentInput.addEventListener("change", async () => {
  const assistant = selectedAssistant();
  const file = documentInput.files[0];
  if (!assistant || !file) return;
  showAssistantError("");

  const formData = new FormData();
  formData.append("file", file);

  try {
    const updated = await apiJson(`/api/assistants/${assistant.id}/document`, {
      method: "POST",
      body: formData,
    });
    assistants = assistants.map((item) => (item.id === updated.id ? updated : item));
    renderAssistants();
  } catch (error) {
    showAssistantError(error.message);
  } finally {
    documentInput.value = "";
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
  setLoading(true);

  let assistantMessage;

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ assistant_id: assistant.id, messages }),
    });

    if (!response.ok) {
      const responseText = await response.text();
      throw new Error(`HTTP ${response.status}: ${responseText || response.statusText}`);
    }

    assistantMessage = { role: "assistant", content: "" };
    visibleMessages.push(assistantMessage);
    renderChat();

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let usage = null;
    let donePayload = null;

    while (true) {
      const { value, done } = await reader.read();
      buffer += done ? decoder.decode() : decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop();

      for (const frame of frames) {
        if (!frame.trim()) continue;
        const streamEvent = parseSseFrame(frame);

        if (streamEvent.event === "token") {
          assistantMessage.content += streamEvent.data.content || "";
          renderChat();
        } else if (streamEvent.event === "usage") {
          usage = streamEvent.data;
        } else if (streamEvent.event === "done") {
          donePayload = streamEvent.data;
        } else if (streamEvent.event === "error") {
          throw new Error(streamEvent.data.detail || "Streaming request failed");
        }
      }

      if (done) break;
    }

    if (!donePayload) throw new Error("Stream ended before completion.");

    messages.push({ role: "assistant", content: assistantMessage.content });
    turns.push({
      assistant_id: assistant.id,
      filled_prompt: donePayload.filled_prompt,
      messages_sent: donePayload.messages_sent,
      usage,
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
    setLoading(false);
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

loadAssistants().catch((error) => showAssistantError(error.message));
renderChat();
renderContext();
