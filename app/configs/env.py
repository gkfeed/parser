import os

from dotenv import load_dotenv

load_dotenv()

FEED_POLL_NOTIFICATIONS = os.environ.get("FEED_POLL_NOTIFICATIONS", "").lower() in {
    "1",
    "true",
}

try:
    DB_URL = os.environ["DB_URL"]
    TWITCH_CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
    TWITCH_CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
    REDIS_HOST = os.environ["REDIS_HOST"]
    BROKER_URL = os.environ.get("BROKER_URL", "http://127.0.0.1:8000")
    SELENIUM_DOCKER_URL = os.environ.get("SELENIUM_DOCKER_URL", "http://10.5.0.5:4444")
    GKUPLOAD_URL = os.environ.get("GKUPLOAD_URL", "")
    UPLOADS_JWT_SECRET = os.environ.get("UPLOADS_JWT_SECRET", "")
except (ValueError, KeyError):
    raise ValueError("Missing configuration")
