<template>
  <div class="chat-layout">
    <!-- session list -->
    <aside class="sessions panel">
      <div class="row" style="margin-bottom: 10px">
        <h3 class="grow" style="margin: 0">会话</h3>
        <button class="small" @click="newSession">+ 新建</button>
      </div>
      <div
        v-for="s in sessions"
        :key="s.id"
        :class="['sess-item', { active: s.id === activeId }]"
        @click="selectSession(s.id)"
      >
        <div class="sess-title">{{ s.title }}</div>
        <div class="muted">{{ s.model || "未设置模型" }}</div>
      </div>
      <div v-if="!sessions.length" class="muted">暂无会话，点击「新建」开始。上下文严格按会话隔离，无长期记忆。</div>
    </aside>

    <!-- chat area -->
    <section class="chat-main" v-if="active">
      <div class="panel chat-header">
        <div class="row">
          <input v-model="active.title" class="grow" @change="saveSession" style="background: transparent; border: 0; font-size: 15px; font-weight: 600" />
          <button class="small ghost" @click="clearMessages">清空会话</button>
          <button class="small danger" @click="deleteSession">删除会话</button>
        </div>
        <div class="row" style="margin-top: 10px; flex-wrap: wrap">
          <select v-model="active.channel_id" @change="saveSession">
            <option value="" disabled>选择渠道</option>
            <option v-for="c in channels" :key="c.id" :value="c.id">{{ c.name }} ({{ c.protocol }})</option>
          </select>
          <input v-model="active.model" placeholder="模型名，如 gpt-4o / claude-sonnet-4" @change="saveSession" style="width: 220px" />
          <button class="small ghost" @click="showParams = !showParams">参数</button>
        </div>
        <div v-if="showParams" class="row" style="margin-top: 8px; flex-wrap: wrap">
          <label style="margin: 0">system<br /><textarea v-model="active.system_prompt" rows="2" style="width: 300px" @change="saveSession"></textarea></label>
          <label>temperature<br /><input v-model="active.params.temperature" style="width: 80px" @change="saveSession" placeholder="留空默认" /></label>
          <label>top_p<br /><input v-model="active.params.top_p" style="width: 80px" @change="saveSession" placeholder="留空默认" /></label>
          <label>max_tokens<br /><input v-model="active.params.max_tokens" style="width: 90px" @change="saveSession" placeholder="留空默认" /></label>
          <label style="margin-top: 18px"><input type="checkbox" class="checkbox" v-model="active.params.stream" @change="saveSession" /> 流式</label>
        </div>
      </div>

      <div class="messages" ref="msgBox">
        <div v-for="m in messages" :key="m.id ?? m._tmp" :class="['msg', m.role]">
          <div class="msg-head">
            <b>{{ m.role === "user" ? "我" : "助手" }}</b>
            <span v-if="m.usage && (m.usage.total_tokens || m.usage.output_tokens)" class="muted">
              · tokens: {{ m.usage.prompt_tokens ?? m.usage.input_tokens ?? "?" }} 入 / {{ m.usage.completion_tokens ?? m.usage.output_tokens ?? "?" }} 出
            </span>
            <span v-if="m.latency_ms" class="muted">· {{ fmtMs(m.latency_ms) }}</span>
            <span v-if="m.ttft_ms" class="muted">· TTFT {{ fmtMs(m.ttft_ms) }}</span>
            <span class="grow"></span>
            <button class="small ghost" @click="copyMsg(m)">复制</button>
            <button v-if="m.role === 'user'" class="small ghost" @click="editResend(m)">编辑重发</button>
            <button class="small ghost" @click="deleteMsg(m)">删除</button>
          </div>
          <div v-if="m.reasoning_text && (m._reasoningOpen || !m._done)" class="reasoning">
            <div class="muted" style="cursor: pointer" @click="m._reasoningOpen = !m._reasoningOpen">
              🧠 推理过程 {{ m._reasoningOpen ? "（点击折叠）" : "" }}
            </div>
            <div v-if="m._reasoningOpen" class="reasoning-body">{{ m.reasoning_text }}</div>
          </div>
          <div v-else-if="m.reasoning_text && m._done" class="muted" style="cursor: pointer; font-size: 12px" @click="m._reasoningOpen = true">
            🧠 查看推理过程
          </div>
          <div v-if="m.attachments && m.attachments.length" class="muted" style="margin: 4px 0">
            附件: {{ m.attachments.map((a) => a.name || (a.kind === "image" ? "图片" : "文件")).join(", ") }}
          </div>
          <div class="msg-body" v-html="renderMd(m.content_text)"></div>
          <div v-if="m._upstreamError" class="error-text">上游错误: {{ m._upstreamError }}</div>
        </div>
        <div v-if="!messages.length" class="muted" style="padding: 30px; text-align: center">
          发送消息开始对话。支持图片直传与文档解析注入（PDF/DOCX/XLSX/PPTX/TXT/MD/CSV/代码文件）。
        </div>
      </div>

      <div v-if="pendingFiles.length" class="row" style="flex-wrap: wrap; margin-bottom: 8px">
        <span v-for="(f, i) in pendingFiles" :key="i" class="badge" style="background: var(--panel2); color: var(--muted)">
          {{ f.name }} <a style="cursor: pointer; margin-left: 4px" @click="pendingFiles.splice(i, 1)">✕</a>
        </span>
      </div>
      <div class="composer panel">
        <textarea
          v-model="input"
          rows="3"
          placeholder="输入消息… Enter 发送 / Shift+Enter 换行"
          @keydown.enter.exact.prevent="send"
        ></textarea>
        <div class="row" style="margin-top: 8px">
          <input type="file" multiple ref="fileInput" style="display: none" @change="onFiles" />
          <button class="small ghost" @click="fileInput.click()">📎 附件</button>
          <span class="muted">图片: PNG/JPEG/WebP/GIF · 文档: PDF/DOCX/XLSX/PPTX/TXT/MD/CSV/代码</span>
          <span class="grow"></span>
          <button :disabled="sending || (!input.trim() && !pendingFiles.length)" @click="send">
            {{ sending ? "生成中…" : "发送" }}
          </button>
        </div>
      </div>
    </section>
    <section v-else class="chat-main" style="display: flex; align-items: center; justify-content: center">
      <div class="muted">创建或选择一个会话开始。每个会话独立维护渠道、模型与参数，上下文互不共享。</div>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from "vue";
