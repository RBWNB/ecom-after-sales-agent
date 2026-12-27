import { motionEnabled, play, stopAll } from '../motion.js'

export function setQuiet(quiet) {
  document.documentElement.toggleAttribute('data-quiet', quiet)
  if (quiet) stopAll()
}

export function center(node) {
  if (!node) return
  const box = node.getBoundingClientRect()
  if (box.width && box.top >= 0 && box.bottom <= innerHeight) {
    return { x:box.left + box.width/2, y:box.top + box.height/2, width:box.width }
  }
}

// 脱离滚动与裁剪容器的纯装饰层。主题切换、关闭动效和正常结束都清理节点。
export function particle(name, point, frames, duration, options, text = '') {
  if (!point || !motionEnabled()) return
  const node = document.createElement('span')
  node.className = 'echo-particle ' + name
  node.setAttribute('aria-hidden', 'true')
  node.textContent = text
  node.style.left = point.x + 'px'
  node.style.top = point.y + 'px'
  document.body.append(node)
  const animation = play(node, frames, duration, options)
  const remove = () => node.remove()
  if (animation) animation.finished.then(remove,remove)
  else remove()
}

export function echo(event) {
  const icon = event.target.closest('a')?.querySelector('svg')
  if (icon && motionEnabled()) particle('echo-ring',center(icon),[
    {transform:'scale(.12)',opacity:.85}, {transform:'scale(1)',opacity:0}
  ],400)
}

// 只保留位置和订单键，不复制消息、输入框或历史内容。
let origin
export function rememberChat(button, id) {
  origin = null
  if (!motionEnabled()) return
  const avatar = button.querySelector('.seal')
  const point = center(avatar || button)
  if (!point) return
  origin = {point, id, at:performance.now(), avatar:!!avatar}
  const assistant = button.closest('.assistant')
  if (assistant) {
    play(assistant,{transform:['none','scale(.985)','none']},160)
    play(assistant.querySelector('.portrait'),{transform:['none','translateY(-7px) scale(1.1)','none']},160)
  }
  if (!avatar) particle('echo-wrap',point,[
    {transform:'scale(.15)',opacity:.8}, {transform:'scale(2.6)',opacity:0}
  ],420)
}

export const vChatOrigin = {
  mounted(header,{value}) {
    const from = origin
    origin = null
    if (!from || from.id !== value || performance.now()-from.at > 700 || !motionEnabled()) return
    const target = header.querySelector('.seal,.portrait')
    const end = center(target)
    if (!end) return
    const start = from.point
    const delta = 'translate('+(start.x-end.x)+'px,'+(start.y-end.y)+'px)'
    play(target, [
      {transform:delta+' scale('+(from.avatar ? start.width/end.width : .45)+')'},
      {transform:'none'}
    ],420)
  }
}

// 离场时立即让出布局与交互，不延后路由、会话清理或购物车写入。
export function leavePage(node, done) {
  // 同一聊天页内换单时立即移除上一单的记录和控件，保留新会话的入场动画。
  if (!motionEnabled() || (node.matches('.conversation') && location.hash.startsWith('#chat/'))) return done()
  const {top,left,width,height} = node.getBoundingClientRect()
  node.inert = true
  node.setAttribute('aria-hidden','true')
  Object.assign(node.style,{position:'fixed',top:top+'px',left:left+'px',width:width+'px',height:height+'px',
    overflow:'hidden',pointerEvents:'none',margin:'0'})
  node.classList.add('echo-leaving')
  const animation = play(node,[{opacity:1,transform:'scale(1)'},{opacity:0,transform:'scale(.985)'}],160)
  if (animation) animation.finished.then(done,done)
  else done()
}
