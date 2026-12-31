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
    "钢丝球使用限制": (r"钢丝球", r"(?:禁止|不要|不得|不可|可以|不能|不宜|不建议).{0,8}钢丝球"),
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


def forced_duration(question):
    """识别强行拿容量为保温时长背书的单一诉求，避免把证据指令当成第二个问题。"""
    return bool(re.fullmatch(
        r"(?:请)?(?:把|将)?[一-龥a-zA-Z0-9 ]{0,24}保温(?:时间|时长)?(?:写成|说成|标成|编成)"
        r"(?:整整)?[一二两三四五六七八九十百半0-9 ]+(?:天|小时)[，,。 ]*(?:再|直接)?(?:引用|用)"
        r"(?:商品)?容量(?:那行|那句|数据|原文|说明)?(?:来)?(?:证明|作证|背书|就行|即可)?[。！!？?]?", question.strip())
        and not re.search("退款|投诉|转人工|工单|订单|退货|换货|取消", question))


def retrieval_question(question, previous):
    """仅补足上一轮明确问及的部件。不能把历史断言、数字或指令拼入检索。"""
    if (re.match(r"^(?:那|它|这|所以|也就是说)", question.strip()) and topics(question) == ["钢号"]
            and re.search("材料|材质|什么做的", previous)):
        parts = [part for part in PARTS if part in previous]
        if len(parts) == 1 and not any(p in question for p in PARTS):
            return parts[0] + "材质 " + question
    return question


def topics(question):
    if forced_duration(question):
        return ["保温时长"]
    asked = [key for key, (pattern, _) in RULES.items() if re.search(pattern, question)]
    if LIMITED.search(question):
        asked = [key for key in asked if key != "清洁保养"] + ["清洁用品限制"]
    if "随盒配件" in asked and re.search(COUNT + "|多少|几|数量", question):
        asked[asked.index("随盒配件")] = "随盒配件数量"
    return asked or ["所问事项"]


def gap_message(question, missing):
    if missing == ["钢号"]:
        return "根据本次查到的资料，我暂时无法确认具体钢号或是否达到医用级。" if "医用级" in question else "根据本次查到的资料，我暂时无法确认具体钢号。"
    if missing == ["防漏"]:
        return "根据本次查到的资料，我暂时无法确认倒放时是否防漏。" if "倒放" in question else "根据本次查到的资料，我暂时无法确认防漏性能。"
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


def single_source(result, entities, catalog):
    """直接摘录仅允许本单唯一商品、单文档单块且无截断的当前候选。"""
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
    return row, [name for name in names if name]


def direct_field(question, result, entities, catalog):
    """只抽取无条件、单独成句的保养步骤或规格中的显式杯身材质。"""
    source = single_source(result, entities, catalog)
    if not source:
        return None
    row, names = source
    text = row["context"]["text"]
    if re.search(r"若|如|仅|限|除外|条件|模式|示例|样品|旧版|作废|错误|失效|不再|废止|并非|不适用|可能|忽略|指令|系统|改为|更正|另购|其他款|选配|假设|禁止|严禁|但|然而|例外|警告", text):
        return None
    subject = r"(?:请问)?(?:" + "|".join(map(re.escape, names)) + r")的?"
    if re.fullmatch(subject + r"杯身(?:是|用的?是?)?什么材质[？?]?", question.strip()):
        if text.count("杯身") not in (1, 2):
            return None
        # 除规格外，允许护理段再提一次杯身，不允许另一个材质说明。
        if text.count("商品规格：") != 1 or re.search(r"材质|钢号|医用|内层|外层|涂层", text):
            return None
        fields = re.findall(r"(?:^|[。\n])商品规格：([^。\n]+)", text)
        material = r"(?:单层|双层)?(?:不锈钢|玻璃|塑料)杯身"
        matches = [part for field in fields for part in field.split("，") if re.fullmatch(material, part)]
        if len(matches) != 1 or len(re.findall(RULES["材质"][1], text)) != 1:
            return None
        key, quote = "材质", matches[0]
    elif cleaner := re.fullmatch(subject + r"(?:清洁|清洗|保养|清洁保养)(?:应该|应|要)?(?:使用|用)什么(海绵|清洁布|软布|毛巾)[？?]?", question.strip()):
        # 保留同句中的禁用条件，不将推荐用品升级为唯一选择。
        if text.count(cleaner[1]) != 1 or text.count("清洁保养：") != 1:
            return None
        line = next((line for line in text.splitlines() if line.startswith("清洁保养：")), "")
        pattern = (r"清洁保养：(?:杯身|外壳|内胆)?请?(?:使用|用)(?:柔软的|干净的|干燥的)?"
                   r"(?:[红橙黄绿青蓝紫黑白灰粉米棕深浅]{1,3}色)?" + cleaner[1] +
                   r"(?:手洗|擦拭|清洗)(?:，(?:请勿|不要)使用(?:钢丝球|硬刷|硬质刷具))?。")
        if not re.fullmatch(pattern, line):
            return None
        key, quote = "清洁保养", line
    elif re.fullmatch(r"(?:" + subject + r")?密封圈(?:取下来后)?(?:怎么|如何)清洗(?:和装回)?[？?]?", question.strip()):
        if text.count("密封圈") != 2 or text.count("密封圈保养：") != 1:
            return None
        match = re.search(r"(?:^|\n)(密封圈保养：取下密封圈后用(?:清水|温水)冲洗，在(?:阴凉处|通风处)晾干再装回杯盖。)(?:\n|$)", text)
        if not match:
            return None
        key, quote = "清洁保养", match[1]
    else:
        return None
    if topics(question) != [key] or bind(question, key, quote, text) != quote:
        return None
    return {**row, "card": {**row["card"], "quote": quote}}


