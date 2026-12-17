from flask import Blueprint, current_app, flash, redirect, render_template, url_for
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException
from extensions import db

bp = Blueprint('errors', __name__)

@bp.app_errorhandler(404)
def err404(e):
    return render_template('message.html', icon='bi-search', title='پیدا نشد', text='صفحه‌ای که دنبالش هستید وجود ندارد.', back_label='بازگشت', back_url=url_for('auth.index')), 404

@bp.app_errorhandler(403)
def err403(e):
    return render_template('message.html', icon='bi-slash-circle-fill', title='دسترسی غیرمجاز', text='شما اجازه دسترسی به این صفحه را ندارید.', back_label='بازگشت به پنل', back_url=url_for('teacher.panel')), 403

@bp.app_errorhandler(CSRFError)
def err_csrf(e):
    flash('توکن امنیتی نامعتبر است. لطفاً صفحه را رفرش کنید و دوباره تلاش کنید.', 'err')
    return redirect(url_for('auth.index'))

@bp.app_errorhandler(400)
def err400(e):
    return render_template('message.html', icon='bi-exclamation-octagon-fill', title='درخواست نادرست', text='درخواست شما کامل یا معتبر نیست. لطفاً صفحه را رفرش کنید و دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 400

@bp.app_errorhandler(405)
def err405(e):
    return render_template('message.html', icon='bi-exclamation-triangle-fill', title='روش نامعتبر', text='این عمل برای این صفحه مجاز نیست. لطفاً به صفحه قبل برگردید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 405

@bp.app_errorhandler(415)
def err415(e):
    return render_template('message.html', icon='bi-file-earmark', title='نوع فایل پشتیبانی نمی‌شود', text='فرمت داده‌ای که ارسال کردید پشتیبانی نمی‌شود. لطفاً دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 415

@bp.app_errorhandler(429)
def err429(e):
    return render_template('message.html', icon='bi-hourglass-split', title='درخواست‌های زیاد', text='درخواست‌های شما در بازهٔ کوتاه زیادی بود. کمی صبر کنید و دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 429

@bp.app_errorhandler(501)
def err501(e):
    return render_template('message.html', icon='bi-tools', title='در دسترس نیست', text='این قابلیت هنوز در دسترس نیست.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 501

@bp.app_errorhandler(503)
def err503(e):
    return render_template('message.html', icon='bi-wrench', title='موقتاً در دسترس نیست', text='سایت در لحظهٔ فعلی نمی‌تواند درخواست شما را پردازش کند. چند دقیقهٔ دیگر دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 503

@bp.app_errorhandler(500)
def err500(e):
    current_app.logger.exception('Unhandled 500 error')
    return render_template('message.html', icon='bi-x-octagon-fill', title='خطای سرور', text='مشکلی پیش آمد. لطفاً دوباره تلاش کنید.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 500

@bp.app_errorhandler(413)
def err413(e):
    return render_template('message.html', icon='bi-image', title='حجم فایل بیش از حد مجاز است', text='هر تصویر حداکثر ۵ مگابایت و حجم کل بارگذاری حداکثر ۱۰ مگابایت مجاز است.', back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 413

@bp.app_errorhandler(Exception)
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
