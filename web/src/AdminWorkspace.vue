<script setup>
import { ref } from 'vue'
import { vGlide } from './motion.js'
import { Document, Notebook, User } from '@element-plus/icons-vue'
import ThemeToggle from './ThemeToggle.vue'
import Directory from './accounts/Directory.vue'
import AdminLogCenter from './AdminLogCenter.vue'
import KnowledgeLibrary from './KnowledgeLibrary.vue'


const props = defineProps({ profile: { type: Object, required: true } })
defineEmits(['logout'])

const sections = [
  { id: 'accounts', label: '账号与对话', icon: User },
  { id: 'logs', label: '日志中心', icon: Document },
  ...(!props.profile.shop_mode ? [{ id: 'faqs', label: '知识库', icon: Notebook }] : []),
]
const view = ref('accounts')
</script>

<template>
  <main class="page-shell admin-shell">
    <header class="topbar">
      <div class="brand-lockup">
        <img class="brand-mark" src="/project-logo-256.png" alt="">
        <h1 class="brand-title">有应 · 管理后台</h1>
      </div>
      <nav v-glide="view" class="surface-nav" aria-label="管理入口">
        <button v-for="section in sections" :key="section.id" type="button"
          :class="{ active: view === section.id }" :aria-current="view === section.id ? 'page' : undefined"
          @click="view = section.id"><component :is="section.icon" />{{ section.label }}</button>
      </nav>
      <div class="topbar-meta">
        <ThemeToggle />
        <span>{{ profile.display_name }}</span>
        <button class="quiet-button" type="button" @click="$emit('logout')">退出登录</button>
      </div>
    </header>

    <KnowledgeLibrary v-if="view === 'faqs'" />
    <AdminLogCenter v-else-if="view === 'logs'" />
    <Directory v-else :shop-mode="profile.shop_mode" />
  </main>
</template>

<style scoped>
.brand-title { margin: 0; }
button svg { width: 17px; height: 17px; }
@media (max-width: 900px) {
  .topbar { flex-wrap: wrap; }
  .surface-nav { order: 3; width: 100%; justify-content: center; }
}
@media (max-width: 720px) {
  .topbar-meta span { display: none; }
  .surface-nav button { padding-inline: 6px; white-space: nowrap; gap: 4px; }
}
@media (max-width: 380px) {
  .surface-nav svg { display: none; }
}
</style>
