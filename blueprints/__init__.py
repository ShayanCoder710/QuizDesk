from .auth import bp as auth_bp
from .admin import bp as admin_bp
from .teacher import bp as teacher_bp
from .student import bp as student_bp

BLUEPRINTS = [auth_bp, admin_bp, teacher_bp, student_bp]
