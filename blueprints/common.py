import os
import time
from datetime import datetime, timedelta
from functools import wraps
from flask import flash, redirect, session, url_for
from extensions import db
from models import Quiz, Submission
from sqlalchemy.exc import DatabaseError
import func

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
MAX_IMAGE_SIZE = 5 * 1024 * 1024
ADMIN_USERNAME = 'shayan'

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('teacher_id'):
            flash('لطفاً ابتدا وارد حساب خود شوید.', 'err')
            return redirect(url_for('auth.login'))
        return view(*args, **kwargs)
    return wrapped

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def image_size(file_storage):
    try:
        if not file_storage or not file_storage.stream:
            return 0
        file_storage.stream.seek(0, os.SEEK_END)
        size = file_storage.stream.tell()
        file_storage.stream.seek(0)
        return size
    except OSError:
        return 0

def save_question_image(file, token, q_index):
    if file and allowed_file(file.filename):
        ext = file.filename.rsplit('.', 1)[1].lower()
        filename = f"{token}_q{q_index}.{ext}"
        filepath = os.path.join(UPLOAD_FOLDER, filename)
        file.save(filepath)
        return filename
    return None

def remove_question_image(image_path):
    if not image_path:
        return
    filepath = os.path.join(UPLOAD_FOLDER, image_path)
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except OSError:
            pass

def remove_quiz_images(quiz):
    for question in quiz.questions:
        remove_question_image(question.image_path)

def lock_submission(sid):
    last_err = None
    for attempt in range(3):
        try:
            submission = db.session.execute(
                db.select(Submission).where(Submission.id == sid).with_for_update()
            ).scalar_one_or_none()
            if submission is not None:
                return submission
        except DatabaseError as e:
            last_err = e
            db.session.rollback()
            time.sleep(0.1 * (2 ** attempt))
        except Exception:
            db.session.rollback()
            raise

    try:
        submission = db.session.get(Submission, sid)
        if submission and not submission.submitted_at:
            return submission
    except Exception:
        db.session.rollback()

    if last_err:
        raise last_err
    return None

def finalize_expired_submissions(quiz=None):
    query = Submission.query.filter(Submission.submitted_at.is_(None))
    if quiz is not None:
        query = query.filter(Submission.quiz_id == quiz.id)
    now = datetime.now()
    for submission in query.all():
        quiz_row = quiz if quiz is not None else db.session.get(Quiz, submission.quiz_id)
        if not quiz_row:
            continue
        if now < submission.started_at + timedelta(minutes=quiz_row.time_limit):
            continue
        locked = lock_submission(submission.id)
        if locked is not None and not locked.submitted_at:
            func.finalize_submission(locked, None)
