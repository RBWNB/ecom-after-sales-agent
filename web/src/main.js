import { createApp } from 'vue'
import { ElButton, ElInput, ElTag } from 'element-plus'
import 'element-plus/theme-chalk/base.css'
import 'element-plus/theme-chalk/el-button.css'
import 'element-plus/theme-chalk/el-input.css'
import 'element-plus/theme-chalk/el-tag.css'
import 'element-plus/theme-chalk/el-message.css'
import Portal from './Portal.vue'
import './style.css'

const app = createApp(Portal)
app.component('ElButton', ElButton)
app.component('ElInput', ElInput)
app.component('ElTag', ElTag)
app.mount('#app')