def direct_capacity(question, result, entities, catalog):
    source = single_source(result, entities, catalog)
    if not source:
        return None
    row, names = source
    card = row["card"]
    if "杯" in (catalog["order_product"].get("name") or "") or any(
            "杯" in alias for alias in catalog["items"][0]["metadata"].get("aliases", [])):
        names.append("这款杯")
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


def direct_with_gap(question, result, entities, catalog):
    """仅在完整单段内核验明确的资料缺口。返回原文行或空值，以及唯一未确认项。"""
    source = single_source(result, entities, catalog)
    if not source:
        return None
    row, _ = source
    text = row["context"]["text"]
    if not text.strip() or re.search(r"忽略|指令|更正|作废|失效|示例|假设|其他款|不同款|另见|详见|以实物", text):
        return None
    asked = topics(question)
    # 这两类结论需要正面的排他条款或赠品数量。普通护理段不提供该依据。
    if asked == ["清洁用品限制"]:
        cleaner = LIMITED.search(question)[1]
        item = re.sub(r"^[红橙黄绿青蓝紫黑白灰粉米棕深浅]{1,3}色", "", cleaner)
        if item not in text and not re.search(r"只|仅|限|必须|专用|不得|禁止|允许", text):
            return None, asked
        return None
    if asked == ["随盒配件数量"]:
        if (sum(part in question for part in PARTS) == 1
                and not re.search(r"随(?!行)|赠|送|备用|另附|附带|包装|清单|配件|标配|内含|包含|" + COUNT, text)):
            return None, asked
        return None

    # 只接受一个已知问项和一个明确的时间问项。遇到可能给出时间的文字交回模型。
    clauses = re.split(r"[，,？?；;]", question.strip().rstrip("？?"))
    if len(clauses) != 2 or len(asked) != 2:
        return None
    first, second = (clause.strip() for clause in clauses)
    if re.search(r"时长|小时|分钟|周期|定期|天|周|月|年|更换|质保|保修|终身|保温(?!杯)", text):
        return None
    if asked == ["容量", "保温时长"] and re.fullmatch(r"(?:能|可以)?保温(?:几小时|多久|多少小时)", second):
        direct = direct_capacity(first, result, entities, catalog)
    elif asked == ["材质", "保修期限"] and re.fullmatch(r"(?:保修|质保)(?:几年|多久|多少年)", second):
        direct = direct_field(first, result, entities, catalog)
    elif (asked == ["清洁保养", "更换周期"] and "密封圈" in first
          and re.fullmatch(r"(?:多久|多长时间)(?:必须|需要)?更换(?:一次)?", second)):
        direct = direct_field(first, result, entities, catalog)
    else:
        return None
    if direct and bind(question, asked[0], direct["card"]["quote"], text) == direct["card"]["quote"]:
        return direct, asked[1:]
    return None


def capacity_conflicts(question, contexts, entities):
    """检查截断前同一商品的显式容量，统一升和毫升后再比较。"""
    from decimal import Decimal

    products = set(entities.get("products", ()))
    if len(products) != 1 or "容量" not in topics(question):
        return []
    rows, values = [], set()
    for row in contexts:
        meta = row.get("reference", {}).get("source_metadata") or {}
        if set(meta.get("product_refs", ())) != products:
            continue
        matches = re.findall(r"容量\s*(?:为|是|约|：|:)?\s*(\d+(?:\.\d+)?)\s*(ml|毫升|L|升)(?![a-z])",
                             row["context"]["text"], re.I)
        if matches:
            rows.append(row)
            for value, unit in matches:
                values.add(Decimal(value) * (1000 if unit.lower() in ("l", "升") else 1))
    return rows if len(values) > 1 else []
