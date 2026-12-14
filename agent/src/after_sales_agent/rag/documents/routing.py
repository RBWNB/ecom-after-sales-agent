"""C111 narrow mixed-message projection. Existing business authorization and Java precheck remain authoritative."""
import re
from after_sales_agent.tools.business_routing import _EXPLICIT_REFUND_PRECHECK,_TARGET_FIRST_PRECHECK,_POLICY_TERMS,_QUOTED_TEXT
from after_sales_agent.rag.documents.retrieval import resolve_entities


def knowledge_precheck_without_extra_policy(query,flow,plan,route):
    """Only one explicit precheck plus unambiguous metadata-scoped knowledge clauses can omit duplicate FAQ work."""
    if (not flow.get('closed') or flow.get('status')!='verified' or not flow.get('mixed') or plan.question
            or route.user_requested_human or set(route.required_business_tools)!={'query_order','query_logistics','refund_preview'}):return False
    # A quoted/request-example clause is not silently discarded to manufacture this optimization.
    if _QUOTED_TEXT.search(query):return False
    catalog=flow.get('catalog',{});terms=[w for key,values in catalog.get('aspect_terms',{}).items() if key!='policy' for w in values]
    clauses=[c.strip() for c in re.split(r'[，,。；;！!？?\n]+|同时|并且',query) if c.strip()]
    prechecks=knowledge=0
    for clause in clauses:
        if _EXPLICIT_REFUND_PRECHECK.fullmatch(clause) or _TARGET_FIRST_PRECHECK.fullmatch(clause):prechecks+=1;continue
        entities=resolve_entities(clause,catalog)
        if (entities['question'] or not (entities['products'] or entities['materials'])
                or any(term in clause for term in _POLICY_TERMS) or not any(term in clause for term in terms)):return False
        knowledge+=1
    return prechecks==1 and knowledge>0
