import os
import json
import duckdb
import faiss
import numpy as np
from openai import OpenAI

def init_duckdb():
    
    current_dir = os.path.dirname(os.path.abspath(__file__))
    db_dir = os.path.join(current_dir,'db')
    raw_dir = os.path.join(current_dir, 'raw')
    
    os.makedirs(db_dir, exist_ok=True)
    db_path = os.path.join(db_dir, 'freenow.db')
    faiss_path = os.path.join(db_dir, 'policies.faiss')
    chunks_path = os.path.join(db_dir, 'policy_chunks.json')
    
    # STAGE 1: STRUCTURED DATA (DUCKDB) : support tickets + driver profiles
    
    print("Connecting to DuckDB...")
    conn = duckdb.connect(db_path)

    try:
        # 1 ingest support tickets csv
        csv_path = os.path.join(raw_dir, 'support_tickets.csv')
        print(f"Ingesting CSV from {csv_path}...")
        conn.execute(f"""
            CREATE OR REPLACE TABLE tickets AS 
            SELECT * FROM read_csv_auto('{csv_path}')
        """)

        # 2 Ingest driver profiles json
        json_path = os.path.join(raw_dir, 'driver_profiles.json')
        print(f"Ingesting JSON from {json_path}...")
        conn.execute(f"""
            CREATE OR REPLACE TABLE profiles AS 
            SELECT * FROM read_json_auto('{json_path}')
        """)
        
        # # Quick verification query to prove it works
        # print("\n--- Quick Verification ---")
        # tables = conn.execute("SHOW TABLES").fetchall()
        # print(f"Created Tables: {[t[0] for t in tables]}")
        
        # row_count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
        # print(f"Total Driver Profiles Loaded: {row_count}")

    except Exception as e:
        print(f"Error initializing Data Layer: {e}")
    finally:
        conn.close()

    #  STAGE 2: UNSTRUCTURED DATA (FAISS RAG) : internal policies
    print("\n--- building vector DB ---")
    api_key = "sk-proj-FrEKm0cuY7bkx5bFkmVNTYYvu5Y0YvuuTTD9YXJoiTXJAB3" \
    "QJGpO2_vkMgYe0LQzjBNl4mXTjlT3BlbkFJQbfMGtkxRFDOptvMtiG_vPv16D" \
    "-TjFrEHR7uuIg5e6qIksXNWSlMjsKcbxRTb3hsgxAPAbDGYA"
    client = OpenAI(api_key=api_key)

    POLICY_CHUNKS = [
    "[Section A: Compensation Caps & Stacking] Rule 1 (Global Monthly Cap): No automated retention package may exceed £150.00 in total value per driver, per calendar month.",
    
    "[Section A: Compensation Caps & Stacking] Rule 2 (Credit Stacking): A driver may not receive more than two (2) immediate credits within the same 24-hour window. If a third issue occurs, escalate to a human City Manager.",
    
    "[Section A: Compensation Caps & Stacking] Rule 3 (Tier Multipliers): Goodwill credits (Category: Churn) are strictly reserved for Gold and Silver tiers only.",
    
    "[Section B: Specific Issue Resolutions] Rule 1 (Airport Short Fares): Applicable only if wait time >90 mins and trip distance <3km. GOLD TIER CAP: £25.00 maximum per instance (Do not use INC-002). SILVER/BRONZE CAP: £15.00 maximum.",
    
    "[Section B: Specific Issue Resolutions] Rule 2 (Technical & GPS Glitches): Maximum compensation is £10.00 per confirmed glitch (INC-003). Priority Support Access (INC-004) offered for recurring issues (>2 tickets in 7 days).",
    
    "[Section B: Specific Issue Resolutions] Rule 3 (New Starters - Tenure <3 Months): Priority should be given to Commission Shields (INC-006) rather than direct credits to encourage continued app usage.",
    
    "[Section B: Specific Issue Resolutions] Rule 4 (Infeasible Quests): If a driver completes >80% of a Quest but fails due to documented low demand (<1.5 offers/hour), compensation is allowed."
    ]

    print("Generating OpenAI Embeddings...")
    response = client.embeddings.create(input=POLICY_CHUNKS, model="text-embedding-3-small")
    embeddings = [data.embedding for data in response.data]
    vector_dimension = len(embeddings[0])
    index = faiss.IndexFlatIP(vector_dimension)
    print(embeddings)    
    vector_array = np.array(embeddings, dtype=np.float32)
    index.add(vector_array)

    faiss.write_index(index, faiss_path)
    with open(chunks_path, 'w') as f:
        json.dump(POLICY_CHUNKS, f)
if __name__ == "__main__":
    init_duckdb()