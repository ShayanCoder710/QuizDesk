from datetime import datetime
from extensions import db


class WarningLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey('submission.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
