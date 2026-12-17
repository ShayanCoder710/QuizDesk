import os
import secrets
import shutil
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, abort, send_from_directory, Response
from flask import current_app
from sqlalchemy import or_
from sqlalchemy.orm import joinedload
from extensions import db
from models import Teacher, Quiz, Submission, Question, WarningLog
import func
from .common import UPLOAD_FOLDER, ALLOWED_EXTENSIONS, MAX_IMAGE_SIZE, allowed_file, image_size, save_question_image, lock_submission

bp = Blueprint('teacher', __name__)

@bp.route('/panel')
def panel():
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))
    teacher = db.session.get(Teacher, session['teacher_id'])
    if not teacher:
        session.clear()
        flash('حساب شما پیدا نشد. لطفاً دوباره وارد شوید.', 'err')
        return redirect(url_for('auth.login'))
    quizzes = db.session.query(Quiz).filter(Quiz.teacher_id == teacher.id).order_by(Quiz.created_at.desc()).options(
        joinedload(Quiz.questions), joinedload(Quiz.submissions)
    ).all()

    from sqlalchemy import func, case

    submission_counts = db.session.query(
        Quiz.id,
        func.count(Submission.id).label('total_count'),
        func.count(case((Submission.submitted_at.isnot(None), Submission.id))).label('submitted_count')
    ).outerjoin(Submission, Quiz.id == Submission.quiz_id)\
     .filter(Quiz.teacher_id == teacher.id)\
     .group_by(Quiz.id)\
     .all()

    count_dict = {quiz_id: (total_count, submitted_count) for quiz_id, total_count, submitted_count in submission_counts}

    total_students = sum(counts[1] for counts in count_dict.values())
    total_questions = sum(len(q.questions) for q in quizzes)

    return render_template('panel.html', teacher=teacher, quizzes=quizzes, total_students=total_students, total_questions=total_questions)

@bp.route('/quiz/new', methods=['GET', 'POST'])
def create_quiz():
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))
    if request.method == 'POST':
        if not request.form.get('csrf_token'):
            flash('خطای اعتبارسنجی امنیتی. لطفاً صفحه را رفرش کنید.', 'err')
            return render_template('create_quiz.html', quiz=None, questions_data=None, prefill={
                'title': '', 'time_limit': '', 'shuffle': False, 'show_answers': False,
            }), 400

        title = request.form.get('title', '').strip()
        raw_time = request.form.get('time_limit', '').strip()
        shuffle = 'shuffle' in request.form
        show_answers = 'show_answers' in request.form
        errors = []

        if not title or len(title) > 150:
            errors.append('نام آزمون الزامی است و باید حداکثر ۱۵۰ حرف باشد.')
        try:
            minutes = int(raw_time)
            if not (1 <= minutes <= 480):
                errors.append('زمان آزمون باید بین ۱ تا ۴۸۰ دقیقه باشد.')
        except ValueError:
            minutes = 0
            errors.append('زمان آزمون معتبر نیست.')
        try:
            count = int(request.form.get('question_count', '0'))
        except ValueError:
            count = 0
        if not (1 <= count <= 200):
            errors.append('حداقل ۱ و حداکثر ۲۰۰ سوال می‌توان ساخت.')

        questions = []
        redisplay = []
        for i in range(count):
            text = func.sanitize_rich_text(request.form.get(f'q{i}_text', ''))
            opts = [request.form.get(f'q{i}_opt{j}', '').strip() for j in range(1, 5)]
            correct_raw = request.form.get(f'q{i}_correct', '')
            score_raw = request.form.get(f'q{i}_score', '1').strip()
            image_file = request.files.get(f'q{i}_image')
            ok = True

            if not func.rich_plain_length(text) or func.rich_plain_length(text) > 600:
                errors.append(f'سوال {i + 1}: متن سوال را کامل بنویسید.')
                ok = False
            if any((not o) or len(o) > 300 for o in opts):
                errors.append(f'سوال {i + 1}: هر چهار گزینه را کامل بنویسید.')
                ok = False
            if correct_raw not in ('1', '2', '3', '4'):
                errors.append(f'سوال {i + 1}: گزینه صحیح را مشخص کنید.')
                ok = False
            try:
                score = float(score_raw)
                if not (0 <= score <= 100):
                    errors.append(f'سوال {i + 1}: نمره باید بین ۰ تا ۱۰۰ باشد.')
                    ok = False
            except ValueError:
                score = None
                errors.append(f'سوال {i + 1}: نمره معتبر نیست.')
                ok = False
            if image_file and image_file.filename:
                if not allowed_file(image_file.filename):
                    errors.append(f'سوال {i + 1}: فرمت تصویر مجاز نیست (PNG, JPG, WEBP, GIF).')
                    ok = False
                elif image_size(image_file) > MAX_IMAGE_SIZE:
                    errors.append(f'سوال {i + 1}: حجم تصویر نباید بیشتر از ۵ مگابایت باشد.')
                    ok = False

            redisplay.append({
                'id': '', 'text': text, 'image_path': None,
                'option1': opts[0], 'option2': opts[1],
                'option3': opts[2], 'option4': opts[3],
                'correct': int(correct_raw) if correct_raw in ('1', '2', '3', '4') else None,
                'score': score if score is not None else score_raw,
            })
            if ok:
                questions.append((text, opts, int(correct_raw), score))

        if errors:
            for e in errors:
                flash(e, 'err')
            return render_template(
                'create_quiz.html',
                quiz=None,
                questions_data=redisplay,
                prefill={
                    'title': title,
                    'time_limit': raw_time,
                    'shuffle': shuffle,
                    'show_answers': show_answers,
                }
            )
        else:
            quiz = Quiz(teacher_id=session['teacher_id'], token=secrets.token_urlsafe(10), title=title, time_limit=minutes, shuffle_questions=shuffle, show_answers=show_answers)
            db.session.add(quiz)
            db.session.flush()

            for i, (text, opts, correct, score) in enumerate(questions):
                image_file = request.files.get(f'q{i}_image')
                image_path = save_question_image(image_file, quiz.token, i)

                db.session.add(Question(
                    quiz_id=quiz.id, text=text, image_path=image_path,
                    option1=opts[0], option2=opts[1], option3=opts[2], option4=opts[3],
                    correct=correct, score=score
                ))

            db.session.commit()
            flash('آزمون با موفقیت ساخته شد. لینک آزمون آماده است.', 'ok')
            return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    return render_template('create_quiz.html', quiz=None, questions_data=None, prefill={
        'title': '', 'time_limit': '', 'shuffle': False, 'show_answers': False,
    })