import { api, fmtMs, authFetch } from "../api.js";
import { marked } from "marked";

const sessions = ref([]);
const channels = ref([]);
const activeId = ref(null);
const messages = ref([]);
const input = ref("");
const pendingFiles = ref([]);
const sending = ref(false);
const showParams = ref(false);
const msgBox = ref(null);
const fileInput = ref(null);
const editingMsgId = ref(null);

const active = computed(() => sessions.value.find((s) => s.id === activeId.value));

function renderMd(text) {
  if (!text) return "";
  try {
    return marked.parse(text, { breaks: true });
  } catch {
    return text;
  }
}

async function loadSessions() {
  sessions.value = await api.get("/api/sessions");
  sessions.value.forEach((s) => {
    if (!s.params) s.params = {};
    if (s.params.stream === undefined) s.params.stream = true;
  });
}

async function loadChannels() {
  channels.value = await api.get("/api/channels");
}

async function newSession() {
  const s = await api.post("/api/sessions", {
    title: "新会话 " + new Date().toLocaleTimeString(),
    params: { stream: true },
  });
  await loadSessions();
  await selectSession(s.id);
}

async function selectSession(id) {
  activeId.value = id;
  const data = await api.get(`/api/sessions/${id}`);
  messages.value = data.messages.map((m) => ({ ...m, _done: true, _reasoningOpen: false }));
  const s = sessions.value.find((x) => x.id === id);
  if (s) {
    s.title = data.session.title;
    s.channel_id = data.session.channel_id;
    s.model = data.session.model;
    s.system_prompt = data.session.system_prompt;
    s.params = data.session.params || { stream: true };
  }
  scrollBottom();
}

async function saveSession() {
  if (!active.value) return;
  const s = active.value;
  const body = {
    title: s.title, channel_id: s.channel_id || null, model: s.model,
    system_prompt: s.system_prompt, params: s.params,
  };
  await api.patch(`/api/sessions/${s.id}`, body);
  await loadSessions();
}

async function deleteSession() {
  if (!confirm("删除该会话及其全部消息？")) return;
  await api.del(`/api/sessions/${activeId.value}`);
  activeId.value = null;
  messages.value = [];
  await loadSessions();
}

async function clearMessages() {
  if (!confirm("清空当前会话全部消息？")) return;
  await api.del(`/api/sessions/${activeId.value}/messages`);
  messages.value = [];
}

function onFiles(ev) {
  for (const f of ev.target.files) pendingFiles.value.push(f);
  ev.target.value = "";
}

function scrollBottom() {
  nextTick(() => {
    if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight;
  });
}

function copyMsg(m) {
  navigator.clipboard.writeText(m.content_text || "").catch(() => {});
}

async function editResend(m) {
  input.value = m.content_text || "";
  editingMsgId.value = m.id;
  // truncate this message and everything after
  await api.del(`/api/sessions/${activeId.value}/truncate/${m.id}`);
  const idx = messages.value.findIndex((x) => x.id === m.id);
  if (idx >= 0) messages.value = messages.value.slice(0, idx);
}

