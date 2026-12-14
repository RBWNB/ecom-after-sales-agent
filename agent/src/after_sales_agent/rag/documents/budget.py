"""Request-scoped knowledge limits shared with existing model nodes; no provider configuration is read."""
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
import os
import time

_current = ContextVar('knowledge_model_budget', default=None)


class KnowledgeLimit(RuntimeError):
    """Stable limit exit; not a service error or permission to reset a subgraph."""


@dataclass(frozen=True)
class KnowledgeLimits:
    """Configurable engineering defaults can only be tightened before calibration."""
    rounds: int = 3
    queries: int = 6
    blocks: int = 60
    tokens: int = 6000
    plans: int = 3
    drafts: int = 1
    verifications: int = 1
    seconds: float = 60

    def __post_init__(self):
        ceilings = dict(rounds=3, queries=6, blocks=60, tokens=6000, plans=3, drafts=1, verifications=1, seconds=60)
        for name, ceiling in ceilings.items():
            value = getattr(self, name)
            if isinstance(value, bool) or name != 'seconds' and type(value) is not int or not 0 < value <= ceiling:
                raise ValueError('KNOWLEDGE_LIMIT_CONFIGURATION')

    @classmethod
    def configured(cls):
        return cls(**{key: (float if key == 'seconds' else int)(os.getenv('KNOWLEDGE_MAX_' + key.upper(), str(value)))
                      for key, value in cls().__dict__.items()})


def check_deadline(flow):
    if time.time() >= flow['deadline_at']:
        raise KnowledgeLimit('deadline')


class EvidenceAllowance:
    """One mutable allowance for all subqueries; parent contexts count once and child admission never exceeds the cap."""
    def __init__(self, usage, limits, encoding):
        self.usage, self.limits, self.encoding = usage, limits, encoding
        usage.setdefault('blocks', []); usage.setdefault('contexts', []); usage.setdefault('tokens', 0)

    def admit(self, rows):
        accepted = []
        for row in rows:
            key = '|'.join(str(row[k]) for k in ('source_type', 'document_id', 'version_id', 'chunk_id'))
            if key not in self.usage['blocks']:
                if len(self.usage['blocks']) >= self.limits.blocks:
                    self.usage['exhausted'] = 'blocks'; break
                self.usage['blocks'].append(key)
            accepted.append(row)
        if len(self.usage['blocks']) >= self.limits.blocks: self.usage['exhausted']='blocks'
        return accepted

    def take(self, key, text):
        identity = '|'.join(key)
        if identity in self.usage['contexts']:
            return True
        size = len(self.encoding.encode_ordinary(text))
        if self.usage['tokens'] + size > self.limits.tokens:
            self.usage['exhausted'] = 'tokens'; return False
        self.usage['contexts'].append(identity); self.usage['tokens'] += size
        if self.usage['tokens'] >= self.limits.tokens: self.usage['exhausted']='tokens'
        return True


def charge(kind):
    budget = _current.get()
    if budget is None:
        return
    calls = budget['calls']
    if calls.get(kind, 0) >= budget['limits'][kind]:
        raise KnowledgeLimit('model_' + kind)
    calls[kind] = calls.get(kind, 0) + 1


async def budgeted(node, state):
    """Persist charged attempts even when an existing node catches a failed model call and falls back."""
    flow = state.get('knowledge_state') or {}
    enabled = flow.get('active') and flow.get('turn_id') == state.get('turn_id')
    execution = deepcopy(state.get('execution_budget') or {})
    quota = execution.get('knowledge') if enabled else None
    token = _current.set(quota)
    try:
        delta = await node(state)
    finally:
        _current.reset(token)
    if quota is not None:
        delta['execution_budget'] = {**execution, **delta.get('execution_budget', {}), 'knowledge': quota}
        updated = deepcopy(delta.get('knowledge_state', flow))
        updated['budget']['model_calls'] = dict(quota['calls'])
        delta['knowledge_state'] = updated
    return delta


class BudgetedModelAdapter:
    """Delegate existing adapter contracts, charging actual attempts across knowledge and business nodes without fake logs."""
    def __init__(self, adapter):
        self.adapter = adapter

    def __getattr__(self, name):
        return getattr(self.adapter, name)

    async def plan(self, *args, **kwargs):
        charge('plan'); return await self.adapter.plan(*args, **kwargs)

    async def invoke(self, *args, **kwargs):
        charge('draft'); return await self.adapter.invoke(*args, **kwargs)

    async def check_evidence(self, *args, **kwargs):
        charge('verify'); return await self.adapter.check_evidence(*args, **kwargs)

    async def knowledge(self, stage, payload):
        charge(stage)
        if self.adapter.provider != 'mock':
            from after_sales_agent.evaluation.knowledge_paid_transport import authorized_model
            if not authorized_model(self.adapter):raise ValueError('KNOWLEDGE_MOCK_ADAPTER_REQUIRED')
        return await self.adapter.knowledge(stage, payload)
