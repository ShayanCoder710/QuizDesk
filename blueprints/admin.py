import os
from flask import Blueprint, render_template, redirect, url_for, session, flash, abort
from extensions import db
from models import Teacher, Quiz, Submission
from sqlalchemy.orm import joinedload
from .common import UPLOAD_FOLDER

bp = Blueprint('admin', __name__)

ADMIN_USERNAME = 'shayan'

def _remove_question_images(quiz):
    for q in quiz.questions:
        if q.image_path:
            filepath = os.path.join(UPLOAD_FOLDER, q.image_path)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass

@bp.route('/admin')
def admin_panel():
    if session.get('teacher_username') != ADMIN_USERNAME:
        abort(403)

    teachers = db.session.query(Teacher).options(joinedload(Teacher.quizzes)).all()
    quizzes = db.session.query(Quiz).order_by(Quiz.created_at.desc()).options(
        joinedload(Quiz.teacher), joinedload(Quiz.submissions)
    ).all()
    total_submissions = Submission.query.filter(Submission.submitted_at.isnot(None)).count()

    return render_template('admin.html', teachers=teachers, quizzes=quizzes, total_submissions=total_submissions, admin_username=ADMIN_USERNAME)

@bp.route('/admin/quiz/<token>')
def admin_view_quiz(token):
    if session.get('teacher_username') != ADMIN_USERNAME:
        abort(403)

    quiz = db.session.query(Quiz).filter(Quiz.token == token).options(joinedload(Quiz.submissions)).first_or_404()
    done = [s for s in quiz.submissions if s.submitted_at]
    return render_template('admin_quiz_detail.html', quiz=quiz, done_count=len(done))

@bp.route('/admin/delete_teacher/<int:teacher_id>', methods=['POST'])
def admin_delete_teacher(teacher_id):
    if session.get('teacher_username') != ADMIN_USERNAME:
        abort(403)

    teacher = db.session.get(Teacher, teacher_id)
    if teacher:
        for quiz in teacher.quizzes:
            _remove_question_images(quiz)
            db.session.delete(quiz)
        db.session.delete(teacher)
        db.session.commit()
        flash('کاربر و تمام آزمون‌های مرتبط با موفقیت حذف شد.', 'ok')

    return redirect(url_for('admin.admin_panel'))

@bp.route('/admin/delete_quiz/<token>', methods=['POST'])
def admin_delete_quiz(token):
    if session.get('teacher_username') != ADMIN_USERNAME:
        abort(403)

    quiz = Quiz.query.filter_by(token=token).first_or_404()
    _remove_question_images(quiz)
    db.session.delete(quiz)
    db.session.commit()
    flash('آزمون با موفقیت حذف شد.', 'ok')
    return redirect(url_for('admin.admin_panel'))
