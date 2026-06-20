import streamlit as st
import asyncio
from langchain_core.messages import HumanMessage
from langchain_core.tracers.context import tracing_v2_enabled

# Import your graph setup (assuming your file is named graphu.py)
from graph import setup_graph

st.set_page_config(page_title="FREENOW Co-Pilot", page_icon="🚕", layout="centered")

st.title("🚕 FREENOW Driver Retention Co-Pilot")
st.markdown("Diagnose churn risk, propose incentives, and validate against corporate policy.")

# --- 1. INITIALIZE BACKEND ---
async def init_backend():
    if "graph_app" not in st.session_state:
        app, config, client = await setup_graph()
        st.session_state.graph_app = app
        st.session_state.config = config
        st.session_state.client = client

try:
    asyncio.run(init_backend())
except Exception as e:
    st.error(f"Failed to connect to backend: {e}")

# --- 2. INITIALIZE CHAT MEMORY ---
if "messages" not in st.session_state:
    st.session_state.messages = []

# Display previous chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# --- 3. CHAT INTERFACE ---
if prompt := st.chat_input("E.g., Driver Maria (D-LON-001) just called..."):
    
    # Render user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    # Render Assistant Response
    with st.chat_message("assistant"):
        status_text = st.empty()
        response_placeholder = st.empty()
        
        async def run_agent_workflow():
            final_text = ""
            
            # Keep the LangSmith tracing active for the UI!
            with tracing_v2_enabled(project_name="freenow_assessment"):
                
                # Stream the active nodes so the user sees the system "thinking"
                async for event in st.session_state.graph_app.astream(
                    {"messages": [HumanMessage(content=prompt)], "user_query": prompt}, 
                    st.session_state.config
                ):
                    for node_name in event.keys():
                        if node_name != "__end__":
                            status_text.info(f"⚙️ System routing to: **{node_name.upper()}**...")
                
                # Retrieve final state from memory checkpointer
                current_state = st.session_state.graph_app.get_state(st.session_state.config).values
                
                # Format the output beautifully for the UI
                if current_state.get('final_resolution'):
                    final_text = f"✅ **RESOLUTION:**\n{current_state.get('final_resolution')}"
                elif current_state.get('escalation_reason'):
                    final_text = f"🚨 **ESCALATED:**\n{current_state.get('escalation_reason')}"
                else:
                    plan = current_state.get('proposed_plan', 'None')
                    bonus = current_state.get('proposed_bonus', '0')
                    reason = current_state.get('plan_reasoning', '')
                    final_text = f"📋 **PROPOSED PLAN:** {plan} (£{bonus})\n\n**Reasoning:** {reason}"
                    
                return final_text

        with st.spinner("Analyzing driver state and policies..."):
            final_output = asyncio.run(run_agent_workflow())
            
            # Clear status and show final result
            status_text.empty() 
            response_placeholder.markdown(final_output)
            
            # Save to Streamlit memory
            st.session_state.messages.append({"role": "assistant", "content": final_output})

            # Reset Loop State for the next interaction
            st.session_state.graph_app.update_state(st.session_state.config, {
                "loop_count": 0,
                "escalation_reason": None,
                "approval_status": "PENDING",
                "proposed_plan": None,
                "proposed_bonus": None
            })