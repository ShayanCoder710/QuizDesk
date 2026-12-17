from flask import Flask, render_template, url_for, flash, redirect, current_app, request
from flask.sessions import SecureCookieSessionInterface
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException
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

@app.errorhandler(404)
def err404(e):
    return render_template('message.html', icon='bi-search', title='پیدا نشد', text='صفحه‌ای که دنبالش هستید وجود ندارد.', back_label='بازگشت', back_url=url_for('auth.index')), 404

@app.errorhandler(403)
def err403(e):
    return render_template('message.html', icon='bi-slash-circle-fill', title='دسترسی غیرمجاز', text='شما اجازه دسترسی به این صفحه را ندارید.', back_label='بازگشت به پنل', back_url=url_for('teacher.panel')), 403

@app.errorhandler(CSRFError)
def err_csrf(e):
    flash('توکن امنیتی نامعتبر است. لطفاً صفحه را رفرش کنید و دوباره تلاش کنید.', 'err')
    return redirect(url_for('auth.index'))

@app.errorhandler(400)
def err400(e):
    return render_template('message.html', icon='bi-exclamation-octagon-fill', title='درخواست نادرست', text='درخواست شما کامل یا معتبر نیست. لطفاً صفحه را رفرش کنید و دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 400

@app.errorhandler(405)
def err405(e):
    return render_template('message.html', icon='bi-exclamation-triangle-fill', title='روش نامعتبر', text='این عمل برای این صفحه مجاز نیست. لطفاً به صفحه قبل برگردید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 405

@app.errorhandler(415)
def err415(e):
    return render_template('message.html', icon='bi-file-earmark', title='نوع فایل پشتیبانی نمی‌شود', text='فرمت داده‌ای که ارسال کردید پشتیبانی نمی‌شود. لطفاً دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 415

@app.errorhandler(429)
def err429(e):
    return render_template('message.html', icon='bi-hourglass-split', title='درخواست‌های زیاد', text='درخواست‌های شما در بازهٔ کوتاه زیادی بود. کمی صبر کنید و دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 429

@app.errorhandler(501)
def err501(e):
    return render_template('message.html', icon='bi-tools', title='در دسترس نیست', text='این قابلیت هنوز در دسترس نیست.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 501

@app.errorhandler(503)
def err503(e):
    return render_template('message.html', icon='bi-wrench', title='موقتاً در دسترس نیست', text='سایت در لحظهٔ فعلی نمی‌تواند درخواست شما را پردازش کند. چند دقیقهٔ دیگر دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 503

@app.errorhandler(500)
def err500(e):
    current_app.logger.exception('Unhandled 500 error')
    return render_template('message.html', icon='bi-x-octagon-fill', title='خطای سرور', text='مشکلی پیش آمد. لطفاً دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 500

@app.errorhandler(413)
def err413(e):
    return render_template('message.html', icon='bi-image', title='حجم فایل بیش از حد مجاز است', text='هر تصویر حداکثر ۵ مگابایت و حجم کل بارگذاری حداکثر ۱۰ مگابایت مجاز است.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 413

@app.errorhandler(Exception)
def err_unhandled(e):
    if isinstance(e, HTTPException):
        code = e.code or 500
        return render_template('message.html', icon='bi-slash-circle', title=f'خطای {code}', text='مشکلی در این صفحه پیش آمد.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), code
    try:
        db.session.rollback()
    except Exception:
        pass
    current_app.logger.exception('Unhandled exception')
    return render_template('message.html', icon='bi-x-octagon-fill', title='خطای سرور', text='مشکلی پیش آمد. لطفاً دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 500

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
