import earbudsPhoto from './photos/earbuds.jpg'
import keyboardPhoto from './photos/keyboard.jpg'
import lampPhoto from './photos/lamp.jpg'

export const shops = {
  qinghe: { name: '青禾数码', monogram: '青', color: 'jade' },
  muchuan: { name: '木川家居', monogram: '木', color: 'clay' },
}

// 合成订单仅在浏览器原型中展示，图片来源可通过 photo 字段替换。
export const orders = [
  { quantity: 1, id: 'QH12050318', shop: 'qinghe', name: '云听 Air 无线降噪耳机', variant: '云雾白 · 标准版', price: '329.00', day: '12月05日', date: '2026-12-05', status: '已签收', tracking: '包裹已签收', photo: earbudsPhoto },
  { quantity: 1, id: 'QH12020826', shop: 'qinghe', name: '原野 68 无线机械键盘', variant: '燕麦色 · 线性轴', price: '459.00', day: '12月02日', date: '2026-12-02', status: '已签收', tracking: '包裹已签收', photo: keyboardPhoto },
  { quantity: 1, id: 'MC12010462', shop: 'muchuan', name: '林间 LED 阅读台灯', variant: '鼠尾草绿 · 可调光', price: '219.00', day: '12月01日', date: '2026-12-01', status: '运输中', tracking: '包裹已发往目的地', photo: lampPhoto },
]