@bp.route('/teacher/quiz/<token>/edit', methods=['GET', 'POST'])
def edit_quiz(token):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))

    quiz = func.owned_quiz_or_404(token)

    now = datetime.now()
    for s in [x for x in quiz.submissions if not x.submitted_at and (x.started_at + timedelta(minutes=quiz.time_limit)) < now]:
        locked = lock_submission(s.id)
        if locked is not None and not locked.submitted_at:
            func.finalize_submission(locked, None)

    finished = [s for s in quiz.submissions if s.submitted_at]
    active = [s for s in quiz.submissions if not s.submitted_at]
    if finished:
        flash('این آزمون قبلاً توسط دانش‌آموزان ثبت نهایی شده است. برای حفظ یکپارچگی نمرات و پاسخ‌ها، ویرایش سوالات امکان‌پذیر نیست. لطفاً یک آزمون جدید بسازید.', 'err')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))
    if active:
        flash('هنوز دانش‌آموزی آزمون را شروع کرده و ثبت نهایی نکرده است. برای جلوگیری از بهم‌ریختگی نمرات آن دانش‌آموز، تا زمانی که پاسخ‌ها ثبت نشده، ویرایش ممکن نیست.', 'err')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    if request.method == 'POST':
        errors = []
        title = request.form.get('title', '').strip()
        if not title or len(title) > 150:
            errors.append('نام آزمون الزامی است و باید حداکثر ۱۵۰ حرف باشد.')
        try:
            minutes = int(request.form.get('time_limit', '').strip())
            if not 1 <= minutes <= 480:
                raise ValueError
        except (TypeError, ValueError):
            minutes = quiz.time_limit
            errors.append('زمان آزمون باید بین ۱ تا ۴۸۰ دقیقه باشد.')
        try:
            question_count = int(request.form.get('question_count', '0'))
        except ValueError:
            question_count = 0
        if not 1 <= question_count <= 200:
            errors.append('حداقل ۱ و حداکثر ۲۰۰ سوال می‌توان ساخت.')
        old_questions = {q.id: q for q in Question.query.filter_by(quiz_id=quiz.id).all()}
        parsed = []
        redisplay = []
        for i in range(question_count):
            text = func.sanitize_rich_text(request.form.get(f'q{i}_text', ''))
            opts = [request.form.get(f'q{i}_opt{j}', '').strip() for j in range(1, 5)]
            correct_raw = request.form.get(f'q{i}_correct', '')
            score_raw = request.form.get(f'q{i}_score', '1').strip()
            old_id = request.form.get(f'q{i}_id', '').strip()
            image_file = request.files.get(f'q{i}_image')
            old = old_questions.get(int(old_id)) if old_id.isdigit() else None
            ok = True

            if not func.rich_plain_length(text) or func.rich_plain_length(text) > 600:
                errors.append(f'سوال {i + 1}: متن سوال را کامل بنویسید.')
                ok = False
            if any(not o or len(o) > 300 for o in opts):
                errors.append(f'سوال {i + 1}: هر چهار گزینه را کامل بنویسید.')
                ok = False
            if correct_raw not in ('1', '2', '3', '4'):
                errors.append(f'سوال {i + 1}: گزینه صحیح را مشخص کنید.')
                ok = False
            try:
                score = float(score_raw)
                if not 0 <= score <= 100:
                    errors.append(f'سوال {i + 1}: نمره معتبر نیست.')
                    ok = False
            except (TypeError, ValueError):
                score = None
                errors.append(f'سوال {i + 1}: نمره معتبر نیست.')
                ok = False
            if image_file and image_file.filename:
                if not allowed_file(image_file.filename):
                    errors.append(f'سوال {i + 1}: فرمت تصویر مجاز نیست (PNG, JPG, WEBP, GIF).')
                    ok = False
                elif image_size(image_file) > MAX_IMAGE_SIZE:
                    errors.append(f'سوال {i + 1}: حجم تصویر نباید بیشتر از ۵ مگابایت باشد.')
                    ok = False

            redisplay.append({
                'id': old_id,
                'text': text,
                'image_path': old.image_path if old else None,
                'option1': opts[0], 'option2': opts[1],
                'option3': opts[2], 'option4': opts[3],
                'correct': int(correct_raw) if correct_raw in ('1', '2', '3', '4') else (old.correct if old else None),
                'score': score if score is not None else score_raw,
            })
            if ok:
                parsed.append((i, text, opts, int(correct_raw), score, old_id))
        if errors:
            for e in errors:
                flash(e, 'err')
            return render_template(
                'create_quiz.html',
                quiz=quiz,
                questions_data=redisplay,
                prefill={
                    'title': title,
                    'time_limit': request.form.get('time_limit', ''),
                    'shuffle': 'shuffle' in request.form,
                    'show_answers': 'show_answers' in request.form,
                }
            )
        quiz.title, quiz.time_limit = title, minutes
        quiz.shuffle_questions = 'shuffle' in request.form
        quiz.show_answers = 'show_answers' in request.form
        retained_paths = set()
        Question.query.filter_by(quiz_id=quiz.id).delete()
        db.session.flush()
        for i, text, opts, correct, score, old_id in parsed:
            old = old_questions.get(int(old_id)) if old_id.isdigit() else None
            image_path = old.image_path if old else None
            if request.form.get(f'q{i}_remove_image') == '1':
                image_path = None
            image_file = request.files.get(f'q{i}_image')
            if image_file and image_file.filename:
                image_path = save_question_image(image_file, quiz.token, i)
            if image_path:
                retained_paths.add(image_path)
            db.session.add(Question(quiz_id=quiz.id, text=text, image_path=image_path,
                                    option1=opts[0], option2=opts[1], option3=opts[2], option4=opts[3],
                                    correct=correct, score=score))
        for old in old_questions.values():
            if old.image_path and old.image_path not in retained_paths:
                path = os.path.join(UPLOAD_FOLDER, old.image_path)
                if os.path.exists(path):
                    os.remove(path)
        db.session.commit()
        flash('آزمون با موفقیت ویرایش شد.', 'ok')
        return redirect(url_for('teacher.quiz_detail', token=quiz.token))

    questions_data = [
        {
            'id': q.id,
            'text': q.text,
            'image_path': q.image_path,
            'option1': q.option1,
            'option2': q.option2,
            'option3': q.option3,
            'option4': q.option4,
            'correct': q.correct,
            'score': q.score
        }
        for q in quiz.questions
    ]

    return render_template('create_quiz.html', quiz=quiz, questions_data=questions_data, prefill={
        'title': quiz.title,
        'time_limit': quiz.time_limit,
        'shuffle': quiz.shuffle_questions,
        'show_answers': quiz.show_answers,
    })

