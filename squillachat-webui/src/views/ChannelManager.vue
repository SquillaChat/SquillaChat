<template>
  <div>
    <div class="row" style="margin-bottom: 14px">
      <h2 class="grow">渠道管理</h2>
      <button @click="openCreate">+ 新建渠道</button>
    </div>
    <div v-if="error" class="error-text">{{ error }}</div>
    <div class="panel" style="overflow-x: auto">
      <table v-if="channels.length">
        <thead>
          <tr><th>名称</th><th>协议</th><th>Base URL</th><th>Key</th><th>启用</th><th>自动巡检</th><th>间隔</th><th>关注模型</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="c in channels" :key="c.id">
            <td>{{ c.name }}</td>
            <td><span class="badge" :style="{ background: c.protocol === 'anthropic' ? '#d97706' : '#10b981' }">{{ c.protocol }}</span></td>
            <td class="muted" style="max-width: 260px; overflow: hidden; text-overflow: ellipsis">{{ c.base_url }}</td>
            <td>{{ c.has_api_key ? "已配置" : "—" }}</td>
            <td><input type="checkbox" class="checkbox" :checked="!!c.enabled" @change="toggle(c, 'enabled', $event)" /></td>
            <td><input type="checkbox" class="checkbox" :checked="!!c.poll_enabled" @change="toggle(c, 'poll_enabled', $event)" /></td>
            <td>
              <select :value="c.poll_interval_sec" @change="toggle(c, 'poll_interval_sec', $event)">
                <option :value="300">5m</option><option :value="900">15m</option>
                <option :value="1800">30m</option><option :value="3600">1h</option>
              </select>
            </td>
            <td class="muted">{{ (c.watched_models || []).join(", ") || "—" }}</td>
            <td class="row">
              <button class="small ghost" @click="edit(c)">编辑</button>
              <button class="small ghost" @click="checkModels(c)">拉取模型</button>
              <button class="small danger" @click="remove(c)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else class="muted">尚无渠道，点击右上角新建。支持 OpenAI Compatible 与 Anthropic Compatible 两种协议。</div>
    </div>

    <div v-if="modelsInfo" class="panel" style="margin-top: 14px">
      <h3>模型列表 — {{ modelsInfo.name }} <span class="badge" :style="{ background: modelsInfo.color }">{{ modelsInfo.status }}</span> <span class="muted">{{ modelsInfo.latency_ms }} ms · {{ modelsInfo.model_ids.length }} 个模型</span></h3>
      <div class="row" style="flex-wrap: wrap; gap: 6px">
        <span v-for="m in modelsInfo.model_ids" :key="m" class="muted" style="background: var(--panel2); padding: 2px 8px; border-radius: 6px">{{ m }}</span>
      </div>
      <div v-if="modelsInfo.raw_error" class="error-text">{{ modelsInfo.raw_error }}</div>
    </div>

    <div v-if="showForm" class="modal-mask" @click.self="showForm = false">
      <div class="modal panel">
        <h3>{{ form.id ? "编辑渠道" : "新建渠道" }}</h3>
        <label>名称</label>
        <input v-model="form.name" placeholder="my-openai-provider" />
        <label>协议类型</label>
        <select v-model="form.protocol">
          <option value="openai">OpenAI Compatible</option>
          <option value="anthropic">Anthropic Compatible</option>
        </select>
        <label>Base URL（自动规范化尾部斜杠，无需带 /v1）</label>
        <input v-model="form.base_url" placeholder="https://api.openai.com" />
        <label>API Key（留空则不修改）</label>
        <input v-model="form.api_key" type="password" placeholder="sk-..." />
        <label v-if="form.protocol === 'anthropic'">anthropic-version</label>
        <input v-if="form.protocol === 'anthropic'" v-model="form.anthropic_version" placeholder="2023-06-01" />
        <label>自定义额外 Headers（JSON，可选）</label>
        <textarea v-model="form.extra_headers" rows="2" placeholder='{"X-Team": "abc"}'></textarea>
        <label>关注模型列表（逗号分隔，用于探活命中率统计）</label>
        <input v-model="form.watched" placeholder="gpt-4o, gpt-4o-mini" />
        <label>轮询间隔（自动巡检启用时生效）</label>
        <select v-model="form.poll_interval_sec">
          <option :value="300">5 分钟</option><option :value="900">15 分钟</option>
          <option :value="1800">30 分钟</option><option :value="3600">1 小时</option>
        </select>
        <div class="row" style="margin-top: 8px">
          <label style="margin: 0"><input type="checkbox" class="checkbox" v-model="form.enabled" /> 启用渠道</label>
          <label style="margin: 0"><input type="checkbox" class="checkbox" v-model="form.poll_enabled" /> 纳入定时巡检</label>
        </div>
        <div class="row" style="margin-top: 14px; justify-content: flex-end">
          <button class="ghost" @click="showForm = false">取消</button>
          <button @click="save">保存</button>
        </div>
        <div v-if="formError" class="error-text">{{ formError }}</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref } from "vue";
