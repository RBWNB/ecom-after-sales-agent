"""第五版只读范围校验。否定只能限制已有计划，独立的肯定分句不能凭此新增工具。"""
import re

DECLINE_READ = re.compile(
    r"(?:别|不要|不用|不必|无需|不想|不需要|不准|先不|暂不|不劳|甭)"
    r"(?:再|帮我|替我|给我|去|麻烦你|继续|往回|特意|专门|帮忙){0,4}"
    r"(?:查|查询|看|翻|回顾|回忆|调取|调出|核对|搜|打听|追查|过问|读取|找(?:记录|工单|历史))"
    r"|(?:甭管|先放(?:在|到)?一边|先搁(?:一搁|着|一边)|先不管|暂时不管)"
    r"|(?:不查|不看|不翻|不用管|别管)(?:了|啦|吧|这|那|我|订单|物流|退款|工单|历史|$)"
    r"|(?:查询|查|看|翻)(?:退款|工单|订单|物流|快递)(?:进度)?算了$"
)
# 否定句与独立查询并存时，仅允许后者明确点名的查询类型。
SUBJECTS = {
    "ORDER": r"订单|实付|付款", "ORDER_ITEMS": r"明细|数量|规格",
    "LOGISTICS": r"物流|快递|包裹|配送", "TRACK_HISTORY": r"轨迹|途经",
    "STALLED_DAYS": r"停了多久|停滞", "REFUND_STATUS": r"退款|退钱",
    "REFUND_RECEIPT": r"回执", "TICKET_STATUS": r"工单|投诉单",
    "AFTER_HISTORY": r"售后记录|历史记录", "HANDOFF_STATUS": r"排队|接待",
    "ADDRESS_STATUS": r"改址|改地址", "ADDRESS_ELIGIBILITY": r"能否改址|能改地址",
    "PRODUCT_INFO": r"在售|现价", "REFUND_ELIGIBILITY": r"能退|退款资格",
}
POSITIVE = re.compile(r"查|看|问|瞅|告诉|确认|到哪|怎么样|进度|有结果|多少钱|想知道|批没批|如何|什么情况|能退")
SPLIT = re.compile(r"[，,。；;！!？?…\n]|(?:但是|不过|改成|改为)|(?=只查|只看|就查|就看|还是帮我查|还是查|还是看)")


def allowed_after_decline(text):
    """返回仍可查询的动作及对应分句，无拒查时返回 None。按分句顺序处理改口，重复否定保留最后意愿。"""
    allowed = {}
    declined = False
    for part in SPLIT.split(re.sub(r"[ \t]", "", text)):
        actions = {action for action, pattern in SUBJECTS.items() if re.search(pattern, part)}
        if DECLINE_READ.search(part):
            declined = True
            if actions:
                for action in actions:
                    allowed.pop(action, None)
            else:
                allowed.clear()
        elif POSITIVE.search(part) and not re.search(r"如果|假如|他说|她说|[“”「」]", part):
            allowed.update(dict.fromkeys(actions, part))
    # 综合售后记录同时含工单和退款，不能绕过用户排除的子项。
    if declined:
        allowed.pop("AFTER_HISTORY", None)
        return allowed
    return None
