import os
from werkzeug.datastructures import FileStorage
from extensions import db
from models import Submission
from sqlalchemy.exc import DatabaseError

UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
MAX_IMAGE_SIZE = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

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

def lock_submission(sid):
    last_err = None
    for _ in range(3):
        try:
            return db.session.execute(
                db.select(Submission).where(Submission.id == sid).with_for_update()
            ).scalar_one_or_none()
        except DatabaseError as e:
            last_err = e
            db.session.rollback()
    if last_err:
        raise last_err
    return None
