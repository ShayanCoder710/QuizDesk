import os
import secrets
import shutil
from datetime import timedelta
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_from_directory, Response
from flask import current_app
from sqlalchemy import or_, func as sa_func, case
from sqlalchemy.orm import joinedload
from extensions import db
from models import Teacher, Quiz, Submission, Question, WarningLog
import func
from .common import ADMIN_USERNAME, UPLOAD_FOLDER, MAX_IMAGE_SIZE, allowed_file, image_size, save_question_image, login_required, remove_quiz_images, remove_question_image, finalize_expired_submissions

bp = Blueprint('teacher', __name__)

def _quiz_settings(form, fallback_time):
    title = form.get('title', '').strip()
    raw_time = form.get('time_limit', '').strip()
    errors = []

    if not title or len(title) > 150:
        errors.append('نام آزمون الزامی است و باید حداکثر ۱۵۰ حرف باشد.')
    try:
        minutes = int(raw_time)
        if not 1 <= minutes <= 480:
            raise ValueError
    except (TypeError, ValueError):
        minutes = fallback_time
        errors.append('زمان آزمون باید بین ۱ تا ۴۸۰ دقیقه باشد.')
    try:
        count = int(form.get('question_count', '0'))
    except (TypeError, ValueError):
        count = 0
    if not 1 <= count <= 200:
        errors.append('حداقل ۱ و حداکثر ۲۰۰ سوال می‌توان ساخت.')
        count = 0

    return {
        'title': title,
        'raw_time': raw_time,
        'minutes': minutes,
        'count': count,
        'shuffle': 'shuffle' in form,
        'show_answers': 'show_answers' in form,
        'errors': errors,
    }

def _parse_question(index, old=None):
    prefix = f'q{index}'
    text = func.sanitize_rich_text(request.form.get(f'{prefix}_text', ''))
    opts = [request.form.get(f'{prefix}_opt{j}', '').strip() for j in range(1, 5)]
    correct_raw = request.form.get(f'{prefix}_correct', '')
    score_raw = request.form.get(f'{prefix}_score', '1').strip()
    image_file = request.files.get(f'{prefix}_image')
    errors = []

    text_length = func.rich_plain_length(text)
    if not text_length or text_length > 600 or len(text) > 600:
        errors.append(f'سوال {index + 1}: متن سوال را کامل بنویسید.')
    if any(not option or len(option) > 300 for option in opts):
        errors.append(f'سوال {index + 1}: هر چهار گزینه را کامل بنویسید.')
    if correct_raw not in ('1', '2', '3', '4'):
        errors.append(f'سوال {index + 1}: گزینه صحیح را مشخص کنید.')
    score = func.to_float(score_raw)
    if score is None or not 0 <= score <= 100:
        score = None
        errors.append(f'سوال {index + 1}: نمره باید بین ۰ تا ۱۰۰ باشد.')
    if image_file and image_file.filename:
        if not allowed_file(image_file.filename):
            errors.append(f'سوال {index + 1}: فرمت تصویر مجاز نیست (PNG, JPG, WEBP, GIF).')
        elif image_size(image_file) > MAX_IMAGE_SIZE:
            errors.append(f'سوال {index + 1}: حجم تصویر نباید بیشتر از ۵ مگابایت باشد.')

    return {
        'index': index,
        'old': old,
        'old_id': str(old.id) if old else '',
        'text': text,
        'opts': opts,
        'correct': int(correct_raw) if correct_raw in ('1', '2', '3', '4') else (old.correct if old else None),
        'remove_image': request.form.get(f'{prefix}_remove_image') == '1',
        'score': score,
        'score_display': score if score is not None else score_raw,
        'image_file': image_file,
        'ok': not errors,
    }, errors

def _question_display(question):
    old = question['old']
    return {
        'id': question['old_id'],
        'text': question['text'],
        'image_path': old.image_path if old else None,
        'remove_image': question.get('remove_image', False),
        'option1': question['opts'][0],
        'option2': question['opts'][1],
        'option3': question['opts'][2],
        'option4': question['opts'][3],
        'correct': question['correct'],
        'score': question['score_display'],
    }

def _question_data(question):
    return {
        'id': question.id,
        'text': question.text,
        'image_path': question.image_path,
        'option1': question.option1,
        'option2': question.option2,
        'option3': question.option3,
        'option4': question.option4,
        'correct': question.correct,
        'score': question.score,
    }

