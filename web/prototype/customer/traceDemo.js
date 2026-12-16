// 仅供原型回放。所有事件、耗时、资料和业务结果均为示例，不连接业务接口。
const order = ['核对订单', '已匹配林间 LED 阅读台灯 · MC12010462', 'query_order', 740]
const shipping = ['查询物流', '包裹已发出，正在运输中', 'query_logistics', 1320]
const finish = ['整理回复', '已生成答复', null, 620]

export const scenarios = {
  delivery: {
    title:'订单与物流', question:'我的台灯发货了吗？现在到哪了？',
    steps:[['识别问题','查询这笔订单的配送进度'], order, shipping, finish],
    answer:'你的台灯已发出，正在运往目的地。物流还没有更新预计送达时间，你可以稍后再查一次。',
    summary:'已核对订单和物流',
  },
  guide: {
    title:'商品知识库', question:'晚上看书，台灯怎么调比较舒服？',
    steps:[['识别问题','了解阅读模式与色温设置'], ['检索店铺资料','找到《林间台灯使用指南》和《阅读模式说明》',null,1250],
      ['核对资料来源','两份示例资料均适用于这款台灯'],finish],
    answer:'可以先轻触灯座上的阅读键，再长按亮度键微调。夜间试试暖白光，调到纸面清晰、不刺眼就好。',
    summary:'已核对 2 份店铺资料',
  },
  refund: {
    title:'退款预检', question:'物流已经停了三天多，帮我申请退款。',
    steps:[['识别问题','申请物流停滞模拟退款'],order,
      ['查询物流','物流已停滞 80 小时','query_logistics',870],
      ['预检退款资格','满足 72 小时停滞条件，可申请 ¥219.00','refund_preview',1080],
      ['准备退款草稿','已生成草稿，尚未提交']],
    answer:'这笔订单的物流已停滞 80 小时，符合模拟退款条件。请核对下方草稿，确认后再提交审核。',
    summary:'预检通过，等待确认', approval:true,
  },
  retry: {
    title:'失败与重试', question:'帮我再查一下包裹的最新进度。',
    steps:[['识别问题','查看最近一次配送更新'], order,
      ['查询物流','服务超时，未取得物流信息','query_logistics',1180,true],
      ['重试物流查询','第二次查询成功，包裹正在派送','query_logistics',1370],finish],
    answer:'第一次查询超时了。重新查询后确认，包裹已进入派送阶段，请留意配送通知。',
    summary:'重试成功，包裹派送中',
  },
}

export function decisionDemo(confirm) {
  return confirm ? {
    question:'确认提交模拟申请',
    steps:[['收到确认','已确认本次模拟退款草稿'],['提交模拟申请','已进入客服审核，尚未退款','submit_refund',1100]],
    answer:'模拟申请已提交，正在等待客服审核。', summary:'模拟申请待审核',
  } : {
    question:'取消模拟申请',
    steps:[['收到取消决定','已撤销本次草稿，未提交申请']],
    answer:'已取消这份草稿，没有提交退款申请。', summary:'草稿已取消',
  }
}

// 把演示脚本转换为逐条到达的界面事件，开始时不携带未发生的结果。
export function demoEvents(scene) {
  const events = []
  scene.steps.forEach(([label, detail, tool, duration = 780, failed = false], index) => {
    events.push({ type:'start', index, label, tool, delay:index ? 180 : 0 })
    events.push({ type:'result', index, detail, duration, failed, delay:duration })
  })
  for (let end = 4; end < scene.answer.length; end += 4) {
    events.push({ type:'preview', text:scene.answer.slice(0,end), delay:70 })
  }
  events.push({ type:'complete', text:scene.answer, summary:scene.summary, waiting:!!scene.approval, delay:70 })
  return events
}

export function applyDemoEvent(turn, event) {
  if (event.type === 'start') {
    turn.steps.push({ label:event.label, tool:event.tool, state:'running' })
  } else if (event.type === 'result') {
    Object.assign(turn.steps[event.index], {
      detail:event.detail, duration:event.duration, state:event.failed ? 'failed' : 'done',
    })
  } else if (event.type === 'preview') {
    turn.text = event.text
  } else if (event.type === 'complete') {
    turn.text = event.text
    turn.summary = event.summary
    turn.status = event.waiting ? 'waiting' : 'done'
  }
}
