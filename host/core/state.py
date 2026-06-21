from typing import TypedDict, Annotated, Sequence, Literal
from pydantic import BaseModel, Field
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage, AIMessage, ToolMessage
from langgraph.graph.message import add_messages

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
    immediate_escalation : bool = Field (
        description="If the driver already received TWO CREDITS OR MORE in the last 24 hours, set to True. Otherwise False. If there is only one credit in the last 24 hour, set it to False"
    )