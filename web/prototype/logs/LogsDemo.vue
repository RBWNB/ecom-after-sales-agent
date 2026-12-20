<script setup>
import AdminLogCenter from '../../src/AdminLogCenter.vue'
import ThemeToggle from '../../src/ThemeToggle.vue'
import { sampleRequest } from './samples.js'
</script>
<template>
  <main class="page-shell admin-shell">
    <header class="topbar">
      <div class="brand-lockup"><img class="brand-mark" src="/project-logo-256.png" alt=""><h1 class="brand-title">有应 · 管理后台</h1></div>
      <div class="topbar-meta"><ThemeToggle/>日志中心 · 答辩样例</div>
    </header>
    <AdminLogCenter :request="sampleRequest"/>
  </main>
</template>
