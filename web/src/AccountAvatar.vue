<script setup>
import { computed } from 'vue'
import { User } from '@element-plus/icons-vue'
import ManagedImage from './ManagedImage.vue'
import MediaEditor from './MediaEditor.vue'
import { portalRequest } from './portalTransport.js'

const props = defineProps({ id: String, editable: Boolean })
const emit = defineEmits(['updated'])
const endpoint = '/api/auth/me/avatar'
const src = computed(() => props.id ? endpoint + '?v=' + encodeURIComponent(props.id) : '')
const mutation = computed(() => props.id ? endpoint + '?current=' + encodeURIComponent(props.id) : endpoint)
async function refresh() {
  try {
    const { avatar_id } = await portalRequest('/api/auth/me')
    emit('updated', avatar_id)
  } catch {
    // The session event handles expired logins. A fresh page will load the current avatar.
  }
}
</script>

<template>
  <div v-if="editable" class="avatar-editor">
    <span class="account-avatar large">
      <ManagedImage :src="src" alt="我的头像"><slot><User aria-hidden="true" /></slot></ManagedImage>
    </span>
    <MediaEditor label="头像" :endpoint="mutation" :removable="!!id" @changed="refresh" />
  </div>
  <span v-else class="account-avatar">
    <ManagedImage :src="src"><slot><User aria-hidden="true" /></slot></ManagedImage>
  </span>
</template>

<style scoped>
.avatar-editor{display:flex;align-items:center;flex-wrap:wrap;gap:14px;min-width:0}
.account-avatar{display:grid;place-items:center;width:28px;height:28px;flex:none;border-radius:50%;background:var(--night-sage, #e8eee7);color:var(--night-green, #40594b);overflow:hidden}
.account-avatar.large{width:60px;height:60px}
.account-avatar :deep(img){width:100%;height:100%;object-fit:cover}
.account-avatar :deep(svg){width:16px;height:16px}
.account-avatar.large :deep(svg){width:24px;height:24px}
</style>
