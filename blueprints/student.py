import json
import random
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort
from werkzeug.exceptions import NotFound
from extensions import db
from models import Quiz, Question, Submission, Answer, WarningLog
from sqlalchemy.orm import joinedload
import func
from .common import lock_submission

bp = Blueprint('student', __name__)

@bp.route('/take/<token>', methods=['GET', 'POST'])
def take_quiz(token):
    try:
        quiz = db.session.query(Quiz).filter(Quiz.token == token).options(joinedload(Quiz.questions)).first_or_404()
    except NotFound:
        return render_template('message.html', icon='bi-search', title='آزمون پیدا نشد',
                               text='لینک آزمون نامعتبر است یا این آزمون حذف شده است.',
                               back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 404

    key = f'take_{token}'
    sid = session.get(key)
    if sid:
        sub = db.session.get(Submission, sid)
        if sub and sub.quiz_id == quiz.id:
            if sub.submitted_at:
                return redirect(url_for('student.take_result', token=token))
            return redirect(url_for('student.take_exam', token=token))

    if quiz.is_locked:
        return render_template('message.html', icon='bi-lock-fill', title='آزمون قفل است',
                               text='این آزمون در حال حاضر قفل است و امکان شرکت در آن وجود ندارد.',
                               back_label='بازگشت به صفحه اصلی', back_url=url_for('auth.index')), 403

    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        class_no = request.form.get('class_no', '').strip()
        errors = []
        if not (1 <= len(first_name) <= 60): errors.append('نام الزامی است.')
        if not (1 <= len(last_name) <= 60): errors.append('نام خانوادگی الزامی است.')
        if not (1 <= len(class_no) <= 30): errors.append('شماره کلاس الزامی است.')
        if errors:
            for err in errors: flash(err, 'err')
        else:
            qids = [q.id for q in quiz.questions]
            if not qids:
                flash('این آزمون هنوز سوالی ندارد.', 'err')
                return redirect(url_for('student.take_quiz', token=token))
            db.session.execute(db.select(Quiz).where(Quiz.id == quiz.id).with_for_update())
            if quiz.shuffle_questions:
                random.shuffle(qids)
            sub = Submission(quiz_id=quiz.id, first_name=first_name, last_name=last_name, class_no=class_no, question_order=json.dumps(qids), started_at=datetime.now())
            db.session.add(sub)
            db.session.commit()
            session[key] = sub.id
            return redirect(url_for('student.take_exam', token=token))
    return render_template('student_enter.html', quiz=quiz)

@bp.route('/take/<token>/exam')
def take_exam(token):
    quiz, sub = func.get_take(token)
    if not quiz:
        abort(404)
    if not sub:
        flash('ابتدا اطلاعات خود را وارد کنید.', 'err')
        return redirect(url_for('student.take_quiz', token=token))
    if sub.submitted_at:
        return redirect(url_for('student.take_result', token=token))
    elapsed = (datetime.now() - sub.started_at).total_seconds()
    remaining = int(quiz.time_limit * 60 - elapsed)
    if remaining <= 0:
        locked = lock_submission(sub.id)
        if locked is not None and not locked.submitted_at:
            func.finalize_submission(locked, None)
        flash('زمان آزمون به پایان رسید.', 'err')
        return redirect(url_for('student.take_result', token=token))
    questions, orig_index = func.ordered_questions(quiz, sub)
    return render_template('exam.html', quiz=quiz, sub=sub, questions=questions, remaining=remaining, orig_index=orig_index)

@bp.route('/take/<token>/submit', methods=['POST'])
def take_submit(token):
    key = f'take_{token}'
    sid = session.get(key)
    locked = lock_submission(sid) if sid else None
    if locked is None:
        if sid:
            db.session.rollback()
        return redirect(url_for('student.take_quiz', token=token))
    if locked.submitted_at:
        db.session.rollback()
        return redirect(url_for('student.take_result', token=token))
    quiz = db.session.get(Quiz, locked.quiz_id)
    if not quiz:
        db.session.rollback()
        return redirect(url_for('student.take_quiz', token=token))
    deadline = locked.started_at + timedelta(minutes=quiz.time_limit)
    if datetime.now() >= deadline:
        func.finalize_submission(locked, None)
        flash('زمان آزمون به پایان رسید.', 'err')
        return redirect(url_for('student.take_result', token=token))
    func.finalize_submission(locked, request.form)
    return redirect(url_for('student.take_result', token=token))

@bp.route('/take/<token>/answer', methods=['POST'])
def take_answer(token):
    quiz, sub = func.get_take(token)
    if not quiz or not sub or sub.submitted_at:
        return {'ok': False}, 400
    locked = lock_submission(sub.id)
    if locked is None or locked.submitted_at:
        db.session.rollback()
        return {'ok': False}, 400
    deadline = locked.started_at + timedelta(minutes=quiz.time_limit)
    if datetime.now() >= deadline:
        db.session.rollback()
        return {'ok': False}, 400
    qid = func.to_int(request.form.get('question_id'))
    q = next((item for item in quiz.questions if item.id == qid), None)
    if q is None:
        db.session.rollback()
        return {'ok': False}, 400
    selected = func.normalize_selected(request.form.get('selected'))
    answer = Answer.query.filter_by(submission_id=locked.id, question_id=q.id).first()
    if answer is None:
        answer = Answer(submission_id=locked.id, question_id=q.id)
        db.session.add(answer)
    answer.selected = selected
    answer.is_correct = selected == q.correct
    db.session.commit()
    return {'ok': True}

@bp.route('/take/<token>/warn', methods=['POST'])
def take_warn(token):
    quiz, sub = func.get_take(token)
    if not quiz or not sub or sub.submitted_at:
        return {'ok': False}
    last = WarningLog.query.filter_by(submission_id=sub.id).order_by(WarningLog.created_at.desc()).first()
    if last and (datetime.now() - last.created_at).total_seconds() < 3:
        return {'ok': True, 'warnings': sub.warnings}
    db.session.add(WarningLog(submission_id=sub.id))
    sub.warnings = (sub.warnings or 0) + 1
    db.session.commit()
    return {'ok': True, 'warnings': sub.warnings}

@bp.route('/take/<token>/result')
def take_result(token):
    quiz, sub = func.get_take(token)
    if not quiz or not sub or not sub.submitted_at:
        return redirect(url_for('student.take_quiz', token=token))

    answers = list(sub.answers)

    correct_count = sum(1 for a in answers if a.is_correct)
    wrong_count = sum(1 for a in answers if a.selected in (1, 2, 3, 4) and not a.is_correct)
    blank_count = sum(1 for a in answers if a.selected not in (1, 2, 3, 4))

    max_score = sum(float(q.score) for q in quiz.questions)
    percent = round((sub.score / max_score) * 100) if max_score > 0 else 0

    return render_template(
        'student_result.html',
        quiz=quiz,
        sub=sub,
        percent=percent,
        max_score=max_score,
        correct_count=correct_count,
        wrong_count=wrong_count,
        blank_count=blank_count
    )

@bp.route('/take/<token>/review')
def take_review(token):
    quiz, sub = func.get_take(token)
    if not quiz or not sub or not sub.submitted_at:
        return redirect(url_for('student.take_quiz', token=token))

    if not quiz.show_answers:
        flash('معلم نمایش پاسخ‌ها را غیرفعال کرده است.', 'err')
        return redirect(url_for('student.take_result', token=token))

    questions, orig_index = func.ordered_questions(quiz, sub)
    answers = {a.question_id: a for a in sub.answers}
    questions_data = [(q, answers.get(q.id)) for q in questions]
    return render_template('student_review.html', quiz=quiz, sub=sub, questions_data=questions_data, orig_index=orig_index)

@bp.route('/take/<token>/finish', methods=['POST'])
def take_finish(token):
    session.pop(f'take_{token}', None)
    return redirect(url_for('student.take_quiz', token=token))
