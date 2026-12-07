from datetime import datetime
from extensions import db


class Submission(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quiz.id'), nullable=False)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    class_no = db.Column(db.String(30), nullable=False)
    question_order = db.Column(db.Text, nullable=False)
    started_at = db.Column(db.DateTime, default=datetime.now)
    submitted_at = db.Column(db.DateTime, nullable=True)
    score = db.Column(db.Float, default=0.0)
    total = db.Column(db.Float, default=0.0)
    warnings = db.Column(db.Integer, default=0)
    answers = db.relationship('Answer', backref='submission', lazy=True, cascade='all, delete-orphan')
    warning_logs = db.relationship('WarningLog', backref='submission', lazy=True, cascade='all, delete-orphan')
    __table_args__ = (db.Index('ix_submission_quiz_submitted', 'quiz_id', 'submitted_at'),)
