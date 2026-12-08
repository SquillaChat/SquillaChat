<template>
  <div v-if="authed" class="app-shell">
    <aside class="sidebar">
      <div class="brand">🦑 SquillaChat</div>
      <nav>
        <button
          v-for="t in tabs"
          :key="t.id"
          :class="['nav-btn', { active: view === t.id }]"
          @click="view = t.id"
        >
          {{ t.label }}
        </button>
      </nav>
      <button class="nav-btn logout" @click="logout">退出登录</button>
      <div class="muted version">Docker + WebUI · 零费用测试台</div>
    </aside>
    <main class="main">
      <HealthDashboard v-if="view === 'health'" />
      <ChatWorkbench v-else-if="view === 'chat'" />
      <ImageWorkbench v-else-if="view === 'image'" />
      <ChannelManager v-else />
    </main>
  </div>
  <LoginView v-else />
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from "vue";
import { getToken, clearToken } from "./api.js";
import HealthDashboard from "./views/HealthDashboard.vue";
import ChatWorkbench from "./views/ChatWorkbench.vue";
import ImageWorkbench from "./views/ImageWorkbench.vue";
import ChannelManager from "./views/ChannelManager.vue";
import LoginView from "./views/LoginView.vue";

const tabs = [
  { id: "chat", label: "💬 对话工作台" },
  { id: "image", label: "🎨 生图工作台" },
  { id: "health", label: "🩺 可用性测试台" },
  { id: "channels", label: "⚙️ 渠道管理" },
];
const view = ref("chat");
const authed = ref(!!getToken());

function onAuthed() {
  authed.value = true;
}
function onUnauthorized() {
  authed.value = false;
}
function logout() {
  clearToken();
  authed.value = false;
}

onMounted(() => {
  window.addEventListener("squillachat:authenticated", onAuthed);
  window.addEventListener("squillachat:unauthorized", onUnauthorized);
});
onBeforeUnmount(() => {
  window.removeEventListener("squillachat:authenticated", onAuthed);
  window.removeEventListener("squillachat:unauthorized", onUnauthorized);
});
</script>

<style scoped>
.app-shell {
  display: flex;
  height: 100vh;
}
.sidebar {
  width: 210px;
  background: var(--panel);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 14px 10px;
  gap: 6px;
}
.brand {
  font-size: 17px;
  font-weight: 700;
  padding: 6px 10px 14px;
}
nav { display: flex; flex-direction: column; gap: 4px; }
.nav-btn {
  text-align: left;
  background: transparent;
  border: 0;
  padding: 9px 12px;
  border-radius: 8px;
  color: var(--muted);
  font-size: 14px;
}
.nav-btn:hover { background: var(--panel2); color: var(--text); }
.nav-btn.active { background: var(--accent); color: #fff; }
.logout { margin-top: 8px; color: var(--err); }
.logout:hover { background: rgba(239, 68, 68, 0.12); color: var(--err); }
.version { margin-top: auto; padding: 8px; }
.main { flex: 1; overflow: auto; padding: 20px; }
</style>
