"""从顾客自述提取有限的故障和已尝试措施。只返回固定标签，不转述历史原文。"""
import re

ISSUE = re.compile(r"(?:我的?|这副|这个|这个订单的)?(?:蓝牙)?(?:耳机|手机|设备)?"
                   r"(左耳|右耳|耳机)?(?:一直|突然|总是|经常)?(无声|没(?:有)?声音|无法发声|断连|连不上|无法开机|开不了机|充不进电|无法充电)了?")
TRIED = re.compile(r"(?:我)?(?:已经|刚才|刚刚|也|还|都)?(重启|重新配对|恢复出厂设置|重新连接|换充电线)(过了?|了)(?:耳机|手机|设备)?")
SOLVED = re.compile(r"解决了|好了|恢复正常|弄好了|不是|说错|没试|没(?:有)?(?:重启|重新配对|恢复出厂设置|重新连接|换充电线)")


def extract_issue(messages):
    """只关联单一故障之后的明确尝试。多种问题或纠正时放弃联想。"""
    issues, actions = set(), []
    for text in messages:
        if SOLVED.search(text) or re.search(r"[?？“”「」]|如果|假如|要不要|可以|建议|比如|能否|是否|吗", text):
            return None
        for part in re.split(r"[，,。！!、；;\s]+", text):
            if issue := ISSUE.fullmatch(part):
                issues.add((issue[1] or "") + issue[2])
            elif issues and (action := TRIED.fullmatch(part)) and action[1] not in actions:
                actions.append(action[1])
    if len(issues) != 1:
        return None
    return issues.pop() + ("，并尝试过" + "、".join(actions[:3]) if actions else "")