def _prefill(title='', time_limit='', shuffle=False, show_answers=False):
    return {
        'title': title,
        'time_limit': time_limit,
        'shuffle': shuffle,
        'show_answers': show_answers,
    }

@bp.route('/panel')
@login_required
def panel():
    teacher = db.session.get(Teacher, session['teacher_id'])
    if not teacher:
        session.clear()
        flash('حساب شما پیدا نشد. لطفاً دوباره وارد شوید.', 'err')
        return redirect(url_for('auth.login'))
    finalize_expired_submissions()
    quizzes = db.session.query(Quiz).filter(Quiz.teacher_id == teacher.id).order_by(Quiz.created_at.desc()).options(
        joinedload(Quiz.questions), joinedload(Quiz.submissions)
    ).all()

    submission_counts = db.session.query(
        Quiz.id,
        sa_func.count(Submission.id).label('total_count'),
        sa_func.count(case((Submission.submitted_at.isnot(None), Submission.id))).label('submitted_count'),
    ).outerjoin(
        Submission, Quiz.id == Submission.quiz_id
    ).filter(
        Quiz.teacher_id == teacher.id
    ).group_by(Quiz.id).all()

    total_students = sum(submitted_count for _, _, submitted_count in submission_counts)
    total_questions = sum(len(quiz.questions) for quiz in quizzes)

    return render_template('panel.html', teacher=teacher, quizzes=quizzes, total_students=total_students, total_questions=total_questions)

@bp.route('/quiz/new', methods=['GET', 'POST'])
@login_required
def create_quiz():
    if request.method == 'POST':
        settings = _quiz_settings(request.form, 0)
        errors = list(settings['errors'])
        questions = []
        redisplay = []

        for index in range(settings['count']):
            question, question_errors = _parse_question(index)
            errors.extend(question_errors)
            redisplay.append(_question_display(question))
            if question['ok']:
                questions.append(question)

        if errors:
            for error in errors:
                flash(error, 'err')
            return render_template(
                'create_quiz.html',
                quiz=None,
                questions_data=redisplay,
                prefill=_prefill(settings['title'], settings['raw_time'], settings['shuffle'], settings['show_answers']),
            )

        quiz = Quiz(
            teacher_id=session['teacher_id'],
            token=secrets.token_urlsafe(10),
            title=settings['title'],
            time_limit=settings['minutes'],
            shuffle_questions=settings['shuffle'],
            show_answers=settings['show_answers'],
        )
        db.session.add(quiz)
        db.session.flush()

        for question in questions:
            index = question['index']
            image_path = save_question_image(question['image_file'], quiz.token, index)
            db.session.add(Question(
                quiz_id=quiz.id,
                text=question['text'],
                image_path=image_path,
                option1=question['opts'][0],
                option2=question['opts'][1],
                option3=question['opts'][2],
                option4=question['opts'][3],
                correct=question['correct'],
                score=question['score'],
            ))

        db.session.commit()
        flash('آزمون با موفقیت ساخته شد. لینک آزمون آماده است.', 'ok')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    return render_template('create_quiz.html', quiz=None, questions_data=None, prefill=_prefill())

