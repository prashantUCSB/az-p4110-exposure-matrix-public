"""
POST /quiz               →  create quiz, returns {quiz_id, admin_token, student_url}
GET  /quiz/{id}          →  quiz questions (no answers, for students)
POST /quiz/{id}/submit   →  student submission
GET  /quiz/{id}/results?token=…  →  all submissions (professor view)

No auth required. Student URL is public; results URL is gated by admin_token.
Questions are generated from simulation results passed at creation time.
"""

import json
import random
import secrets
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.db import get_db

router = APIRouter()


# ── Question generation ────────────────────────────────────────────────────────

DEFECT_LABELS = ["nominal", "marginal", "CD loss", "bridging", "scum", "collapsed"]


def _generate_questions(cells: list[dict], sim_params: dict) -> list[dict]:
    """
    Build multiple-choice questions from simulation cell results.
    cells: list of cell dicts with keys dose, develop, label, cd_pct.
    Returns list of question dicts.
    """
    questions = []
    used = set()

    # Q type 1: "What defect do you expect at dose=X, develop=Y?"
    interesting = [c for c in cells if c["label"] != "nominal"]
    random.shuffle(interesting)
    for cell in interesting[:4]:
        key = (round(cell["dose"], 1), round(cell["develop"], 0))
        if key in used:
            continue
        used.add(key)
        correct = cell["label"]
        distractors = [l for l in DEFECT_LABELS if l != correct]
        random.shuffle(distractors)
        choices = [correct] + distractors[:3]
        random.shuffle(choices)
        questions.append({
            "id":       str(uuid.uuid4()),
            "type":     "defect_id",
            "text":     f"At dose = {cell['dose']:.0f} mJ/cm² and develop = {cell['develop']:.0f} s, "
                        f"what defect do you expect?",
            "choices":  choices,
            "answer":   correct,
        })

    # Q type 2: "Which condition produces the largest CD loss?"
    cd_losses = sorted(cells, key=lambda c: c["cd_pct"])
    if cd_losses:
        worst = cd_losses[0]
        other_3 = random.sample([c for c in cells if c is not worst], min(3, len(cells)-1))
        def _label(c):
            return f"Dose={c['dose']:.0f}, Dev={c['develop']:.0f} s"
        correct_text = _label(worst)
        choices = [correct_text] + [_label(c) for c in other_3]
        random.shuffle(choices)
        questions.append({
            "id":       str(uuid.uuid4()),
            "type":     "worst_cd",
            "text":     "Which condition produces the largest CD loss (most negative CD deviation)?",
            "choices":  choices,
            "answer":   correct_text,
        })

    # Q type 3: "CD % at the nominal condition is closest to…"
    nom_d = sim_params.get("nominal_dose",   90)
    nom_t = sim_params.get("nominal_develop", 60)
    questions.append({
        "id":      str(uuid.uuid4()),
        "type":    "nom_cd",
        "text":    f"At the nominal condition (dose={nom_d} mJ/cm², develop={nom_t} s), "
                   f"the CD deviation is closest to:",
        "choices": ["−30%", "−10%", "0%", "+10%", "+30%"],
        "answer":  "0%",
    })

    # Q type 4: process window direction
    nom_dose = sim_params.get("nominal_dose", 90)
    questions.append({
        "id":      str(uuid.uuid4()),
        "type":    "pw_direction",
        "text":    "If you observe resist bridging between adjacent features, "
                   "which adjustment is most likely to fix it?",
        "choices": [
            "Increase dose",
            "Decrease dose",
            "Increase develop time",
            "Decrease develop time",
        ],
        "answer": "Decrease dose",
    })

    return questions


# ── Schemas ────────────────────────────────────────────────────────────────────

class CreateQuizRequest(BaseModel):
    sim_params: dict
    cells:      list[dict]   # cell events from /simulate SSE stream
    title:      str = "Process Window Quiz"


class SubmitRequest(BaseModel):
    student_name: str
    answers:      dict[str, str]   # {question_id: chosen_answer}


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("")
def create_quiz(req: CreateQuizRequest):
    db          = get_db()
    quiz_id     = str(uuid.uuid4())
    admin_token = secrets.token_urlsafe(24)
    questions   = _generate_questions(req.cells, req.sim_params)

    db.table("quizzes").insert({
        "id":          quiz_id,
        "title":       req.title,
        "admin_token": admin_token,
        "sim_params":  json.dumps(req.sim_params),
        "questions":   json.dumps(questions),
        "created_at":  datetime.utcnow().isoformat(),
    }).execute()

    return {
        "quiz_id":    quiz_id,
        "admin_token": admin_token,
        "student_url": f"/quiz/{quiz_id}",
        "admin_url":   f"/quiz/{quiz_id}/admin?token={admin_token}",
        "n_questions": len(questions),
    }


@router.get("/{quiz_id}")
def get_quiz(quiz_id: str):
    db  = get_db()
    row = db.table("quizzes").select("id,title,questions").eq("id", quiz_id).single().execute()
    if not row.data:
        raise HTTPException(404, "Quiz not found")
    questions = json.loads(row.data["questions"])
    # Strip answers before sending to student
    for q in questions:
        q.pop("answer", None)
    return {"quiz_id": quiz_id, "title": row.data["title"], "questions": questions}


@router.post("/{quiz_id}/submit")
def submit_quiz(quiz_id: str, req: SubmitRequest):
    db  = get_db()
    row = db.table("quizzes").select("questions").eq("id", quiz_id).single().execute()
    if not row.data:
        raise HTTPException(404, "Quiz not found")

    questions = json.loads(row.data["questions"])
    answer_key = {q["id"]: q["answer"] for q in questions}

    correct = sum(1 for qid, ans in req.answers.items() if answer_key.get(qid) == ans)
    score   = round(correct / len(questions) * 100) if questions else 0

    sub_id = str(uuid.uuid4())
    db.table("quiz_submissions").insert({
        "id":           sub_id,
        "quiz_id":      quiz_id,
        "student_name": req.student_name,
        "answers":      json.dumps(req.answers),
        "score":        score,
        "n_correct":    correct,
        "n_questions":  len(questions),
        "submitted_at": datetime.utcnow().isoformat(),
    }).execute()

    # Return score + correct answers
    return {
        "score":       score,
        "n_correct":   correct,
        "n_questions": len(questions),
        "answer_key":  answer_key,
    }


@router.get("/{quiz_id}/results")
def get_results(quiz_id: str, token: str):
    db  = get_db()
    row = db.table("quizzes").select("admin_token,title,questions").eq("id", quiz_id).single().execute()
    if not row.data:
        raise HTTPException(404, "Quiz not found")
    if row.data["admin_token"] != token:
        raise HTTPException(403, "Invalid admin token")

    subs = db.table("quiz_submissions") \
             .select("student_name,score,n_correct,n_questions,submitted_at") \
             .eq("quiz_id", quiz_id) \
             .order("submitted_at") \
             .execute()

    return {
        "title":       row.data["title"],
        "questions":   json.loads(row.data["questions"]),
        "submissions": subs.data or [],
    }