@bp.route('/teacher/quiz/<token>/duplicate', methods=['POST'])
def duplicate_quiz(token):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))

    original_quiz = func.owned_quiz_or_404(token)

    new_token = secrets.token_urlsafe(10)
    new_quiz = Quiz(
        teacher_id=session['teacher_id'],
        token=new_token,
        title=f"{original_quiz.title} (کپی)",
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
def quiz_detail(token):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))
    quiz = func.owned_quiz_or_404(token)
    done = [s for s in quiz.submissions if s.submitted_at]
    active = [s for s in quiz.submissions if not s.submitted_at]
    max_score = sum(q.score for q in quiz.questions)
    return render_template('quiz_detail.html', quiz=quiz, done_count=len(done), max_score=max_score,
                           has_active=bool(active), has_finished=bool(done))

@bp.route('/teacher/quiz/<token>/delete', methods=['POST'])
def delete_quiz(token):
    quiz = func.owned_quiz_or_404(token)
    for q in quiz.questions:
        if q.image_path:
            filepath = os.path.join(UPLOAD_FOLDER, q.image_path)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass
    db.session.delete(quiz)
    db.session.commit()
    flash('آزمون حذف شد.', 'ok')
    return redirect(url_for('teacher.panel'))

@bp.route('/teacher/quiz/<token>/results')
def quiz_results(token):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))
    quiz = func.owned_quiz_or_404(token)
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
def quiz_results_pdf(token):
    if not session.get('teacher_id'):
        return redirect(url_for('auth.login'))

    quiz = func.owned_quiz_or_404(token)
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
def toggle_quiz_lock(token):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))

    quiz = func.owned_quiz_or_404(token)
    quiz.is_locked = not quiz.is_locked
    db.session.commit()

    if quiz.is_locked:
        flash(f'آزمون «{quiz.title}» قفل شد. دانش‌آموزان نمی‌توانند در آن شرکت کنند.', 'ok')
    else:
        flash(f'آزمون «{quiz.title}» باز شد. دانش‌آموزان می‌توانند در آن شرکت کنند.', 'ok')

    return redirect(url_for('teacher.panel'))