@bp.route('/teacher/quiz/<token>/edit', methods=['GET', 'POST'])
@login_required
def edit_quiz(token):
    quiz = func.owned_quiz_or_404(token)
    finalize_expired_submissions(quiz)

    finished = any(s.submitted_at for s in quiz.submissions)
    active = any(not s.submitted_at for s in quiz.submissions)
    if finished:
        flash('این آزمون قبلاً توسط دانش‌آموزان ثبت نهایی شده است. برای حفظ یکپارچگی نمرات و پاسخ‌ها، ویرایش سوالات امکان‌پذیر نیست. لطفاً یک آزمون جدید بسازید.', 'err')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))
    if active:
        flash('هنوز دانش‌آموزی آزمون را شروع کرده و ثبت نهایی نکرده است. برای جلوگیری از بهم‌ریختگی نمرات آن دانش‌آموز، تا زمانی که پاسخ‌ها ثبت نشده، ویرایش ممکن نیست.', 'err')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    if request.method == 'POST':
        settings = _quiz_settings(request.form, quiz.time_limit)
        errors = list(settings['errors'])
        old_questions = {q.id: q for q in Question.query.filter_by(quiz_id=quiz.id).all()}
        parsed = []
        redisplay = []

        for index in range(settings['count']):
            old_id = request.form.get(f'q{index}_id', '').strip()
            old = old_questions.get(func.to_int(old_id))
            question, question_errors = _parse_question(index, old)
            errors.extend(question_errors)
            redisplay.append(_question_display(question))
            if question['ok']:
                parsed.append(question)

        if errors:
            for error in errors:
                flash(error, 'err')
            return render_template(
                'create_quiz.html',
                quiz=quiz,
                questions_data=redisplay,
                prefill=_prefill(settings['title'], settings['raw_time'], settings['shuffle'], settings['show_answers']),
            )

        db.session.execute(db.select(Quiz).where(Quiz.id == quiz.id).with_for_update())
        busy = db.session.execute(
            db.select(Submission.id).where(Submission.quiz_id == quiz.id).with_for_update()
        ).first()
        if busy is not None:
            db.session.rollback()
            flash('دانش‌آموزی آزمون را شروع کرده است. ویرایش امکان‌پذیر نیست.', 'err')
            return redirect(url_for('teacher.quiz_detail', token=token))

        quiz.title = settings['title']
        quiz.time_limit = settings['minutes']
        quiz.shuffle_questions = settings['shuffle']
        quiz.show_answers = settings['show_answers']
        retained_paths = set()
        Question.query.filter_by(quiz_id=quiz.id).delete()
        db.session.flush()

        for question in parsed:
            index = question['index']
            old = question['old']
            image_path = old.image_path if old else None
            if request.form.get(f'q{index}_remove_image') == '1':
                image_path = None
            if question['image_file'] and question['image_file'].filename:
                image_path = save_question_image(question['image_file'], quiz.token, index)
            if image_path:
                retained_paths.add(image_path)
            db.session.add(Question(
                quiz_id=quiz.id,
                text=question['text'],
                image_path=image_path,
                option1=question['opts'][0],
                option2=question['opts'][1],
                option3=question['opts'][2],
                option4=question['opts'][3],
                correct=question['correct'],
                score=question['score'],
            ))

        for old in old_questions.values():
            if old.image_path and old.image_path not in retained_paths:
                remove_question_image(old.image_path)

        db.session.commit()
        flash('آزمون با موفقیت ویرایش شد.', 'ok')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    questions_data = [_question_data(q) for q in quiz.questions]
    return render_template(
        'create_quiz.html',
        quiz=quiz,
        questions_data=questions_data,
        prefill=_prefill(quiz.title, quiz.time_limit, quiz.shuffle_questions, quiz.show_answers),
    )

@bp.route('/teacher/quiz/<token>/duplicate', methods=['POST'])
@login_required
def duplicate_quiz(token):
    original_quiz = func.owned_quiz_or_404(token)

    new_token = secrets.token_urlsafe(10)
    copy_suffix = ' (کپی)'
    new_quiz = Quiz(
        teacher_id=session['teacher_id'],
        token=new_token,
        title=f"{original_quiz.title[:150 - len(copy_suffix)]}{copy_suffix}",
        time_limit=original_quiz.time_limit,
        shuffle_questions=original_quiz.shuffle_questions,
        show_answers=original_quiz.show_answers
    )
    db.session.add(new_quiz)
    db.session.flush()

    missing_images = 0
    for idx, q in enumerate(original_quiz.questions):
        new_image_path = None
        if q.image_path:
            old_filepath = os.path.join(UPLOAD_FOLDER, q.image_path)
            ext = q.image_path.rsplit('.', 1)[1].lower()
            new_filename = f"{new_token}_q{idx}.{ext}"
            new_filepath = os.path.join(UPLOAD_FOLDER, new_filename)
            if os.path.exists(old_filepath):
                shutil.copy2(old_filepath, new_filepath)
                new_image_path = new_filename
            else:
                missing_images += 1

        new_q = Question(
            quiz_id=new_quiz.id,
            text=q.text,
            image_path=new_image_path,
            option1=q.option1,
            option2=q.option2,
            option3=q.option3,
            option4=q.option4,
            correct=q.correct,
            score=q.score
        )
        db.session.add(new_q)

    db.session.commit()
    if missing_images:
        flash(f'آزمون کپی شد. توجه: برای {missing_images} سوال، فایل تصویر روی دیسک پیدا نشد و بدون تصویر کپی شد.', 'err')
    else:
        flash('آزمون با موفقیت کپی شد و اکنون قابل ویرایش است.', 'ok')
    return redirect(url_for('teacher.edit_quiz', token=new_token))

