import re
import json
import logging
from typing import TypedDict, Annotated, Sequence, Literal
from pydantic import BaseModel, Field

from langchain_openai import ChatOpenAI
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, AIMessage, ToolMessage
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langchain_core.messages import RemoveMessage
from client.mcp_client import FreenowMCPClient

# ==========================================
# 0. LOGGING & CONFIGURATION
# ==========================================

# Set up basic structured logging
logging.basicConfig(
    level=logging.INFO, 
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    filename='agent_trace.log',  
    filemode='a'                 
)
logger = logging.getLogger("FreenowAgent")

api_key = "sk-proj-FrEKm0cuY7bkx5bFkmVNTYYvu5Y0YvuuTTD9YXJoiTXJAB3" \
              "QJGpO2_vkMgYe0LQzjBNl4mXTjlT3BlbkFJQbfMGtkxRFDOptvMtiG_vPv16D" \
              "-TjFrEHR7uuIg5e6qIksXNWSlMjsKcbxRTb3hsgxAPAbDGYA"

# ==========================================
# 1. STATE & SCHEMA DEFINITIONS
# ==========================================

class AgentState(TypedDict):
    """The Blackboard Memory featuring Dual-Memory Streams"""
    # Dual Memory to prevent RAG contamination
    messages: Annotated[list[BaseMessage], add_messages]        # Strategist's Memory
    critic_messages: Annotated[list[BaseMessage], add_messages] # Critic's Memory
    
    # Input variables
    user_query: str
    driver_id: str
    ticket_id: str
    
    # Tracked State variables
    loop_count: int
    proposed_plan: str | None
    proposed_bonus: float | None
    plan_reasoning: str | None
    approval_status: Literal["APPROVED", "REJECTED", "PENDING"]
    final_resolution: str | None
    
    # Circuit Breaker & Escalation Flags
    error_count: int 
    escalation_reason: str | None 

class StrategistDecision(BaseModel):
    proposed_plan: str = Field(description="The exact ID of the chosen package (e.g., INC-001)")
    proposed_bonus: float = Field(description="The numeric financial value of the package as a float (e.g., 50.0)")
    reasoning: str = Field(description="Brief justification for selecting this package")

class CriticDecision(BaseModel):
    status: Literal["APPROVED", "REJECTED"] = Field(
        description="Whether the plan strictly adheres to the retrieved maximum caps/limits."
    )
    feedback: str = Field(
        description="Detailed explanation of the rule violated, or confirmation of approval."
    )

# ==========================================
# 2. SYSTEM PROMPTS 
# ==========================================

STRATEGIST_PROMPT = """You are the FREENOW Retention Strategist. Your task is to act as a copilot for the Driver Relation Managers (the users). 

You MUST follow this exact two-phase workflow. Do not skip steps.
First of all, you have to retrieve the Driver_ID (e.g D-LON-001) and the ticket_id (e.g T-1001) from the user query. 

Then : 
PHASE 1 (Data Gathering):
- Call `get_open_tickets` to review their history, using ticket_id
- Call `get_driver_profile` to retrieve their city, loyalty tier, and tenure, using driver_id
Wait for the results of these tools before proceeding to Phase 2.

PHASE 2 (Strategy Gathering):
- Call `get_eligible_incentives` using the exact city, tier, and tenure retrieved in Phase 1.

PHASE 3 (Selection):
Do NOT invent a compensation amount or a plan. Select ONE specific package from the eligible list. Your selection should be based on the analysis of the driver's state, evaluate the churn risk of the respective driver, and choose an incentive package accordingly.
State the Package ID, its value, and your reasoning. 
Format your answer as a JSON similar to the following example, and do not include any other text than the json format. Your output MUST BE exactly like the following format :
{{
  "proposed_plan": "XXX-XXX",
  "proposed_bonus": XX.X,
  "reasoning": "Brief justification for selecting this incentive plan",
  "ticket_id": "T-XXXX",
  "driver_id": "D-XXX"
}}
"""


# 2. THE REVISION PROMPT (For the Loop)
STRATEGIST_REVISION_PROMPT = """You are the FREENOW Retention Strategist.
The Compliance Auditor REJECTED your previous package selection. 
Read their feedback below. 
You do not need to call tools again. Look at the eligible incentives you already fetched, and select a DIFFERENT, strictly compliant package.
You must never choose an incentive plan you already chose before.
Justify your new choice.
"""

