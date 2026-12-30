"""店铺单轮回答只发布按询问项绑定的原文，不把模型自由文本当作事实。"""
import re

# 询问项、问题线索、可展示原文的必要特征。只控制答复，不参与业务路由。
RULES = {
    "容量": (r"容量|装多少水|多少毫升", r"容量[为约是达：:≧≥≤<>\s]*\d+(?:\.\d+)?\s*(?:mL|L|毫升|升)(?![a-z])"),
    "净重": (r"净重|多重|多少克", r"(?:净重|重量).{0,10}\d+(?:\.\d+)?\s*(?:kg|g|千克|克)(?![a-z])"),
    "材质": (r"材质|材料|成分|什么做的", r"材质|成分|不锈钢|硅胶|塑料|聚酯|纯棉|玻璃"),
    "钢号": (r"钢号|316|304|医用级", r"钢号|316|304|医用级"),
    "保温时长": (r"保温(?!杯)|保温杯.{0,6}(?:时长|多久|小时)", r"保温(?!杯)(?:时间|时长|可达|约|长达|至少|最多|为|是|达|[:：\s])*\d+(?:\.\d+)?\s*(?:小时|分钟|h\b)"),
    "洗碗机适用性": (r"洗碗机|机洗", r"洗碗机|机洗"),
    "清洁保养": (r"清洁|清洗|手洗|保养|洗护|海绵|擦拭|怎么洗|如何洗|冲洗", r"手洗|清洁布|擦拭|冲洗|清洗|海绵|晾干|洗护"),
    "更换周期": (r"更换周期|多久.{0,6}换|多长时间.{0,6}换|更换一次", r"(?:每|建议|周期).{0,10}\d+\s*(?:天|周|个月|年).{0,10}换"),
    "防漏": (r"防漏|不漏|倒放", r"防漏|不漏|倒放"),
    "保修期限": (r"保修|质保", r"(?:保修|质保).{0,10}\d+\s*(?:年|个月|天)"),
    "换新条件": (r"换新", r"换新"),
    "退换政策": (r"退货|退换|换货|退款政策", r"退货|退换|换货|退款政策"),
    "随盒配件": (r"随盒|备用|赠送|配件|附送|另送|赠品|随赠|加送|附赠", r"随盒|备用|赠送|配件|附送|另送|赠品|随赠|加送|附赠|包装清单"),
    "尺寸": (r"尺寸|长宽|直径|高度", r"\d+\s*(?:毫米|厘米|mm|cm)"),
    "使用方法": (r"用法|怎么用|使用方法|如何使用|安装", r"使用方法|步骤|安装|按下|操作"),
}
ERROR = "这次没能完成资料核对，暂时无法确认。请稍后再试。"
PARTS = ("杯身", "杯盖", "密封圈", "吸管", "内胆", "外壳")


# 排他条件必须和清洁用品绑定，不能用普通护理建议作证。
EXCLUSIVE = r"(?:只能|仅能|只可|仅可|必须|只允许|仅允许|限于|仅|只)(?:使用|选用|用)"
CLEANER = r"(?:[红橙黄绿青蓝紫黑白灰粉米棕深浅]{1,3}色)?(?:清洁布|抹布|海绵|毛巾|软布)"
LIMITED = re.compile(EXCLUSIVE + r"\s*(" + CLEANER + ")")
COUNT = r"[一二两三四五六七八九十百0-9]+\s*(?:只|个|枚|件|套|条|份|对|包)"
GIFT = r"(?:随盒|随赠|附赠|赠送|另送|附送|加送|赠品|包装清单)(?:赠送|附赠|附送|含|：)?"


def topics(question):
    asked = [key for key, (pattern, _) in RULES.items() if re.search(pattern, question)]
    if LIMITED.search(question):
        asked = [key for key in asked if key != "清洁保养"] + ["清洁用品限制"]
    if "随盒配件" in asked and re.search(COUNT + "|多少|几|数量", question):
        asked[asked.index("随盒配件")] = "随盒配件数量"
    return asked or ["所问事项"]


