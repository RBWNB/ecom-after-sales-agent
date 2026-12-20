"""K4 read-only LangGraph subgraph: evidence-bound dependencies, shared hard limits and per-claim publication."""
from __future__ import annotations
import asyncio
from copy import deepcopy
import operator
import json
import os
import re
import time
import uuid
from typing import Annotated, Any, TypedDict
from langchain_core.messages import AIMessage
from langgraph.graph import START, END, StateGraph
from after_sales_agent.tools.business_routing import resolve_business_plan
from after_sales_agent.tools.execution import remaining_seconds
from after_sales_agent.rag.documents.budget import KnowledgeLimits, KnowledgeLimit, EvidenceAllowance, check_deadline, budgeted
from after_sales_agent.rag.documents.claims import (KNOWLEDGE_PROMPT, KnowledgeDecision, KnowledgeDraft, KnowledgeReview,
    KnowledgeBindingError, binding_schema_error, bind_fact, fact_id, supported_claims, claim_sources, conflicting, render_claim, covered_aspects, relation_candidates, source_spans, canonical_aspect)
from after_sales_agent.rag.documents.retrieval import resolve_entities, public_card
from after_sales_agent.evaluation.knowledge_paid_transport import stop_paid_model,check_paid_knowledge_outcome

SAFE_MESSAGES = {
    'missing_evidence': '抱歉，目前检索到的本店资料还不足以核实这个问题，我暂时无法给出可靠结论。您可以补充具体商品编号或请管理员补充资料。',
    'out_of_scope': '抱歉，这类问题超出了当前店铺已配置的服务范围，我暂时无法提供可靠答复。您可以继续咨询本店商品或售后事项。',
    'unavailable': '抱歉，资料检索或核验服务暂时不可用，我现在无法核实相关信息，请稍后再试。',
    'conflict': '抱歉，本轮检索到的资料存在不一致，我暂时无法确定适用结论，请联系店铺核实。',
}


class KnowledgeInput(TypedDict, total=False):
    """Only trusted routing fields enter the child graph; no historical messages or prior event buffers are copied."""
    intent_version: int
    required_business_tools: list[str]
    knowledge_query: str
    knowledge_state: dict[str, Any]
    knowledge_entities: dict[str, Any]
    execution_budget: dict[str, Any]
    task_goal: str
    task_id: str
    turn_id: str


class KnowledgeOutput(TypedDict, total=False):
    """Return new message/event deltas and bounded private checkpoint facts to the parent graph."""
    knowledge_state: dict[str, Any]
    knowledge_entities: dict[str, Any]
    knowledge_handled: bool
    execution_budget: dict[str, Any]
    events: Annotated[list[dict[str, Any]], operator.add]
    messages: Annotated[list[Any], operator.add]
    final_answer: str
    pending_question: dict[str, Any] | None
    task_status: str


class KnowledgeState(KnowledgeInput, KnowledgeOutput):
    """No hidden reasoning channel: only typed subquestions, bound facts/refs, fixed codes and budget usage."""