CRITIC_PROMPT = """You are the FREENOW Compliance Auditor.
Your ONLY job is to find reasons to reject the selected incentive plan that is suggested by the stratigest model. 
1. Look at the specific user complaint, the tickets submitted by the driver, and the driver profile data. 
2. Use the 'query_policies' tool to search the internal policies of FREENOW incetive program, 
   specifically for "Maximum Caps", "Limits", or "Restrictions" related to that specific issue and driver tier.
3. If the proposed plan by the stratigest model violates any of the retrieved internal policies, REJECT IT.""" 

# ==========================================
# 3. NODE DEFINITIONS (THE DOERS)
# ==========================================

def strategist_node(state: AgentState, tools_dict: dict):
    # --- 1. CIRCUIT BREAKER (Tool Failure Check) ---
    current_errors = state.get("error_count", 0)
    if state["messages"]:
        last_msg = state["messages"][-1]
        if isinstance(last_msg, ToolMessage):
            if "error" in str(last_msg.content).lower():
                current_errors += 1
                if current_errors >= 3:
                    logger.error(f"CIRCUIT BREAKER TRIPPED in Strategist: {last_msg.content}")
                    return {
                        "escalation_reason": f"API Failure in Strategist: {last_msg.content}",
                        "error_count": current_errors
                    }
            else:
                current_errors = 0 
    # -----------------------------------------------
    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage) and msg.name == "get_driver_profile":
            profile = json.loads(msg.content)
            if profile.get("immediate_credits_24h_window", 0) >= 2:
                return { "escalation_reason": f"Policy Violation: Driver has already received {profile.get('immediate_credits_24h_window')} credits in 24 hours. Escalate per Section A, Rule 2."}        
            
    # --- 2. RESILIENT LLM INITIALIZATION ---
    primary_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.7, api_key=api_key)
    backup_llm = ChatOpenAI(model="gpt-3.5-turbo", temperature=0.7, api_key=api_key)
    
    if state.get("loop_count", 0) == 0:
        # First pass: Junior Employee Pattern. (No search_policy tool!)
        tools = [
            tools_dict["get_open_tickets"],  
            tools_dict["get_driver_profile"], 
            tools_dict["get_eligible_incentives"]
        ]
        
        primary_llm_with_tools = primary_llm.bind_tools(tools) 
        backup_llm_with_tools = backup_llm.bind_tools(tools) 

        llm_with_tools = primary_llm_with_tools.with_retry(
                    stop_after_attempt=3, wait_exponential_jitter=True
                ).with_fallbacks([backup_llm_with_tools])   
             
        sys_msg = SystemMessage(content=STRATEGIST_PROMPT.format(user_query=state["user_query"]))
        response = llm_with_tools.invoke([sys_msg] + state["messages"])
        
        if hasattr(response, "tool_calls") and response.tool_calls:
            return {"messages": [response], "error_count": current_errors}
        else:
            try:
                clean_json_string = response.content.strip().strip("```json").strip("```")
                decision = json.loads(clean_json_string)
                logger.info(f"Strategist drafted initial plan: {decision.get('proposed_plan')} for £{decision.get('proposed_bonus')}")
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
                logger.warning("Strategist failed JSON formatting.")
                return {"messages": [AIMessage(content="Error: Strategist failed to format output as JSON.")], "error_count": current_errors}
            
    else:
        # Rejection Loop
        sys_msg = SystemMessage(content=STRATEGIST_REVISION_PROMPT)
        primary_struct = primary_llm.with_structured_output(StrategistDecision)
        backup_struct = backup_llm.with_structured_output(StrategistDecision)

        resilient_struct = primary_struct.with_retry(
            stop_after_attempt=3, wait_exponential_jitter=True
        ).with_fallbacks([backup_struct])

        response = resilient_struct.invoke([sys_msg] + state["messages"])
        
        formatted_msg = AIMessage(content=f"Plan ID: {response['proposed_plan']}\nBonus: £{response['proposed_bonus']}\nReasoning: {response['reasoning']}")
        logger.info(f"Strategist revised plan to: {response['proposed_plan']} for £{response['proposed_bonus']}")
        
        return {
            "messages": [formatted_msg], 
            "proposed_plan": response['proposed_plan'], 
            "proposed_bonus": response['proposed_bonus'], 
            "plan_reasoning": response['reasoning'],
            "error_count": current_errors
        }