import { api } from "../api.js";

const channels = ref([]);
const error = ref("");
const showForm = ref(false);
const formError = ref("");
const modelsInfo = ref(null);
const form = ref(defaultForm());

function defaultForm() {
  return {
    id: null, name: "", protocol: "openai", base_url: "", api_key: "",
    anthropic_version: "2023-06-01", extra_headers: "{}", watched: "",
    poll_interval_sec: 900, enabled: true, poll_enabled: false,
  };
}

async function load() {
  error.value = "";
  try {
    channels.value = await api.get("/api/channels");
  } catch (e) {
    error.value = e.message;
  }
}

function openCreate() {
  form.value = defaultForm();
  formError.value = "";
  showForm.value = true;
}

function edit(c) {
  form.value = {
    id: c.id, name: c.name, protocol: c.protocol, base_url: c.base_url, api_key: "",
    anthropic_version: c.anthropic_version || "2023-06-01",
    extra_headers: JSON.stringify(c.extra_headers || {}, null, 0),
    watched: (c.watched_models || []).join(", "),
    poll_interval_sec: c.poll_interval_sec, enabled: !!c.enabled, poll_enabled: !!c.poll_enabled,
  };
  formError.value = "";
  showForm.value = true;
}

async function save() {
  formError.value = "";
  let headers = {};
  try {
    headers = form.value.extra_headers.trim() ? JSON.parse(form.value.extra_headers) : {};
  } catch {
    formError.value = "额外 Headers 不是合法 JSON";
    return;
  }
  const body = {
    name: form.value.name,
    protocol: form.value.protocol,
    base_url: form.value.base_url,
    extra_headers: headers,
    watched_models: form.value.watched.split(",").map((s) => s.trim()).filter(Boolean),
    poll_interval_sec: Number(form.value.poll_interval_sec),
    enabled: !!form.value.enabled,
    poll_enabled: !!form.value.poll_enabled,
    anthropic_version: form.value.anthropic_version,
  };
  if (form.value.api_key) body.api_key = form.value.api_key;
  try {
    if (form.value.id) await api.patch(`/api/channels/${form.value.id}`, body);
    else await api.post("/api/channels", body);
    showForm.value = false;
    await load();
  } catch (e) {
    formError.value = e.message;
  }
}

async function toggle(c, key, ev) {
  const value = ev.target.type === "checkbox" ? ev.target.checked : ev.target.value;
  try {
    await api.patch(`/api/channels/${c.id}`, { [key]: value });
    await load();
  } catch (e) {
    error.value = e.message;
    await load();
  }
}

async function remove(c) {
  if (!confirm(`删除渠道「${c.name}」？其历史探活记录将一并删除。`)) return;
  try {
    await api.del(`/api/channels/${c.id}`);
    await load();
  } catch (e) {
    error.value = e.message;
  }
}

async function checkModels(c) {
  modelsInfo.value = null;
  try {
    const r = await api.get(`/api/channels/${c.id}/models`);
    const colors = { UP: "#22c55e", AUTH_ERROR: "#ef4444", NOT_FOUND: "#f59e0b", RATE_LIMITED: "#f97316", SERVER_ERROR: "#dc2626", TIMEOUT: "#a855f7", NETWORK_ERROR: "#64748b" };
    modelsInfo.value = { ...r, name: c.name, color: colors[r.status] || "#64748b" };
  } catch (e) {
    modelsInfo.value = { name: c.name, status: "ERROR", color: "#ef4444", model_ids: [], latency_ms: null, raw_error: e.message };
  }
}

onMounted(load);
</script>

<style scoped>
.modal-mask {
  position: fixed; inset: 0; background: rgba(0,0,0,.55);
  display: flex; align-items: center; justify-content: center; z-index: 50;
}
.modal { width: 480px; max-height: 86vh; overflow: auto; }
.modal label { margin-top: 10px; }
</style>
