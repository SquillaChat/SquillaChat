<template>
  <div class="login-wrap">
    <form class="login-card" @submit.prevent="doLogin">
      <h1>🦑 SquillaChat</h1>
      <p class="muted">个人向 Docker 部署 · 多模态对话 & 零费用 API 测试台</p>
      <label>访问密码</label>
      <input v-model="password" type="password" placeholder="由 SQUILLACHAT_AUTH_PASSWORD 环境变量设置" autofocus />
      <button type="submit" :disabled="loading || !password">{{ loading ? "登录中…" : "登录" }}</button>
      <div v-if="error" class="error-text">{{ error }}</div>
    </form>
  </div>
</template>

<script setup>
import { ref } from "vue";
import { api, setToken } from "../api.js";

const password = ref("");
const loading = ref(false);
const error = ref("");

async function doLogin() {
  loading.value = true;
  error.value = "";
  try {
    const r = await api.post("/api/auth/login", { password: password.value });
    setToken(r.access_token);
    window.dispatchEvent(new CustomEvent("squillachat:authenticated"));
  } catch (e) {
    error.value = e.message.includes("invalid password") ? "密码错误" : e.message;
  } finally {
    loading.value = false;
  }
}
</script>

<style scoped>
.login-wrap {
  height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 30% 20%, #1e293b, #0f172a);
}
.login-card {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 34px 30px;
  width: 360px;
}
h1 { margin: 0 0 6px; font-size: 22px; }
p { margin: 0 0 18px; }
label { margin-bottom: 6px; }
input { width: 100%; margin-bottom: 14px; }
button { width: 100%; padding: 10px; }
.error-text { margin-top: 10px; }
</style>
