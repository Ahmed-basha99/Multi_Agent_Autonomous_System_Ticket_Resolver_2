import os
import json
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage, RemoveMessage
from host.core.state import AgentState, StrategistDecision, CriticDecision
from host.core.prompts import STRATEGIST_PROMPT, STRATEGIST_REVISION_PROMPT, CRITIC_PROMPT

api_key = os.getenv("OPENAI_API_KEY")
primary_llm_stratigest  = ChatOpenAI(model="gpt-4o-mini", temperature=0, api_key=api_key)
backup_llm_stratigest = ChatOpenAI(model="gpt-3.5-turbo", temperature=0, api_key=api_key)
def strategist_node(state: AgentState, tools_dict: dict):
    # ---  CIRCUIT BREAKER (Tool Failure Check) ---, escalate if requests failed three times
    current_errors = state.get("error_count", 0)
    if state["messages"]:
        last_msg = state["messages"][-1]
        if isinstance(last_msg, ToolMessage):
            if "error" in str(last_msg.content).lower():
                current_errors += 1
                if current_errors >= 3:
                    return {
                        "escalation_reason": f"API Failure in Strategist: {last_msg.content}",
                        "error_count": current_errors
                    }
            else:
                current_errors = 0 
    
    # case 1: loop count = 0, no rejection received yet. 
    if state.get("loop_count", 0) == 0:
        tools = [
            tools_dict["get_tickets"],  
            tools_dict["get_driver_profile"], 
            tools_dict["get_eligible_incentives"]
        ]
        
        primary_llm_with_tools = primary_llm_stratigest.bind_tools(tools) 
        backup_llm_with_tools = backup_llm_stratigest.bind_tools(tools) 

        llm_with_tools = primary_llm_with_tools.with_retry(
                    stop_after_attempt=3, wait_exponential_jitter=True
                ).with_fallbacks([backup_llm_with_tools])   
             
        sys_msg = SystemMessage(content=STRATEGIST_PROMPT.format(user_query=state["user_query"]))
        response = llm_with_tools.invoke([sys_msg] + state["messages"])
        
        # case 1.1 : this case is when the llm receives user request at first and call mcp server tools
        if hasattr(response, "tool_calls") and response.tool_calls:
            return {"messages": [response], "error_count": current_errors}
        # case 1.2 : this case is when the llm already received tool responses, and now decided proposed a plan
        # structred output is not used here to avoid double calling the llm. 
        else:
            try:
                clean_json_string = response.content.strip().strip("```json").strip("```")
                decision = json.loads(clean_json_string)
                return {
                    "messages": [response], 
                    "proposed_plan": decision.get("proposed_plan"), 
                    "proposed_bonus": decision.get("proposed_bonus"),
                    "plan_reasoning": decision.get("reasoning"),
                    "error_count": current_errors,
                    "driver_id": decision.get("driver_id"),
                    "ticket_id": decision.get("ticket_id")
                }
            except json.JSONDecodeError:
                return {"messages": [AIMessage(content="Error: Strategist failed to format output as JSON.")], "error_count": current_errors}

    # Case 2 : Rejection Loop : this is when the critic rejects a plan
    # this node does not have to call tools again since they are already called and retrieved
    # previous iterations     
    else:
        # Strcutred output is used here to insure the
        sys_msg = SystemMessage(content=STRATEGIST_REVISION_PROMPT)
        primary_struct = primary_llm_stratigest.with_structured_output(StrategistDecision)
        backup_struct = backup_llm_stratigest.with_structured_output(StrategistDecision)

        resilient_struct = primary_struct.with_retry(
            stop_after_attempt=3, wait_exponential_jitter=True
        ).with_fallbacks([backup_struct])

        response = resilient_struct.invoke([sys_msg] + state["messages"])

        # not needed  
        formatted_msg = AIMessage(content=f"Plan ID: {response['proposed_plan']}\nBonus: £{response['proposed_bonus']}\nReasoning: {response['reasoning']}")
        
        return {
            "messages": [formatted_msg], 
            "proposed_plan": response['proposed_plan'], 
            "proposed_bonus": response['proposed_bonus'], 
            "plan_reasoning": response['reasoning'],
            "error_count": current_errors
        }