@bp.route('/teacher/submission/<int:sid>')
def submission_detail(sid):
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))
    sub = db.session.query(Submission).options(joinedload(Submission.answers)).get(sid)
    if not sub or not sub.submitted_at:
        abort(404)
    quiz = db.session.get(Quiz, sub.quiz_id)
    if not quiz or quiz.teacher_id != session.get('teacher_id'):
        abort(403)
    qids = func.order_of(sub)
    qmap = {q.id: q for q in quiz.questions}
    questions = [qmap[qid] for qid in qids if qid in qmap]
    answers = {a.question_id: a for a in sub.answers}
    warns = WarningLog.query.filter_by(submission_id=sub.id).order_by(WarningLog.created_at.asc()).all()
    wrong = len([a for a in sub.answers if a.selected and not a.is_correct])
    blank = len([a for a in sub.answers if not a.selected])
    orig_index = {q.id: i + 1 for i, q in enumerate(quiz.questions)}
    return render_template('submission_detail.html', sub=sub, quiz=quiz, questions=questions, answers=answers, warns=warns, wrong=wrong, blank=blank, orig_index=orig_index)

@bp.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

@bp.route('/teacher/settings', methods=['GET', 'POST'])
def teacher_settings():
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))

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
        elif len(new_password) < 6:
            flash('رمز عبور جدید باید حداقل ۶ حرف باشد.', 'err')
        elif new_password != confirm_password:
            flash('تکرار رمز عبور جدید یکسان نیست.', 'err')
        else:
            teacher.password_hash = func.hash_password(new_password)
            db.session.commit()
            flash('رمز عبور شما با موفقیت تغییر کرد.', 'ok')
            return redirect(url_for('teacher.teacher_settings'))

    return render_template('settings.html', teacher=teacher)

@bp.route('/teacher/delete_account', methods=['POST'])
def delete_account():
    if not session.get('teacher_id'):
        flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
        return redirect(url_for('auth.login'))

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

    for quiz in teacher.quizzes:
        for q in quiz.questions:
            if q.image_path:
                filepath = os.path.join(UPLOAD_FOLDER, q.image_path)
                if os.path.exists(filepath):
                    try:
                        os.remove(filepath)
                    except OSError:
                        pass

    db.session.delete(teacher)
    db.session.commit()

    session.clear()
    flash('حساب شما و تمام اطلاعات مرتبط با آن با موفقیت حذف شد.', 'ok')
    return redirect(url_for('auth.login'))
