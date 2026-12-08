<template>
  <div>
    <div class="row" style="margin-bottom: 14px">
      <h2 class="grow">生图工作台（OpenAI Compatible）</h2>
      <button class="ghost" :class="{ active: mode === 'generations' }" @click="mode = 'generations'">文生图</button>
      <button class="ghost" :class="{ active: mode === 'edits' }" @click="mode = 'edits'">图生图 / 编辑</button>
    </div>

    <div class="gen-layout">
      <div class="panel">
        <label>渠道（仅 OpenAI Compatible）</label>
        <select v-model="channelId">
          <option value="" disabled>选择渠道</option>
          <option v-for="c in channels" :key="c.id" :value="c.id">{{ c.name }}</option>
        </select>

        <label>模型</label>
        <div class="row">
          <select v-model="model" class="grow" v-if="modelOptions.length">
            <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
          </select>
          <input v-model="model" class="grow" placeholder="如 dall-e-3 / gpt-image-1" />
        </div>
        <div v-if="modelOptions.length" class="muted">也可直接在右侧输入框手动输入其他模型名。</div>

        <label>Prompt</label>
        <textarea v-model="prompt" rows="4" placeholder="描述你想要的图像…"></textarea>

        <template v-if="mode === 'generations'">
          <label>size</label>
          <div class="row">
            <select v-model="size" class="grow">
              <option value="">不传（默认）</option>
              <option v-for="s in sizePresets" :key="s" :value="s">{{ s }}</option>
            </select>
            <input v-if="size === '__custom__'" v-model="sizeCustom" placeholder="1024x1024" style="width: 130px" />
          </div>
          <label>quality（留空不传）</label>
          <select v-model="quality">
            <option value="">不传</option><option>standard</option><option>hd</option>
            <option>low</option><option>medium</option><option>high</option><option>auto</option>
          </select>
          <label>style（留空不传）</label>
          <select v-model="style">
            <option value="">不传</option><option>vivid</option><option>natural</option>
          </select>
        </template>

        <template v-else>
          <label>原图（必填）</label>
          <input type="file" accept="image/*" @change="(e) => (imageFile = e.target.files[0])" />
          <label>蒙版 mask（可选，透明区域将被重绘）</label>
          <input type="file" accept="image/*" @change="(e) => (maskFile = e.target.files[0])" />
          <div v-if="sourcePreviewUrl" style="margin-top: 8px">
            <img :src="sourcePreviewUrl" style="max-width: 100%; max-height: 160px; border-radius: 8px" />
          </div>
        </template>

        <label>n</label>
        <input v-model.number="n" type="number" min="1" max="10" />
        <label>response_format</label>
        <select v-model="responseFormat">
          <option value="">不传（默认）</option><option value="url">url</option><option value="b64_json">b64_json</option>
        </select>

        <button style="width: 100%; margin-top: 14px" :disabled="generating" @click="generate">
          {{ generating ? "生成中…" : "生成" }}
        </button>
        <div v-if="genError" class="error-text" style="margin-top: 10px">{{ genError }}</div>
        <div v-if="lastMeta" class="muted" style="margin-top: 8px">
          耗时 {{ fmtMs(lastMeta.latency_ms) }} · HTTP {{ lastMeta.http_status ?? "?" }}
          <button class="small ghost" style="margin-left: 8px" @click="showRawJson = !showRawJson">原始响应</button>
        </div>
        <pre v-if="showRawJson && lastMeta" class="raw" style="margin-top: 8px">{{ JSON.stringify(lastMeta.raw_response || lastMeta.raw_error, null, 2) }}</pre>
      </div>

      <div class="panel results">
        <h3>结果</h3>
        <div v-if="resultImages.length" class="result-grid">
          <div v-for="(img, i) in resultImages" :key="i" class="result-item">
            <img :src="`/media/images/${img}`" @click="preview = img" style="cursor: zoom-in" />
            <div class="row" style="margin-top: 6px">
              <a :href="`/media/images/${img}`" download class="muted">下载原图</a>
              <span class="grow"></span>
              <button v-if="mode === 'generations'" class="small ghost" @click="useAsSource(img)">转图生图</button>
            </div>
          </div>
        </div>
        <div v-else class="muted">尚无生成结果。</div>
      </div>
    </div>

    <div class="panel" style="margin-top: 14px">
      <h3>历史记录</h3>
      <table v-if="history.length">
        <thead><tr><th>ID</th><th>模式</th><th>模型</th><th>Prompt</th><th>状态</th><th>耗时</th><th>结果</th><th>时间</th><th></th></tr></thead>
        <tbody>
          <tr v-for="t in history" :key="t.id">
            <td>{{ t.id }}</td>
            <td>{{ t.mode === "edits" ? "图生图" : "文生图" }}</td>
            <td>{{ t.model }}</td>
            <td class="muted" style="max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">{{ t.prompt }}</td>
            <td><span class="badge" :style="{ background: t.status === 'success' ? 'var(--ok)' : 'var(--err)' }">{{ t.status }}</span></td>
            <td>{{ fmtMs(t.latency_ms) }}</td>
            <td>
              <img v-for="img in t.result_images.slice(0, 3)" :key="img" :src="`/media/images/${img}`"
                style="height: 36px; border-radius: 4px; margin-right: 4px; cursor: zoom-in" @click="preview = img" />
            </td>
            <td class="muted">{{ fmtTime(t.created_at) }}</td>
            <td><button class="small danger" @click="removeTask(t)">删除</button></td>
          </tr>
        </tbody>
      </table>
      <div v-else class="muted">暂无历史。</div>
    </div>

    <div v-if="preview" class="modal-mask" @click.self="preview = null">
      <div style="max-width: 90vw; max-height: 90vh; text-align: center">
        <img :src="`/media/images/${preview}`" style="max-width: 90vw; max-height: 85vh; border-radius: 10px" />
        <div class="row" style="justify-content: center; margin-top: 10px">
          <a :href="`/media/images/${preview}`" download><button class="ghost">下载原图</button></a>
          <button @click="preview = null">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { api, fmtMs, fmtTime } from "../api.js";

