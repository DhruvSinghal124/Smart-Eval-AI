"""
Flask extensions initialization
"""
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from mongoengine import connect
import redis
import os

# Initialize extensions
cors = CORS()
jwt = JWTManager()
limiter = Limiter(key_func=get_remote_address)

# Flask-Mail (lazy — only imported if MAIL_ENABLED)
mail = None

# MongoDB connection (will be initialized in app factory)
db = None

# Redis connection (will be initialized in app factory)
redis_client = None


def init_extensions(app):
    """Initialize Flask extensions"""

    # CORS
    cors.init_app(app, origins=app.config['CORS_ORIGINS'])

    # JWT
    jwt.init_app(app)

    # Rate Limiter
    limiter.init_app(app)

    # MongoDB
    # MongoDB
    global db
    try:
        db = connect(**app.config['MONGODB_SETTINGS'])
        # Try to ping the server to ensure it's actually there
        from pymongo import MongoClient
        client = MongoClient(app.config['MONGODB_SETTINGS']['host'], serverSelectionTimeoutMS=2000)
        client.admin.command('ping')
        app.logger.info("MongoDB connected successfully")
    except Exception as e:
        app.logger.warning(f"MongoDB connection failed: {e}. Falling back to mongomock.")
        from mongoengine import disconnect
        disconnect(alias='default')
        import mongomock
        db = connect('smarteval', mongo_client_class=mongomock.MongoClient)

    # Flask-Mail (only when enabled)
    global mail
    if app.config.get('MAIL_ENABLED'):
        try:
            from flask_mail import Mail
            mail = Mail(app)
            app.logger.info("Flask-Mail initialised")
        except ImportError:
            app.logger.warning("flask-mail not installed — email disabled")

    # Redis (Optional - only for Celery tasks)
    global redis_client
    redis_url = app.config.get('REDIS_URL')
    if redis_url:
        try:
            redis_client = redis.from_url(redis_url)
            redis_client.ping()  # Test connection
            app.logger.info("Redis connected successfully")
        except Exception as e:
            app.logger.warning(f"Redis connection failed: {e}. Running without Redis.")
            redis_client = None
    else:
        app.logger.info("Redis not configured. Running without Redis.")

    return app
