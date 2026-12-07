from datetime import datetime
from extensions import db


class Quiz(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey('teacher.id'), nullable=False)
    token = db.Column(db.String(40), unique=True, nullable=False)
    title = db.Column(db.String(150), nullable=False)
    time_limit = db.Column(db.Integer, nullable=False)
    shuffle_questions = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    questions = db.relationship('Question', backref='quiz', lazy=True, cascade='all, delete-orphan', order_by='Question.id')
    submissions = db.relationship('Submission', backref='quiz', lazy=True, cascade='all, delete-orphan')
    show_answers = db.Column(db.Boolean, default=False)
    is_locked = db.Column(db.Boolean, default=False)
