import os
from langsmith import Client

# 1. The ENDPOINT gets the web URL
os.environ["LANGCHAIN_ENDPOINT"] = "https://eu.api.smith.langchain.com"

# 2. The API KEY gets your 'lsv2_pt_...' password
os.environ["LANGCHAIN_API_KEY"] = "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"

def test_connection():
    print("Attempting to ping LangSmith EU servers directly...")
    
    try:
        client = Client()
        projects = list(client.list_projects())
        
        print("\n✅ SUCCESS: Connected to LangSmith EU!")
        print(f"Projects found: {[p.name for p in projects]}")
        
    except Exception as e:
        print("\n❌ FAILED TO CONNECT:")
        print(e)

if __name__ == "__main__":
    test_connection()