import { createApp } from 'vue'
import CustomerPrototype from './CustomerPrototype.vue'
import './customer.css'

if (new URLSearchParams(location.search).has('xiaoying')) {
  import('./XiaoyingPreview.vue').then(({ default: preview }) => createApp(preview).mount('#app'))
} else {
  createApp(CustomerPrototype).mount('#app')
}
