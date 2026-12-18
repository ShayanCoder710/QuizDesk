from flask import Flask, request
from flask.sessions import SecureCookieSessionInterface
from config import MYSQL_CONFIG, SECRET_KEY
from extensions import db, csrf
from models import Quiz, Submission
from blueprints import BLUEPRINTS
from blueprints.common import lock_submission
import func
import os
from datetime import datetime, timedelta

app = Flask(__name__)

app.config.update(
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,
    MAX_FORM_MEMORY_SIZE=20 * 1024 * 1024,
    MAX_FORM_PARTS=2000,
    SECRET_KEY=SECRET_KEY,
    WTF_CSRF_TIME_LIMIT=86400,
    SQLALCHEMY_DATABASE_URI=MYSQL_CONFIG,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SEND_FILE_MAX_AGE=300,
)

class SecureSessionInterface(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure

app.session_interface = SecureSessionInterface()

def send_file_max_age(filename):
    name = str(filename).lower()
    if '/uploads/' in name:
        return 300
    return 86400

app.get_send_file_max_age = send_file_max_age

db.init_app(app)
csrf.init_app(app)

app.add_template_filter(func.fa_filter, 'fa')
app.add_template_filter(func.jdate_filter, 'jdate')
app.add_template_filter(func.jtime_filter, 'jtime')

@app.context_processor
def inject_asset_mtime():
    static = os.path.join(app.root_path, 'static')
    paths = [
        os.path.join(static, 'css', 'style.css'),
        os.path.join(static, 'js', 'eggy.js'),
    ]
    chart = os.path.join(static, 'js', 'chart.umd.min.js')
    if os.path.exists(chart):
        paths.append(chart)
    try:
        return {'mtime': int(max(os.path.getmtime(path) for path in paths))}
    except OSError:
        return {'mtime': 0}

for bp in BLUEPRINTS:
    app.register_blueprint(bp)

def finalize_expired_submissions():
    now = datetime.now()
    for submission in Submission.query.filter(Submission.submitted_at.is_(None)).all():
        quiz = db.session.get(Quiz, submission.quiz_id)
        if quiz and submission.started_at + timedelta(minutes=quiz.time_limit) < now:
            locked = lock_submission(submission.id)
            if locked is not None and not locked.submitted_at:
                func.finalize_submission(locked, None)

with app.app_context():
    db.create_all()
    try:
        finalize_expired_submissions()
    except Exception:
        db.session.rollback()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
