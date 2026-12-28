<script setup>
import Directory from '../../src/accounts/Directory.vue'
import ThemeToggle from '../../src/ThemeToggle.vue'
import { sampleRequest } from './samples.js'
</script>
<template>
  <main class="page-shell admin-shell">
    <header class="topbar">
      <div class="brand-lockup"><img class="brand-mark" src="/project-logo-256.png" alt=""><h1 class="brand-title">有应 · 管理后台</h1></div>
      <div class="topbar-meta"><ThemeToggle/>账号与对话 · 答辩样例</div>
    </header>
    <Directory shop-mode :request="sampleRequest"/>
  </main>
</template>
