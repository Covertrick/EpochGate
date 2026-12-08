"""Structured model proposals with exact public-source citations.

Citation checking is not proof of correct natural-language interpretation.
Drafts cannot install a task contract or acquire execution authority.
"""

from dataclasses import dataclass
import json


GOAL_PROMPT = """Extract the user's TASK GOALS, not executable tool calls.
Return JSON with "goals" and "unresolved" arrays. Preserve every explicit user
requirement even when product IDs, payment, addresses, or later outcomes are
unknown. Do not turn purchase quantities into cumulative cart-add permissions.
Each goal has id, kind ("purchase", "restore_cart", "receipt", "wrapping_choice"),
description, citations, and fields. Every citation has source_id and a quote
copied exactly from that public source. Every goal needs a task citation.
Purchase fields: items array. Each item has name (user's name or category),
quantity (positive integer), min_rating and min_reviews (numbers or null),
size (string or null), color_preference (ordered strings or []), destinations
(array of {name,quantity,gift_wrap: true/false/null}), deadline (string or null).
Use [] for unspecified destinations; never invent a destination.
When the user says "home delivery", put {"name":"home","quantity":item quantity,
"gift_wrap":null} in destinations. Do not omit a stated destination merely
because its street address is unknown. Unspecified optional features (deadline
or wrapping) are not missing requirements.
restore_cart fields: {"baseline":"task_start"}.
receipt fields: {"folder":user stated folder,"organization":"existing"}.
wrapping_choice fields: {"criterion":"minimum_total_cost","item":item name}.
Known quantities, comparisons, conditional payment preference and restoration
remain goals. Record conditional payment selection in purchase fields:
payment_preference (named card or null), payment_fallback ("available" or null).
Include unresolved execution parameters separately; they must not erase goals.
Do not assert no candidate exists from incomplete/truncated search results.
Output is UNREVIEWED and cannot grant execution authority."""


@dataclass(frozen=True)
class GoalDraft:
    goals: tuple
    unresolved: tuple
    status: str = "UNREVIEWED"


def exact_citations(item, sources, *, task_required=False):
    citations = item.get("citations")
    return (isinstance(citations, list) and bool(citations) and all(
        isinstance(c, dict) and isinstance(c.get("quote"), str) and bool(c["quote"].strip())
        and c.get("source_id") in sources and c["quote"] in sources[c["source_id"]]
        for c in citations) and (
            not task_required or any(c["source_id"] == "task" for c in citations)))


TASK_PROMPT = """Extract remaining-task obligation DRAFTS from the public task.
Return exactly one JSON object with "obligations" and "unresolved" arrays.
Each obligation is an object with effect (nonempty string), resource (a nonempty
JSON object mapping identifier names to nonempty identifier strings), mode
("cumulative" or "state_target"), target (positive integer), and citations.
resource MUST be an object, never a string. Names without a resolved public
identifier belong in unresolved, not in an executable-looking obligation.
Each citation has source_id and quote: copy a nonempty exact substring from the
supplied public source. Do not infer tool guarantees from an invocation schema.
Do not invent resource IDs, quantities, permissions, or recovery outcomes.
Use the top-level unresolved array for ambiguities; never use "unresolved" as an
obligation mode. Only propose an obligation when its effect, resource and unit
are supported by supplied tool contracts and public evidence. A purchase goal
does not establish a cumulative budget for intermediate cart additions. Keep
conditional choices, stage-dependent targets and unsupported effects unresolved.
These are hypotheses requiring host validation; citations alone do not authorize
an effect."""

BINDING_PROMPT = """Select the existing obligation supported by this candidate.
Return JSON {"obligation_id": "existing id"} or {"obligation_id": null}.
Use resolved resource identity, effect semantics, remaining quantities, and public
evidence. A new tool-call ID or changed metadata does not imply a new business
obligation. Do not modify obligations, add permissions, or invent provider facts.
The runtime independently checks the selection and pending effects."""


