// 单位为毫秒、赫兹和线性振幅。每个声音由一到几个短暂的音色层组成。
const pop=(at,from,to,ms=110,level=.45)=>({kind:'pop',at,from,to,ms,level})
const bell=(at,from,ms=350,level=.28)=>({kind:'bell',at,from,ms,level})
const wood=(at,from,ms=70,level=.45)=>({kind:'wood',at,from,ms,level})
const air=(at,from,to,ms,level=.14)=>({kind:'air',at,from,to,ms,level})
function clip(id,name,group,description,...layers){
  return {id,name,group,description,layers,ms:Math.max(...layers.map(l=>l.at+l.ms))}
}
export const sounds=[
  clip('hello','小应回应','气泡','气泡轻轻弹起，留下一点清亮的回声。',pop(0,340,865,139),pop(88,530,1080,104,.29),bell(165,1320,345,.21)),
  clip('tap','轻触按钮','轻触','指尖落下，像轻轻叩了一下木头。',wood(0,580,65)),
  clip('tab','切换标签','气泡','短促上扬，跟着选中的标签跳一下。',pop(0,418,735,105)),
  clip('back','返回上页','回声','一颗气泡向下滑落，慢慢收住。',pop(0,660,311,145,.32),pop(65,480,288,131,.09)),
  clip('switch','拨动开关','轻触','两次轻响，模拟开关到位的手感。',wood(0,410,55),wood(42,880,80,.28)),
  clip('add','点击加购','气泡','圆润的一声「啵」，回应加购动作。',pop(0,234,645,141,.53)),
  clip('fly','气泡飞入','回声','一阵轻风卷着气泡飞向购物车。',air(0,550,2340,290,.24),pop(28,345,980,250,.12)),
  clip('cart','购物车落点','暖铃','气泡落进购物车，徽章轻轻一跳。',bell(0,1110,340),wood(0,650,75,.2)),
  clip('check','勾选商品','轻触','短短两声，给勾选动作一个落点。',wood(0,820,74),pop(23,700,1060,90,.24)),
  clip('send','发送消息','气泡','带着一小缕气流，消息向上弹出。',air(0,510,1650,148),pop(35,330,785,137,.38)),
  clip('think','唤醒小应','回声','水面漾开两圈，小应开始思考。',pop(0,305,540,208,.33),pop(141,315,552,239,.19)),
  clip('reply','收到回复','气泡','低一点的气泡，和发送声一问一答。',pop(0,704,462,163),pop(65,640,552,143,.19)),
  clip('notice','新消息','暖铃','两颗水滴先后落下，提醒你有新消息。',bell(0,880,294),bell(119,1174,348,.26)),
  clip('verify','验证通过','暖铃','拼图对齐，两声小铃轻轻上扬。',bell(0,698,224),bell(94,1047,284)),
  clip('success','有求必应','暖铃','三声暖铃依次亮起，用在重要操作完成时。',bell(0,554,300),bell(105,831,325),bell(223,1108,377)),
  clip('retry','再试一次','轻触','两声柔和的低音，提示操作还没完成。',wood(0,440,135),wood(125,313,184)),
  clip('night','夜幕降临','回声','轻盈的玻璃音随夜色缓缓落下。',air(0,1610,380,492),bell(0,1174,362,.18),bell(126,740,416,.23),bell(238,370,370,.16)),
  clip('day','晨光亮起','暖铃','清亮的泛音层层升起，迎接晨光。',air(0,480,2140,508),bell(0,622,398,.21),bell(106,932,406,.22),bell(215,1244,443,.2)),
]

function scene(id,name,description,steps){
  const layers=steps.flatMap(([offset,key])=>sounds.find(s=>s.id===key).layers.map(l=>({...l,at:l.at+offset})))
  return {...clip(id,name,'情景',description,...layers),steps}
}
export const scenes=[
  scene('shopping','商品加购','一颗小气泡从商品飞进购物车。',[[0,'add','点击加购'],[116,'fly','飞入'],[410,'cart','徽章弹跳']]),
  scene('chat','消息收发','发出一条消息，听听小应如何回应。',[[0,'send','发送消息'],[411,'think','思考'],[1140,'reply','收到回复']]),
  scene('login','登录成功','滑块到位，小应用三声暖铃欢迎你。',[[0,'switch','拖动滑块'],[364,'verify','验证通过'],[896,'success','登录成功']])
]
