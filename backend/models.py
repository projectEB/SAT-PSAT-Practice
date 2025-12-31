from sqlalchemy import Column, Integer, String, Text, Boolean, ForeignKey, DateTime, Enum
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from .database import Base

class ExamType(str, enum.Enum):
    SAT = "SAT"
    PSAT = "PSAT"

class SubjectType(str, enum.Enum):
    MATH = "MATH"
    ELA = "ELA"

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    hashed_password = Column(String)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    attempts = relationship("Attempt", back_populates="user")

class MathQuestion(Base):
    __tablename__ = "math_questions"
    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(String, index=True, unique=True) 
    exam_type = Column(Enum(ExamType))
    year = Column(Integer)
    question_text = Column(Text, nullable=False)
    choices_json = Column(Text, nullable=False)
    correct_answer = Column(String(5))
    explanation = Column(Text)
    passage_text = Column(Text, nullable=True)

class Passage(Base):
    __tablename__ = "passages"
    id = Column(Integer, primary_key=True, index=True)
    text = Column(Text, nullable=False, unique=True)

class EnglishQuestion(Base):
    __tablename__ = "english_questions"
    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(String, index=True, unique=True) 
    exam_type = Column(Enum(ExamType))
    year = Column(Integer)
    question_text = Column(Text, nullable=False)
    choices_json = Column(Text, nullable=False)
    correct_answer = Column(String(5))
    explanation = Column(Text)
    passage_id = Column(Integer, ForeignKey("passages.id"), nullable=True)
    passage = relationship("Passage")

class PracticeTestLink(Base):
    __tablename__ = "practice_test_links"
    id = Column(Integer, primary_key=True, index=True)
    test_number = Column(Integer, index=True)
    module_number = Column(Integer, index=True)
    question_source_id = Column(String, index=True)

class Attempt(Base):
    __tablename__ = "attempts"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    question_id = Column(Integer)
    selected_answer = Column(String(5))
    is_correct = Column(Boolean)
    mode = Column(String)
    subject = Column(String)
    timestamp = Column(DateTime, default=datetime.utcnow)
    
    user = relationship("User", back_populates="attempts")