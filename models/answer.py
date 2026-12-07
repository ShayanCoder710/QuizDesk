from extensions import db


class Answer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey('submission.id'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('question.id'), nullable=False)
    selected = db.Column(db.SmallInteger, default=0)
    is_correct = db.Column(db.Boolean, default=False)
    question = db.relationship('Question', lazy=True)
