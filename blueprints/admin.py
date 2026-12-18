from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, session, flash, abort
from extensions import db
from models import Teacher, Quiz, Submission
from sqlalchemy.orm import joinedload
from .common import ADMIN_USERNAME, finalize_expired_submissions, remove_quiz_images

bp = Blueprint('admin', __name__)

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get('teacher_username') != ADMIN_USERNAME:
            abort(403)
        return view(*args, **kwargs)
    return wrapped

@bp.route('/admin')
@admin_required
def admin_panel():
    finalize_expired_submissions()
    teachers = db.session.query(Teacher).options(joinedload(Teacher.quizzes)).all()
    quizzes = db.session.query(Quiz).order_by(Quiz.created_at.desc()).options(
        joinedload(Quiz.teacher), joinedload(Quiz.submissions)
    ).all()
    total_submissions = Submission.query.filter(Submission.submitted_at.isnot(None)).count()

    return render_template('admin.html', teachers=teachers, quizzes=quizzes, total_submissions=total_submissions, admin_username=ADMIN_USERNAME)

@bp.route('/admin/quiz/<token>')
@admin_required
def admin_view_quiz(token):
    quiz = db.session.query(Quiz).filter(Quiz.token == token).options(joinedload(Quiz.submissions)).first_or_404()
    finalize_expired_submissions(quiz)
    done = [s for s in quiz.submissions if s.submitted_at]
    return render_template('admin_quiz_detail.html', quiz=quiz, done_count=len(done))

@bp.route('/admin/delete_teacher/<int:teacher_id>', methods=['POST'])
@admin_required
def admin_delete_teacher(teacher_id):
    teacher = db.session.get(Teacher, teacher_id)
    if teacher:
        if teacher.username == ADMIN_USERNAME:
            flash('حساب مدیر اصلی قابل حذف نیست.', 'err')
            return redirect(url_for('admin.admin_panel'))
        for quiz in teacher.quizzes:
            remove_quiz_images(quiz)
        db.session.delete(teacher)
        db.session.commit()
        flash('کاربر و تمام آزمون‌های مرتبط با موفقیت حذف شد.', 'ok')

    return redirect(url_for('admin.admin_panel'))

@bp.route('/admin/delete_quiz/<token>', methods=['POST'])
@admin_required
def admin_delete_quiz(token):
    quiz = Quiz.query.filter_by(token=token).first_or_404()
    remove_quiz_images(quiz)
    db.session.delete(quiz)
    db.session.commit()
    flash('آزمون با موفقیت حذف شد.', 'ok')
    return redirect(url_for('admin.admin_panel'))
