"""Same contracts and total budgets; only per-response output budget changes."""
from bridge import HARD, adapter
base = adapter(HARD, "contracts")
TASKS, DEVELOPMENT_TASKS, CUTPOINTS = base.TASKS, base.DEVELOPMENT_TASKS, base.CUTPOINTS
MODEL_CALL_LIMIT, MODEL_TOKEN_LIMIT = base.MODEL_CALL_LIMIT, base.MODEL_TOKEN_LIMIT
BUSINESS_CALL_LIMIT, TOTAL_TOOL_LIMIT = base.BUSINESS_CALL_LIMIT, base.TOTAL_TOOL_LIMIT
operation_kind, business_state, validate = base.operation_kind, base.business_state, base.validate
is_cutpoint = base.is_cutpoint
