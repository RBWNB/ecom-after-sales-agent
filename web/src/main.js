import './mobile.js'
import { createApp } from 'vue'
import { ElButton, ElInput, ElTag } from 'element-plus'
import 'element-plus/theme-chalk/base.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import 'element-plus/theme-chalk/el-button.css'
import 'element-plus/theme-chalk/el-input.css'
import 'element-plus/theme-chalk/el-tag.css'
import 'element-plus/theme-chalk/el-message.css'
import Portal from './Portal.vue'
import './style.css'
import './login.css'

// 浏览器也可能给鼠标点入的文本字段匹配 :focus-visible。下一次按键即恢复键盘外环。
document.addEventListener('pointerdown', () => document.documentElement.setAttribute('data-pointer-focus', ''), true)
document.addEventListener('keydown', () => document.documentElement.removeAttribute('data-pointer-focus'), true)

const app = createApp(Portal)
app.component('ElButton', ElButton)
app.component('ElInput', ElInput)
app.component('ElTag', ElTag)
app.mount('#app')
