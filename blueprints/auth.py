from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from extensions import db
from models import Teacher
from sqlalchemy.exc import IntegrityError
import func

bp = Blueprint('auth', __name__)

@bp.route('/')
def index():
    if session.get('teacher_id'):
        return redirect(url_for('teacher.panel'))
    return render_template('landing.html')

@bp.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('teacher_id'):
        return redirect(url_for('teacher.panel'))
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm', '')
        errors = []
        if not (2 <= len(name) <= 80):
            errors.append('نام باید بین ۲ تا ۸۰ حرف باشد.')
        if not (3 <= len(username) <= 32):
            errors.append('نام کاربری باید بین ۳ تا ۳۲ حرف باشد.')
        if not (6 <= len(password) <= func.PASSWORD_MAX_LENGTH):
            errors.append(f'رمز عبور باید بین ۶ تا {func.PASSWORD_MAX_LENGTH} حرف باشد.')
        if password != confirm:
            errors.append('تکرار رمز عبور یکسان نیست.')
        if not errors and Teacher.query.filter_by(username=username).first():
            errors.append('این نام کاربری قبلاً ثبت شده است.')
        if errors:
            for err in errors:
                flash(err, 'err')
        else:
            teacher = Teacher(name=name, username=username, password_hash=func.hash_password(password))
            db.session.add(teacher)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                flash('این نام کاربری قبلاً ثبت شده است.', 'err')
                return render_template('register.html')
            flash('حساب شما با موفقیت ساخته شد.', 'ok')
            return redirect(url_for('auth.login'))
    return render_template('register.html')

@bp.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('teacher_id'):
        return redirect(url_for('teacher.panel'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        teacher = Teacher.query.filter_by(username=username).first()
        if teacher and func.verify_password(password, teacher.password_hash):
            session['teacher_id'] = teacher.id
            session['teacher_name'] = teacher.name
            session['teacher_username'] = teacher.username
            session.permanent = True
            flash(f'{teacher.name} عزیز، خوش آمدید', 'ok')
            return redirect(url_for('teacher.panel'))
        flash('نام کاربری یا رمز عبور اشتباه است.', 'err')
    return render_template('login.html')

@bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('با موفقیت خارج شدید.', 'ok')
    return redirect(url_for('auth.login'))