async function deleteMsg(m) {
  if (m.id) await api.del(`/api/sessions/${activeId.value}/messages/${m.id}`);
  messages.value = messages.value.filter((x) => x !== m && x.id !== m.id);
}

async function send() {
  const text = input.value.trim();
  if ((!text && !pendingFiles.value.length) || !active.value) return;
  if (!active.value.channel_id || !active.value.model) {
    alert("请先为会话选择渠道与模型");
    return;
  }
  sending.value = true;
  const tmpMsg = { role: "user", content_text: text, attachments: pendingFiles.value.map((f) => ({ kind: "file", name: f.name })), _tmp: Date.now(), _done: true };
  messages.value.push(tmpMsg);
  const assistantMsg = { role: "assistant", content_text: "", reasoning_text: "", _tmp: Date.now() + 1, _reasoningOpen: true, _done: false };
  messages.value.push(assistantMsg);
  input.value = "";
  const files = pendingFiles.value;
  pendingFiles.value = [];
  scrollBottom();

  try {
    const fd = new FormData();
    fd.append("text", text);
    files.forEach((f) => fd.append("files", f));
    const resp = await authFetch(`/api/sessions/${activeId.value}/send`, { method: "POST", body: fd });
    if (!resp.ok) {
      const t = await resp.text();
      assistantMsg._upstreamError = `HTTP ${resp.status}: ${t.slice(0, 300)}`;
      assistantMsg._done = true;
      sending.value = false;
      return;
    }
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") continue;
        let evt;
        try { evt = JSON.parse(payload); } catch { continue; }
        if (evt.type === "user_saved") {
          tmpMsg.id = evt.id;
          tmpMsg.attachments = evt.attachments || tmpMsg.attachments;
        } else if (evt.type === "text") {
          assistantMsg.content_text += evt.text;
        } else if (evt.type === "reasoning") {
          assistantMsg.reasoning_text += evt.text;
        } else if (evt.type === "upstream_error") {
          assistantMsg._upstreamError = `HTTP ${evt.http_status}: ${evt.body}`;
        } else if (evt.type === "error") {
          assistantMsg._upstreamError = evt.message;
        } else if (evt.type === "done") {
          assistantMsg.id = evt.id;
          assistantMsg.latency_ms = evt.latency_ms;
          assistantMsg.ttft_ms = evt.ttft_ms;
          assistantMsg.usage = evt.usage || {};
          assistantMsg._done = true;
          assistantMsg._reasoningOpen = false;
        }
        scrollBottom();
      }
    }
  } catch (e) {
    assistantMsg._upstreamError = String(e);
  } finally {
    assistantMsg._done = true;
    sending.value = false;
    scrollBottom();
  }
}

onMounted(async () => {
  await Promise.all([loadSessions(), loadChannels()]);
});
</script>

<style scoped>
.chat-layout { display: flex; gap: 14px; height: calc(100vh - 40px); }
.sessions { width: 240px; overflow: auto; flex-shrink: 0; }
.sess-item { padding: 8px 10px; border-radius: 8px; cursor: pointer; margin-bottom: 4px; }
.sess-item:hover { background: var(--panel2); }
.sess-item.active { background: var(--accent); }
.sess-item.active .muted { color: rgba(255,255,255,.7); }
.sess-title { font-weight: 600; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chat-main { flex: 1; display: flex; flex-direction: column; min-width: 0; gap: 10px; }
.chat-header { flex-shrink: 0; }
.messages { flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; padding: 4px; }
.msg { background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
.msg.user { border-left: 3px solid var(--accent); }
.msg.assistant { border-left: 3px solid var(--ok); }
.msg-head { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; }
.reasoning { background: var(--panel2); border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; }
.reasoning-body { white-space: pre-wrap; font-size: 12px; color: var(--muted); margin-top: 6px; max-height: 240px; overflow: auto; }
.msg-body :deep(p) { margin: 6px 0; }
.msg-body :deep(pre) { background: #0b1220; padding: 10px; border-radius: 8px; overflow: auto; font-size: 12px; }
.msg-body :deep(code) { background: #0b1220; padding: 1px 5px; border-radius: 4px; font-size: 12px; }
.msg-body :deep(pre code) { padding: 0; background: transparent; }
.msg-body :deep(table) { border-collapse: collapse; }
.msg-body :deep(th), .msg-body :deep(td) { border: 1px solid var(--border); padding: 4px 8px; }
.composer { flex-shrink: 0; }
.composer textarea { width: 100%; }
</style>
