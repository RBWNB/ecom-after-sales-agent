import { createApp } from 'vue'
import CustomerPrototype from './CustomerPrototype.vue'
import './customer.css'

const params = new URLSearchParams(location.search)
if (params.get('xiaoying') === 'trace') {
  import('./TracePreview.vue').then(({ default: preview }) => createApp(preview).mount('#app'))
} else if (params.has('xiaoying')) {
  import('./XiaoyingPreview.vue').then(({ default: preview }) => createApp(preview).mount('#app'))
} else {
  createApp(CustomerPrototype).mount('#app')
}