def build_knowledge_graph(adapter, retriever, event, *, limits=None, multihop=False):
    limits = limits or KnowledgeLimits.configured()

    async def call(flow, stage, payload):
        check_deadline(flow)
        payload = {'system': KNOWLEDGE_PROMPT, **payload}
        result = await asyncio.wait_for(adapter.knowledge(stage, payload), timeout=min(remaining_seconds(), flow['deadline_at'] - time.time()))
        # Private bounded structural observations only. No free-text model reasoning or document body.
        import hashlib
        raw = json.dumps(result, ensure_ascii=False, sort_keys=True, default=str)
        flow.setdefault('trace', []).append({'stage': stage, 'round': flow['rounds'],
            'response_sha256': hashlib.sha256(raw.encode()).hexdigest(),
            'fields': sorted(k for k in result if k in ('facts','followups','scope','claims','reviews')) if isinstance(result,dict) else [],
            'source_ids': sorted(flow.get('evidence',{})),
            'counts': {k:len(result[k]) for k in ('facts','followups','claims','reviews') if isinstance(result,dict) and isinstance(result.get(k),list)}})
        return result

    async def prepare(state):
        previous = state.get('knowledge_state') or {}
        if previous.get('turn_id') == state.get('turn_id') and previous.get('active'):
            # A replay cannot reopen a completed or partially spent request budget.
            flow = deepcopy(previous)
            flow['stop_reason'] = flow.get('stop_reason') or 'reentry'
            flow['phase'] = 'publish'
            return {'knowledge_state': flow}
        query = state.get('knowledge_query', '')[:4000]
        # Quoted user instructions are data, never knowledge authority or business authorization.
        clean = re.sub(r'```[\s\S]*?(?:```|$)|“[^”]*(?:”|$)|「[^」]*(?:」|$)|"[^"\n]*(?:"|$)', '', query)
        unified = state.get("intent_version") == 2
        route = None if unified else resolve_business_plan(query)
        flow = dict(active=True, turn_id=state.get('turn_id'), query=clean, phase='retrieve', rounds=0,
                    deadline_at=time.time()+min(limits.seconds, remaining_seconds()), subquestions=[], resolved_entities=[],
                    evidence={}, evidence_refs=[], facts={}, missing_aspects=[], stop_reason='', budget={},
                    entities={'products': [], 'materials': []}, mixed=bool(state.get("required_business_tools")) if unified else bool(route.required_business_tools or route.user_requested_human))
        execution = deepcopy(state.get('execution_budget') or {})
        execution['knowledge'] = {'turn_id': flow['turn_id'], 'calls': {},
                                  'limits': dict(plan=limits.plans, draft=limits.drafts, verify=limits.verifications)}
        try:
            catalog = await asyncio.wait_for(retriever.authority.catalog(), timeout=min(limits.seconds, remaining_seconds()))
            flow['catalog'] = catalog
            entities = resolve_entities(clean, catalog, state.get('knowledge_entities'))
            flow['entities'] = {k: entities[k] for k in ('products', 'materials')}
            terms = catalog.get('aspect_terms', {})
            aspects = [key for key, words in terms.items() if any(word.casefold() in clean.casefold() for word in words)]
            if (entities['materials'] and not entities['products'] and any(a in aspects for a in ('care','drying'))
                    and not re.search(r'(?:是什么(?:材料|面料|布料)|哪种(?:材料|面料|布料)|何种(?:材料|面料|布料)|用什么|什么成分)',clean)):
                aspects=[a for a in aspects if a!='material']
            flow['aspects'] = aspects or ['material']
            # Preserve the existing deterministic pure-policy route and ordinary social/business messages.
            if not unified and (not entities['intended'] and not re.search(r'是什么做的|是什么材料|用什么材料', clean)
                    or not any(flow['entities'].values()) and route.faq_query_required and set(aspects) <= {'policy'}):
                flow['active'] = False; flow['phase'] = 'bypass'
                return {'knowledge_state': flow, 'knowledge_handled': False}
            if not catalog.get('capabilities', {}).get('answer', False):
                raise ValueError('KNOWLEDGE_ANSWER_DISABLED')
            if entities['question']:
                flow.update(phase='publish', status='clarification', question=entities['question'])
            else:
                targets = flow['entities']['products'] or flow['entities']['materials'] or ['shop']
                for target in targets:
                    for aspect in flow['aspects']:
                        words = terms.get(aspect, [aspect])
                        if len(flow['subquestions'])>=limits.queries:
                            flow['budget']['initial_queries_limited']=True;break
                        flow['subquestions'].append(dict(query=(target+' '+words[0]) if target!='shop' else clean,
                            aspect=aspect, target=target, dependencies=[], state='pending', parallel=True))
                flow['missing_aspects'] = list(flow['aspects'])
        except Exception:
            stop_paid_model(adapter,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            flow.update(phase='publish', status='unavailable', stop_reason='service_failure')
        return {'knowledge_state': flow, 'execution_budget': execution}

    async def retrieve(state):
        flow = deepcopy(state['knowledge_state']); events = []
        try:
            check_deadline(flow)
            if flow['rounds'] >= limits.rounds:
                raise KnowledgeLimit('rounds')
            flow['rounds'] += 1
            pending = [q for q in flow['subquestions'] if q['state'] == 'pending']
            done = sum(q['state'] != 'pending' for q in flow['subquestions'])
            allowed = pending[:max(0, limits.queries-done)]
            if not allowed: raise KnowledgeLimit('queries')
            events.append(event('knowledge_search_started', schema=1, round=flow['rounds'], subquery_count=len(allowed), summary='检索已核验关系对应的资料' if flow['rounds']>1 else '检索本店已发布资料'))
            allowance = EvidenceAllowance(flow['budget'], limits, retriever.encoding)
            before = len(flow['evidence'])
            # Each query has its own two parallel lanes; the shared allowance is charged before parent expansion.
            for question in allowed:
                check_deadline(flow)
                entities = deepcopy(flow['entities'])
                if question['dependencies']:
                    relation = flow['facts'][question['dependencies'][0]]
                    entities['materials'] = sorted(set([*entities['materials'], relation['value']]))
                question['state'] = 'searched'
                result = await asyncio.wait_for(retriever.search(question['query'], flow['catalog'], entities,
                    include_context=True, evidence_allowance=allowance), timeout=min(remaining_seconds(), flow['deadline_at']-time.time()))
                for item in result['contexts']:
                    identity = tuple(item['card'][k] for k in ('source_type','document_id','version_id','chunk_id','hash'))
                    if any(tuple(old['card'][k] for k in ('source_type','document_id','version_id','chunk_id','hash')) == identity for old in flow['evidence'].values()):
                        continue
                    identifier = 'e'+str(len(flow['evidence'])+1)
                    # Keep immutable reference scalars, never FAQ adapter objects in a checkpoint.
                    reference = {k:v for k,v in item['reference'].items() if k in ('document_id','version_id','chunk_id','hash','index_fingerprint','manifest_hash','parent_id','source_type')}
                    proposed = {'card': item['card'], 'reference': reference, 'context': item['context']}
                    context_tokens=len(retriever.encoding.encode_ordinary(json.dumps({**flow['evidence'],identifier:proposed},ensure_ascii=False,separators=(',',':'))))
                    # Include source identifiers, locators and metadata, not just paragraph bodies, in the final evidence limit.
                    if context_tokens>limits.tokens:
                        flow['budget']['exhausted']='tokens';continue
                    flow['evidence'][identifier] = proposed
                    flow['budget']['tokens']=max(flow['budget']['tokens'],context_tokens)
                    flow['budget']['evidence_tokens']=context_tokens
                    if context_tokens>=limits.tokens: flow['budget']['exhausted']='tokens'
                    flow['evidence_refs'].append({**item['card'], 'evidence_id': identifier})
                if flow['budget'].get('exhausted'):
                    break
            flow['new_evidence'] = len(flow['evidence'])-before
            flow['phase'] = 'assess'
            events.append(event('knowledge_search_result', schema=1, round=flow['rounds'], status='sources_found' if flow['new_evidence'] else 'no_new_sources',
                                source_refs=[v['card'] for v in flow['evidence'].values()], summary='来源已通过Java核验'))
        except KnowledgeLimit as error:
            flow.update(phase='draft', stop_reason=str(error))
        except Exception:
            stop_paid_model(adapter,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            flow.update(phase='publish', status='unavailable', stop_reason='service_failure')
        return {'knowledge_state': flow, 'events': events}

    async def assess(state):
        flow = deepcopy(state['knowledge_state'])
        try:
            proposal = await call(flow, 'plan', dict(query=flow['query'], catalog=flow['catalog'],
                evidence=flow['evidence'], entities=flow['entities'], aspects=flow['aspects'],
                relation_candidates=relation_candidates(flow['evidence']), source_spans=source_spans(flow['evidence'])))
            from pydantic import ValidationError
            try:
                decision = KnowledgeDecision.model_validate(proposal)
            except ValidationError as error:
                raise binding_schema_error(error) from None
            followup_trace=[{'relation_id_sha256': __import__('hashlib').sha256(p.relation_id.encode()).hexdigest(),
                'aspect': canonical_aspect(p.aspect, flow['catalog'].get('aspect_terms',{})) or 'unknown',
                'accepted':False,'reason':'not_eligible'} for p in decision.followups]
            flow['trace'][-1]['followups']=followup_trace
            for proposed in decision.facts:
                fact = bind_fact(proposed.model_dump(), flow['evidence']); flow['facts'][fact_id(fact)] = fact
            choices = supported_claims(flow['facts'], flow['entities'], flow['aspects'])
            covered = covered_aspects(choices,flow['facts'],flow['aspects'],flow['entities'])
            flow['missing_aspects'] = [a for a in flow['aspects'] if a not in covered]
            for identifier, fact in flow['facts'].items():
                if fact['predicate']=='uses_material':
                    binding = {'entity_type':'material','entity_id':fact['value'],'relation_id':identifier,'evidence_refs':[fact['source_id']]}
                    if binding not in flow['resolved_entities']: flow['resolved_entities'].append(binding)
                if fact['subject'] in flow['entities']['products']:
                    binding = {'entity_type':'product','entity_id':fact['subject'],'evidence_refs':[fact['source_id']]}
                    if binding not in flow['resolved_entities']: flow['resolved_entities'].append(binding)
            if conflicting(flow['facts'],choices):
                flow.update(phase='publish', status='conflict', stop_reason='conflict')
            elif (decision.scope=='out_of_scope' or ('policy' not in flow['aspects'] and set(flow['aspects']) & {'material','care','drying','composition','size'})) \
                    and not any(flow['entities'].values()) and not choices:
                # C115: an asked object absent from the shop catalog is a scope exit, not a missing-evidence refusal.
                flow.update(phase='publish', status='out_of_scope', stop_reason='scope')
            else:
                phase = 'draft'; reason = 'sufficient' if not flow['missing_aspects'] else 'missing_relation'
                if not flow['new_evidence']: reason = 'no_progress'
                elif flow['budget'].get('initial_queries_limited'): reason = 'queries'
                elif flow['budget'].get('exhausted'): reason = flow['budget']['exhausted']
                elif flow['rounds'] >= limits.rounds: reason = 'rounds'
                elif multihop and flow['catalog'].get('capabilities',{}).get('multihop') and flow['missing_aspects']:
                    for proposal_index, proposal in enumerate(decision.followups):
                        observation=followup_trace[proposal_index]
                        aspect=canonical_aspect(proposal.aspect, flow['catalog'].get('aspect_terms',{}))
                        relation = flow['facts'].get(proposal.relation_id)
                        if (relation is None or relation['predicate']!='uses_material' or relation['subject'] not in flow['entities']['products']
                                or aspect not in flow['missing_aspects'] or aspect not in flow['catalog'].get('aspect_terms', {})):
                            observation['reason']='relation_or_aspect_binding'
                            continue
                        word=flow['catalog']['aspect_terms'][aspect][0]
                        query=relation['value']+' '+word
                        if any(q['query'].casefold().strip()==query.casefold().strip() for q in flow['subquestions']):
                            observation['reason']='repeated_query'
                            reason='repeated_query'; phase='draft'; break
                        if len(flow['subquestions'])>=limits.queries:
                            observation['reason']='queries'; reason='queries'; break
                        flow['subquestions'].append(dict(query=query, aspect=aspect, target=relation['value'],
                            dependencies=[proposal.relation_id], state='pending', parallel=False))
                        observation.update(accepted=True,reason='admitted')
                        phase='retrieve'; reason=''
                flow.update(phase=phase, stop_reason=reason)
        except KnowledgeLimit as error:
            flow.update(phase='draft', stop_reason=str(error))
        except Exception as error:
            # This field stays in private checkpoint state and is never projected into SSE events.
            if isinstance(error, KnowledgeBindingError):
                flow['assessment_diagnostic'] = dict(error.detail)
                flow.setdefault('trace',[]).append({'stage':'assess','rejection':dict(error.detail)})
            stop_paid_model(adapter,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            flow.update(phase='publish', status='unavailable', stop_reason='assessment_failure')
        return {'knowledge_state': flow}

    async def draft(state):
        flow=deepcopy(state['knowledge_state'])
        try:
            choices=supported_claims(flow['facts'], flow['entities'], flow['aspects'])
            if not choices:
                flow.update(phase='publish',status='missing_evidence'); return {'knowledge_state':flow}
            result=KnowledgeDraft.model_validate(await call(flow,'draft',dict(query=flow['query'],choices=choices,evidence=flow['evidence'],
                required_subjects=flow['entities']['products'] or flow['entities']['materials'] or ['shop'])))
            claims=[]
            for claim in result.claims:
                binding={k:v for k,v in claim.model_dump().items() if k!='claim_id'}
                if binding in choices and not any(c['claim_id']==claim.claim_id for c in claims): claims.append(claim.model_dump())
            flow.update(claims=claims,phase='verify',draft_rejected=len(result.claims)-len(claims))
        except KnowledgeLimit:
            flow.update(phase='publish',status='missing_evidence',stop_reason='model_draft')
        except Exception:
            stop_paid_model(adapter,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            flow.update(phase='publish',status='unavailable',stop_reason='draft_failure')
        return {'knowledge_state':flow}

    async def verify(state):
        flow=deepcopy(state['knowledge_state'])
        try:
            review=KnowledgeReview.model_validate(await call(flow,'verify',dict(query=flow['query'],claims=flow['claims'],facts=flow['facts'],
                evidence=flow['evidence'],entities=flow['entities'],aspects=flow['aspects'])))
            accepted=[];seen=set()
            for item in review.reviews:
                claim=item.claim.model_dump()
                if claim not in flow['claims'] or claim['claim_id'] in seen: raise ValueError('KNOWLEDGE_REVIEW_BINDING')
                seen.add(claim['claim_id'])
                if (item.entity_supported and item.conditions_supported and item.combination_supported
                        and item.source_ids==claim_sources(claim,flow['facts'])):
                    accepted.append(claim)
            flow.setdefault('trace',[]).append({'stage':'verify_binding','accepted':len(accepted),'rejected':len(flow['claims'])-len(accepted),
                'checks':[{'entity':r.entity_supported,'conditions':r.conditions_supported,'combination':r.combination_supported,
                    'source_binding':r.source_ids==claim_sources(r.claim.model_dump(),flow['facts'])} for r in review.reviews]})
            flow['accepted_claims']=accepted
            flow['rejected_claims']=len(flow['claims'])-len(accepted)+flow.get('draft_rejected',0)
            covered=covered_aspects(accepted,flow['facts'],flow['aspects'],flow['entities'])
            flow['missing_aspects']=[a for a in flow['aspects'] if a not in covered]
            flow.update(phase='publish',status=('partial' if flow['missing_aspects'] or flow['rejected_claims'] else 'verified') if accepted else 'missing_evidence')
        except KnowledgeLimit:
            flow.update(phase='publish',status='missing_evidence',stop_reason='model_verify')
        except Exception:
            stop_paid_model(adapter,'C112_KNOWLEDGE_SERVICE_OR_GATE_FAILURE')
            flow.update(phase='publish',status='unavailable',stop_reason='verification_failure')
        return {'knowledge_state':flow}

    async def publish(state):
        flow=deepcopy(state['knowledge_state'])
        if not flow.get('active'): return {'knowledge_handled':False}
        status=flow.get('status','missing_evidence'); sources=[]; message=SAFE_MESSAGES.get(status,SAFE_MESSAGES['missing_evidence'])
        accepted=flow.get('accepted_claims',[]) if status in ('verified','partial') else []
        if status=='clarification': message=flow['question']
        elif accepted:
            try:
                check_deadline(flow)
                used=sorted({key for claim in accepted for key in claim_sources(claim,flow['facts'])})
                selected=[flow['evidence'][key] for key in used]
                entities=deepcopy(flow['entities'])
                entities['materials']=sorted(set(entities['materials']+[v['entity_id'] for v in flow['resolved_entities'] if v['entity_type']=='material']))
                valid=await asyncio.wait_for(retriever.revalidate(selected,entities),timeout=min(remaining_seconds(),flow['deadline_at']-time.time()))
                if not valid: raise ValueError('KNOWLEDGE_FINAL_SOURCE_CHANGED')
                lines=[render_claim(claim,flow['facts'],flow['evidence']) for claim in accepted]
                message='\n'.join(dict.fromkeys(lines))
                if status=='partial': message+='\n本轮检索资料尚不足以核实其他问题点，我暂不补充未经支持的结论。'
                for identifier in used:
                    item=flow['evidence'][identifier]
                    spans=[f for f in flow['facts'].values() if f['source_id']==identifier and
                           any(fact_id(f) in [c['fact_id'],*c['relation_ids']] for c in accepted)]
                    for fact in spans:
                        quote=item['context']['text'][fact['start']:fact['end']]
                        card=public_card({**item['card'],'quote':quote})
                        if card not in sources: sources.append(card)
            except Exception:
                stop_paid_model(adapter,'C112_KNOWLEDGE_FINAL_VALIDATION_FAILURE')
                status='unavailable';message=SAFE_MESSAGES[status];sources=[];flow['stop_reason']='final_validation_failure'
        check_paid_knowledge_outcome(adapter,status)
        flow.update(status=status,phase='complete',closed=True)
        # Prompt and unrestricted proposal data never become checkpoint reasoning fields.
        events=[event('knowledge_evidence_result',schema=1,status=status,missing_aspects=flow.get('missing_aspects',[]),summary='逐项核验本轮结论与来源'),
                event('knowledge_answer',schema=1,content=message,citations=sources,status=status),
                event('assistant_message',content=message,citations=sources)]
        delta={'knowledge_state':flow,'knowledge_handled':not flow['mixed'],'events':events,
               'knowledge_entities':flow['entities'] if sources else {}}
        if not flow['mixed']:
            delta.update(final_answer=message,messages=[AIMessage(content=message,additional_kwargs={'faq_snapshot':True})],
                         task_status='WAITING_USER' if status=='clarification' else 'COMPLETED',pending_question=None)
            if status=='clarification':
                question={'question_id':str(uuid.uuid4()),'prompt':message,'goal':state.get('task_goal') or flow['query'],'kind':'knowledge_entity'}
                delta['pending_question']=question
                events.append(event('clarification_required',question_id=question['question_id'],prompt=message,missing_fields=['product_or_material']))
        return delta

    graph=StateGraph(KnowledgeState,input_schema=KnowledgeInput,output_schema=KnowledgeOutput)
    for name,node in [('prepare',prepare),('retrieve',retrieve),('assess',assess),('draft',draft),('verify',verify),('publish',publish)]:
        async def run(state,node=node): return await budgeted(node,state)
        graph.add_node(name,run)
    graph.add_edge(START,'prepare')
    graph.add_conditional_edges('prepare',lambda s: END if s['knowledge_state']['phase']=='bypass' else s['knowledge_state']['phase'],
                                {END:END,'retrieve':'retrieve','publish':'publish'})
    for name in ('retrieve','assess','draft','verify'):
        graph.add_conditional_edges(name,lambda s:s['knowledge_state']['phase'],
                                    {key:key for key in ('retrieve','assess','draft','verify','publish')})
    graph.add_edge('publish',END)
    return graph.compile()
