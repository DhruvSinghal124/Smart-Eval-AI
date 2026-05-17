from flask import Blueprint, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity

notifications_bp = Blueprint('notifications', __name__)

@notifications_bp.route('', methods=['GET'])
@jwt_required()
def get_notifications():
    """Return a placeholder list of notifications to stop the 404 errors."""
    return jsonify({
        'success': True,
        'data': [],
        'meta': {
            'total': 0,
            'page': 1,
            'limit': 20
        }
    })
