"""只从顾客明确的自述中提取固定标签，不把历史文本交给模型执行。"""
import re

ISSUE = re.compile(r"(?:我的?|这副|这个|这个订单的)?(?:蓝牙)?(?:耳机|手机|设备)?"
                   r"(左耳|右耳|耳机)?(?:一直|突然|总是|经常)?(无声|没(?:有)?声音|无法发声|断连|连不上|无法开机|开不了机|充不进电|无法充电)了?")
TRIED = re.compile(r"(?:我)?(?:已经|刚才|刚刚|也|还|都)?(重启|重新配对|恢复出厂设置|重新连接|换充电线)(过了?|了)(?:耳机|手机|设备)?")
STOP = re.compile(r"(?<!没)(?<!未)解决了|(?<!没)好了|恢复正常|修好|能用了|不是|说错|搞错|记错|更正|另一个问题"
                  r"|没试|没(?:有)?(?:重启|重新配对|恢复出厂设置|重新连接|换充电线)")
QUESTION = re.compile(r"[?？“”「」]|如果|假如|要不要|可以|建议|比如|能否|是否|吗")


def recall_issue(sessions):
    """由近到远跳过无关会话。纠正或解决截断更早的记录，冲突时不猜测。"""
    recent = recent_issue = None
    for messages in sessions:
        issue, actions = None, []
        for text in messages:
            if STOP.search(text):
                return recent
            if QUESTION.search(text):
                if issue and re.search(r"如果|假如|建议|要不要|比如", text):
                    return recent
                continue
            for part in re.split(r"[，,。！!、；;\s]+", text):
                if match := ISSUE.fullmatch(part):
                    label = (match[1] or "") + match[2]
                    if issue and label != issue:
                        return None
                    issue = label
                elif issue and (action := TRIED.fullmatch(part)) and action[1] not in actions:
                    actions.append(action[1])
        if not issue:
            continue
        if recent_issue and recent_issue != issue:
            return None
        if recent is None:
            recent_issue = issue
            recent = issue + ("，并尝试过" + "、".join(actions[:3]) if actions else "")
    return recent


def extract_issue(messages):
    """单会话提取复用相同的冲突判断。"""
    return recall_issue([messages])
