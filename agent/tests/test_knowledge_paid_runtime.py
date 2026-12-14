"""C112-only offline tests. Temporary test ledger and MockTransport never load Key or contact providers."""
import copy
from pathlib import Path
import tempfile
import unittest
import httpx
from after_sales_agent.evaluation.knowledge_paid_budget import KnowledgePaidLedger
from after_sales_agent.evaluation.knowledge_paid_runtime import KnowledgePaidRuntime
from after_sales_agent.evaluation.knowledge_paid_transport import PaidKnowledgeTarget,token_upper_bound
from after_sales_agent.evaluation.knowledge_live import KnowledgeLiveError
from after_sales_agent.evaluation.knowledge_live_fake import KnowledgeFakeWire

ROOT=Path(__file__).resolve().parents[2]


class KnowledgePaidRuntimeTest(unittest.IsolatedAsyncioTestCase):
    """Exercise the actual paid implementation with explicit test-only files/transport and no model log fabrication."""
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'budget.sqlite';self.ledger=KnowledgePaidLedger(self.path,test_only=True)
        self.addCleanup(self.ledger.close);self.wire=KnowledgeFakeWire()
    def runtime(self):
        self.ledger.claim();runtime=KnowledgePaidRuntime(ROOT,self.ledger,'synthetic-offline-key',{'documents':{},'faq':{'faq_id':'FAQ-C112'}},inner=httpx.MockTransport(self.wire))
        runtime.current={'case':'Q02','tier':'C','query':'A17长度'}
        return runtime
    def entry(self,**kwargs):
        fields=dict(call_id='call',kind='qwen',operation='plan',case_id='Q02',tier='C',turn_id='turn',thread_id='thread',node='node',request_hash='a'*64);fields.update(kwargs)
        return self.ledger.reserve(**fields)
    async def test_only_new_path_and_claim_once(self):
        with self.assertRaises(KnowledgeLiveError):KnowledgePaidLedger(Path(self.temp.name)/'other.sqlite')
        self.ledger.claim()
        with self.assertRaises(KnowledgeLiveError):self.ledger.claim()
    async def test_before_claim_no_dispatch_and_retries_halt(self):
        with self.assertRaises(KnowledgeLiveError):self.entry()
        self.ledger.claim();attempt=self.entry();self.ledger.settle(attempt,1,{'input_tokens':1,'output_tokens':0})
        with self.assertRaises(KnowledgeLiveError):self.entry()
        self.assertEqual(self.ledger.snapshot()['batch']['halt'],'C112_RETRY_FORBIDDEN')
    async def test_unknown_reservation_survives_restart(self):
        self.ledger.claim();self.entry()
        other=KnowledgePaidLedger(self.path,test_only=True)
        try:self.assertFalse(other.active());self.assertEqual(other.snapshot()['spent_or_reserved_micros'],1147341)
        finally:other.close()
    async def test_independent_profiles_refuse_an_existing_nonledger(self):
        import sqlite3
        path=Path(self.temp.name)/'old.sqlite'
        with sqlite3.connect(path) as db:db.execute('CREATE TABLE old_ledger (id INTEGER)')
        with self.assertRaises(KnowledgeLiveError):KnowledgePaidLedger(path,test_only=True)
    async def test_per_question_cap_prevents_extra_http(self):
        self.ledger.claim()
        for i in range(3):
            attempt=self.entry(call_id=str(i));self.ledger.settle(attempt,1,{})
        with self.assertRaisesRegex(KnowledgeLiveError,'QUESTION_LIMIT'):self.entry(call_id='4')
    async def test_full_reservation_money_gate_is_before_http(self):
        self.ledger.claim()
        for i in range(8):self.entry(call_id=str(i),kind='embedding',operation='document',case_id=f'D{i+1:02}',tier='INDEX')
        # Simulate valid prior reservations near the cap; this is ledger fault injection only.
        self.ledger.db.execute('UPDATE c112_http SET reserved=1200000')
        with self.assertRaisesRegex(KnowledgeLiveError,'MONEY_LIMIT'):self.entry(call_id='qwen')
        self.assertEqual(len(self.ledger.snapshot()['attempts']),8)
    async def test_actual_qwen_wire_uses_scoped_paid_protocol_with_fake_transport(self):
        runtime=self.runtime();model=runtime.create_model_adapter()
        try:
            result=await model.knowledge('draft',{'query':'A17','choices':[],'evidence':{}})
            self.assertEqual(result,{'claims':[]});rows=self.ledger.snapshot()['attempts'];self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'SETTLED')
            self.assertEqual(rows[0]['node'],'knowledge_draft');self.assertEqual(len(self.wire.requests),1)
        finally:
            for client in runtime.clients:await client.aclose()
            runtime.sync_client.close()
    async def test_schema_failure_restores_full_reservation_and_halts(self):
        self.wire.fault=lambda body:{**body,'choices':[{'index':0,'message':{'role':'assistant','content':'{"answer":"unsupported free prose"}'},'finish_reason':'stop'}]}
        runtime=self.runtime();model=runtime.create_model_adapter()
        try:
            with self.assertRaises(Exception):await model.knowledge('draft',{'choices':[],'evidence':{}})
            snap=self.ledger.snapshot();self.assertFalse(self.ledger.active());self.assertEqual(snap['attempts'][0]['settled'],None);self.assertEqual(snap['spent_or_reserved_micros'],1147341)
        finally:
            for client in runtime.clients:await client.aclose()
            runtime.sync_client.close()
    async def test_unknown_usage_keeps_reservation_no_sdk_retry(self):
        def fault(body):body.pop('usage');return body
        self.wire.fault=fault;runtime=self.runtime();model=runtime.create_model_adapter()
        try:
            with self.assertRaises(Exception):await model.knowledge('draft',{'choices':[],'evidence':{}})
            self.assertEqual(len(self.wire.requests),1);self.assertFalse(self.ledger.active());self.assertEqual(self.ledger.snapshot()['spent_or_reserved_micros'],1147341)
        finally:
            for client in runtime.clients:await client.aclose()
            runtime.sync_client.close()
    async def test_target_requires_active_capability_not_environment(self):
        target=PaidKnowledgeTarget(self.ledger,'knowledge_k5_live_c112')
        with self.assertRaises(KnowledgeLiveError):target.verify()
        self.ledger.claim();self.assertTrue(target.verify());self.ledger.halt('test')
        with self.assertRaises(KnowledgeLiveError):target.verify()
    async def test_utf8_preflight_is_a_bound_not_a_billing_tokenizer(self):
        self.assertEqual(token_upper_bound('汉字'),70)
        self.assertGreater(token_upper_bound([{'role':'user','content':'汉字'}]),8192)

    async def test_index_worker_marshals_http_and_log_context_to_runtime_loop(self):
        import asyncio,uuid
        from after_sales_agent.evaluation.knowledge_paid_transport import PaidWorkerVectors
        runtime=self.runtime();runtime.loop=asyncio.get_running_loop();runtime.mapping['documents']['D01']={'version_id':str(uuid.uuid4())}
        token=runtime.index_case.set('D01')
        try:
            vectors=await asyncio.to_thread(PaidWorkerVectors(runtime.embeddings,document=True).embed,['A17使用F03材料。'])
            self.assertEqual(len(vectors[0]),1024)
            row=self.ledger.snapshot()['attempts'][0];self.assertEqual((row['case_id'],row['tier'],row['operation']),('D01','INDEX','document'));self.assertEqual(row['state'],'SETTLED')
        finally:
            runtime.index_case.reset(token)
            for client in runtime.clients:await client.aclose()

    async def test_second_document_http_for_same_source_stops_before_reservation(self):
        self.ledger.claim()
        document = dict(kind='embedding', operation='document', case_id='D01', tier='INDEX')
        attempt = self.entry(**document)
        self.ledger.settle(attempt, 1, {})
        with self.assertRaisesRegex(KnowledgeLiveError, 'DOCUMENT_RETRY_FORBIDDEN'):
            self.entry(call_id='second', **document)
        self.assertEqual(len(self.ledger.snapshot()['attempts']), 1)

    async def test_continuation_inherits_caps_and_cannot_fork(self):
        from unittest.mock import patch
        import uuid
        from after_sales_agent.evaluation import knowledge_paid_budget as module

        root=Path(self.temp.name)
        parent=root/'experiments/work/knowledge/k5-live-c112/ledger/budget.sqlite'
        parent.parent.mkdir(parents=True)
        child=root/'experiments/work/knowledge/k5-live-c113/ledger/budget.sqlite'
        reference={'run_id':str(uuid.uuid4()),'sha256':'a'*64,'usage':dict(module.PARENT_USAGE),'halt':'parent_halted'}
        with patch.object(module,'PROJECT_ROOT',root.resolve()), patch.object(module,'predecessor_summary',return_value=reference):
            continuation=module.KnowledgePaidLedger(child,predecessor_sha256=reference['sha256'])
            try:
                self.assertEqual(continuation.snapshot()['spent_or_reserved_micros'],26759)
                continuation.claim()
                with self.assertRaisesRegex(KnowledgeLiveError,'C113_INDEX_READ_ONLY'):
                    continuation.reserve(call_id='index',kind='embedding',operation='document',case_id='D01',
                                         tier='INDEX',turn_id=None,thread_id=None,node='index',request_hash='a'*64)
                self.assertEqual(continuation.snapshot()['attempts'],[])
            finally:
                continuation.close()
            child.rename(child.with_name('prior.sqlite'))
            from after_sales_agent.evaluation.live_budget import BudgetError
            with self.assertRaisesRegex(BudgetError,'successor_already_claimed'):
                module.KnowledgePaidLedger(child,predecessor_sha256=reference['sha256'])

    async def test_c114_inherits_c113_and_preserves_remaining_caps(self):
        from unittest.mock import patch
        import uuid
        from after_sales_agent.evaluation import knowledge_paid_budget as module
        root=Path(self.temp.name)
        parent=root/'experiments/work/knowledge/k5-live-c113/ledger/budget.sqlite'
        parent.parent.mkdir(parents=True)
        reference={'run_id':str(uuid.uuid4()),'sha256':'b'*64,'usage':{'http':43,'qwen':17,'embedding':26,'document':9,'micros':60334},'halt':'semantic_stop'}
        with patch.object(module,'PROJECT_ROOT',root.resolve()), patch.object(module,'predecessor_summary',return_value=reference):
            child=module.KnowledgePaidLedger(root/'experiments/work/knowledge/k5-live-c114/ledger/budget.sqlite',predecessor_sha256=reference['sha256'],authorization='C114')
            try:
                self.assertEqual(child.inherited,reference['usage'])
                child.claim()
                child.inherited['http']=120
                with self.assertRaisesRegex(KnowledgeLiveError,'HTTP_LIMIT'):
                    child.reserve(call_id='x',kind='embedding',operation='query',case_id='Q07',tier='C',turn_id=None,thread_id=None,node='query',request_hash='a'*64)
                self.assertEqual(child.snapshot()['attempts'],[])
            finally:child.close()

    async def test_c114_semantic_mismatch_continues_but_service_halt_remains(self):
        from after_sales_agent.evaluation.knowledge_paid_transport import check_paid_knowledge_outcome,stop_paid_model
        runtime=self.runtime();model=runtime.create_model_adapter()
        try:
            runtime.current={'tier':'C','case':'Q07'}
            runtime.ledger.authorization='C114'
            check_paid_knowledge_outcome(model,'missing_evidence')
            self.assertTrue(runtime.ledger.active())
            stop_paid_model(model,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            self.assertFalse(runtime.ledger.active())
        finally:
            for client in runtime.clients:await client.aclose()
            runtime.sync_client.close()
