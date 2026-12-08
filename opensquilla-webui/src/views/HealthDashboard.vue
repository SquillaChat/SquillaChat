<template>
  <div>
    <div class="row" style="margin-bottom: 14px">
      <h2 class="grow">可用性测试台（零费用 · 仅调用 GET /models）</h2>
      <span class="muted">并发</span>
      <input v-model.number="concurrency" type="number" min="1" max="50" style="width: 70px" />
      <span class="muted">超时(s)</span>
      <input v-model.number="timeoutSec" type="number" min="1" max="120" style="width: 70px" />
      <button :disabled="probing" @click="probeAll">{{ probing ? "检活中…" : "一键全量检活" }}</button>
      <button class="ghost" :disabled="probing || !checkedIds.length" @click="probeChecked">检活勾选 ({{ checkedIds.length }})</button>
      <button class="ghost" :disabled="probing || !failedIds.length" @click="probeFailed">重试失败 ({{ failedIds.length }})</button>
    </div>

    <div class="cards">
      <div class="panel card">
        <div class="muted">可用渠道 / 总数</div>
        <div class="big">{{ overview.channels_up ?? 0 }} <span class="muted">/ {{ overview.channels_total ?? 0 }}</span></div>
      </div>
      <div class="panel card">
        <div class="muted">最近一轮平均延迟 (UP)</div>
        <div class="big">{{ overview.avg_latency_ms != null ? overview.avg_latency_ms + " ms" : "—" }}</div>
      </div>
      <div class="panel card">
        <div class="muted">24h 可用率</div>
        <div class="big">{{ overview.availability_rate != null ? overview.availability_rate + "%" : "—" }}</div>
      </div>
      <div class="panel card">
        <div class="muted">异常渠道</div>
        <div class="big" :style="{ color: abnormal.length ? 'var(--err)' : 'var(--ok)' }">{{ abnormal.length }}</div>
      </div>
    </div>

    <div class="panel" style="margin-top: 14px">
      <table>
        <thead>
          <tr><th style="width: 34px"><input type="checkbox" class="checkbox" :checked="allChecked" @change="toggleAll" /></th>
          <th>渠道</th><th>最近状态</th><th>HTTP</th><th>延迟</th><th>模型数</th><th>关注命中率</th><th>检查时间</th><th>详情</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.id" :class="{ abnormal: row.abnormal }">
            <td><input type="checkbox" class="checkbox" v-model="row.checked" /></td>
            <td>{{ row.name }}</td>
            <td><span class="badge" :style="{ background: row.color }">{{ row.status || "从未检活" }}</span></td>
            <td>{{ row.http_status ?? "—" }}</td>
            <td>{{ row.latency_ms != null ? row.latency_ms + " ms" : "—" }}</td>
            <td>{{ row.model_count ?? "—" }}</td>
            <td>{{ row.missText }}</td>
            <td class="muted">{{ fmtTime(row.checked_at) }}</td>
            <td><button v-if="row.raw_error" class="small ghost" @click="showRaw(row)">原始响应</button></td>
          </tr>
        </tbody>
      </table>
      <div v-if="!rows.length" class="muted" style="padding: 10px">尚无数据，请先在渠道管理中添加渠道。</div>
    </div>

    <div class="panel" style="margin-top: 14px">
      <div class="row" style="margin-bottom: 10px">
        <h3 class="grow" style="margin: 0">趋势（近 24h / 7d 可用率与延迟）</h3>
        <select v-model="trendChannel">
          <option v-for="row in rows" :key="row.id" :value="row.id">{{ row.name }}</option>
        </select>
        <select v-model="trendWindow">
          <option value="24h">近 24h</option>
          <option value="7d">近 7 天</option>
        </select>
        <button class="ghost" @click="loadTrend">刷新</button>
      </div>
      <svg v-if="trend.length > 1" :viewBox="`0 0 700 220`" style="width: 100%; height: 240px">
        <polyline :points="latencyPoints" fill="none" stroke="#6366f1" stroke-width="2" />
        <polyline :points="availPoints" fill="none" stroke="#22c55e" stroke-width="2" />
        <circle v-for="(p, i) in badPoints" :key="i" :cx="p.x" :cy="p.y" r="4" fill="#ef4444"
          style="cursor: pointer" @click="showRaw(p.record)" />
        <text x="8" y="16" fill="#94a3b8" font-size="11">延迟 ms（紫） / 可用率 %（绿 0-1 ×100 缩放到底部）</text>
      </svg>
      <div v-else class="muted">该渠道暂无足够历史数据。</div>
      <div class="muted">点击红色异常点可查看当次原始错误。绿色折线基于窗口内逐次 UP=100% 统计。</div>
    </div>

    <div v-if="rawView" class="modal-mask" @click.self="rawView = null">
      <div class="panel modal">
        <h3>原始错误 — {{ rawView.status }} @ {{ fmtTime(rawView.checked_at) }}</h3>
        <pre class="raw">{{ rawView.raw_error }}</pre>
        <div class="row" style="justify-content: flex-end; margin-top: 10px">
          <button @click="rawView = null">关闭</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { api, STATUS_COLORS, fmtTime } from "../api.js";