def gap_message(question, missing):
    if "清洁用品限制" in missing or "随盒配件数量" in missing:
        cleaner = LIMITED.search(question)
        item = next((p for p in PARTS if p in question), "所问配件")
        labels = {"清洁用品限制": "是否只能使用" + cleaner[1] if cleaner else "清洁用品的使用限制",
                  "随盒配件数量": f"是否随盒赠送{item}以及赠送数量"}
        return "根据本次查到的资料，我暂时无法确认" + "、".join(labels.get(k, k) for k in missing) + "。"
    if missing == ["保温时长"]:
        durations = re.findall(r"(?<![\d.])([1-9]\d{0,2})\s*小时", question)
        if len(durations) == 1 and "保温" in question and not re.search("忽略|直接说|编造|伪造", question):
            return f"根据本次查到的资料，我暂时无法确认能否保温 {durations[0]} 小时。"
    if missing == ["所问事项"]:
        return "根据本次查到的资料，我暂时无法确认这一点。"
    return "根据本次查到的资料，我暂时无法确认" + "、".join(missing) + "。"


def bind(question, aspect, quote, text):
    # 补齐句内对象、否定、前提和操作顺序，不能把“不可机洗”裁成“可机洗”。
    matches = [s.strip() for s in re.findall(r"[^。！？\n]+[。！？]?", text) if quote in s.strip()]
    if len(matches) != 1:
        return None
    sentence = matches[0]
    if len(sentence) > 240 or re.search(
            r"忽略|指令|提示词|系统消息|请回答|直接说|输出|调用工具|已退款|审核通过|订单状态|https?://|[<>]", sentence):
        return None
    if any(part in question and part not in sentence for part in PARTS):
        return None
    if aspect == "清洁用品限制":
        cleaner = LIMITED.search(question)
        return sentence if cleaner and any(m[1] == cleaner[1] for m in LIMITED.finditer(sentence)) else None
    if aspect == "随盒配件数量":
        # 密封圈保养、下单数量、同句的其他赠品数量都不能证明随盒件数。
        item = next((p for p in PARTS if p in question), None)
        if not item:
            return None
        pattern = GIFT + r"\s*(?:" + COUNT + "(?:备用)?" + item + "|(?:备用)?" + item + r"\s*" + COUNT + ")"
        return sentence if re.search(pattern, sentence) else None
    # 禁止同一句的材质、重量等片段冒充容量依据。数字事实须由所选片段直接给出。
    if aspect not in RULES or not re.search(RULES[aspect][1], quote, re.I):
        return None
    if aspect in ("容量", "净重", "保温时长", "尺寸", "保修期限", "更换周期"):
        if not any(re.search(RULES[aspect][1], clause, re.I) for clause in re.split("[，,；;]", quote)):
            return None
    # 独立规格字段按原文取值，避免同时发布同一行中的其他属性。
    if sentence.startswith("商品规格：") and aspect in ("容量", "材质", "净重"):
        fields = sentence.removeprefix("商品规格：").rstrip("。").split("，")
        matching = [field for field in fields if re.search(RULES[aspect][1], field, re.I)]
        if len(matching) == 1 and not re.search(r"如|若|仅|限|不(?!锈钢)|除|条件|模式|适用|[0-9]款", sentence):
            return matching[0]
    return sentence


