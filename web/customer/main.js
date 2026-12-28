import '../src/mobile.js'
import { createApp } from 'vue'
import CustomerPortal from '../src/customer/CustomerPortal.vue'
import '../prototype/customer/customer.css'
import '../src/customer/echo.css'

document.body.classList.add('customer-app')
createApp(CustomerPortal).mount('#app')
