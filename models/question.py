from extensions import db


class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quiz.id'), nullable=False)
    text = db.Column(db.String(600), nullable=False)
    image_path = db.Column(db.String(300), nullable=True)
    option1 = db.Column(db.String(300), nullable=False)
    option2 = db.Column(db.String(300), nullable=False)
    option3 = db.Column(db.String(300), nullable=False)
    option4 = db.Column(db.String(300), nullable=False)
    correct = db.Column(db.SmallInteger, nullable=False)
    score = db.Column(db.Float, default=1.0)