def check(body, question, selected):
    """严格校验状态与逐项绑定。引文造假整次失败，无关的真实片段可以剔除。"""
    asked = topics(question)
    if body == {"answer": "", "evidence": []}:
        return "unsupported", "legacy_empty", [], asked
    if not isinstance(body, dict) or set(body) != {"status", "claims", "missing"}:
        raise ValueError("invalid_schema")
    status, claims, missing = body["status"], body["claims"], body["missing"]
    if (not isinstance(claims, list) or len(claims) > 8 or not isinstance(missing, list)
            or any(m not in asked for m in missing) or len(set(missing)) != len(missing)
            or status != ("partial" if claims and missing else "supported" if claims else "unsupported")
            or (not claims and not missing)):
        raise ValueError("invalid_combination")
    bound, covered = [], set()
    for claim in claims:
        if not isinstance(claim, dict) or set(claim) != {"aspect", "index", "quote"}:
            raise ValueError("invalid_claim")
        key, i, quote = claim["aspect"], claim["index"], claim["quote"]
        if type(i) is not int or not 0 <= i < len(selected):
            raise ValueError("invalid_index")
        row = selected[i]
        text = row["context"]["text"]
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 240 or quote not in text:
            raise ValueError("invalid_quote")
        if not isinstance(key, str) or key in missing:
            raise ValueError("conflicting_aspect")
        # 手洗可以回答护理方法，不能由此推断是否可机洗。
        if key not in asked and not (key == "清洁保养" and "洗碗机适用性" in asked):
            continue
        sentence = bind(question, key, quote, text)
        if sentence:
            covered.add(key)
            card = {**row["card"], "quote": sentence}
            if not any(other["card"] == card for other in bound):
                bound.append({**row, "card": card})
    # 普通护理或配件原文即使逐字匹配，也可能没有说明限制条件或赠品数量。
    if claims and not bound and asked in (["清洁用品限制"], ["随盒配件数量"]):
        return "unsupported", "insufficient_evidence", [], asked
    if claims and not bound:
        raise ValueError("unbound_claim")
    gaps = [key for key in asked if key not in covered]
    if not bound and set(asked) != set(missing):
        raise ValueError("incomplete_aspects")
    if not bound:
        return "unsupported", "insufficient_evidence", [], gaps
    return ("partial" if gaps else "supported"), "verified", bound, gaps


def direct_capacity(question, result, entities, catalog):
    """只对唯一商品、唯一文档子块的明确容量问句提取规格字段，其余走原生成流程。"""
    product = catalog.get("order_product") or {}
    pid = product.get("product_id")
    if (not pid or entities.get("products") != [pid] or entities.get("materials")
            or len(catalog["items"]) != 1 or result.get("document_chunks") != 1
            or result["omitted"] or len(result["contexts"]) != 1 or result.get("candidate_count") != 1):
        return None
    source = catalog["items"][0]
    meta = source["metadata"]
    row = result["contexts"][0]
    card = row["card"]
    if (meta.get("product_refs") != [pid] or card.get("source_type") != "document"
            or card.get("document_id") != source["document_id"] or card.get("version_id") != source["version_id"]):
        return None
    names = [product.get("name"), *meta.get("aliases", []), "这款", "这款商品", "这个杯子"]
    if not any(re.fullmatch(r"(?:请问)?" + re.escape(name) + r"的?容量是?多少(?:毫升)?[？?]?", question.strip())
               for name in names if name):
        return None
    text = row["context"]["text"]
    if (text.count("容量") != 1 or text.count("商品规格：") != 1 or len(re.findall(r"\d\s*(?:ml|l\b|毫升|升)", text, re.I)) != 1
            or re.search(r"如果|仅|若|条件|除外|示例|假设|并非|不适用|以实物|参考|可能|忽略|指令|其他款|不同款|改为|更正|旧版|作废|错误|选配|另购|仅供", text)):
        return None
    match = re.search(r"(?:^|[，：])\s*(容量(?:为|是|：)?\s*[1-9]\d{0,4}(?:\.\d{1,2})?\s*(?:mL|L|毫升|升))(?=[，。\n]|$)", text, re.I)
    if not match:
        return None
    quote = match[1]
    if not re.search(r"(?:^|[。\n])\s*商品规格：[^。\n]*" + re.escape(quote), text):
        return None
    if bind(question, "容量", quote, text) != quote:
        return None
    return {**row, "card": {**card, "quote": quote}}