@bp.route('/teacher/quiz/<token>')
@login_required
def quiz_detail(token):
    quiz = func.owned_quiz_or_404(token)
    finalize_expired_submissions(quiz)
    done = [s for s in quiz.submissions if s.submitted_at]
    active = [s for s in quiz.submissions if not s.submitted_at]
    max_score = sum(q.score for q in quiz.questions)
    return render_template('quiz_detail.html', quiz=quiz, done_count=len(done), max_score=max_score,
                           has_active=bool(active), has_finished=bool(done))

@bp.route('/teacher/quiz/<token>/delete', methods=['POST'])
@login_required
def delete_quiz(token):
    quiz = func.owned_quiz_or_404(token)
    remove_quiz_images(quiz)
    db.session.delete(quiz)
    db.session.commit()
    flash('آزمون حذف شد.', 'ok')
    return redirect(url_for('teacher.panel'))

@bp.route('/teacher/quiz/<token>/results')
@login_required
def quiz_results(token):
    quiz = func.owned_quiz_or_404(token)
    finalize_expired_submissions(quiz)
    q = Submission.query.filter_by(quiz_id=quiz.id).filter(Submission.submitted_at.isnot(None))

    name = (request.args.get('name') or '').strip()
    score_v = (request.args.get('score') or '').strip()
    warn_v = (request.args.get('warn') or '').strip()
    d_from = (request.args.get('d_from') or '').strip()
    d_to = (request.args.get('d_to') or '').strip()

    active = False
    if name:
        like = f"%{name}%"
        q = q.filter(or_(Submission.first_name.ilike(like), Submission.last_name.ilike(like)))
        active = True
    score_n = func.to_float(score_v)
    if score_v and score_n is not None:
        q = q.filter(Submission.score == score_n)
        active = True
    warn_n = func.to_int(warn_v)
    if warn_v and warn_n is not None:
        q = q.filter(Submission.warnings == warn_n)
        active = True
    start_dt = func.parse_jalali_date(d_from)
    end_dt = func.parse_jalali_date(d_to)
    if start_dt:
        q = q.filter(Submission.submitted_at >= start_dt)
        active = True
    if end_dt:
        q = q.filter(Submission.submitted_at < end_dt + timedelta(days=1))
        active = True

    subs = q.order_by(Submission.submitted_at.desc()).all()
    avg = round(sum(s.score for s in subs) / len(subs), 1) if subs else 0
    best = max((s.score for s in subs), default=0)
    max_score = sum(qz.score for qz in quiz.questions)
    return render_template('quiz_results.html', quiz=quiz, subs=subs, avg=avg, best=best, max_score=max_score,
                          search=name, search_score=score_v, search_warn=warn_v,
                          search_d_from=d_from, search_d_to=d_to, filtered=active)

@bp.route('/teacher/quiz/<token>/results/pdf')
@login_required
def quiz_results_pdf(token):
    quiz = func.owned_quiz_or_404(token)
    finalize_expired_submissions(quiz)
    subs = Submission.query.filter_by(quiz_id=quiz.id).filter(Submission.submitted_at.isnot(None)).order_by(Submission.submitted_at.desc()).all()

    avg = round(sum(s.score for s in subs) / len(subs), 1) if subs else 0
    best = max((s.score for s in subs), default=0)
    max_score = sum(q.score for q in quiz.questions)

    font_url = func.font_file_url('Vazir-Bold.ttf')

    html_content = render_template(
        'quiz_results_pdf.html',
        quiz=quiz,
        subs=subs,
        avg=avg,
        best=best,
        max_score=max_score,
        font_url=font_url
    )

    from weasyprint import HTML
    try:
        pdf_file = HTML(string=html_content).write_pdf()
    except (OSError, ValueError) as e:
        current_app.logger.error('PDF render failed for quiz %s: %s', quiz.token, e)
        return render_template('message.html', icon='bi-exclamation-octagon-fill', title='خطا در ساخت PDF',
                               text='ساخت فایل PDF ممکن نشد. لطفاً دوباره تلاش کنید.',
                               back_url=url_for('teacher.quiz_results', token=quiz.token),
                               back_label='بازگشت به نتایج'), 500

    return Response(
        pdf_file,
        mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename=QuizDesk_{quiz.token}.pdf'}
    )

