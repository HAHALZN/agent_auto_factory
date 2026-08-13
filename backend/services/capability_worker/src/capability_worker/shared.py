from agent_sdk.db.session import Database
from agent_sdk.settings import get_settings

settings = get_settings()
database = Database(settings.worker_database_url)
