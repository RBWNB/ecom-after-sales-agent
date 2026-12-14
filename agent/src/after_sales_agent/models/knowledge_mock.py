"""K4 deterministic test adapter grammar. This is not semantic generalization or real injection resistance."""
import re
from after_sales_agent.rag.documents.claims import fact_id, supported_claims, claim_sources


def extract_fixture_facts(evidence, query=None):
    """Recognize explicit synthetic sentences only; never infer materials from a percentage or general knowledge."""
    facts = []
    for source_id, source in evidence.items():
        text = source['context']['text']; meta = source['context']['metadata']
        if (source['card']['source_type']=='faq' and text.startswith('店铺政策：') and len(text)<=240
                and (query is None or all(term in text+' '+str(meta.get('title',''))+' '+str(meta.get('questions',''))+' '+str(meta.get('tags','')) for term in ('保修','运费','寄回','退换','退款') if term in query))):
            facts.append(dict(source_id=source_id,subject='shop',predicate='policy',value=text,start=0,end=len(text),applicability='subject'))
        products, materials = meta.get('product_refs', []), meta.get('material_refs', [])
        for subject in [*products, *materials]:
            for sentence in re.finditer(r'[^。！？\n]+[。！？]?', text):
                quote = sentence.group()
                def add(predicate, value, applicability='subject'):
                    if len(quote) <= 240:
                        facts.append(dict(source_id=source_id, subject=subject, predicate=predicate, value=value,
                                          start=sentence.start(), end=sentence.end(), applicability=applicability))
                if not quote.lstrip().startswith(subject):
                    continue
                if subject in products:
                    for material in materials:
                        if re.fullmatch(re.escape(subject) + r'\s*(?:采用|使用)\s*' + re.escape(material) + r'(?:材料|面料)[。]?', quote):
                            add('uses_material', material)
                    if re.fullmatch(re.escape(subject) + r'\s*为混纺制品[。]?', quote): add('composition', 'blend')
                    if any(re.fullmatch(re.escape(subject) + r'\s*为纯' + re.escape(m) + r'制品[。]?', quote) for m in materials): add('composition', 'pure')
                    match = re.search(re.escape(subject) + r'\s*(?:长度|衣长)\s*([0-9.]+\s*(?:cm|mm|厘米))', quote)
                    if match: add('size', match.group(1))
                applicability = 'subject'
                rule = re.escape(subject) + r'(?:洗护)?[：:]?'
                if subject in materials:
                    broad = re.escape(subject) + r'洗护适用于所有(?:明确)?使用' + re.escape(subject) + r'的商品[：:]'
                    pure = re.escape(subject) + r'洗护仅适用于纯' + re.escape(subject) + r'制品[：:]'
                    if re.match(broad, quote): applicability = 'material_users'; rule = broad
                    elif re.match(pure, quote): applicability = 'pure_material_users'; rule = pure
                if re.fullmatch(rule + r'(?:禁止|不可)滚筒烘干[。]?', quote): add('drying', 'forbidden', applicability)
                elif re.fullmatch(rule + r'允许滚筒烘干[。]?', quote): add('drying', 'allowed', applicability)
                if re.fullmatch(rule + r'(?:建议低温清洗|仅可手洗|禁止漂白)[。]?', quote): add('washing', quote.rstrip('。'), applicability)
    return facts


def mock_knowledge(stage, payload):
    """Return schema-shaped test data through the existing Mock adapter, without model-call log fabrication."""
    if stage == 'plan':
        proposals = extract_fixture_facts(payload['evidence'],payload.get('query'))
        facts = {fact_id(f): f for f in proposals}
        explicit = payload['entities']['products'] or payload['entities']['materials']
        query = payload['query']
        # Positive configured subjects, never a blacklist of foreign products.
        subjects = payload['catalog'].get('scope_subjects', [])
        target = re.search(r'(?:^|[，,；;。])\s*(?:请问|那么)?([^，,；;。？?]{1,30}?)(?:是什么材料|用什么材料|是什么做的)', query)
        outside = bool(not explicit and target and subjects and not any(s in target.group(1) for s in subjects))
        followups = [dict(relation_id=key, aspect=aspect) for key, f in facts.items() for aspect in payload['aspects']
                     if f['predicate'] == 'uses_material' and aspect in {'care','drying'}]
        return {'scope': 'out_of_scope' if outside else 'in_scope', 'facts': proposals, 'followups': followups[:6]}
    if stage == 'draft':
        return {'claims': [dict(claim_id=f'c{i+1}', **choice) for i, choice in enumerate(payload['choices'])]}
    if stage == 'verify':
        # Re-read the admitted originals independently of draft text/IDs and recompute permitted bindings.
        facts = {fact_id(f): f for f in extract_fixture_facts(payload['evidence'],payload.get('query'))}
        choices = supported_claims(facts, payload['entities'], payload['aspects'])
        reviews = []
        for claim in payload['claims']:
            binding = {key: claim[key] for key in ('subject', 'fact_id', 'relation_ids')}
            ok = binding in choices
            reviews.append({'claim': claim, 'entity_supported': ok, 'conditions_supported': ok, 'combination_supported': ok,
                            'source_ids': claim_sources(claim, facts) if ok else []})
        return {'reviews': reviews}
    raise ValueError('KNOWLEDGE_MOCK_STAGE')