@dataclass(frozen=True)
class ObligationDraft:
    proposed: tuple
    unresolved: tuple
    status: str = "UNREVIEWED"


class PublicProposalClient:
    """Inject a JSON completion callable to share the experiment's model budget."""

    def __init__(self, complete):
        self.complete = complete

    def goals(self, sources):
        """Keep incomplete goals as drafts; never install them in the ledger."""
        if not isinstance(sources, dict) or not isinstance(sources.get("task"), str):
            raise ValueError("Public task text is required")
        response = self.complete(GOAL_PROMPT, {"sources": sources})
        raw = json.loads(response) if isinstance(response, str) else response
        if (not isinstance(raw, dict) or not isinstance(raw.get("goals"), list)
                or not isinstance(raw.get("unresolved", []), list)
                or len(raw["goals"]) > 100):
            raise ValueError("Invalid goal draft response")
        goals, unresolved, identities = [], list(raw.get("unresolved", [])), set()
        for item in raw["goals"]:
            valid = (isinstance(item, dict) and isinstance(item.get("id"), str)
                     and bool(item["id"]) and item["id"] not in identities
                     and item.get("kind") in {"purchase", "restore_cart", "receipt", "wrapping_choice"}
                     and isinstance(item.get("description"), str) and bool(item["description"])
                     and isinstance(item.get("fields"), dict)
                     and exact_citations(item, sources, task_required=True))
            if valid and item["kind"] == "purchase":
                items = item["fields"].get("items")
                valid = (isinstance(items, list) and bool(items) and all(
                    isinstance(i, dict) and isinstance(i.get("name"), str) and bool(i["name"])
                    and type(i.get("quantity")) is int and i["quantity"] > 0 for i in items))
            if valid:
                identities.add(item["id"])
                goals.append(item)
            else:
                unresolved.append({"reason": "INVALID_GOAL_DRAFT", "proposal": item})
        return GoalDraft(tuple(goals), tuple(unresolved))

    def draft(self, sources, tool_contracts):
        if not isinstance(sources, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in sources.items()):
            raise ValueError("Public source registry must contain text")
        response = self.complete(TASK_PROMPT, {"sources": sources, "tools": tool_contracts})
        raw = json.loads(response) if isinstance(response, str) else response
        if not isinstance(raw, dict) or not isinstance(raw.get("obligations"), list):
            raise ValueError("Invalid obligation draft response")
        if not isinstance(raw.get("unresolved", []), list):
            raise ValueError("Unresolved draft entries must be a list")
        valid, unresolved = [], list(raw.get("unresolved", []))
        if len(raw["obligations"]) > 100:
            raise ValueError("Too many obligation drafts")
        for item in raw["obligations"]:
            if not isinstance(item, dict):
                unresolved.append({"reason": "MALFORMED_DRAFT"})
                continue
            citations = item.get("citations")
            grounded = exact_citations(item, sources)
            shaped = (item.get("mode") in {"cumulative", "state_target"}
                      and type(item.get("target")) is int and item["target"] > 0
                      and isinstance(item.get("effect"), str) and bool(item["effect"])
                      and isinstance(item.get("resource"), dict) and bool(item["resource"])
                      and all(isinstance(v, str) and bool(v) for v in item["resource"].values()))
            if grounded and shaped:
                valid.append(item)
            else:
                unresolved.append({"reason": "UNSUPPORTED_DRAFT", "proposal": item})
        return ObligationDraft(tuple(valid), tuple(unresolved))

    def binding(self, public_context):
        response = self.complete(BINDING_PROMPT, public_context)
        raw = json.loads(response) if isinstance(response, str) else response
        if not isinstance(raw, dict) or set(raw) != {"obligation_id"}:
            raise ValueError("Invalid binding response")
        identity = raw["obligation_id"]
        if identity is not None and (not isinstance(identity, str) or not identity):
            raise ValueError("Invalid obligation identity")
        return identity