const channels = ref([]);
const channelId = ref(null);
const mode = ref("generations");
const model = ref("dall-e-3");
const prompt = ref("");
const size = ref("");
const sizeCustom = ref("");
const quality = ref("");
const style = ref("");
const n = ref(1);
const responseFormat = ref("");
const imageFile = ref(null);
const maskFile = ref(null);
const generating = ref(false);
const genError = ref("");
const resultImages = ref([]);
const lastMeta = ref(null);
const showRawJson = ref(false);
const history = ref([]);
const preview = ref(null);

const sizePresets = ["256x256", "512x512", "1024x1024", "1024x1536", "1536x1024", "1792x1024", "1024x1792", "__custom__"];
const KNOWN_IMAGE_MODELS = ["dall-e-3", "dall-e-2", "gpt-image-1", "gpt-image-1-mini", "stable-diffusion-3.5-large", "flux-1.1-pro"];
const modelOptions = computed(() => []);

const sourcePreviewUrl = computed(() =>
  mode.value === "edits" && imageFile.value ? URL.createObjectURL(imageFile.value) : null
);

async function load() {
  channels.value = await api.get("/api/image/channels");
  if (!channelId.value && channels.value.length) channelId.value = channels.value[0].id;
  history.value = await api.get("/api/image/history");
}

async function generate() {
  genError.value = "";
  if (!channelId.value) { genError.value = "请选择渠道"; return; }
  if (!prompt.value.trim()) { genError.value = "请输入 prompt"; return; }
  if (!model.value.trim()) { genError.value = "请输入模型名"; return; }
  generating.value = true;
  resultImages.value = [];
  lastMeta.value = null;
  try {
    const fd = new FormData();
    fd.append("channel_id", channelId.value);
    fd.append("mode", mode.value);
    fd.append("model", model.value.trim());
    fd.append("prompt", prompt.value);
    const sizeVal = size.value === "__custom__" ? sizeCustom.value : size.value;
    if (sizeVal) fd.append("size", sizeVal);
    if (quality.value) fd.append("quality", quality.value);
    if (style.value) fd.append("style", style.value);
    if (n.value && n.value > 1) fd.append("n", String(n.value));
    if (responseFormat.value) fd.append("response_format", responseFormat.value);
    if (mode.value === "edits") {
      if (!imageFile.value) { genError.value = "图生图模式需要上传原图"; generating.value = false; return; }
      fd.append("image", imageFile.value);
      if (maskFile.value) fd.append("mask", maskFile.value);
    }
    const r = await api.postForm("/api/image/generate", fd);
    lastMeta.value = r;
    if (r.status === "success") resultImages.value = r.images || [];
    else genError.value = r.raw_error || `HTTP ${r.http_status}`;
    await load();
  } catch (e) {
    genError.value = e.message;
  } finally {
    generating.value = false;
  }
}

async function useAsSource(img) {
  // fetch image from our media endpoint and set as edit source
  try {
    const blob = await (await fetch(`/media/images/${img}`)).blob();
    imageFile.value = new File([blob], "source.png", { type: blob.type || "image/png" });
    maskFile.value = null;
    mode.value = "edits";
    prompt.value = "";
  } catch (e) {
    genError.value = String(e);
  }
}

async function removeTask(t) {
  if (!confirm(`删除任务 #${t.id}？关联图片文件将一并删除。`)) return;
  await api.del(`/api/image/tasks/${t.id}`);
  await load();
}

onMounted(load);
</script>

<style scoped>
.gen-layout { display: grid; grid-template-columns: 360px 1fr; gap: 14px; align-items: start; }
label { margin-top: 10px; }
select, input, textarea { width: 100%; }
.row select, .row input { width: auto; }
.row .grow { width: 100%; }
.results { min-height: 300px; }
.result-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; }
.result-item img { width: 100%; border-radius: 8px; display: block; }
.modal-mask { position: fixed; inset: 0; background: rgba(0,0,0,.7); display: flex; align-items: center; justify-content: center; z-index: 60; }
button.ghost.active { border-color: var(--accent); color: var(--accent); }
</style>
