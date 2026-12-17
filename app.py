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

app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024
app.config['MAX_FORM_MEMORY_SIZE'] = 20 * 1024 * 1024
app.config['MAX_FORM_PARTS'] = 2000

app.config['SECRET_KEY'] = SECRET_KEY
app.config['WTF_CSRF_TIME_LIMIT'] = 86400
app.config['SQLALCHEMY_DATABASE_URI'] = MYSQL_CONFIG
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
app.config['SEND_FILE_MAX_AGE'] = 300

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
    css_path = os.path.join(app.root_path, 'static', 'css', 'style.css')
    js_path = os.path.join(app.root_path, 'static', 'js', 'eggy.js')
    chart_path = os.path.join(app.root_path, 'static', 'js', 'chart.umd.min.js')
    paths = [css_path, js_path]
    if os.path.exists(chart_path):
        paths.append(chart_path)
    try:
        return {'mtime': int(max(os.path.getmtime(p) for p in paths))}
    except OSError:
        return {'mtime': 0}

for bp in BLUEPRINTS:
    app.register_blueprint(bp)

with app.app_context():
    db.create_all()
    try:
        now = datetime.now()
        for sub in Submission.query.filter(Submission.submitted_at.is_(None)).all():
            quiz = db.session.get(Quiz, sub.quiz_id)
            if quiz and (sub.started_at + timedelta(minutes=quiz.time_limit)) < now:
                locked = lock_submission(sub.id)
                if locked is not None and not locked.submitted_at:
                    func.finalize_submission(locked, None)
    except Exception:
        db.session.rollback()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
