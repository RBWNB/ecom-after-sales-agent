# 前端 UI/UX 重构记录（视觉与结构，不改数据契约）

范围：仅 `web/src` 的样式与展示结构。业务接口、publicEvent/publicMessage/publicCitation 白名单、HITL 确认流程与退款/工单写入路径均未改动；未新增订单/物流明文卡片（publicEvent 的 tool_result 仅含脱敏回执，原型中的订单/物流卡片仅作演示，不进入真实前端）。

## 基线与提交

- 回退基线：`0ab3881730c516a871e8bd2c21854fc9c52af576`（feat(admin): add audit log center）。
- `a7f93bd` style(web): rebuild global stylesheet on design tokens —— `web/src/style.css` 全量重写为设计令牌体系（色彩/字号/圆角/阴影单一来源），正文 14px、辅助信息不低于 12px，提升次级文字对比度；保留全部既有 class 名，七个组件模板无需改动；Element Plus 通过 `--el-*` 变量对齐主题。
- `66e3d0b` feat(web): pin refund confirmation and add phase progress view —— `web/src/App.vue`：退款确认卡移出消息流，固定在输入框上方 `.action-zone`（绑定与按钮行为不变）；执行过程默认五阶段客户可读进度（由 rawEvents 推导），原始事件收进「技术事件」开关（默认关）；坐席右栏加「工单详情 / 退款审核」内页签，`v-show` 切换保留两侧组件状态。
- `e2f8b16` style(web): restyle admin log center on design tokens —— `web/src/AdminLogCenter.vue` scoped 样式对齐令牌：筛选区、统计条、表格、抽屉字段卡；运行状态改语义色徽章。

## 验证

每个切片提交前运行：`node --test web/tests/*.test.mjs`（37 项通过）与 `npm --prefix web run build`（通过）。提交仅含上述三个源文件，无 .env/SQLite/work/依赖/构建产物。未推送远端。

## 未覆盖边界

- 未做真实浏览器逐页回归（需启动 Java/Python 服务）；建议人工验收客户聊天、HITL 确认、坐席页签切换与管理员日志中心抽屉。
- 阶段进度为展示层推导，不改变事件白名单与审计口径；技术事件开关关闭时原始事件不渲染，但数据仍按原契约接收。
- Portal/AdminWorkspace/FaqMaintenance/RefundReviewDesk/CustomerRefundForms 仅通过全局样式受益，模板未改。

## 技术事件独立滚动

客户聊天的右栏根据视口限制高度，滚动区域保留完整事件列表，标题、开关、收起按钮和说明保持可见。键盘可以聚焦技术事件列表并滚动。

使用 Chrome 加载构建产物和 80 条合成历史事件。在 1440×900、1024×768 和 390×844 下，打开技术事件前后页面与聊天栏高度一致。桌面滚轮、手机触摸、键盘和收起后重新展开均通过。前端 37 项测试及生产构建通过。

## 回退

- 整体回退：`git reset --hard 0ab3881730c516a871e8bd2c21854fc9c52af576`（未推送，无损）。
- 单切片回退：`git revert <commit>`，三个切片相互独立（样式 / App 结构 / 日志中心样式）。