@bp.route('/teacher/quiz/<token>/toggle-lock', methods=['POST'])
@login_required
def toggle_quiz_lock(token):
    quiz = func.owned_quiz_or_404(token)
    quiz.is_locked = not quiz.is_locked
    db.session.commit()

    if quiz.is_locked:
        flash(f'آزمون «{quiz.title}» قفل شد. دانش‌آموزان نمی‌توانند در آن شرکت کنند.', 'ok')
    else:
        flash(f'آزمون «{quiz.title}» باز شد. دانش‌آموزان می‌توانند در آن شرکت کنند.', 'ok')

    return redirect(url_for('teacher.panel'))

@bp.route('/teacher/submission/<int:sid>')
@login_required
def submission_detail(sid):
    sub = db.session.get(Submission, sid)
    if not sub:
        abort(404)
    quiz = db.session.get(Quiz, sub.quiz_id)
    if not quiz:
        abort(404)
    if quiz.teacher_id != session.get('teacher_id'):
        abort(403)
    if not sub.submitted_at:
        finalize_expired_submissions(quiz)
        db.session.refresh(sub)
        if not sub.submitted_at:
            abort(404)
    sub = db.session.query(Submission).options(joinedload(Submission.answers)).filter_by(id=sid).one()
    questions, orig_index = func.ordered_questions(quiz, sub)
    answers = {a.question_id: a for a in sub.answers}
    warns = WarningLog.query.filter_by(submission_id=sub.id).order_by(WarningLog.created_at.asc()).all()
    wrong = sum(1 for a in sub.answers if a.selected in (1, 2, 3, 4) and not a.is_correct)
    blank = sum(1 for a in sub.answers if a.selected not in (1, 2, 3, 4))
    return render_template('submission_detail.html', sub=sub, quiz=quiz, questions=questions, answers=answers, warns=warns, wrong=wrong, blank=blank, orig_index=orig_index)

@bp.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

@bp.route('/teacher/settings', methods=['GET', 'POST'])
@login_required
def teacher_settings():
    teacher = db.session.get(Teacher, session['teacher_id'])
    if not teacher:
        session.clear()
        flash('حساب شما پیدا نشد. لطفاً دوباره وارد شوید.', 'err')
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not func.verify_password(current_password, teacher.password_hash):
            flash('رمز عبور فعلی اشتباه است.', 'err')
        elif not (6 <= len(new_password) <= func.PASSWORD_MAX_LENGTH):
            flash(f'رمز عبور جدید باید بین ۶ تا {func.PASSWORD_MAX_LENGTH} حرف باشد.', 'err')
        elif new_password != confirm_password:
            flash('تکرار رمز عبور جدید یکسان نیست.', 'err')
        else:
            teacher.password_hash = func.hash_password(new_password)
            db.session.commit()
            flash('رمز عبور شما با موفقیت تغییر کرد.', 'ok')
            return redirect(url_for('teacher.teacher_settings'))

    return render_template('settings.html', teacher=teacher, admin_username=ADMIN_USERNAME)

@bp.route('/teacher/delete_account', methods=['POST'])
@login_required
def delete_account():
    password = request.form.get('password', '')
    confirm_text = request.form.get('confirm_text', '')
    teacher = db.session.get(Teacher, session['teacher_id'])

    if not teacher:
        session.clear()
        return redirect(url_for('auth.login'))

    if not func.verify_password(password, teacher.password_hash):
        flash('رمز عبور اشتباه است.', 'err')
        return redirect(url_for('teacher.teacher_settings'))

    if confirm_text.strip() != 'حذف حساب':
        flash('متن تایید نادرست است. باید دقیقاً بنویسید: حذف حساب', 'err')
        return redirect(url_for('teacher.teacher_settings'))

    if teacher.username == ADMIN_USERNAME:
        flash('حساب مدیر اصلی قابل حذف نیست.', 'err')
        return redirect(url_for('teacher.teacher_settings'))

    for quiz in teacher.quizzes:
        remove_quiz_images(quiz)

    db.session.delete(teacher)
    db.session.commit()

    session.clear()
    flash('حساب شما و تمام اطلاعات مرتبط با آن با موفقیت حذف شد.', 'ok')
    return redirect(url_for('auth.login'))
