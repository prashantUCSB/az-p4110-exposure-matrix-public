import os

SUPABASE_URL         = os.environ.get("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
CORS_ORIGINS         = os.environ.get("CORS_ORIGINS", "*").split(",")
