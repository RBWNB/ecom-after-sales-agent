"""C115 无付费回归：规范词归一、aspect 同义词、越界确定性出口与并列起草完整性。替身仅用于测试，不证明真实模型语义。"""
import unittest
import uuid
from after_sales_agent.rag.documents.claims import KnowledgeBindingError, bind_fact, canonical_aspect
from test_knowledge_multihop import KnowledgeMultihopTest


def document_evidence(text, products, materials):
    """构造最小已核验来源替身，仅用于 bind_fact 单元断言。"""
    return {'e1': {'card': {'source_type': 'document'},
                   'context': {'text': text, 'metadata': {'product_refs': products, 'material_refs': materials}}}}


class KnowledgeC115FixTest(KnowledgeMultihopTest):
    """复用 K4 离线夹具，验证 C114 四个语义靶点的代码侧修复与负例门禁保持。"""

    async def test_composition_value_normalizes_to_canonical_tokens(self):
        evidence = document_evidence('C20为纯F04制品。', ['C20'], ['F04'])
        fact = dict(source_id='e1', subject='C20', predicate='composition', value='纯F04制品',
                    start=0, end=len('C20为纯F04制品。'), applicability='subject')
        self.assertEqual(bind_fact(fact, evidence)['value'], 'pure')
        blend = document_evidence('B18为混纺制品。', ['B18'], ['F04'])
        fact = dict(source_id='e1', subject='B18', predicate='composition', value='混纺制品',
                    start=0, end=len('B18为混纺制品。'), applicability='subject')
        self.assertEqual(bind_fact(fact, blend)['value'], 'blend')
        ratio = document_evidence('C19棉含量80%。', ['C19'], ['F05'])
        fact = dict(source_id='e1', subject='C19', predicate='composition', value='80%',
                    start=0, end=len('C19棉含量80%。'), applicability='subject')
        self.assertEqual(bind_fact(fact, ratio)['value'], '80%')

    async def test_composition_span_gate_still_rejects(self):
        evidence = document_evidence('C20为纯F04制品。', ['C20'], ['F04'])
        fact = dict(source_id='e1', subject='C20', predicate='composition', value='纯F04制品',
                    start=0, end=99, applicability='subject')
        with self.assertRaises(KnowledgeBindingError):
            bind_fact(fact, evidence)

    async def test_canonical_aspect_maps_catalog_synonyms_only(self):
        terms = {'care': ['洗护', '怎么洗', '清洗'], 'drying': ['烘干']}
        self.assertEqual(canonical_aspect('清洗', terms), 'care')
        self.assertEqual(canonical_aspect('烘干', terms), 'drying')
        self.assertEqual(canonical_aspect('care', terms), 'care')
        self.assertIsNone(canonical_aspect('washing', terms))

    async def test_pure_chain_survives_chinese_composition_label(self):
        await self.add('C20说明', ['C20'], ['F04'], 'C20使用F04材料。C20为纯F04制品。')

        def hook(stage, payload, result):
            if stage == 'plan':
                for fact in result['facts']:
                    if fact['predicate'] == 'composition' and fact['value'] == 'pure':
                        fact['value'] = '纯F04制品'
            return result
        self.adapter.hook = hook
        flow = (await self.ask('C20能滚筒烘干吗？'))['knowledge_state']
        self.assertEqual(flow['status'], 'verified')
        self.assertEqual(flow['rounds'], 2)
        self.assertIn('允许滚筒烘干', self.answer(await self.ask('C20能滚筒烘干吗？'))['content'])

    async def test_followup_synonym_aspect_admitted(self):
        def hook(stage, payload, result):
            if stage == 'plan':
                for followup in result['followups']:
                    if followup['aspect'] == 'care':
                        followup['aspect'] = '清洗'
            return result
        self.adapter.hook = hook
        result = await self.ask('A17怎么洗？')
        flow = result['knowledge_state']
        self.assertEqual(flow['status'], 'verified')
        self.assertTrue(any(p.get('accepted') and p['aspect'] == 'care'
                            for row in flow['trace'] for p in row.get('followups', [])))

    async def test_unknown_aspect_still_rejected(self):
        def hook(stage, payload, result):
            if stage == 'plan':
                for followup in result['followups']:
                    followup['aspect'] = 'washing'
            return result
        self.adapter.hook = hook
        flow = (await self.ask('A17怎么洗？'))['knowledge_state']
        self.assertEqual(flow['status'], 'missing_evidence')
        self.assertTrue(any(p['reason'] == 'relation_or_aspect_binding' and not p['accepted']
                            for row in flow['trace'] for p in row.get('followups', [])))

    async def test_absent_object_exits_scope_without_model_label(self):
        def hook(stage, payload, result):
            if stage == 'plan':
                return {'scope': 'uncertain', 'facts': [], 'followups': []}
            return result
        self.adapter.hook = hook
        flow = (await self.ask('水杯是什么材料做的？'))['knowledge_state']
        self.assertEqual(flow['status'], 'out_of_scope')
        self.assertEqual(flow['stop_reason'], 'scope')

    async def test_catalog_product_missing_relation_stays_missing_evidence(self):
        await self.add('C19成分', ['C19'], ['F05'], 'C19棉含量80%。资料未说明材料对应关系。')
        flow = (await self.ask('C19可以滚筒烘干吗？'))['knowledge_state']
        self.assertEqual(flow['status'], 'missing_evidence')

    async def test_parallel_comparison_drafts_every_subject(self):
        await self.add('C20说明', ['C20'], ['F04'], 'C20使用F04材料。C20为纯F04制品。')
        seen = {}

        def hook(stage, payload, result):
            if stage == 'draft':
                seen['required_subjects'] = payload.get('required_subjects')
            return result
        self.adapter.hook = hook
        result = await self.ask('比较A17和C20能否滚筒烘干，分别依据什么？')
        flow = result['knowledge_state']
        self.assertEqual(seen['required_subjects'], ['A17', 'C20'])
        self.assertEqual(flow['status'], 'verified')
        self.assertEqual({c['subject'] for c in flow['accepted_claims']}, {'A17', 'C20'})

class CompositionBoundaryTest(unittest.TestCase):
    """仅测试用，阻止模型措辞或百分比绕过纯料原文证据。"""
    def test_model_purity_word_cannot_replace_source_purity(self):
        evidence=document_evidence('C19棉含量80%。',['C19'],['F05'])
        for value in ('纯棉','pure','混纺','blend'):
            with self.subTest(value=value), self.assertRaises(KnowledgeBindingError):
                bind_fact(dict(source_id='e1',subject='C19',predicate='composition',value=value,start=0,end=len('C19棉含量80%。'),applicability='subject'),evidence)

    def test_percentage_remains_raw_even_with_purity_text(self):
        text='C20为纯F04制品，含量100%。'
        fact=dict(source_id='e1',subject='C20',predicate='composition',value='100%',start=0,end=len(text),applicability='subject')
        self.assertEqual(bind_fact(fact,document_evidence(text,['C20'],['F04']))['value'],'100%')


if __name__ == '__main__':
    unittest.main()
