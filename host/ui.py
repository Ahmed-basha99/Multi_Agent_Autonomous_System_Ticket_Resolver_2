# app.py
import streamlit as st
import requests
import uuid 

st.set_page_config(page_title="FREENOW Co-Pilot", page_icon="🚕", layout="centered")
st.title("🚕 FREENOW Driver Retention Co-Pilot")

# --- USER ID MANAGEMENT & INITIALIZE CHAT MEMORY ---
if "messages" not in st.session_state:
    st.session_state.messages = []

if "user_id" not in st.session_state:
    st.session_state.user_id = str(uuid.uuid4()) 
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

# --- CHAT INTERFACE ---
if prompt := st.chat_input("E.g., Driver Maria (D-LON-001) just called..."):
    
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Analyzing driver state and policPies..."):
            
            try:
                response = requests.post(
                    "http://host-api:49001/chat",
                    json={"user_id": st.session_state.user_id, "message": prompt}
                )
                response.raise_for_status()
                data = response.json()
                
                # Format the UI based on the API response
                if data.get('resolution'):
                    final_text = f"✅ **RESOLUTION:**\n{data['resolution']}"
                elif data.get('escalation'):
                    final_text = f"🚨 **ESCALATED:**\n{data['escalation']}.\n\n Reasoning : {data['reasoning']}"
                else:
                    final_text = f"📋 **PROPOSED PLAN:** {data.get('plan')} (£{data.get('bonus')})\n\n**Reasoning:** {data.get('reasoning')}"
                
                st.markdown(final_text)
                st.session_state.messages.append({"role": "assistant", "content": final_text})
                
            except Exception as e:
                st.error(f"Failed to reach the backend server: {e}")