primary_llm_critic = ChatOpenAI(model="gpt-5", temperature=0, api_key=api_key)
backup_llm_critic = ChatOpenAI(model="gpt-4o", temperature=0, api_key=api_key)
def critic_node(state: AgentState, tools_dict: dict):
    # --- 1. CIRCUIT BREAKER (Tool Failure Check) ---
    current_errors = state.get("error_count", 0)
    if state.get("critic_messages"):
        last_msg = state["critic_messages"][-1]
        if isinstance(last_msg, ToolMessage):
            if "error" in str(last_msg.content).lower():
                current_errors += 1
                if current_errors >= 4:
                    return {
                        "escalation_reason": f"RAG/Policy Database Failure: {last_msg.content}",
                        "error_count": current_errors, 
                    }
            else:
                current_errors = 0

    # Build context from Strategist's history
    # Here, I decided not to call the tool with deterministic outputs (the two database queries)
    # because the output is determined by the mcp_server, and does not depend on the quality of the 
    # stratigest answer. The decision is to save/decrease number of calls to mcp server 
    ticket_data, profile_data = "Missing", "Missing"
    user_query = state.get("user_query", "Missing")
    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage):
            if msg.name == "get_tickets": ticket_data = msg.content
            if msg.name == "get_driver_profile": profile_data = msg.content
        if ticket_data != "Missing" and profile_data != "Missing":
            break

    audit_payload = f"""
    ORIGINAL DRIVER COMPLAINT: {user_query}
    RELEVANT TICKET DETAILS: {ticket_data}
    DRIVER FINANCIAL CAPS & TIER: {profile_data}
    
    STRATEGIST Model's PROPOSED PLAN:
    Proposed Plan ID: {state.get('proposed_plan')}
    Proposed Bonus Value: £{state.get('proposed_bonus')}
    Plan Reasoning: {state.get('plan_reasoning')}
    
    Audit this plan. 
    """
    
    sys_msg = [SystemMessage(content=CRITIC_PROMPT)]

    # this is the case when the stratigest suggest the first proposed plan, no rejection yet.
    # in this case, the internal policy search tool is called. 
    if not state.get("critic_messages"):
        critic_primary_llm_with_tools = primary_llm_critic.bind_tools([tools_dict["search_policy"]])
        critic_backup_llm_with_tools = backup_llm_critic.bind_tools([tools_dict["search_policy"]])

        llm_with_tools = critic_primary_llm_with_tools.with_retry(
                stop_after_attempt=3, wait_exponential_jitter=True
            ).with_fallbacks([critic_backup_llm_with_tools])
        
        response = llm_with_tools.invoke(sys_msg + [HumanMessage(content=audit_payload)])
        return {"critic_messages": [HumanMessage(content=audit_payload), response], "error_count": current_errors}

    # this is the case when the critic already called the search policy tool, or after receiving
    # the second or third proposed plans by the stratigest    
    else: 
        primary_struct = primary_llm_critic.with_structured_output(CriticDecision)
        backup_struct = backup_llm_critic.with_structured_output(CriticDecision)

        resilient_llm = primary_struct.with_retry(
            stop_after_attempt=3, wait_exponential_jitter=True
        ).with_fallbacks([backup_struct])

        decision = resilient_llm.invoke(sys_msg + state["critic_messages"])
        new_loop_count = state["loop_count"] + 1 if decision['status'] == "REJECTED" else state["loop_count"]
        
        escalation_reason = state.get("escalation_reason")
        if decision["immediate_escalation"]: 
            escalation_reason = decision["feedback"]
        elif new_loop_count >= 3 and decision['status'] == "REJECTED":
            escalation_reason = f"Policy Violation Limit Reached: Failed 3 attempts. Ticket {state["ticket_id"]} requires human review."
        # --------------------------------
            
        new_message = HumanMessage(content=f"CRITIC DECISION: {decision['status']}. FEEDBACK: {decision['feedback']}")
        
        return {
            "messages": [new_message],
            "critic_messages": [RemoveMessage(id=m.id) for m in state["critic_messages"]], 
            "approval_status": decision['status'],
            "loop_count": new_loop_count,
            "escalation_reason": escalation_reason,
            "error_count": current_errors
        }
    
async def execute_node(state: AgentState, tools_dict: dict):  
    result_str = await tools_dict["resolve_ticket"].ainvoke({
        "ticket_id": state["ticket_id"], 
        "credit_amount": state["proposed_bonus"]
    })
    try:
        result_dict = json.loads(result_str)
        if "error" in result_dict:
            return {"final_resolution": f"EXECUTION FAILED: {result_dict['error']}"}
        
        plan = state.get("proposed_plan", "Unknown Plan")
        bonus = state.get("proposed_bonus", 0.0)
        reasoning = state.get("plan_reasoning", "No reasoning provided.")
        status = state.get("approval_status", "UNKNOWN")
        
        formatted_resolution = (
            f"**Policy Audit:**  {status}\n\n"
            f"**Applied Package:** {plan} (£{bonus})\n\n"
            f"**Strategist Reasoning:** {reasoning}"
        )
        return {"final_resolution": formatted_resolution}
        
    except json.JSONDecodeError:
        return {"final_resolution": f"EXECUTION RESULT: {result_str}"}


def escalate_node(state: AgentState):
    reason = state.get("escalation_reason", "Unknown Escalation")
    return {"final_resolution": f"SYSTEM ESCALATION: {reason}", "proposed_plan" : None }