def critic_node(state: AgentState, tools_dict: dict):
    # --- 1. CIRCUIT BREAKER (Tool Failure Check) ---
    current_errors = state.get("error_count", 0)
    if state.get("critic_messages"):
        last_msg = state["critic_messages"][-1]
        if isinstance(last_msg, ToolMessage):
            if "error" in str(last_msg.content).lower():
                current_errors += 1
                if current_errors >= 4:
                    logger.error(f"CIRCUIT BREAKER TRIPPED in Critic: {last_msg.content}")
                    return {
                        "escalation_reason": f"RAG/Policy Database Failure: {last_msg.content}",
                        "error_count": current_errors
                    }
            else:
                current_errors = 0

    # Build context from Strategist's history
    ticket_data, profile_data = "Missing", "Missing"
    user_query = state.get("user_query", "Missing")
    for msg in reversed(state["messages"]):
        if isinstance(msg, ToolMessage):
            if msg.name == "get_open_tickets": ticket_data = msg.content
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

    critic_primary_llm = ChatOpenAI(model="gpt-4o", temperature=0, api_key=api_key)
    critic_backup_llm = ChatOpenAI(model="gpt-4o-mini", temperature=0, api_key=api_key)

    if not state.get("critic_messages"):
        
        
        critic_primary_llm_with_tools = critic_primary_llm.bind_tools([tools_dict["search_policy"]])
        critic_backup_llm_with_tools = critic_backup_llm.bind_tools([tools_dict["search_policy"]])

        llm_with_tools = critic_primary_llm_with_tools.with_retry(
                stop_after_attempt=3, wait_exponential_jitter=True
            ).with_fallbacks([critic_backup_llm_with_tools])
        
        response = llm_with_tools.invoke(sys_msg + [HumanMessage(content=audit_payload)])
        return {"critic_messages": [HumanMessage(content=audit_payload), response], "error_count": current_errors}
               
    else: 
        primary_struct = critic_primary_llm.with_structured_output(CriticDecision)
        backup_struct = critic_backup_llm.with_structured_output(CriticDecision)

        resilient_llm = primary_struct.with_retry(
            stop_after_attempt=3, wait_exponential_jitter=True
        ).with_fallbacks([backup_struct])

        decision = resilient_llm.invoke(sys_msg + state["critic_messages"])
        print ("decisionssx : ", decision)
        new_loop_count = state["loop_count"] + 1 if decision['status'] == "REJECTED" else state["loop_count"]
        
        # --- UNIFIED ESCALATION LOGIC ---
        escalation_reason = state.get("escalation_reason")
        if new_loop_count >= 3 and decision['status'] == "REJECTED":
            escalation_reason = f"Policy Violation Limit Reached: Failed 3 attempts. Ticket {state['ticket_id']} requires human review."
            logger.warning(escalation_reason)
        # --------------------------------
            
        new_message = HumanMessage(content=f"CRITIC DECISION: {decision['status']}. FEEDBACK: {decision['feedback']}")
        logger.info(f"Critic Decision: {decision['status']}")
        
        return {
            "messages": [new_message],
            "critic_messages": [RemoveMessage(id=m.id) for m in state["critic_messages"]], 
            "approval_status": decision['status'],
            "loop_count": new_loop_count,
            "escalation_reason": escalation_reason,
            "error_count": current_errors
        }

async def execute_node(state: AgentState, tools_dict: dict):
    logger.info(f"Executing ticket resolution for: {state['ticket_id']}")
    
    result_str = await tools_dict["resolve_ticket"].ainvoke({
        "ticket_id": state["ticket_id"], 
        "credit_amount": state["proposed_bonus"]
    })
    
    try:
        # Graceful Tool Error Parsing
        result_dict = json.loads(result_str)
        if "error" in result_dict:
            logger.error(f"Execution Failed: {result_dict['error']}")
            return {"final_resolution": f"EXECUTION FAILED: {result_dict['error']}"}
            
        return {"final_resolution": f"SUCCESS: {result_dict.get('message', 'Ticket updated.')}"}
        
    except json.JSONDecodeError:
        return {"final_resolution": f"EXECUTION RESULT: {result_str}"}


def escalate_node(state: AgentState):
    reason = state.get("escalation_reason", "Unknown Escalation")
    logger.warning(f"Routing to Escalate Node: {reason}")
    return {"final_resolution": f"SYSTEM ESCALATION: {reason}"}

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

# ==========================================
# 5. GRAPH COMPILATION
# ==========================================