const channels = ref([]);
const latest = ref([]);
const overview = ref({});
const checked = ref({});
const probing = ref(false);
const concurrency = ref(5);
const timeoutSec = ref(10);
const rawView = ref(null);
const trendChannel = ref(null);
const trendWindow = ref("24h");
const trend = ref([]);

const rows = computed(() =>
  channels.value.map((c) => {
    const l = latest.value.find((x) => x.channel_id === c.id) || {};
    const missing = l.missing_models || [];
    const watched = c.watched_models || [];
    const hit = watched.length ? `${watched.length - missing.length}/${watched.length}` : "—";
    return {
      ...c, ...l,
      checked: checked.value[c.id] ?? false,
      color: STATUS_COLORS[l.status] || "#475569",
      abnormal: !!l.status && l.status !== "UP",
      missText: missing.length ? `缺 ${missing.length}: ${missing.slice(0, 3).join(", ")}` : hit,
    };
  })
);

const checkedIds = computed(() => rows.value.filter((r) => r.checked).map((r) => r.id));
const failedIds = computed(() => rows.value.filter((r) => r.abnormal).map((r) => r.id));
const allChecked = computed(() => rows.value.length > 0 && rows.value.every((r) => r.checked));
const abnormal = computed(() => rows.value.filter((r) => r.abnormal));

function toggleAll(ev) {
  rows.value.forEach((r) => (checked.value[r.id] = ev.target.checked));
}

async function loadOverview() {
  overview.value = await api.get("/api/health/overview");
  latest.value = overview.value.latest || [];
}

async function load() {
  channels.value = await api.get("/api/channels");
  await loadOverview();
  if (!trendChannel.value && channels.value.length) trendChannel.value = channels.value[0].id;
  await loadTrend();
}

async function probe(ids) {
  probing.value = true;
  try {
    const body = { channel_ids: ids && ids.length ? ids : null, concurrency: concurrency.value, timeout_sec: timeoutSec.value };
    const results = await api.post("/api/probe", body);
    // refresh latest from history
    await load();
    if (results && results.length) {
      for (const r of results) {
        const l = latest.value.find((x) => x.channel_id === r.channel_id);
        if (l) Object.assign(l, r);
      }
    }
  } finally {
    probing.value = false;
  }
}

const probeAll = () => probe(null);
const probeChecked = () => probe(checkedIds.value);
const probeFailed = () => probe(failedIds.value);

function showRaw(row) {
  rawView.value = row;
}

async function loadTrend() {
  if (!trendChannel.value) return;
  trend.value = await api.get(`/api/health/history?channel_id=${trendChannel.value}&window=${trendWindow.value}`);
}

const latencyPoints = computed(() => points(trend.value.map((t) => t.latency_ms ?? 0), 20, 200));
const availPoints = computed(() => {
  let ups = 0, total = 0;
  return points(trend.value.map((t) => { total++; if (t.status === "UP") ups++; return (ups / total) * 100; }), 20, 200);
});
const badPoints = computed(() => {
  const pts = trend.value.map((t, i) => ({ record: t, x: 20 + (660 * i) / Math.max(1, trend.value.length - 1) }));
  return pts.filter((p) => p.record.status !== "UP" && p.record.status)
    .map((p, i) => ({ ...p, y: 110 + (i % 5) * 8 }));
});

function points(values, x0, yMax, height = 200) {
  if (!values.length) return "";
  const max = Math.max(...values, 1);
  return values.map((v, i) => {
    const x = x0 + (660 * i) / Math.max(1, values.length - 1);
    const y = yMax + height - (v / max) * height;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
}

onMounted(async () => {
  await load();
  setInterval(() => { loadOverview().catch(() => {}); }, 30000);
});
</script>

<style scoped>
.cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
.card .big { font-size: 26px; font-weight: 700; margin-top: 6px; }
tr.abnormal td { background: rgba(239, 68, 68, 0.08); }
.modal-mask { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; align-items: center; justify-content: center; z-index: 50; }
.modal { width: 620px; max-height: 80vh; overflow: auto; }
</style>
