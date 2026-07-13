import logging
from langgraph.graph import StateGraph, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver

from host.core.state import AgentState
from host.agent.nodes import strategist_node, critic_node, execute_node, escalate_node
from host.agent.routers import strategist_router, critic_router

logger = logging.getLogger("FreenowAgent")

class FreenowCopilot:
    def __init__(self, mcp_client):
        self.mcp_client = mcp_client
        self.tools_dict = {}
        self.app = None
        self.memory = MemorySaver()

    def initialize_state_if_empty(self, config):
        """Replicates your exact initialization from setup_graph"""
        existing_state = self.app.get_state(config)
        if not existing_state.values:
            self.app.update_state(config, {
                "messages": [],
                "critic_messages": [],
                "loop_count": 0,
                "approval_status": "PENDING",
                "proposed_plan": None,
                "proposed_bonus": None,
                "error_count": 0
            })

    async def initialize(self):
        logger.info("Initializing Copilot dependencies...")
        await self.mcp_client.connect()
        
        raw_tools = await self.mcp_client.get_langgraph_tools()
        self.tools_dict = {t.name: t for t in raw_tools}
        
        self.app = self._compile_graph()

    def _compile_graph(self):
        workflow = StateGraph(AgentState)
        
        # --- NODES ---
        workflow.add_node("strategist", lambda s: strategist_node(s, self.tools_dict))
        workflow.add_node("strategist_tools", ToolNode(list(self.tools_dict.values())))
        
        workflow.add_node("critic", lambda s: critic_node(s, self.tools_dict))
        workflow.add_node("critic_tools", ToolNode([self.tools_dict["search_policy"]], messages_key="critic_messages"))
        
        async def execute_wrapper(state: AgentState):
            return await execute_node(state, self.tools_dict)
        
        workflow.add_node("execute", execute_wrapper)
        workflow.add_node("escalate", escalate_node)
        
        # --- EDGES ---
        workflow.add_edge(START, "strategist")
        workflow.add_conditional_edges("strategist", strategist_router)
        workflow.add_edge("strategist_tools", "strategist")
        
        workflow.add_conditional_edges("critic", critic_router)
        workflow.add_edge("critic_tools", "critic")
        
        workflow.add_edge("execute", END)
        workflow.add_edge("escalate", END)
        
        return workflow.compile(checkpointer=self.memory)

    # this was created initially to test the copilot, should have been removed earlier.  
    # async def invoke_agent(self, user_query: str, thread_id: str = "default_session"):
    #     if not self.app:
    #         raise RuntimeError("Copilot must be initialized before invocation.")
            
    #     config = {"configurable": {"thread_id": thread_id}}
        
    #     self.initialize_state_if_empty(config)
            
    #     return await self.app.ainvoke({"user_query": user_query}, config)

    async def shutdown(self):
        await self.mcp_client.disconnect()