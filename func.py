import json
import os
import re
import secrets
import hashlib
import hmac
import math
import html
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime
import jdatetime
from flask import session, abort, current_app
from sqlalchemy.orm import joinedload
from extensions import db
from models import Quiz, Submission, Answer

RICH_TAGS = {'p', 'br', 'b', 'strong', 'i', 'em', 'u', 'ul', 'ol', 'li', 'div', 'span',
            'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'pre', 'code'}
RICH_SKIP = {'script', 'style', 'iframe', 'object', 'embed', 'math', 'svg', 'form', 'link', 'meta'}


class _RichParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in RICH_SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in RICH_TAGS:
            self.out.append('<' + tag + '>')

    def handle_startendtag(self, tag, attrs):
        if self.skip_depth or tag not in RICH_TAGS:
            return
        self.out.append('<' + tag + '/>')

    def handle_endtag(self, tag):
        if tag in RICH_SKIP:
            if self.skip_depth:
                self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in RICH_TAGS:
            self.out.append('</' + tag + '>')

    def handle_data(self, data):
        if self.skip_depth:
            return
        self.out.append(html.escape(data, quote=False))


def sanitize_rich_text(raw):
    if not raw:
        return ''
    p = _RichParser()
    p.feed(raw)
    p.close()
    return ''.join(p.out).strip()


def rich_plain_length(raw_html):
    return len(re.sub(r'<[^>]+>', '', raw_html or '').strip())

PBKDF2_ITERATIONS = 600000
PASSWORD_MAX_LENGTH = 128

def hash_password(password):
    salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), PBKDF2_ITERATIONS).hex()
    return f'pbkdf2${PBKDF2_ITERATIONS}${salt}${hashed}'

def verify_password(password, stored):
    if not isinstance(password, str) or len(password) > PASSWORD_MAX_LENGTH:
        return False
    parts = stored.split('$')
    if len(parts) == 4 and parts[0] == 'pbkdf2':
        try:
            iterations = int(parts[1])
            if not 1 <= iterations <= 10000000:
                return False
            candidate = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(parts[2]), iterations).hex()
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(candidate, parts[3])
    if len(parts) == 2:
        salt, hashed = parts
        candidate = hashlib.sha256((salt + password).encode('utf-8')).hexdigest()
        return hmac.compare_digest(candidate, hashed)
    return False

def owned_quiz_or_404(token):
    quiz = db.session.query(Quiz).filter(Quiz.token == token).options(
        joinedload(Quiz.questions), joinedload(Quiz.submissions)
    ).first_or_404()
    if quiz.teacher_id != session.get('teacher_id'):
        abort(403)
    return quiz

def get_take(token):
    quiz = db.session.query(Quiz).filter(Quiz.token == token).options(joinedload(Quiz.questions)).first()
    if not quiz:
        return None, None
    sid = session.get(f'take_{token}')
    sub = db.session.get(Submission, sid) if sid else None
    if sub and sub.quiz_id != quiz.id:
        sub = None
    return quiz, sub

def order_of(sub):
    try:
        return json.loads(sub.question_order or '[]')
    except (TypeError, ValueError):
        return []

def ordered_questions(quiz, sub):
    question_map = {q.id: q for q in quiz.questions}
    questions = [question_map[qid] for qid in order_of(sub) if qid in question_map]
    original_index = {q.id: i + 1 for i, q in enumerate(quiz.questions)}
    return questions, original_index

def normalize_selected(raw):
    if raw is None:
        return 0
    text = str(raw).strip()
    if not text or len(text) > 20:
        return 0
    value = to_int(text)
    return value if value in (1, 2, 3, 4) else 0

def finalize_submission(sub, form_data):
    quiz = db.session.get(Quiz, sub.quiz_id)
    qids = order_of(sub)
    qmap = {q.id: q for q in quiz.questions}

    saved = {a.question_id: a.selected for a in Answer.query.filter_by(submission_id=sub.id).all()}
    Answer.query.filter_by(submission_id=sub.id).delete()
    db.session.flush()

    total_score = 0.0
    max_score = 0.0

    for qid in qids:
        q = qmap.get(qid)
        if not q:
            continue

        max_score += float(q.score)

        if form_data:
            raw = form_data.get(f'answer_{qid}') or form_data.get(f'q_{qid}')
            selected = normalize_selected(raw)
        else:
            selected = normalize_selected(saved.get(qid))

        is_correct = selected == q.correct
        if is_correct:
            total_score += float(q.score)

        db.session.add(Answer(
            submission_id=sub.id,
            question_id=qid,
            selected=selected,
            is_correct=is_correct
        ))

    sub.score = round(total_score, 4)
    sub.total = round(max_score, 4)
    sub.submitted_at = datetime.now()
    db.session.commit()

ASCII_DIGITS = '0123456789'
FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹'
ARABIC_DIGITS = '٠١٢٣٤٥٦٧٨٩'
FA_TO_ASCII = str.maketrans(ASCII_DIGITS + FA_DIGITS + ARABIC_DIGITS, ASCII_DIGITS * 3)
ASCII_TO_FA = str.maketrans(ASCII_DIGITS + ARABIC_DIGITS + '.', FA_DIGITS * 2 + '٫')

def fa_filter(value):
    return str(value).translate(ASCII_TO_FA)

PERSIAN_MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']

def _local_naive(value):
    if hasattr(value, 'tzinfo') and value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return value

def jdate_filter(value):
    if not value:
        return '—'
    jdt = jdatetime.datetime.fromgregorian(datetime=_local_naive(value))
    month_name = PERSIAN_MONTHS[jdt.month - 1]
    return f"{fa_filter(jdt.day)} {month_name} {fa_filter(jdt.year)} — {fa_filter(jdt.strftime('%H:%M'))}"

def jtime_filter(value):
    if not value:
        return '—'
    jdt = jdatetime.datetime.fromgregorian(datetime=_local_naive(value))
    return fa_filter(jdt.strftime('%H:%M:%S'))

def font_file_url(filename):
    path = os.path.abspath(os.path.join(current_app.root_path, 'static', 'fonts', filename))
    return Path(path).as_uri()

def fa_to_ascii(text):
    if not text:
        return ''
    return str(text).translate(FA_TO_ASCII)

def to_int(text, default=None):
    t = fa_to_ascii(str(text)).strip()
    if not t:
        return default
    try:
        return int(t)
    except ValueError:
        return default

def to_float(text, default=None):
    t = fa_to_ascii(str(text)).strip()
    if not t:
        return default
    try:
        value = float(t)
    except ValueError:
        return default
    return value if math.isfinite(value) else default

def jalali_to_gregorian(y, m, d):
    return jdatetime.datetime(int(y), int(m), int(d)).togregorian()

def parse_jalali_date(text):
    if not text:
        return None
    t = fa_to_ascii(str(text)).strip()
    parts = [p for p in t.replace('/', ' ').replace('-', ' ').split() if p]
    if len(parts) != 3:
        return None
    try:
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    try:
        return jalali_to_gregorian(y, m, d)
    except (ValueError, OverflowError):
        return None
