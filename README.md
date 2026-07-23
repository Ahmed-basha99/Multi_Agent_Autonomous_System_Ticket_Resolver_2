# RideShareCo Driver Retention Copilot 🚕🤖

This repository contains the solution for the **RideShareCo AI Engineer Take-Home Assessment**. It is a Multi-Agent Intelligence System designed to act as a co-pilot for Driver Relationship Managers, helping them diagnose driver churn risks, propose retention strategies, and strictly validate those strategies against internal corporate policies.

## 🌟 High-Level Overview

This project implements a decoupled, horizontally scalable architecture using the **Model Context Protocol (MCP)** and **LangGraph**. It consists of four primary layers running in isolated Docker containers:

1. **Data Layer (`data/`):** A local database volume combining structured SQL queries (DuckDB) for driver profiles and tickets, with a semantic vector search database (FAISS) for unstructured internal policy PDFs.
2.  **Integration Layer (`mcp_server/`):** An MCP Server that safely exposes RideShareCo's backend data and incentive mock-services to the LLM agents via typed tool definitions. 
3.  **Logic Layer (`host/`):** A FastAPI server orchestrating a LangGraph state machine. It utilizes an **Actor/Validator** pattern where a `Strategist` agent drafts compensation plans, and a `Critic` agent audits policy compliance to prevent overspending.
4. **UI Layer:** A Streamlit dashboard allowing managers to interact with the Copilot seamlessly.

### Architecture Diagram
<img src="report/Figure_1_system_architecure.png" alt="System Architecture" width="800"/>

### State Machine Logic
<img src="report/Figure_2_FSM.png" alt="LangGraph FSM" width="800"/>

*(Note: Detailed architectural and FSM diagrams are available in the `report/` directory).*

---

## 📁 Repository Structure

```text
.
├── client/                 # MCP Client logic to dynamically bind server tools
├── data/                   # Data layer initialization
│   ├── db/                 # Generated DuckDB and FAISS database files
│   ├── raw/                # Raw source files (CSV, JSON, PDF, SQL)
│   └── init_data.py        # Pipeline to ingest raw files into the local DBs
├── host/                   # LangGraph Orchestrator & API
│   ├── agent/              # LangGraph nodes, tools, and routers (FSM logic)
│   ├── core/               # System prompts and state definitions
│   ├── graph_service.py    # FastAPI server exposing the agentic loop
│   └── ui.py               # Streamlit frontend dashboard
├── mcp_server/             # FastMCP Server exposing tool definitions
├── report/                 # Architecture and State Machine diagrams
├── tests/                  # Deterministic pytest evaluation suite
├── docker-compose.yml      # Orchestrates all microservices
└── requirements.txt        # Python dependencies

---
## ⚙️ Prerequisites
```text
Before running the system, ensure the following requirements are met:

1. Docker and Docker Compose are installed and running.
2. The following ports are available and not occupied by any other process:
   - `49000`
   - `49001`
   - `49002`

## 🚀 Running the Streamlit UI Application

To build and launch the Streamlit UI application, execute:
`export OPENAI_API_KEY="COPY YOUT KEY HERE"`
`docker compose up --build`

Then copy the following url into your browser

http://localhost:49002

This will start all required services and launch the application interface.

## 🧪 Running Deterministic Test Cases

To execute the deterministic test suite, run:

`docker compose --profile testing up --build pytest-runner`

This will start the testing environment and execute the predefined evaluation cases.P