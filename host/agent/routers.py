from typing import Literal
from host.core.state import AgentState

def escalate_node(state: AgentState):
    reason = state.get("escalation_reason", "Unknown Escalation")
    return {"final_resolution": f"SYSTEM ESCALATION: {reason}", "proposed_plan" : None }

# ==========================================
# 4. ROUTERS
# ==========================================

def strategist_router(state: AgentState) -> Literal["strategist_tools", "critic", "escalate"]:
    if state.get("escalation_reason"): return "escalate"
    
    last_msg = state["messages"][-1]
    if hasattr(last_msg, "tool_calls") and last_msg.tool_calls:
        return "strategist_tools"
    return "critic"

def critic_router(state: AgentState) -> Literal["critic_tools", "execute", "escalate", "strategist"]:
    if state.get("escalation_reason"): return "escalate"
        
    if state.get("critic_messages") and hasattr(state["critic_messages"][-1], "tool_calls") and state["critic_messages"][-1].tool_calls:
        return "critic_tools"
        
    if state["approval_status"] == "APPROVED":
        return "execute"
    else:
        return "strategist"