async def build_and_run_graph(user_query: str):
    logger.info("Initializing MCP Client and connecting to SSE...")
    client = FreenowMCPClient()
    await client.connect()
    
    raw_tools = await client.get_langgraph_tools()
    tools_dict = {t.name: t for t in raw_tools}
    logger.info(f"Tools Retrieved: {list(tools_dict.keys())}")
    
    workflow = StateGraph(AgentState)
    
    # Add Nodes
    workflow.add_node("strategist", lambda s: strategist_node(s, tools_dict))
    workflow.add_node("strategist_tools", ToolNode(list(tools_dict.values())))
    
    workflow.add_node("critic", lambda s: critic_node(s, tools_dict))
    workflow.add_node("critic_tools", ToolNode([tools_dict["search_policy"]], messages_key="critic_messages"))
    
    async def execute_wrapper(state: AgentState):
        return await execute_node(state, tools_dict)
    workflow.add_node("execute", execute_wrapper)
    workflow.add_node("escalate", escalate_node)
    
    # Edges
    workflow.add_edge(START, "strategist")
    
    workflow.add_conditional_edges("strategist", strategist_router)
    workflow.add_edge("strategist_tools", "strategist")
    
    workflow.add_conditional_edges("critic", critic_router)
    workflow.add_edge("critic_tools", "critic")
    
    workflow.add_edge("execute", END)
    workflow.add_edge("escalate", END)
    
    app = workflow.compile()
    
    initial_state = {
        "user_query": user_query,
        "messages": [HumanMessage(content=user_query)],
        "critic_messages": [],
        "loop_count": 0,
        "approval_status": "PENDING",
        "proposed_plan": None,
        "proposed_bonus": None,
        "driver_id": None ,
        "ticket_id": None,
        "error_count": 0,
        "escalation_reason": None
    }
    
    print("\n🚀 STARTING LANGGRAPH EXECUTION TRACE...")
    print("="*100)
    
    state_snapshot = {
        "messages": list(initial_state["messages"]),
        "critic_messages": list(initial_state["critic_messages"]),
        "loop_count": initial_state["loop_count"],
        "proposed_plan": None,
        "approval_status": initial_state["approval_status"],
        "final_resolution": None
    }
    
    async for event in app.astream(initial_state):
        for node_name, node_state in event.items():
            print(f"\n🟢 [NODE COMPLETED]: {node_name.upper()}")
            
            for key, val in node_state.items():
                if key in ["messages", "critic_messages"]:
                    state_snapshot[key].extend(val)
                else:
                    state_snapshot[key] = val
            
            print("-" * 100)
            print("📊 [FULL STATE SNAPSHOT]")
            print(f"   - Loop Count:       {state_snapshot['loop_count']}")
            print(f"   - Proposed Plan:    {state_snapshot['proposed_plan']}")
            print(f"   - Approval Status:  {state_snapshot['approval_status']}")
            if state_snapshot.get('escalation_reason'):
                print(f"   - Escalation Flag:  {state_snapshot['escalation_reason']}")
            if state_snapshot['final_resolution']:
                print(f"   - Final Resolution: {state_snapshot['final_resolution']}")
            
            print("\n   [STRATEGIST MESSAGES HISTORY]:")
            for i, msg in enumerate(state_snapshot["messages"]):
                msg_type = type(msg).__name__
                print(f"      {i+1}. {msg_type}")
                if msg.content:
                    for line in str(msg.content).split('\n'):
                        print(f"         {line}")
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        print(f"         🔧 Tool Call: {tc['name']} | Args: {tc['args']}")
                        
            print("\n   [CRITIC MESSAGES HISTORY]:")
            if not state_snapshot["critic_messages"]:
                print("      (Empty)")
            else:
                for i, msg in enumerate(state_snapshot["critic_messages"]):
                    msg_type = type(msg).__name__
                    print(f"      {i+1}. {msg_type}")
                    if msg.content:
                        for line in str(msg.content).split('\n'):
                            print(f"         {line}")
                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                        for tc in msg.tool_calls:
                            print(f"         🔧 Tool Call: {tc['name']} | Args: {tc['args']}")
            print("=" * 100)
            
    print("\n🏁 EXECUTION COMPLETE.")
    # final_state = await app.ainvoke(initial_state)
    
    # print("\n✅ FINAL RESOLUTION:\n", final_state["final_resolution"])
    await client.disconnect()

if __name__ == "__main__":
    import asyncio
    query = "Driver Maria (ID: D-LON-001) just called about her airport trip (Ticket ID: T-1001). She waited in the queue for over two hours only to get a 1.5km trip. She is a Gold tier driver and is threatening to churn. Please immediately issue her the Premium Airport Recovery package (INC-002) for £50 to save the relationship."
    # query = "Driver Maria (ID: D-LON-001) just called, why is threatning to churn ?"
    asyncio.run(build_and_run_graph(query))